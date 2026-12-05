"""The services of the application are a slot of the core (ADR-131, add. 12): distribution 0 contributes its own in
hundreds, a distribution adds a service that reads an existing one (visible on the state of that application only), a taken name or a
service that cannot be built refuses that foreign distribution (fail closed for its traffic, ADR-131 add. 10), and the introspection shows names and owners, never the objects."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import pytest
from fastapi import FastAPI

from openartifact.app import _create_app
from openartifact.app_services import SERVICES
from openartifact.config import Settings
from openartifact.distribution import build_core
from openartifact_core import (
    SERVICES_SLOT,
    Distribution,
    DistributionContext,
    Service,
    ServiceError,
    build_services,
    load,
    new_registry,
    services_of,
)


def adding(*services: tuple[str, Any, int]) -> Distribution:
    """A distribution ``notes`` with services ``(key, Service-or-value, order)``."""

    def register(ctx: DistributionContext) -> None:
        for key, value, order in services:
            ctx.contribute(SERVICES_SLOT, key, value, order=order)

    return Distribution("notes", "0.1", register, needs=("openartifact",))


@pytest.fixture
def make(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> Callable[[Distribution], FastAPI]:
    def build(extra: Distribution) -> FastAPI:
        monkeypatch.setattr("openartifact.distribution.discover", lambda group: [extra])
        return _create_app(migrated_settings)

    return build


def test_distribution_0_contributes_its_services_in_hundreds() -> None:
    registry = build_core()
    contributions = registry.contributions(SERVICES_SLOT)
    assert [c.order for c in contributions] == [n * 100 for n in range(1, len(SERVICES) + 1)]
    assert services_of(registry) == [("openartifact", name) for name, _ in SERVICES]
    assert [c.key for c in contributions] == [name for name, _ in SERVICES]


def test_the_slot_is_declared_by_the_core() -> None:
    (slot,) = [s for s in new_registry().slots() if s.name == SERVICES_SLOT]
    assert slot.owner == "core"


def test_a_distribution_adds_a_service_that_reads_an_existing_one(
    make: Callable[[Distribution], FastAPI], migrated_settings: Settings
) -> None:
    plain = _create_app(migrated_settings)
    extra = adding(
        ("bus-name", Service("bus_name", lambda app: type(app.state.event_bus).__name__), 1150)
    )
    app = make(extra)
    assert app.state.bus_name == "EventBus"
    # it sits where its number puts it, between two services of distribution 0
    order = [name for _, name in services_of(app.state.core)]
    assert order[order.index("bus_name") - 1 :][:3] == ["engine", "bus_name", "assistant_board"]
    assert not hasattr(plain.state, "bus_name")


def refusal_of(app: FastAPI) -> str:
    """The reason the one foreign distribution ``notes`` was refused with; the application started without it and its service."""
    (refusal,) = app.state.core.refused
    assert refusal.name == "notes"
    return str(refusal.reason)


def test_a_taken_name_refuses_the_distribution(make: Callable[[Distribution], FastAPI]) -> None:
    app = make(adding(("again", Service("engine", lambda app: object()), 2450)))
    assert re.search(r"'engine' of notes refused: .*already taken by openartifact", refusal_of(app))


def test_a_name_of_the_host_is_taken_as_well(make: Callable[[Distribution], FastAPI]) -> None:
    app = make(adding(("mine", Service("settings", lambda app: object()), 100)))
    assert re.search(r"'settings' of notes refused: .*taken by the host", refusal_of(app))
    assert app.state.settings is not None  # the host's own stays


def test_a_service_that_cannot_be_built_refuses_the_distribution(
    make: Callable[[Distribution], FastAPI],
) -> None:
    def broken(app: FastAPI) -> object:
        raise RuntimeError("no way")

    app = make(adding(("broken", Service("broken", broken), 2450)))
    assert "'broken' cannot be built (RuntimeError)" in refusal_of(app)
    assert "no way" not in refusal_of(app)  # the text of the error stays in the log
    assert not hasattr(app.state, "broken")


@pytest.mark.parametrize("value", ["a string", Service("_hidden", lambda app: 1)])
def test_a_contribution_that_is_no_service_or_has_no_attribute_name_refuses_the_distribution(
    make: Callable[[Distribution], FastAPI], value: object
) -> None:
    assert re.search(
        r"is no Service|no name for an attribute", refusal_of(make(adding(("odd", value, 2450))))
    )


def test_the_slot_alone_still_fails_closed_with_the_distribution_named() -> None:
    registry = new_registry()
    odd = adding(("odd", "a string", 1))
    load(registry, [Distribution(odd.name, odd.version, odd.register)])
    with pytest.raises(ServiceError, match=r"is no Service") as stop:
        build_services(FastAPI(), registry)
    assert stop.value.distribution == "notes"


def test_the_slot_alone_builds_in_order_and_shows_no_values() -> None:
    registry = new_registry()
    log: list[str] = []

    def making(name: str) -> Callable[[FastAPI], str]:
        def build(app: FastAPI) -> str:
            log.append(name)
            return name.upper()

        return build

    def contribute(ctx: DistributionContext) -> None:
        ctx.contribute(SERVICES_SLOT, "b", Service("b", making("b")), order=200)
        ctx.contribute(SERVICES_SLOT, "a", Service("a", making("a")), order=100)

    load(registry, [Distribution("notes", "0.1", contribute)])
    app = FastAPI()
    assert build_services(app, registry) == [("notes", "a"), ("notes", "b")]
    assert log == ["a", "b"] and (app.state.a, app.state.b) == ("A", "B")
    assert services_of(registry) == [("notes", "a"), ("notes", "b")]
