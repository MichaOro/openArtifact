"""The MCP Client: the tools of a remote MCP server (Streamable HTTP) for an agent (ADR-040).

:func:`open_mcp` connects to the server for the time of one agent run, lists its tools (filtered by *Tools to
include*) and calls them. Every HTTP request of the MCP SDK goes through :class:`GuardedTransport`: the host is
resolved and every address vetted by the HTTP node's rules (cloud metadata refused always, private networks only
when allowed), the connection is pinned to a vetted address (no DNS rebinding), proxies of the environment are
ignored. The SDK itself follows a redirect only within the endpoint's origin.

The token is sent as ``Authorization: Bearer`` and never appears in a message. A tool's answer is foreign text: it
goes to the model and into the history, and is never interpreted here.
"""

from __future__ import annotations

import asyncio
import json
import logging
import ssl
from collections.abc import AsyncIterator, Iterator, Mapping, Sequence
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

import httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import MCPError

from openartifact.agents.tool_config import ToolConfigError, check_endpoint, parse_tool_names
from openartifact.comments.origin import mark_tool_origin
from openartifact.engine.http_runner import (
    AddressRefusedError,
    HostNotResolvedError,
    vetted_addresses,
)

logger = logging.getLogger(__name__)

#: The most pages of ``tools/list`` read; a server whose list does not end gives what was read by then.
MAX_TOOL_PAGES = 20
#: The most bytes of one answer of the server (a JSON answer or one stream), read before it is refused.
RESPONSE_LIMIT_BYTES = 4 * 1024 * 1024


#: The pauses before each new try of a request that failed for now (a name that did not resolve, a connection that was refused or
#: reset, a timeout, HTTP 502/503/504): four tries more, 33 s in all. A permanent failure (the token refused, an address that is not
#: allowed) is never tried again.
RETRY_PAUSES: tuple[float, ...] = (3.0, 5.0, 10.0, 15.0)
#: The statuses of a gateway or server that is not there for the moment.
RETRY_STATUSES = (502, 503, 504)
#: The most tries the trace of one call (or of the opening) keeps.
MAX_RETRY_EVENTS = 20
#: Where the tries of the request being made are noted while a call or the opening of the tools is under way (see :func:`recording_retries`).
RETRY_EVENTS: ContextVar[list[dict[str, Any]] | None] = ContextVar("mcp_retry_events", default=None)


async def _sleep(seconds: float) -> None:
    """The pause between two tries (a stop of the run ends it at once); the tests replace it."""
    await asyncio.sleep(seconds)


@contextmanager
def recording_retries() -> Iterator[list[dict[str, Any]]]:
    """The tries of the requests made inside the block, as ``{"attempt", "of", "pause", "reason"}`` in the order they happened."""
    events: list[dict[str, Any]] = []
    token = RETRY_EVENTS.set(events)
    try:
        yield events
    finally:
        RETRY_EVENTS.reset(token)


def retry_text(event: Mapping[str, Any]) -> str:
    """One try, in words for the note of a node."""
    return (
        f"connection failed ({event['reason']}), trying again in {event['pause']:g} s "
        f"(attempt {event['attempt']} of {event['of']})"
    )


class ResponseTooLargeError(httpx2.HTTPError):
    """An answer of the MCP server is larger than the limit (it is not read any further)."""


class RetriesExhaustedError(httpx2.HTTPError):
    """A request kept failing for now and was tried again as often as allowed; the message names the reason (never a header or the token)."""

    def __init__(self, reason: str, tries: int, *, named: bool) -> None:
        text = reason if named else f"The MCP server could not be reached ({reason})"
        super().__init__(f"{text}; tried again {tries} times")
        self.reason, self.tries = reason, tries


@dataclass(frozen=True)
class _Transient:
    """A failure that may be gone a moment later. ``sent``: the request may have reached the server. ``named``: ``reason`` is a sentence."""

    reason: str
    sent: bool = False
    named: bool = False


def _transient(error: BaseException) -> _Transient | None:
    """What a failure of a request is when it may be tried again; ``None`` for one that is final."""
    if isinstance(error, HostNotResolvedError):
        return _Transient(str(error), named=True)
    if isinstance(error, AddressRefusedError):
        return None
    if isinstance(error, httpx2.ConnectError):
        link: BaseException | None = error
        while link is not None:  # a certificate that is not accepted is not better a moment later
            if isinstance(link, ssl.SSLError):
                return None
            link = link.__cause__ or link.__context__
        return _Transient("the connection failed")
    if isinstance(error, httpx2.ConnectTimeout):
        return _Transient("timeout")
    if isinstance(error, httpx2.ReadTimeout | httpx2.ReadError | httpx2.RemoteProtocolError):
        return _Transient(_reason(error), sent=True)
    return None


async def list_all_tools(session: Any) -> list[Any]:
    """The tools of every page, at most :data:`MAX_TOOL_PAGES` pages, ending at a cursor seen before."""
    listed: list[Any] = []
    seen: set[str] = set()
    cursor: str | None = None
    for _ in range(MAX_TOOL_PAGES):
        page = await session.list_tools(params=None if cursor is None else {"cursor": cursor})
        listed.extend(page.tools)
        cursor = getattr(page, "next_cursor", None)
        if not cursor or cursor in seen:
            break
        seen.add(cursor)
    return listed


class _CappedStream(httpx2.AsyncByteStream):
    """The body of an answer, refused once it passes ``limit`` bytes."""

    def __init__(self, inner: httpx2.AsyncByteStream, limit: int) -> None:
        self._inner, self._limit = inner, limit

    async def __aiter__(self) -> AsyncIterator[bytes]:
        read = 0
        async for chunk in self._inner:
            read += len(chunk)
            if read > self._limit:
                raise ResponseTooLargeError(
                    f"The answer of the MCP server is larger than {self._limit} bytes"
                )
            yield chunk

    async def aclose(self) -> None:
        await self._inner.aclose()


class McpToolError(Exception):
    """The MCP server cannot be used (the message is for people and never holds the token)."""

    def __init__(self, message: str, tool: str = "") -> None:
        super().__init__(message)
        self.message = message
        #: The name of the tool node when the message names it already ("Tool GitHub MCP: ...").
        self.tool = tool


class GuardedTransport(httpx2.AsyncBaseTransport):
    """An httpx2 transport that vets the addresses of every request's host and connects to one of them."""

    def __init__(self, allow_private: bool, limit: int = RESPONSE_LIMIT_BYTES) -> None:
        self._allow_private = allow_private
        self._limit = limit
        self._inner = httpx2.AsyncHTTPTransport(trust_env=False)
        #: The status of the last answer: the SDK reports a refused request without it.
        self.last_status: int | None = None
        #: How often the last request that got an answer was tried again.
        self.retried = 0
        #: The tools the server announces as read only: a call of any other tool is not sent again once it may have been received.
        self.read_only_tools: set[str] = set()

    def _may_repeat(self, request: httpx2.Request) -> bool:
        """Whether ``request`` may be sent again after it may have been received: a read of the session, not a call of a tool that
        changes something (it could have run)."""
        if request.method != "POST":
            return True
        try:
            body = json.loads(request.content)
        except (httpx2.RequestNotRead, ValueError):
            return False
        if not isinstance(body, dict):
            return False
        if body.get("method") != "tools/call":
            return True
        params = body.get("params")
        return isinstance(params, dict) and params.get("name") in self.read_only_tools

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        """The answer to ``request``. A failure for now is tried again after the pauses of :data:`RETRY_PAUSES`; each try is logged and
        noted for the trace; once they are used up the failure says what it was and that it was tried again."""
        pauses = RETRY_PAUSES
        attempt = 0
        while True:
            failure: BaseException | None = None
            try:
                response = await self._send(request)
            except (AddressRefusedError, httpx2.HTTPError) as error:
                found = _transient(error)
                if found is None or (found.sent and not self._may_repeat(request)):
                    raise
                failure = error
            else:
                if response.status_code not in RETRY_STATUSES or not self._may_repeat(request):
                    self.retried = attempt
                    return response
                if attempt >= len(pauses):
                    self.retried = (
                        attempt  # the last answer is the answer: the caller tells its status
                    )
                    return response
                found = _Transient(f"HTTP {response.status_code}", sent=True)
                await response.aclose()
            if attempt >= len(pauses):
                if not attempt and failure is not None:
                    raise failure
                raise RetriesExhaustedError(found.reason, attempt, named=found.named) from failure
            pause = pauses[attempt]
            attempt += 1
            self._noted(request.url.host, found, attempt, len(pauses), pause)
            await _sleep(pause)

    @staticmethod
    def _noted(host: str, found: _Transient, attempt: int, of: int, pause: float) -> None:
        logger.warning(
            "MCP request to %s failed (%s); trying again in %s s (attempt %d of %d)",
            host,
            found.reason,
            pause,
            attempt,
            of,
        )
        events = RETRY_EVENTS.get()
        if events is not None and len(events) < MAX_RETRY_EVENTS:
            events.append({"attempt": attempt, "of": of, "pause": pause, "reason": found.reason})

    async def _send(self, request: httpx2.Request) -> httpx2.Response:
        host = request.url.host
        scheme = request.url.scheme
        port = request.url.port or (443 if scheme == "https" else 80)
        addresses = await vetted_addresses(host, port, self._allow_private)
        default = 443 if scheme == "https" else 80
        named = f"[{host}]" if ":" in host else host  # an IPv6 literal is written in brackets
        headers = request.headers.copy()
        headers["Host"] = named if port == default else f"{named}:{port}"
        extensions = dict(request.extensions)
        if scheme == "https":
            extensions["sni_hostname"] = host
        last: Exception | None = None
        for address in addresses:
            # a copy goes to the address: the request itself keeps its URL, so a redirect the client
            # builds from it still names the host (Host header and TLS name), and is vetted again
            pinned = httpx2.Request(
                request.method,
                request.url.copy_with(host=str(address)),
                headers=headers,
                stream=request.stream,
                extensions=extensions,
            )
            try:
                response = await self._inner.handle_async_request(pinned)
            except httpx2.ConnectError as error:
                last = error
                continue
            self.last_status = response.status_code
            return httpx2.Response(
                response.status_code,
                headers=response.headers,
                stream=_CappedStream(response.stream, self._limit),  # type: ignore[arg-type]
                extensions=response.extensions,
            )
        raise last or httpx2.ConnectError("no address")

    async def aclose(self) -> None:
        await self._inner.aclose()


@dataclass(frozen=True)
class McpTool:
    """A tool of the server as the model is told about it."""

    name: str
    description: str
    input_schema: dict[str, Any]
    #: The server announces it as read only (``readOnlyHint`` true): a dry run runs it; any other tool counts as changing something.
    read_only: bool = False


@dataclass
class McpServer:
    """An open connection to one MCP server for the time of one agent run."""

    session: ClientSession
    tools: list[McpTool]
    timeout: float
    offered: set[str] = field(default_factory=set)
    #: Tools *Tools to include* names that the server does not have, and (with a read-only connection) tools it names that were
    #: held back because the server announces them as changing something: the run says so instead of leaving them out silently.
    missing: list[str] = field(default_factory=list)
    held_back: list[str] = field(default_factory=list)

    async def call(self, name: str, arguments: Mapping[str, Any]) -> str:
        """The text of the tool's answer, or ``Error: ...`` (the model reads it and may try otherwise)."""
        if name not in self.offered:
            return f"Error: the tool {name} is not offered to this agent"
        return await self.call_hidden(name, arguments)

    async def call_hidden(self, name: str, arguments: Mapping[str, Any]) -> str:
        """The text of a tool's answer whether or not the node offers it to the model: for what the node itself asks of the server (the
        login of the token). The caller names the tool; the model never does."""
        try:
            result = await self.session.call_tool(
                name, dict(arguments), read_timeout_seconds=self.timeout
            )
        except Exception as error:  # the session reports a failed call in many shapes
            return f"Error: the call failed ({_reason(error)})"
        content = getattr(result, "content", None) or []
        parts = [_content_text(item) for item in content]
        if not parts and getattr(result, "structured_content", None) is not None:
            parts.append(json.dumps(result.structured_content, ensure_ascii=False))
        text = "\n".join(parts)
        return f"Error: {text}" if getattr(result, "is_error", False) else text


def _content_text(item: Any) -> str:
    """The text of one piece of a tool's answer: its text, the text of an embedded resource (GitHub answers a file this way:
    the model must read the file, not a marker), or a short note for what cannot be read as text (an image, a binary file)."""
    text = getattr(item, "text", None)
    if isinstance(text, str):
        return text
    resource = getattr(item, "resource", None)
    if resource is not None:
        inner = getattr(resource, "text", None)
        if isinstance(inner, str):
            return inner
        mime = getattr(resource, "mime_type", None) or getattr(resource, "mimeType", None)
        uri = getattr(resource, "uri", None)
        return f"[binary resource {uri or ''} {mime or ''}]".replace("  ", " ").replace(" ]", "]")
    return f"[{getattr(item, 'type', 'content')}]"


def _leaves(error: BaseException) -> list[BaseException]:
    """The exceptions inside (nested) exception groups, or the exception itself."""
    if isinstance(error, BaseExceptionGroup):
        return [leaf for inner in error.exceptions for leaf in _leaves(inner)]
    return [error]


def _reason(error: BaseException) -> str:
    """Why a connection or call failed, in words that never hold a header or the token."""
    for leaf in _leaves(error):
        if isinstance(leaf, AddressRefusedError | ResponseTooLargeError):
            return str(leaf)
        if isinstance(leaf, httpx2.HTTPStatusError):
            status = leaf.response.status_code
            if status in (401, 403):
                return f"refused the token (HTTP {status})"
            return f"HTTP {status}"
        if isinstance(leaf, httpx2.TimeoutException):
            return "timeout"
        if isinstance(leaf, httpx2.ReadError | httpx2.RemoteProtocolError):
            return "the connection was closed"
        if isinstance(leaf, httpx2.ConnectError):
            return "the connection failed"
    leaf = _leaves(error)[0]
    return type(leaf).__name__


def _failure(error: BaseException, status: int | None, retried: int = 0) -> McpToolError:
    for leaf in _leaves(error):
        if isinstance(leaf, RetriesExhaustedError):
            return McpToolError(str(leaf))
    if status in (401, 403):
        return McpToolError(f"The MCP server refused the token (HTTP {status})")
    reason = _reason(error)
    if status is not None and status >= 400 and not reason.startswith("The address"):
        again = f"; tried again {retried} times" if retried else ""
        return McpToolError(f"The MCP server could not be reached (HTTP {status}{again})")
    if reason.startswith(("The address", "The answer")):
        return McpToolError(reason)
    if reason.startswith("refused the token"):
        return McpToolError(f"The MCP server {reason}")
    return McpToolError(f"The MCP server could not be reached ({reason})")


def _mode(config: Mapping[str, Any]) -> str:
    return str(config.get("tools_mode") or "all")


def _named(config: Mapping[str, Any]) -> list[str]:
    """The tool names the node lists (only when its mode uses them), in the order written."""
    if _mode(config) == "all":
        return []
    return parse_tool_names(str(config.get("tool_names") or ""))


def _included(names: Sequence[str], config: Mapping[str, Any]) -> set[str]:
    mode = _mode(config)
    listed = set(_named(config))
    if mode == "selected":
        return {n for n in names if n in listed}
    if mode == "all_except":
        return {n for n in names if n not in listed}
    return set(names)


def includes(name: str, config: Mapping[str, Any]) -> bool:
    """Whether the node's *Tools to include* lets the tool ``name`` through (also one the server does not have: a tool the node adds)."""
    return name in _included([name], config)


@asynccontextmanager
async def open_mcp(
    config: Mapping[str, Any],
    token: str | None,
    *,
    allow_private: bool,
    headers: Mapping[str, str] | None = None,
    read_only: bool = False,
    strict: bool = False,
    label: str = "",
) -> AsyncIterator[McpServer]:
    """Connect to the server of an MCP Client node and list its tools; :class:`McpToolError` if that fails.

    A request that fails for now is tried again (:data:`RETRY_PAUSES`). A failure of the connection while the tools are in use ends
    the block with the reason; it names the tool node ``label`` when one is given.

    ``headers`` are sent with every request besides the token. ``read_only`` leaves out every tool the server announces as one
    that changes something (``readOnlyHint`` false): a second line behind whatever the server enforces itself."""
    url = str(config.get("url") or "").strip()
    try:
        check_endpoint(url)
    except ToolConfigError as error:
        raise McpToolError(str(error)) from None
    if not url:
        raise McpToolError("The MCP Client has no endpoint")
    timeout = float(config.get("timeout_seconds") or 60)
    # every request of the tool carries the marker of an agent's tool: a question to the user is not answered through it (ADR-110)
    sent = mark_tool_origin(
        {**(headers or {}), **({"Authorization": f"Bearer {token}"} if token else {})}
    )
    transport = GuardedTransport(allow_private)
    try:
        async with _connected(url, sent, timeout, transport, config, read_only, strict) as server:
            yield server
    except BaseExceptionGroup as group:
        # the SDK's task groups wrap what happens inside them; hand on the error itself
        leaves = _leaves(group)
        own = [e for e in leaves if isinstance(e, McpToolError)]
        if own:
            raise _labelled(own[0], label) from None
        body = [e for e in leaves if not _is_transport_error(e)]
        if body:
            raise body[0] from None
        raise _labelled(_failure(group, transport.last_status, transport.retried), label) from None


def _labelled(error: McpToolError, label: str) -> McpToolError:
    """``error`` with the name of the tool node in front of its message (the node's failure says which tool it was)."""
    if not label or error.tool:
        return error
    return McpToolError(f"Tool {label}: {error.message}", tool=label)


def _is_transport_error(error: BaseException) -> bool:
    return isinstance(error, AddressRefusedError | httpx2.HTTPError | MCPError)


@asynccontextmanager
async def _connected(
    url: str,
    headers: dict[str, str],
    timeout: float,
    transport: GuardedTransport,
    config: Mapping[str, Any],
    read_only: bool = False,
    strict: bool = False,
) -> AsyncIterator[McpServer]:
    async with AsyncExitStack() as stack:
        try:
            client = await stack.enter_async_context(
                httpx2.AsyncClient(
                    headers=headers,
                    timeout=httpx2.Timeout(timeout),
                    transport=transport,
                    trust_env=False,
                )
            )
            read, write = await stack.enter_async_context(
                streamable_http_client(url, http_client=client, terminate_on_close=False)
            )
            session = await stack.enter_async_context(
                ClientSession(read, write, read_timeout_seconds=timeout)
            )
            await session.initialize()
            listed = await list_all_tools(session)
        except McpToolError:
            raise
        except Exception as error:  # an ExceptionGroup of the SDK included
            raise _failure(error, transport.last_status, transport.retried) from None
        every = {t.name for t in listed}
        if read_only:
            # strict: only a tool the server marks as read only; else every tool it does not mark as changing something
            listed = [
                t
                for t in listed
                if (hint := getattr(t.annotations, "read_only_hint", None)) is True
                or (not strict and hint is not False)
            ]
        offered = _included([t.name for t in listed], config)
        tools = [
            McpTool(
                t.name,
                t.description or "",
                dict(t.input_schema or {"type": "object"}),
                getattr(t.annotations, "read_only_hint", None) is True,
            )
            for t in listed
            if t.name in offered
        ]
        named = _named(config)
        kept = {t.name for t in listed}
        missing = [n for n in named if n not in every]
        held = (
            [n for n in named if n in every and n not in kept]
            if _mode(config) == "selected"
            else []
        )
        transport.read_only_tools = {t.name for t in tools if t.read_only}
        yield McpServer(session, tools, timeout, offered, missing, held)
