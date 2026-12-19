"""Request hardening as ASGI middleware: Host check, body size limit, cross-site guard, headers.

Outermost first: :class:`SecurityHeaders`, :class:`HostCheck`, :class:`BodyLimit`,
:class:`CrossSiteGuard`, then the access gate (``security.py``). Each one is a pure ASGI wrapper, so
it protects pages, the browser API, the integration API and ``/mcp`` alike.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from starlette.responses import JSONResponse, PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from openartifact.cache.http_cache import IMMUTABLE
from openartifact.config import Settings

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
#: Reachable under any Host header, so that container health checks work whatever the list says.
HEALTH_PATHS = ("/health",)


def _headers(scope: Scope) -> dict[str, str]:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}


async def _refuse(scope: Scope, receive: Receive, send: Send, response: PlainTextResponse) -> None:
    if scope["type"] == "http":
        await response(scope, receive, send)
    else:
        await send({"type": "websocket.close", "code": 1008})


def _host_only(host: str) -> str:
    """``Host: Example.org:2909`` -> ``example.org`` (an IPv6 literal keeps its brackets)."""
    host = host.strip().lower()
    if host.startswith("["):
        return host[: host.find("]") + 1]
    return host.partition(":")[0].rstrip(".")  # "localhost." is the same name as "localhost"


class HostCheck:
    """Answer only to the configured host names (``allowed_hosts``); empty list: no check."""

    def __init__(self, app: ASGIApp, allowed: list[str]) -> None:
        self.app = app
        self.allowed = allowed

    def _ok(self, host: str) -> bool:
        for pattern in self.allowed:
            if pattern == "*" or host == pattern:
                return True
            if pattern.startswith("*.") and host.endswith(pattern[1:]):
                return True
        return False

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] in ("http", "websocket")
            and self.allowed
            and scope["path"] not in HEALTH_PATHS
            and not self._ok(_host_only(_headers(scope).get("host", "")))
        ):
            await _refuse(scope, receive, send, PlainTextResponse("Invalid host header", 400))
            return
        await self.app(scope, receive, send)


#: The upload of a file to the Workbench of a card (card #368): the body is the file as base64 in JSON, so it may be larger than the usual limit; the largest
#: file the settings allow is 10 MiB (14 MiB of base64 with the rest of the body). The route checks the real limit of one file and answers ``422``.
UPLOAD_PATH = re.compile(r"^/api/tasks/[^/]+/workbench/upload$")
UPLOAD_BODY_LIMIT = 15 * 1024 * 1024


class BodyLimit:
    """Refuse a request body larger than ``limit`` bytes with ``413``, declared or streamed (the upload route of the Workbench has a limit of its own)."""

    def __init__(self, app: ASGIApp, limit: int) -> None:
        self.app = app
        self.limit = limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = _headers(scope).get("content-length", "")
        too_large = PlainTextResponse("The request is too large", 413)
        limit = (
            max(self.limit, UPLOAD_BODY_LIMIT)
            if scope["method"] == "POST" and UPLOAD_PATH.match(scope["path"])
            else self.limit
        )
        if declared.isdigit() and int(declared) > limit:
            await too_large(scope, receive, send)
            return

        received = 0
        exceeded = False
        started = False

        async def counting_receive() -> Message:
            nonlocal received, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    exceeded = True
                    # the application sees the client leave; nothing it answers is sent
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal started
            if exceeded:
                return
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, counting_receive, guarded_send)
        except Exception:
            if not exceeded:
                raise
        if exceeded and not started:
            await too_large(scope, receive, send)


class CrossSiteGuard:
    """Refuse state-changing requests that a foreign page could have caused.

    Requests without ``Origin`` and ``Sec-Fetch-Site`` (curl, scripts, agents) pass. A browser
    request passes only when it comes from this very site. Unsafe ``/api`` requests that carry a
    body must say they are JSON, which a cross-site form or ``no-cors`` fetch cannot do.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in UNSAFE_METHODS:
            await self.app(scope, receive, send)
            return
        headers = _headers(scope)
        problem = self._problem(scope, headers)
        if problem is not None:
            status, message = problem
            await JSONResponse({"detail": message}, status_code=status)(scope, receive, send)
            return
        await self.app(scope, receive, send)

    @staticmethod
    def _problem(scope: Scope, headers: dict[str, str]) -> tuple[int, str] | None:
        if headers.get("sec-fetch-site") in ("cross-site", "same-site"):
            return 403, "Cross-site request refused"
        origin = headers.get("origin")
        if (
            origin is not None
            and urlsplit(origin).netloc.lower() != headers.get("host", "").lower()
        ):
            return 403, "Cross-origin request refused"
        has_body = (
            headers.get("content-length", "0") not in ("", "0") or "transfer-encoding" in headers
        )
        if scope["path"].startswith("/api/") and has_body:
            media = headers.get("content-type", "").partition(";")[0].strip().lower()
            if media != "application/json" and not media.endswith("+json"):
                return 415, "Send the body as application/json"
        return None


#: The one public class of answers: the build's own files. Every other path is private to the signed-in browser.
PUBLIC_PREFIX = "/static/"
NO_STORE = b"no-store"
#: ``no-transform`` is not about caching but about the body: a proxy must not compress or re-chunk it. A stream (the MCP SDK's SSE
#: answers, the event stream) depends on it, so a route's own value keeps it next to the one ``no-store``.
NO_STORE_NO_TRANSFORM = b"no-store, no-transform"
#: The logout route marks its own answer with this header; ``SecurityHeaders`` turns it into ``Clear-Site-Data`` and drops it (ADR-194).
CLEAR_MARKER = b"x-oa-clear-cache"
PUBLIC_STATUSES = frozenset({200, 206, 304})
IMMUTABLE_VALUE = IMMUTABLE.encode()
CLEAR_CACHE = b'"cache"'


class HeaderPolicy:
    """The headers that keep a page inside its own origin (CSP, framing, sniffing, referrer, HSTS), for one path and scheme.

    One source for :class:`SecurityHeaders` and for the answer to an unhandled error, which Starlette sends from outside every
    middleware (SA-08)."""

    def __init__(self, settings: Settings) -> None:
        self.hsts = settings.cookie_secure == "true"
        self.docs = settings.docs_enabled
        scripts = "'self' 'unsafe-inline'" if settings.csp_script_unsafe_inline else "'self'"
        self.policy = (
            f"default-src 'self'; script-src {scripts}; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; worker-src 'none'; frame-ancestors 'none'; "
            "base-uri 'none'; form-action 'self'"
        )
        # Swagger UI (/api/docs) loads its scripts and styles from a CDN and starts with an inline script
        cdn = "https://cdn.jsdelivr.net"
        self.docs_policy = (
            f"default-src 'self'; script-src 'self' 'unsafe-inline' {cdn}; "
            f"style-src 'self' 'unsafe-inline' {cdn}; img-src 'self' data: https://fastapi.tiangolo.com; "
            "connect-src 'self'; worker-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )

    def headers(
        self, path: str, scheme: str | None, *, outside: bool = False
    ) -> list[tuple[bytes, bytes]]:
        """The headers for ``path``. ``outside`` is for an answer sent from outside :class:`SecurityHeaders` (an unhandled error): no
        mount runs there to say what a file under /static is, so nothing there is public and the answer is ``no-store`` as well."""
        policy = self.docs_policy if path == "/api/docs" and self.docs else self.policy
        found = [
            (b"content-security-policy", policy.encode()),
            (b"x-content-type-options", b"nosniff"),
            (b"referrer-policy", b"same-origin"),
            (b"x-frame-options", b"DENY"),
        ]
        if self.hsts or scheme == "https":
            found.append((b"strict-transport-security", b"max-age=31536000"))
        if outside or not path.startswith(PUBLIC_PREFIX):
            # What the server answers is for this browser and this moment: no cache keeps it (ADR-194). Only the files of
            # /static/ are public and carry their own policy.
            found.append((b"cache-control", NO_STORE))
        return found


class SecurityHeaders:
    """Add the headers of :class:`HeaderPolicy` to every answer that passes through the middlewares."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.policy = HeaderPolicy(settings)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        own = self.policy.headers(scope["path"], scope.get("scheme"))
        in_static = scope["path"].startswith(PUBLIC_PREFIX)
        private = any(k == b"cache-control" for k, _ in own)

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", [])]
                ours = own
                # The logout route is the only code that may ask for the purge. The marker is read from its answer and never
                # forwarded, so a request that a guard refused before the route ran, or any other route, cannot cause it.
                clears = any(k.lower() == CLEAR_MARKER for k, _ in headers)
                headers = [(k, v) for k, v in headers if k.lower() != CLEAR_MARKER]
                if in_static:
                    # Only a real file of the current build is public: the mount sends ``immutable`` for exactly that, and only
                    # with a success status. Any other answer under /static (an older build, a plain path, a 404) is private.
                    kept = (
                        message["status"] in PUBLIC_STATUSES
                        and (b"cache-control", IMMUTABLE_VALUE) in headers
                    )
                    if not kept:
                        headers = [(k, v) for k, v in headers if k.lower() != b"cache-control"]
                        headers.append((b"cache-control", NO_STORE))
                elif private:
                    # whatever a route said (no-cache, an event stream's own value) is replaced by the one policy; only the
                    # route's ``no-transform`` survives, because it protects a stream from a proxy that compresses or buffers it
                    transform = any(
                        k.lower() == b"cache-control"
                        and b"no-transform" in [d.strip().lower() for d in v.split(b",")]
                        for k, v in headers
                    )
                    headers = [(k, v) for k, v in headers if k.lower() != b"cache-control"]
                    if transform:
                        ours = [
                            (k, NO_STORE_NO_TRANSFORM if k == b"cache-control" else v)
                            for k, v in own
                        ]
                headers += ours
                if clears:
                    headers.append((b"clear-site-data", CLEAR_CACHE))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, with_headers)
