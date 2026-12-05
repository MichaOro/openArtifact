"""HTTP routes of distributions: the slot ``http.routers`` (ADR-131, addendum 5).

The core declares one additive slot, :data:`ROUTERS_SLOT`. A contribution is an :class:`~fastapi.APIRouter` (prefix, tags,
dependencies and the other options are the router's own) or a factory ``(app) -> APIRouter`` for a router that needs the state or
the services of the application; a factory may also return several routers, which are included one after the other. Factories are
called once, when the application is built, after its services exist (:func:`build_routers`).

The host includes the routers in the order of the slot (:func:`include_routers`). That order is not cosmetic: Starlette tries the
routes in the order they were included, so a distribution that wants a path to win over another one gives its router a smaller
order number.

**Fail closed** (ADR-131, addendum 15). A factory that fails, a value that is neither a router nor a factory and a factory that
answers with something else than routers are never skipped: a :class:`RouterError` names the distribution that made them. The host
then refuses that whole distribution (a foreign one: it starts without it and the refusal is a startup finding) or does not start
(its own).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter

from openartifact_core.contract import FailClosedError

if TYPE_CHECKING:
    from fastapi import FastAPI

    from openartifact_core.registry import Registry


class RouterError(FailClosedError):
    """A router or a factory of the slot that cannot be built or is of the wrong kind."""


ROUTERS_SLOT = "http.routers"
#: The slots of this module with the sentence that describes each (the registry declares them).
SLOTS = {
    ROUTERS_SLOT: "the HTTP routers of the application: an APIRouter or a factory (app) -> APIRouter, included in this order",
}


def build_routers(registry: Registry, app: FastAPI) -> list[tuple[str, APIRouter]]:
    """``(distribution, router)`` for every contribution of the slot in its order. A factory is called here, once; one that raises
    or answers with something else than routers raises a :class:`RouterError` that names its distribution (fail closed)."""
    built: list[tuple[str, APIRouter]] = []
    for contribution in registry.contributions(ROUTERS_SLOT):
        who = f"{contribution.distribution}/{contribution.key}"
        value: Any = contribution.value
        if not isinstance(value, APIRouter):
            if not callable(value):
                raise RouterError(
                    contribution.distribution,
                    f"router {who} is neither a router nor a factory",
                    summary=f"router {contribution.key!r} is neither a router nor a factory",
                )
            try:
                value = value(app)
            except Exception as error:
                raise RouterError(
                    contribution.distribution,
                    f"router {who}: its factory failed ({type(error).__name__}: {error})",
                    summary=f"router {contribution.key!r}: its factory failed ({type(error).__name__})",
                ) from error
        routers = [value] if isinstance(value, APIRouter) else value
        if not isinstance(routers, Iterable) or not all(isinstance(r, APIRouter) for r in routers):
            raise RouterError(
                contribution.distribution,
                f"router {who}: the factory did not answer with routers",
                summary=f"router {contribution.key!r}: the factory did not answer with routers",
            )
        built.extend((contribution.distribution, router) for router in routers)
    return built


def include_routers(app: FastAPI, registry: Registry) -> list[tuple[str, APIRouter]]:
    """Include the routers of the slot into ``app`` in order; returns what was included."""
    built = build_routers(registry, app)
    for _, router in built:
        app.include_router(router)
    return built
