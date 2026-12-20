"""The HTTP stack of distribution 0: its middleware, and its error handlers, as contributions to the slots
``http.middleware`` and ``http.error_handlers`` of the core (ADR-131, addendum 10; the ``/mcp`` route is the core's, addendum 28).

They were written out in ``app.py``; the code of the handlers is the same, moved here. The order of the middleware is the order a
request meets them (a smaller number is outermost): the headers, the host check, the body limit and the cross-site guard before
the access gate, and the audit trail innermost, where it knows who asks (the gate set it) and how the answer ended (WP-06).
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from openartifact.api.audit import AuditTrail
from openartifact.api.hardening import (
    BodyLimit,
    CrossSiteGuard,
    HeaderPolicy,
    HostCheck,
    SecurityHeaders,
)
from openartifact.config import Settings
from openartifact.engine.limits import InEffect
from openartifact.exceptions import ArtifactError, ConfigurationError, OpenArtifactError
from openartifact.security import AccessGate
from openartifact.web.compression import CompressResponses
from openartifact_core import (
    ERROR_HANDLERS_SLOT,
    MIDDLEWARE_SLOT,
    DistributionContext,
    ErrorHandler,
    Middleware,
)
from openartifact_core.http_stack import Handler

# the handlers log under the name the application's factory always had
logger = logging.getLogger("openartifact.app")

MIDDLEWARE = [
    ("security-headers", Middleware(SecurityHeaders, lambda app: {"settings": app.state.settings})),
    (
        "host-check",
        Middleware(HostCheck, lambda app: {"allowed": app.state.settings.effective_host_list}),
    ),
    (
        "body-limit",
        Middleware(BodyLimit, lambda app: {"limit": app.state.settings.max_request_bytes}),
    ),
    ("cross-site-guard", Middleware(CrossSiteGuard)),
    ("access-gate", Middleware(AccessGate, lambda app: {"settings": app.state.settings})),
    ("audit-trail", Middleware(AuditTrail)),
]
#: The request reads the sizes stored now (ADR-178; an execution it starts enters its own frozen ones). It changes no answer, so where it sits
#: matters little: between the access gate and the audit trail (550), so the numbers of the others stay and the audit trail stays innermost.
#: gzip for pages and JSON (ADR-188), at 150 so that it sits right inside the security headers (the audit trail stays innermost); it
#: changes the body and the encoding only.
COMPRESSION = ("compression", Middleware(CompressResponses), 150)
SIZE_LIMITS = ("size-limits", Middleware(InEffect), 550)


async def _handle_validation_error(
    request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    # FastAPI's default echoes the rejected input, which cannot always be sent as JSON (Infinity)
    detail = [{k: v for k, v in e.items() if k not in ("input", "ctx")} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": detail})


async def _handle_refusal(request: Request, exc: ArtifactError) -> JSONResponse:
    # the same body HTTPException produces: the services refuse, routes do not translate
    body = {"detail": exc.message} | ({"code": exc.code} if exc.code else {}) | (exc.extra or {})
    return JSONResponse(status_code=exc.status, content=body)


async def _handle_app_error(request: Request, exc: OpenArtifactError) -> JSONResponse:
    logger.warning("Application error: %s", exc)
    return JSONResponse(status_code=400, content={"detail": str(exc)})


async def _handle_config_error(request: Request, exc: ConfigurationError) -> JSONResponse:
    logger.error("Configuration error: %s", exc)
    return JSONResponse(status_code=503, content={"detail": str(exc)})


def _unexpected_error_handler(app: FastAPI) -> Handler:
    settings: Settings = app.state.settings
    headers_policy = HeaderPolicy(settings)

    async def _handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        # The server logs the traceback itself (the exception is raised on after this handler);
        # this line says which request it was, in the application's format.
        logger.error("Unexpected %s on %s %s", type(exc).__name__, request.method, request.url.path)
        message = f"Error: {exc}" if settings.debug else "Internal server error"
        # Starlette sends this answer from its outermost middleware, outside SecurityHeaders: the headers are set here (SA-08).
        # Under /static as well: no mount answered, so the answer is no file of a build and is never stored (ADR-194 5.2)
        headers = {
            k.decode(): v.decode()
            for k, v in headers_policy.headers(request.url.path, request.url.scheme, outside=True)
        }
        return JSONResponse(status_code=500, content={"detail": message}, headers=headers)

    return _handle_unexpected_error


ERROR_HANDLERS = [
    ("validation", ErrorHandler(RequestValidationError, lambda app: _handle_validation_error)),
    ("refusal", ErrorHandler(ArtifactError, lambda app: _handle_refusal)),
    ("application", ErrorHandler(OpenArtifactError, lambda app: _handle_app_error)),
    ("configuration", ErrorHandler(ConfigurationError, lambda app: _handle_config_error)),
    ("unexpected", ErrorHandler(Exception, _unexpected_error_handler)),
]


def contribute_http_stack(ctx: DistributionContext) -> None:
    """Contribute the middleware, the handlers and the route, 100 apart (the sizes' middleware at 550, ADR-178)."""
    for position, (key, middleware) in enumerate(MIDDLEWARE, start=1):
        ctx.contribute(MIDDLEWARE_SLOT, key, middleware, order=position * 100)
    key, middleware, order = COMPRESSION
    ctx.contribute(MIDDLEWARE_SLOT, key, middleware, order=order)
    key, middleware, order = SIZE_LIMITS
    ctx.contribute(MIDDLEWARE_SLOT, key, middleware, order=order)
    for position, (key, handler) in enumerate(ERROR_HANDLERS, start=1):
        ctx.contribute(ERROR_HANDLERS_SLOT, key, handler, order=position * 100)
