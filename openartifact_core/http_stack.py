"""The HTTP stack around the routers: the slots ``http.middleware``, ``http.error_handlers`` and ``http.routes`` (ADR-131, addendum 10).

Three additive slots, all read once, when the application is built.

``http.middleware``: a contribution is a :class:`Middleware` (the class and its options, or a function ``(app) -> options`` for
options that need the state of the application). The order of the slot is **the order a request meets them: the smallest number is
outermost**. Starlette wants middleware added innermost first, so :func:`install_middleware` adds them in the reverse order of the
slot and the effective stack is the one the order reads like.

``http.error_handlers``: a contribution is an :class:`ErrorHandler`, the exception class (or status code) and a function
``(app) -> handler`` that makes the handler. They are registered in the order of the slot; Starlette picks a handler by the class of
the exception, so the order matters only for the same class (the later one replaces the earlier one).

``http.routes``: a contribution is a Starlette route (``Route``, ``WebSocketRoute``, ...) or a function ``(app) -> route``. They are
appended to the application's routes *before* the routers of ``http.routers`` are included, so a path that is a route is tried before
every path of a router (Starlette tries routes in the order they were added).

**Fail closed.** A middleware is often what protects the rest, so unlike a router a contribution that cannot be built (a wrong
value, a function that raises) is never skipped: a :class:`StackError` names the distribution that made it. The host then
refuses that whole distribution (a foreign one: it starts without it and the refusal is a startup finding) or does not start (its
own). A stack that cannot be built is no stack.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from starlette.routing import BaseRoute

from openartifact_core.contract import FailClosedError

if TYPE_CHECKING:
    from fastapi import FastAPI

    from openartifact_core.registry import Registry

logger = logging.getLogger(__name__)


class StackError(FailClosedError, TypeError):
    """A middleware, error handler or route that cannot be built or is of the wrong kind (a :class:`TypeError` as before)."""


MIDDLEWARE_SLOT = "http.middleware"
ERROR_HANDLERS_SLOT = "http.error_handlers"
ROUTES_SLOT = "http.routes"
#: The slots of this module with the sentence that describes each (the registry declares them).
SLOTS = {
    MIDDLEWARE_SLOT: "the middleware of the application, in the order a request meets them (the smallest number is outermost)",
    ERROR_HANDLERS_SLOT: "the handlers of exceptions: an exception class (or status) and a function (app) -> handler, registered in this order",
    ROUTES_SLOT: "single routes added before the routers: a Starlette route or a function (app) -> route",
}

Options = Mapping[str, Any] | Callable[["FastAPI"], Mapping[str, Any]]
Handler = Callable[..., Awaitable[Any]]


@dataclass(frozen=True)
class Middleware:
    """A middleware class with its keyword options, or a function ``(app) -> options`` called when the stack is installed."""

    cls: Any  # an ASGI middleware class: ``cls(app, **options)``
    options: Options = field(default_factory=dict)

    def options_for(self, app: FastAPI) -> Mapping[str, Any]:
        return self.options(app) if callable(self.options) else self.options


@dataclass(frozen=True)
class ErrorHandler:
    """The handler of one exception class (or HTTP status code); ``make(app)`` returns the handler function."""

    exception: type[Exception] | int
    make: Callable[[FastAPI], Handler]


def _failed(distribution: str, what: str, which: Any, error: Exception) -> StackError:
    name = getattr(which, "__name__", None) or str(which)
    return StackError(
        distribution,
        f"{what} {name} of {distribution} cannot be built ({type(error).__name__}: {error})",
        summary=f"{what} {name} cannot be built ({type(error).__name__})",
    )


def install_middleware(app: FastAPI, registry: Registry) -> list[tuple[str, Middleware]]:
    """Add the middleware of the slot to ``app``; the slot reads outermost first, Starlette is told innermost first."""
    found: list[tuple[str, Middleware]] = []
    for contribution in registry.contributions(MIDDLEWARE_SLOT):
        if not isinstance(contribution.value, Middleware):
            raise StackError(
                contribution.distribution,
                f"middleware {contribution.distribution}/{contribution.key} is no Middleware: {contribution.value!r}",
                summary=f"middleware {contribution.key!r} is no Middleware",
            )
        found.append((contribution.distribution, contribution.value))
    for who, middleware in reversed(found):
        try:
            options = middleware.options_for(app)
            app.add_middleware(middleware.cls, **options)
        except Exception as error:
            raise _failed(who, "middleware", middleware.cls, error) from error
    return found


def install_error_handlers(app: FastAPI, registry: Registry) -> list[tuple[str, ErrorHandler]]:
    """Register the handlers of the slot on ``app``, in the order of the slot."""
    found: list[tuple[str, ErrorHandler]] = []
    for contribution in registry.contributions(ERROR_HANDLERS_SLOT):
        if not isinstance(contribution.value, ErrorHandler):
            raise StackError(
                contribution.distribution,
                f"error handler {contribution.distribution}/{contribution.key} is no ErrorHandler: {contribution.value!r}",
                summary=f"error handler {contribution.key!r} is no ErrorHandler",
            )
        found.append((contribution.distribution, contribution.value))
    for who, handler in found:
        try:
            app.add_exception_handler(handler.exception, handler.make(app))
        except Exception as error:
            raise _failed(who, "error handler", handler.exception, error) from error
    return found


def include_routes(app: FastAPI, registry: Registry) -> list[tuple[str, BaseRoute]]:
    """Append the routes of the slot to the routes of ``app``, in order. Call it before :func:`~openartifact_core.include_routers`."""
    found: list[tuple[str, BaseRoute]] = []
    for contribution in registry.contributions(ROUTES_SLOT):
        value: Any = contribution.value
        try:
            route = (
                value if isinstance(value, BaseRoute) else value(app) if callable(value) else None
            )
        except Exception as error:
            raise _failed(contribution.distribution, "route", contribution.key, error) from error
        if not isinstance(route, BaseRoute):
            raise StackError(
                contribution.distribution,
                f"route {contribution.distribution}/{contribution.key} is no route and makes none: {value!r}",
                summary=f"route {contribution.key!r} is no route and makes none",
            )
        found.append((contribution.distribution, route))
    for _, route in found:
        app.router.routes.append(route)
    return found
