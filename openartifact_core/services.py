"""The services of the application: the slot ``app.services`` (ADR-131, add. 12).

The core declares one additive slot, :data:`SERVICES_SLOT`. A contribution is a :class:`Service`: a name and a function
``build(app)`` that returns the object kept as ``app.state.<name>``. :func:`build_services` runs once, when the application is built
and the registry is frozen, and builds the services **in the order of the slot**. A service may read every service before it from
``app.state`` (and what the host put there first, the registry as ``app.state.core`` among it); it must not rely on a later one at
build time (a function that is called later, a request or a run, may read any).

**Fail closed.** The services are what the application is made of, so a service is never skipped: a name that is already on
``app.state`` (a host attribute or an earlier service), a name that is no plain attribute name, a value that is no :class:`Service` or
a ``build`` that raises is a :class:`ServiceError` that names the distribution and the service. Like every
:class:`~openartifact_core.contract.FailClosedError` it refuses that distribution: the host builds the application again without a
foreign one (a startup finding says so), and for its own service, or the core's, it does not start (ADR-133).

The introspection (:func:`services_of`, and the slot in the tree of the registry) shows the names, the order and the owner, never the
objects.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fastapi import FastAPI

    from openartifact_core.registry import Registry

from openartifact_core.contract import FailClosedError

logger = logging.getLogger(__name__)

SERVICES_SLOT = "app.services"
#: The slots of this module with the sentence that describes each (the registry declares them).
SLOTS = {
    SERVICES_SLOT: "the services kept as app.state.<name>: built once in this order, each may read the earlier ones; a taken name or a build that fails refuses the distribution",
}


class ServiceError(FailClosedError):
    """A service that cannot be built or whose name is taken: its distribution is refused (the host's own, or the core's: no start)."""


@dataclass(frozen=True)
class Service:
    """The service ``name``: ``build(app)`` returns the object that is kept as ``app.state.<name>``."""

    name: str
    build: Callable[[FastAPI], Any]


def services_of(registry: Registry) -> list[tuple[str, str]]:
    """``(distribution, name)`` of every service of the slot in its order: no object, only who offers what."""
    found: list[tuple[str, str]] = []
    for contribution in registry.contributions(SERVICES_SLOT):
        value = contribution.value
        found.append((contribution.distribution, value.name if isinstance(value, Service) else ""))
    return found


def build_services(app: FastAPI, registry: Registry) -> list[tuple[str, str]]:
    """Build the services of the slot in order and set each as ``app.state.<name>``; return ``(distribution, name)`` as built."""
    built: list[tuple[str, str]] = []
    for contribution in registry.contributions(SERVICES_SLOT):
        where = f"{contribution.distribution}/{contribution.key}"
        service = contribution.value
        if not isinstance(service, Service):
            raise ServiceError(
                contribution.distribution, f"service {where} is no Service: {service!r}"
            )
        if not service.name.isidentifier() or service.name.startswith("_"):
            raise ServiceError(
                contribution.distribution,
                f"service {where}: {service.name!r} is no name for an attribute",
            )
        if hasattr(app.state, service.name):
            owner = next((d for d, n in built if n == service.name), "the host")
            raise ServiceError(
                contribution.distribution,
                f"service {service.name!r} of {contribution.distribution} refused: the name is already taken by {owner}",
            )
        logger.debug("services: building %s/%s", contribution.distribution, service.name)
        try:
            value = service.build(app)
        except FailClosedError:
            raise  # a refusal that names its own distribution (a tool of another distribution that cannot be made) stays that one's
        except Exception as error:
            raise ServiceError(
                contribution.distribution,
                f"service {service.name!r} of {contribution.distribution} cannot be built ({type(error).__name__}: {error})",
                summary=f"service {service.name!r} cannot be built ({type(error).__name__})",
            ) from error
        setattr(app.state, service.name, value)
        built.append((contribution.distribution, service.name))
    return built
