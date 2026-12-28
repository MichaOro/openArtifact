"""Access protection: one API token from the settings, accepted as a bearer header or, for the
browser, as a session cookie set by the sign-in page.

* :class:`AccessGate` guards the whole application once a token is configured: pages, the browser's
  API, Swagger and the integration API. Open stay ``/health``, the sign-in page and the static files.
* :class:`TokenProtected` guards the mounted MCP server, which only ever accepts the bearer header.
* Without a token the application is open as before, but the integration API (``/api/v1``) and the
  MCP server (``/mcp``) refuse everything: they are meant to be reached from outside.

Who the acting person is, once a request is in, is the identity resolver's answer (``identity.py``, set by :func:`establish_person`).

The request hardening (Host check, body limit, cross-site guard, headers) is ``api/hardening.py``.

:func:`protect_process_memory` keeps Code-node processes (same user as the application) from reading
the application's environment. What it does and does not cover is documented there.
"""

from __future__ import annotations

import logging
import re
import secrets
import sys
from collections.abc import Mapping
from contextvars import ContextVar
from typing import Annotated, Any, Literal
from urllib.parse import parse_qsl, quote, urlencode

from fastapi import Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.types import ASGIApp, Receive, Scope, Send

from openartifact import identity
from openartifact.config import Settings
from openartifact.credentials import tokens as managed_tokens

logger = logging.getLogger(__name__)

BEARER = "bearer "
COOKIE = "oa_session"
SECURE_COOKIE = "__Host-oa_session"  # only a Secure cookie may carry the prefix (and needs Path=/)
OPEN_PATHS = (
    "/health",
    "/login",
    "/logout",
    "/login/sso",
    "/login/sso/callback",
    "/api/session",  # reads the cookie itself, so the gate's ``verify`` (which notes the last use) does not run for it
)
OPEN_PREFIXES = ("/static/",)
CHALLENGE = {"WWW-Authenticate": "Bearer"}
#: Makes Swagger UI offer an "Authorize" button for the token.
bearer_scheme = HTTPBearer(auto_error=False, description="The API token (OPENARTIFACT_API_TOKEN)")


def token_matches(configured: str, given: bytes) -> bool:
    """The one token comparison: constant time, on bytes (so no character can make it fail).

    A header arrives decoded as latin-1, a form value as text: callers encode them back.
    """
    return bool(configured) and secrets.compare_digest(given, configured.encode())


def unauthorized(message: str) -> JSONResponse:
    """The ``401`` answer of the middlewares (the dependency raises the same as an HTTPException)."""
    return JSONResponse({"detail": message}, status_code=401, headers=CHALLENGE)


def token_error(configured: str, header: str | None) -> str | None:
    """Why a request with this ``Authorization`` header is refused (``None``: it is accepted).

    The header text is what ASGI servers produce (latin-1), so it is compared as bytes: a header
    with other characters is a wrong token, not an error.
    """
    if not configured:
        return "The API token is not configured (set OPENARTIFACT_API_TOKEN)"
    if not header or not header.lower().startswith(BEARER):
        return "Send the API token as 'Authorization: Bearer <token>'"
    if not token_matches(configured, header[len(BEARER) :].strip().encode("latin-1", "replace")):
        return "Invalid API token"
    return None


#: Who makes the current request, when it is known: the name of the managed token (ADR-051) or ``ADMIN`` for the
#: environment token. ``None``: a browser (or no authentication at all). Set by the gates below, read by whoever
#: writes something under a name (comments, ADR-055); the caller cannot influence it.
principal: ContextVar[str | None] = ContextVar("principal", default=None)
#: The principal of the environment (administrative) token: the only one that may name an author itself.
ADMIN = "\0admin"

Access = Literal["admin", "session", "managed", "open"]
#: How the current request got in (SA-02): ``admin`` the environment token, ``session`` a signed-in browser (the token's sign-in
#: or SSO), ``managed`` a managed token (ADR-051), ``open`` no token is configured. Set by the gates only; ``None`` means no gate
#: ran, which :func:`require_operator` refuses whenever a token is configured.
access: ContextVar[Access | None] = ContextVar("access", default=None)
#: The SSO subject of a signed-in browser, when the session knows it (WP-05); the actor of what it does.
session_identity: ContextVar[str | None] = ContextVar("session_identity", default=None)


#: The id of the browser session of the current request (to keep it when the operator revokes all the others).
current_session: ContextVar[str | None] = ContextVar("current_session", default=None)


async def browser_session(app: object, value: str | None) -> Any:
    """The server-side session (``sessions.SessionService``) of a cookie value, or ``None`` (WP-05)."""
    service = getattr(getattr(app, "state", None), "sessions", None)
    if service is None or not value:
        return None
    return await service.verify(value)


async def establish_person(headers: Mapping[str, str]) -> None:
    """Ask the identity resolver of ``identity.py`` who the acting person of this request is (once, after the gate let it in) and keep the answer
    for the request (``identity.acting_person``). It never decides whether the request may come in: that was decided before."""
    kind = access.get()
    evidence = identity.Evidence(
        access=kind,
        token_name=principal.get() if kind == "managed" else None,
        subject=session_identity.get(),
        headers=headers,
    )
    identity.acting_person.set(await identity.resolve(evidence))


def _header_map(scope: Scope) -> dict[str, str]:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}


def actor() -> str:
    """Who makes the current request, as the audit trail names it: ``admin``, ``session`` (``session:<sso subject>``),
    ``token:<name>`` or ``open``; ``unknown`` when no gate ran."""
    kind = access.get()
    if kind == "managed":
        return f"token:{principal.get() or '?'}"
    if kind == "session":
        identity = session_identity.get()
        return f"session:{identity}" if identity else "session"
    return kind or "unknown"


def is_operator(api_token: str | None) -> bool:
    """Whether the current request is the operator's (the environment token or a signed-in browser), or no token is configured (open
    mode has no operator to tell apart). The one rule :func:`require_operator` enforces and a page renders what only the operator has
    from (the Runtimes tab), so the page never shows an entry its own request would be refused."""
    return not api_token or access.get() in ("admin", "session")


async def require_operator(request: Request) -> None:
    """Dependency of the routes that manage access and configuration (credentials, secrets, providers, instance settings):
    only the operator may use them, i.e. the environment token or a signed-in browser. A managed token is an integration's
    credential: it may use the application, not hand out credentials or change where they go (SA-02, N-04). Open mode
    (no token configured) has no operator to tell apart and stays open, as everything else is."""
    if not is_operator(request.app.state.settings.api_token):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Only the operator (the environment token or a signed-in browser) may do this; a managed token may not",
        )


async def managed_token_name(app: object, header: str | None, scope: str) -> str | None:
    """The name of the managed token (ADR-051) the bearer header carries if it opens ``scope`` (``api`` or ``mcp``).

    Only a token of the form we make is looked up; the environment token (``OPENARTIFACT_API_TOKEN``) stays the
    administrative credential and is checked first by every caller.
    """
    if not header or not header.lower().startswith(BEARER):
        return None
    token = header[len(BEARER) :].strip()
    service = getattr(getattr(app, "state", None), "credentials", None)
    if service is None or managed_tokens.public_id_of(token) is None:
        return None
    name: str | None = await service.verify(token, scope)
    return name


def who(settings: Settings, header: str | None, managed: str | None) -> str | None:
    """The principal of a request that passed: ``ADMIN`` for the environment token, the managed token's name, else None."""
    if token_error(settings.api_token, header) is None:
        return ADMIN
    return managed


def cookie_secure(settings: Settings, scheme: str) -> bool:
    """Whether the session cookie is ``Secure`` for a request of this scheme."""
    if settings.cookie_secure == "auto":
        return scheme in ("https", "wss")
    return settings.cookie_secure == "true"


def cookie_name(secure: bool) -> str:
    return SECURE_COOKIE if secure else COOKIE


def is_token(settings: Settings, header: str | None) -> bool:
    """Whether a request carries the environment token as its bearer header."""
    return token_error(settings.api_token, header) is None


def safe_next(target: str | None) -> str:
    """Where to go after signing in: only a path of this application (no open redirect)."""
    if (
        target
        and target.startswith("/")
        and not target.startswith("//")
        and "\\" not in target
        and not any(ord(char) < 32 or ord(char) == 127 for char in target)
    ):
        return target
    return "/"


#: The query parameters of a link that name a place of the application (``/?artifact=12&tab=history``, ``&workbench=<file id>``), each with
#: the pattern its whole value must match: the only parameters ``next`` keeps (ADR-194). None of them can hold free text; every other
#: parameter (a search, a filter) is dropped. ``static/js/http.js`` (``NEXT_QUERY``) applies the same list; a test compares the two.
NEXT_QUERY = {
    "artifact": r"[0-9]{1,9}",
    "tab": r"[a-z][a-z-]{0,31}",
    "workbench": r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
}


def next_target(path: str, query: str = "") -> str:
    """The ``next`` of a sign-in for a request: the path and, of the query, only the listed parameters whose value matches (``NEXT_QUERY``).

    The first value of a name counts (as ``URLSearchParams.get`` in the browser). The kept values are encoded again, so they cannot end
    ``next`` or start another parameter; ``safe_next`` still decides that the result is a path of this application.
    """
    first: dict[str, str] = {}
    for name, value in parse_qsl(query, keep_blank_values=True):
        first.setdefault(name, value)
    kept = {
        name: first[name]
        for name, pattern in NEXT_QUERY.items()
        if name in first and re.fullmatch(pattern, first[name])
    }
    target = safe_next(path)
    return f"{target}?{urlencode(kept)}" if kept and target == path else target


async def require_api_token(
    request: Request,
    _scheme: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None,
) -> None:
    """Dependency of the integration API: 401 unless the request carries the configured token.

    ``_scheme`` only makes Swagger UI offer its "Authorize" button; the header is read directly.
    """
    header = request.headers.get("authorization")
    settings = request.app.state.settings
    message = token_error(settings.api_token, header)
    managed = None
    if message is not None and settings.api_token:
        managed = await managed_token_name(
            request.app, header, "mcp" if request.url.path.startswith("/mcp") else "api"
        )
    if message is not None and managed is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, message, headers=CHALLENGE)
    principal.set(who(settings, header, managed))
    access.set("managed" if message is not None else "admin")
    await establish_person({k.lower(): v for k, v in request.headers.items()})


class AccessGate:
    """ASGI middleware: with a token configured, everything but the open paths needs it.

    A browser asking for a page (``Accept: text/html``) is sent to the sign-in page; everything else
    (the browser's API calls, scripts, agents) gets ``401``.
    """

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket") or not self.settings.api_token:
            access.set("open" if not self.settings.api_token else None)
            if scope["type"] in ("http", "websocket") and not self.settings.api_token:
                await establish_person(_header_map(scope))
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        if path in OPEN_PATHS or path.startswith(OPEN_PREFIXES):
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        cookies = dict(
            part.strip().split("=", 1)
            for part in headers.get("cookie", "").split(";")
            if "=" in part
        )
        name = cookie_name(cookie_secure(self.settings, scope.get("scheme", "http")))
        header = headers.get("authorization")
        managed = await managed_token_name(
            scope.get("app"), header, "mcp" if path.startswith("/mcp") else "api"
        )
        browser = None
        if not is_token(self.settings, header) and managed is None and cookies.get(name):
            browser = await browser_session(scope.get("app"), cookies.get(name))
        if is_token(self.settings, header) or managed is not None or browser is not None:
            # only a bearer header makes a principal: a session cookie is the browser
            principal.set(who(self.settings, header, managed))
            if is_token(self.settings, header):
                access.set("admin")
            elif managed is not None:
                access.set("managed")
            else:
                access.set("session")
                session_identity.set(browser.subject if browser and browser.subject else None)
                current_session.set(browser.id if browser else None)
            await establish_person(headers)
            await self.app(scope, receive, send)
            return
        # A wrong token, or a session cookie the server does not know (expired, ended, forged): not a visitor who has not signed in yet.
        scheme = "bearer" if header else "session" if cookies.get(name) else None
        if scheme:
            log = getattr(getattr(scope.get("app"), "state", None), "security_log", None)
            if log is not None:
                await log.record(
                    "auth.refused", "refused", path[:255], {"scheme": scheme}, who="anonymous"
                )
        if (
            scope["type"] == "http"
            and scope["method"] == "GET"
            and "text/html" in headers.get("accept", "")
        ):
            # the path and only the parameters of a link that name a place: a query can hold what the page was asked for (a search, a
            # filter) and must not travel to the sign-in page, its address bar or its history (ADR-194)
            target = next_target(path, scope.get("query_string", b"").decode("latin-1"))
            response: JSONResponse | RedirectResponse = RedirectResponse(
                f"/login?next={quote(target, safe='')}", status_code=303
            )
        else:
            response = unauthorized(
                "Sign in or send the API token as 'Authorization: Bearer <token>'"
            )
        if scope["type"] == "http":
            await response(scope, receive, send)
        else:
            await send({"type": "websocket.close", "code": 1008})  # policy violation


class TokenProtected:
    """ASGI wrapper that lets a request through only with the API token (the mounted MCP server)."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            header = dict(scope["headers"]).get(b"authorization")
            text = header.decode("latin-1") if header else None
            message = token_error(self.settings.api_token, text)
            managed = None
            if message is not None and self.settings.api_token:
                managed = await managed_token_name(scope.get("app"), text, "mcp")
            if message is not None and managed is None:
                await unauthorized(message)(scope, receive, send)
                return
            principal.set(who(self.settings, text, managed))
            access.set("managed" if message is not None else "admin")
            await establish_person(_header_map(scope))
        await self.app(scope, receive, send)


_PR_SET_DUMPABLE = 4
_process_protected: bool | None = None


def protect_process_memory() -> bool:
    """Make this process non-dumpable (``prctl(PR_SET_DUMPABLE, 0)``, Linux); True if it is.

    Code nodes run as children with the application's own uid. The kernel lets a process of the same
    uid read ``/proc/<pid>/environ`` (the initial environment: ``OPENARTIFACT_API_TOKEN`` and
    ``OPENARTIFACT_SECRET_KEY`` when they are passed that way), ``/proc/<pid>/mem``, ``maps`` and
    ``fd`` and ``ptrace`` it, but only while the target is dumpable. A non-dumpable process is closed
    to all of that for non-root peers (measured: ``/proc/<ppid>/environ`` gives EACCES in the child);
    the flag is reset by ``execve``, so the code process itself stays normal. Side effects: no core
    dump of the application and no attaching of gdb or py-spy as the same user; the application's own
    ``/proc/self/environ`` and ``fd`` become unreadable to itself (nothing in it needs them). It is
    idempotent and is applied by the code runner before it starts the first child.

    Limits, honestly: the environment copy is the *initial* one, so removing the variables later with
    ``os.environ.pop`` would not help and is not done. A code process can still read the SQLite file
    (same uid); the stored credentials in it are encrypted with a key derived from the secret key, which
    it cannot reach any more, but it can read everything else in the database and write to it. A
    root-owned database is impossible for an application that runs as that same unprivileged user.
    A stronger deployment runs code processes under another uid (a wrapper with ``setuid``/``su``/
    ``sudo``, or a container per run); that is not implemented. Without Linux ``prctl`` nothing happens.
    """
    global _process_protected
    if _process_protected is None:
        ok = False
        if sys.platform.startswith("linux"):
            try:
                import ctypes

                ok = ctypes.CDLL(None, use_errno=True).prctl(_PR_SET_DUMPABLE, 0, 0, 0, 0) == 0
            except (OSError, AttributeError):
                ok = False
        if not ok:
            logger.warning(
                "Could not make the process non-dumpable: code nodes can read its environment"
            )
        _process_protected = ok
    return _process_protected
