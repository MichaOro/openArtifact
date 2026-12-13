"""The ASGI application of the relay (ADR-184, section 5.3): the only thing a job can reach of the application.

It has no routes of its own and no access gate, because it has no API: a request is let in only with the token of a run that is under
way (``tokens.py``), and then only the four requests of the table in ``forward.py`` are served. A request is checked in this order:
the token, its deadline, the path and the interface, the limits (in flight, per minute, per run), the body (size, no encoding, JSON,
the model of the run), the headers; then the bytes are forwarded to the provider and the answer is passed on as it comes. A refusal
that is a sign of a loop (an unknown path, a wrong interface or model, a body that is too large) counts towards the revocation of the
token; a rate limit does not.

What is written: one INFO line for each request (``openartifact.relay``) with no body, header, key or token in it; the counters of the
token (``tokens.py``) for the detail of the step; and, through ``on_refused``, the security event of a refusal, at most one a minute for
each token. The response of an answer that fails after it has begun is not completed: the connection is dropped, which is how the CLI
learns that the stream broke.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable, MutableMapping
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from openartifact.engine.http_runner import (
    AddressRefusedError,
    ConnectFailedError,
    ConnectTimedOutError,
    StreamedResponse,
    guarded_stream,
)
from openartifact.relay import forward
from openartifact.relay.forward import Route
from openartifact.relay.limits import RelayLimits
from openartifact.relay.tokens import RelayRecord, RelayTokens

logger = logging.getLogger("openartifact.relay")

Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
#: Called with the record of the token and a short reason when a request is refused (the security event ``relay.refused``).
OnRefused = Callable[[RelayRecord, str], Awaitable[None]]

#: The largest error body of a provider that is read to mask the key in it; a larger one is not passed on.
ERROR_BODY_LIMIT = 1024 * 1024
#: Bodies larger than this are parsed in a thread: a 32 MiB document would stop the event loop of the whole application for a moment.
THREAD_PARSE_BYTES = 256 * 1024
#: The relay writes at most one security event for a token in this many seconds.
EVENT_SECONDS = 60.0


class _AnswerError(Exception):
    """A request ends with this answer of the relay's own. ``refusal`` says whether it is a refusal of the CLI that is counted
    (``count``), counted towards revoking the token (``revoke``), or the provider's failure (``none``)."""

    def __init__(
        self,
        status: int,
        reason: str,
        message: str,
        *,
        refusal: Literal["revoke", "count", "none"] = "none",
        retry_after: int | None = None,
        close: bool = False,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.reason = reason
        self.message = message
        self.refusal = refusal
        self.retry_after = retry_after
        self.close = close


class _ClientGoneError(Exception):
    """The CLI closed its connection before it was answered."""


@dataclass
class _Request:
    """What is known of a request while it is handled, for its log line."""

    method: str
    raw_path: str
    query: bytes
    headers: dict[str, str]
    started: float = field(default_factory=time.monotonic)
    record: RelayRecord | None = None
    status: int = 0
    bytes_in: int = 0
    bytes_out: int = 0
    note: str = ""
    response_started: bool = False
    #: The reason of a refusal (``unknown_token`` for a request no token belongs to): the log line says it.
    reason: str = ""


async def _until_gone(receive: Receive) -> None:
    while (await receive())["type"] != "http.disconnect":
        pass


def _headers_of(scope: Message) -> dict[str, str]:
    """The header names in lower case, the first value of each (a repeated header of the fixed list is not combined)."""
    headers: dict[str, str] = {}
    for name, value in scope.get("headers", []):
        headers.setdefault(name.decode("latin-1").lower(), value.decode("latin-1"))
    return headers


def _token_of(headers: dict[str, str]) -> str:
    """The token the CLI sent: as a bearer (OpenCode, Claude Code with ``ANTHROPIC_AUTH_TOKEN``) or as ``x-api-key`` (Claude Code
    with ``ANTHROPIC_API_KEY``)."""
    authorization = headers.get("authorization", "")
    if authorization[:7].lower() == "bearer ":
        return authorization[7:].strip()
    return headers.get("x-api-key", "").strip()


class RelayApp:
    """The relay. ``tokens`` is the owner of the run tokens, ``limits`` the numbers of the settings; ``on_refused`` (optional) is told of
    a refusal, at most once a minute for a token."""

    def __init__(
        self, tokens: RelayTokens, limits: RelayLimits, *, on_refused: OnRefused | None = None
    ) -> None:
        self.tokens = tokens
        self.limits = limits
        self.on_refused = on_refused

    async def __call__(self, scope: Message, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return  # no lifespan (the listener is started without one) and no websocket
        raw = scope.get("raw_path")
        req = _Request(
            method=scope["method"],
            raw_path=raw.decode("latin-1") if raw else scope["path"],
            query=scope.get("query_string", b""),
            headers=_headers_of(scope),
        )
        try:
            await self._handle(req, receive, send)
        except _AnswerError as answer:
            await self._answer(req, answer, send)
        except _ClientGoneError:
            req.note = "client gone"
            req.status = req.status or 499
        except asyncio.CancelledError:
            record = req.record
            if record is None or not record.ended:
                raise
            # the run ended, or the token was revoked: the owner cancelled this request. It is over, and the CLI is told.
            task = asyncio.current_task()
            if task is not None:
                task.uncancel()
            req.note = f"token {record.ended}"
            if not req.response_started:
                req.status = 401
                await self._send_error(req, 401, "The token of this run has ended", send)
        except Exception:
            logger.exception("relay: a request failed inside the relay")
            req.note = "relay error"
            if not req.response_started:
                req.status = 500
                await self._send_error(req, 500, "The relay failed", send)
        finally:
            self._log(req)

    # ── the checks, in order ─────────────────────────────────────────

    async def _handle(self, req: _Request, receive: Receive, send: Send) -> None:
        limits = self.limits
        token = _token_of(req.headers)
        record = self.tokens.lookup(token) if token else None
        if record is None or record.ended:
            req.reason = "unknown_token"
            limited = self.tokens.unknown_attempt(per_minute=limits.unknown_per_minute)
            if limited is not None:
                raise _AnswerError(
                    limited.status, "unknown_rate", limited.reason, retry_after=limited.retry_after
                )
            raise _AnswerError(
                401, "unknown_token", "The relay needs the token of a run that is under way"
            )
        req.record = record
        if self.tokens.expired(record):
            raise _AnswerError(401, "expired", "The token of this run has expired", refusal="count")
        route = forward.find_route(req.method, req.raw_path)
        if route is None or (route.interface != record.interface and route.local):
            # a path that is not in the table; and the list of models of the other form, which this relay does not have
            raise _AnswerError(404, "unknown_path", "Not found", refusal="revoke")
        if route.interface != record.interface:
            raise _AnswerError(
                403,
                "wrong_interface",
                f"This token is for the interface {record.interface}; the path {req.raw_path} "
                "is of another one",
                refusal="revoke",
            )
        refusal = self.tokens.admit(
            record,
            per_token_in_flight=limits.in_flight_per_token,
            total_in_flight=limits.in_flight_total,
            per_minute=limits.per_minute,
            per_run=limits.per_run,
        )
        if refusal is not None:
            raise _AnswerError(
                refusal.status,
                "run_limit" if refusal.status == 403 else "rate_limited",
                refusal.reason,
                refusal="count",
                retry_after=refusal.retry_after,
            )
        try:
            if route.local:
                body = forward.models_answer(record)
                self.tokens.count_out(record, len(body))
                req.bytes_out = len(body)
                await self._send_whole(
                    req, 200, [(b"content-type", b"application/json")], body, send
                )
            else:
                await self._forward(req, record, route, receive, send)
        finally:
            self.tokens.finish(record)

    async def _forward(
        self, req: _Request, record: RelayRecord, route: Route, receive: Receive, send: Send
    ) -> None:
        limits = self.limits
        if "content-encoding" in req.headers:
            raise _AnswerError(
                415,
                "encoding",
                "A request with a Content-Encoding is refused",
                refusal="revoke",
                close=True,
            )
        length = req.headers.get("content-length")
        if length is not None:
            if not length.isdigit():
                raise _AnswerError(
                    400, "bad_length", "The Content-Length is not a number", refusal="revoke"
                )
            if int(length) > limits.max_request_bytes:
                raise _AnswerError(
                    413, "too_large", self._too_large(), refusal="revoke", close=True
                )
        body = await self._read_body(receive)
        parsed: object
        try:
            if len(body) > THREAD_PARSE_BYTES:
                parsed = await asyncio.to_thread(json.loads, body)
            else:
                parsed = json.loads(body)
        except ValueError as error:  # includes the UnicodeDecodeError of a body that is no UTF-8
            parsed = error
        problem = forward.body_problem(parsed, record)
        if problem is not None:
            raise _AnswerError(400, problem[0], problem[1], refusal="revoke")
        try:
            headers = forward.upstream_headers(record, req.headers)
        except forward.HeaderRefusedError as error:
            raise _AnswerError(400, "bad_header", str(error), refusal="revoke") from error
        url = forward.upstream_url(record, route, req.query)
        self.tokens.count_in(record, len(body))
        req.bytes_in = len(body)
        # the exchange runs beside a watch on the CLI's connection: when the CLI goes away the request to the provider is closed
        work = asyncio.create_task(self._exchange(req, record, url, headers, body, send))
        gone = asyncio.create_task(_until_gone(receive))
        try:
            await asyncio.wait({work, gone}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in (work, gone):
                if not task.done():
                    task.cancel()
            await asyncio.gather(work, gone, return_exceptions=True)
        if work.cancelled():
            raise _ClientGoneError
        work.result()

    def _too_large(self) -> str:
        return f"The body is larger than {self.limits.max_request_bytes} bytes"

    async def _read_body(self, receive: Receive) -> bytes:
        """The whole body of the request, at most ``max_request_bytes``, with no more than ``idle_seconds`` between two pieces."""
        limit = self.limits.max_request_bytes
        parts: list[bytes] = []
        size = 0
        while True:
            try:
                async with asyncio.timeout(self.limits.idle_seconds):
                    message = await receive()
            except TimeoutError:
                raise _AnswerError(
                    408,
                    "slow_body",
                    "The body of the request did not arrive in time",
                    refusal="revoke",
                    close=True,
                ) from None
            if message["type"] == "http.disconnect":
                raise _ClientGoneError
            piece = message.get("body", b"")
            size += len(piece)
            if size > limit:
                raise _AnswerError(
                    413, "too_large", self._too_large(), refusal="revoke", close=True
                )
            parts.append(piece)
            if not message.get("more_body"):
                return b"".join(parts)

    # ── to the provider and back ─────────────────────────────────────

    async def _exchange(
        self,
        req: _Request,
        record: RelayRecord,
        url: str,
        headers: dict[str, str],
        body: bytes,
        send: Send,
    ) -> None:
        limits = self.limits
        try:
            async with guarded_stream(
                "POST",
                url,
                headers,
                body,
                connect_timeout=limits.connect_seconds,
                idle_timeout=limits.idle_seconds,
                allow_private=record.allow_private,
            ) as upstream:
                req.status = upstream.status
                if upstream.status >= 400:
                    await self._pass_error(req, record, upstream, send)
                else:
                    await self._pass_stream(req, record, upstream, send)
        except _AnswerError:
            raise
        except (httpx.HTTPError, ConnectFailedError, AddressRefusedError, ValueError) as error:
            if (
                req.response_started
            ):  # it has begun: it cannot be an error answer any more, the connection is dropped
                req.note = f"aborted: {type(error).__name__}"
                return
            raise self._upstream_failed(error) from error

    @staticmethod
    def _upstream_failed(error: Exception) -> _AnswerError:
        """The answer for a provider that could not be reached or did not answer, and no secret in it: the names of the failure only."""
        if isinstance(error, ConnectTimedOutError | httpx.TimeoutException):
            return _AnswerError(504, "upstream_timeout", "The provider did not answer in time")
        if isinstance(error, ConnectFailedError | AddressRefusedError):
            return _AnswerError(
                502, "upstream_unreachable", f"The provider could not be reached ({error})"
            )
        if isinstance(error, ValueError):
            return _AnswerError(
                502, "upstream_address", "The address of the provider is not usable"
            )
        return _AnswerError(
            502, "upstream_failed", f"The provider failed ({type(error).__name__})"
        )  # an httpx error: its text may carry the address, so only its name

    async def _pass_error(
        self, req: _Request, record: RelayRecord, upstream: StreamedResponse, send: Send
    ) -> None:
        """An error answer is read whole (it is small) so that the provider's key can be masked in it, then passed on as it came."""
        data = bytearray()
        async for chunk in upstream.chunks():
            data += chunk
            if len(data) > ERROR_BODY_LIMIT:
                raise _AnswerError(
                    502,
                    "upstream_error_too_large",
                    "The provider's error answer is too large to pass on",
                )
        body = forward.mask_key(bytes(data), record.key)
        self.tokens.count_out(record, len(body))
        req.bytes_out = len(body)
        headers = forward.passed_response_headers(upstream.headers.raw)
        await self._send_whole(req, upstream.status, headers, body, send)

    async def _pass_stream(
        self, req: _Request, record: RelayRecord, upstream: StreamedResponse, send: Send
    ) -> None:
        headers = forward.passed_response_headers(upstream.headers.raw)
        await send({"type": "http.response.start", "status": upstream.status, "headers": headers})
        req.response_started = True
        async for chunk in upstream.chunks():
            if record.counters.bytes_out + len(chunk) > self.limits.response_bytes_per_run:
                req.note = "aborted: the answers of the run are over its budget"
                return  # not completed: the CLI sees a dropped connection
            self.tokens.count_out(record, len(chunk))
            req.bytes_out += len(chunk)
            await send({"type": "http.response.body", "body": chunk, "more_body": True})
        await send({"type": "http.response.body", "body": b"", "more_body": False})

    # ── answering ────────────────────────────────────────────────────

    async def _answer(self, req: _Request, answer: _AnswerError, send: Send) -> None:
        record = req.record
        req.status = answer.status
        req.reason = answer.reason
        if record is not None and answer.refusal != "none":
            revoked = self.tokens.refuse(
                record, limit=self.limits.max_refusals if answer.refusal == "revoke" else None
            )
            if revoked:
                req.note = "token revoked: too many refusals"
            await self._note(record, answer.reason)
        if req.response_started:  # it cannot be answered any more: the connection is dropped
            req.note = req.note or f"aborted: {answer.reason}"
            return
        await self._send_error(
            req,
            answer.status,
            answer.message,
            send,
            retry_after=answer.retry_after,
            close=answer.close,
        )

    async def _send_error(
        self,
        req: _Request,
        status: int,
        message: str,
        send: Send,
        *,
        retry_after: int | None = None,
        close: bool = False,
    ) -> None:
        record = req.record
        shape = record.interface if record is not None else forward.shape_of_path(req.raw_path)
        headers = [(b"content-type", b"application/json")]
        if retry_after is not None:
            headers.append((b"retry-after", str(retry_after).encode()))
        if close:
            headers.append((b"connection", b"close"))
        await self._send_whole(
            req, status, headers, forward.error_body(shape, status, message), send
        )

    async def _send_whole(
        self,
        req: _Request,
        status: int,
        headers: list[tuple[bytes, bytes]],
        body: bytes,
        send: Send,
    ) -> None:
        req.status = status
        head = [*headers, (b"content-length", str(len(body)).encode())]
        await send({"type": "http.response.start", "status": status, "headers": head})
        req.response_started = True
        await send({"type": "http.response.body", "body": body})

    async def _note(self, record: RelayRecord, reason: str) -> None:
        """The security event of a refusal, at most one a minute for a token; it never breaks the request it belongs to."""
        if self.on_refused is None:
            return
        now = self.tokens.now()
        if record.last_event is not None and now - record.last_event < EVENT_SECONDS:
            return
        record.last_event = now
        try:
            await self.on_refused(record, reason)
        except Exception:
            logger.exception("relay: the security event of a refusal could not be written")

    # ── the log ──────────────────────────────────────────────────────

    def _log(self, req: _Request) -> None:
        """One line for a request: who, which provider, interface and model, the status, the time and the bytes. Nothing of the request
        or of the answer, no header, no key and no token."""
        millis = int((time.monotonic() - req.started) * 1000)
        record = req.record
        note = f" note={req.note}" if req.note else ""
        if record is None:
            level = logging.DEBUG if req.status == 429 else logging.INFO
            logger.log(
                level, "relay refused status=%d ms=%d reason=%s", req.status, millis, req.reason
            )
            return
        logger.info(
            "relay exec=%.8s node=%.8s provider=%s interface=%s model=%s status=%d ms=%d in=%d out=%d%s",
            record.execution_id,
            record.node_id,
            forward.clean(record.provider_name),
            record.interface,
            forward.clean(record.model),
            req.status,
            millis,
            req.bytes_in,
            req.bytes_out,
            note,
        )
