"""The slot ``events.types`` (ADR-131, addendum 22): a foreign distribution declares events of its own name space, listens to any
declared event, and a bad declaration refuses it; publishing an undeclared name only warns, and only when the bus is told to."""

from __future__ import annotations

import asyncio
import logging

import pytest

from openartifact.config import Settings
from openartifact.distribution import build_core
from openartifact.event_catalogue import (
    EVENTS_SLOT,
    EventCatalogueError,
    EventType,
    catalogue_of,
    contribute_event,
)
from openartifact.events import EventBus
from openartifact_core import Distribution, DistributionContext

OWN = EventType("extra.thing.changed", "a thing of extra changed", "id", False)


def extra(*events: EventType, name: str = "extra", direct: bool = False) -> Distribution:
    def register(ctx: DistributionContext) -> None:
        for event in events:
            if direct:
                ctx.contribute(EVENTS_SLOT, event.name, event, order=1)
            else:
                contribute_event(ctx, event, order=1)

    return Distribution(name, "0.1", register, needs=("openartifact",))


def test_a_foreign_distribution_declares_an_event_of_its_own_name_space() -> None:
    core = build_core([extra(OWN)])
    assert core.refused == []
    names = [e.name for e in catalogue_of(core)]
    assert names[0] == "extra.thing.changed"  # number 1 comes first
    assert "task.created" in names


@pytest.mark.parametrize(
    ("event", "reason"),
    [
        (EventType("task.created", "d", "p", False), "has to start with extra."),
        (EventType("other.thing", "d", "p", False), "has to start with extra."),
        (EventType("extra.x", "d", "p", True), "cannot reach the browser yet"),
        (EventType("extra", "d", "p", False), "is not allowed"),
        (EventType("Extra.x", "d", "p", False), "is not allowed"),
    ],
)
def test_a_name_of_another_space_or_a_claim_on_the_browser_refuses_the_distribution(
    event: EventType, reason: str
) -> None:
    core = build_core([extra(event)])
    assert [r.name for r in core.refused] == ["extra"]
    assert "its register hook failed (ValueError:" in core.refused[0].reason
    assert reason in core.refused[0].reason
    assert "extra" not in {c.distribution for c in core.contributions(EVENTS_SLOT)}


def test_a_declaration_made_around_the_helper_fails_closed_naming_the_distribution() -> None:
    core = build_core([extra(EventType("task.created2", "d", "p", False), direct=True)])
    with pytest.raises(EventCatalogueError, match=r"has to start with extra\.") as failure:
        catalogue_of(core)
    assert failure.value.distribution == "extra"


def test_a_name_declared_twice_is_the_registrys_refusal() -> None:
    core = build_core([extra(OWN, OWN)])
    assert (
        "the key 'extra.thing.changed' is in the slot 'events.types' already"
        in core.refused[0].reason
    )


def test_the_registry_shows_the_catalogue(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from openartifact import cli

    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [extra(OWN)])
    assert cli.registry_command([]) == 0
    out = capsys.readouterr().out
    assert "events.types  [additive, owner core]" in out
    assert "\nevent catalogue (name, from, reaches the browser, description)\n" in out
    assert "  extra.thing.changed  extra  server    a thing of extra changed\n" in out
    assert "  task.created  openartifact  browser  a card was created\n" in out


# ── the bus ─────────────────────────────────────────────────────────


def test_a_foreign_listener_hears_a_declared_event_through_the_subscription_of_the_bus() -> None:
    async def scenario() -> list[str]:
        bus = EventBus()
        queue = bus.subscribe()
        bus.publish("task.created", {"id": 1})  # a type of distribution 0, declared
        bus.publish("extra.thing.changed", {"id": 2})
        heard = []
        while not queue.empty():
            event = queue.get_nowait()
            assert event is not None
            heard.append(event.type)
        return heard

    wanted = {e.name for e in catalogue_of(build_core([extra(OWN)]))}
    assert [t for t in asyncio.run(scenario()) if t in wanted] == [
        "task.created",
        "extra.thing.changed",
    ]


def test_an_undeclared_name_is_logged_once_when_the_bus_has_the_catalogue_and_is_delivered_anyway(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def scenario(bus: EventBus) -> int:
        queue = bus.subscribe()
        bus.publish("unknown.thing", {})
        bus.publish("unknown.thing", {})
        return queue.qsize()

    with caplog.at_level(logging.WARNING, logger="openartifact_core.events"):
        assert asyncio.run(scenario(EventBus(declared={"task.created"}))) == 2
        assert [r.getMessage() for r in caplog.records] == [
            "The event 'unknown.thing' is published but not declared in the catalogue (slot events.types)"
        ]
        caplog.clear()
        assert asyncio.run(scenario(EventBus())) == 2  # no catalogue given: nothing is checked
        assert caplog.records == []


def test_the_application_bus_knows_the_catalogue_only_in_debug_mode(
    migrated_settings: Settings,
) -> None:
    from fastapi import FastAPI

    from openartifact.app_services import _event_bus

    def bus_of(debug: bool) -> EventBus:
        app = FastAPI()
        app.state.settings = migrated_settings.model_copy(update={"debug": debug})
        app.state.core = build_core([extra(OWN)])
        return _event_bus(app)

    assert bus_of(False)._declared is None
    declared = bus_of(True)._declared
    assert declared is not None and {"task.created", "extra.thing.changed"} <= declared
