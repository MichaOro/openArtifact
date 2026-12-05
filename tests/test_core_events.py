"""The event bus belongs to the core (ADR-131, addendum 30): with no distribution the catalogue has zero types; a distribution that
needs only the core declares an event, publishes it, and another one reacts to it; a name of another space and a claim on the browser
are refused; distribution 0 is the exempt host."""

from __future__ import annotations

import asyncio
import logging

import pytest

from openartifact.distribution import build_core
from openartifact.event_catalogue import EVENTS
from openartifact_core import (
    EVENTS_SLOT,
    Distribution,
    DistributionContext,
    EventBus,
    EventCatalogueError,
    EventType,
    build_event_bus,
    contribute_event,
    event_catalogue_of,
    listen,
    load,
    new_registry,
)

PING = EventType("sender.ping", "the sender pinged", "n", False)


def sender(*events: EventType, direct: bool = False) -> Distribution:
    def register(ctx: DistributionContext) -> None:
        for event in events:
            if direct:
                ctx.contribute(EVENTS_SLOT, event.name, event)
            else:
                contribute_event(ctx, event)

    return Distribution("sender", "0.1", register, needs=())


def receiver() -> Distribution:
    return Distribution("receiver", "0.1", lambda ctx: None, needs=())


def test_the_core_alone_has_a_slot_with_zero_types_and_a_bus_that_declares_nothing() -> None:
    registry = new_registry()
    load(registry, [])
    assert registry.has_slot(EVENTS_SLOT)
    assert event_catalogue_of(registry) == []
    assert isinstance(build_event_bus(registry, debug=True), EventBus)


def test_a_distribution_that_needs_only_the_core_declares_an_event_and_another_reacts_to_it() -> (
    None
):
    registry = new_registry()
    load(registry, [sender(PING), receiver()])
    assert registry.refused == []
    assert [e.name for e in event_catalogue_of(registry)] == ["sender.ping"]
    bus = build_event_bus(registry)

    async def scenario() -> list[tuple[str, int]]:
        heard: list[tuple[str, int]] = []
        stream = listen(bus, {"sender.ping"}, registry)

        async def react() -> None:
            async for event in stream:
                heard.append((event.type, event.data["n"]))

        task = asyncio.create_task(react())
        await asyncio.sleep(0)  # the listener subscribes at its first read
        bus.publish("other.thing", {"n": 0})  # not asked for: skipped
        bus.publish("sender.ping", {"n": 1})
        bus.publish("sender.ping", {"n": 2})
        await asyncio.sleep(0.01)
        bus.close()
        await task
        return heard

    assert asyncio.run(scenario()) == [("sender.ping", 1), ("sender.ping", 2)]
    assert bus.subscriber_count == 0


def test_listening_to_a_type_nobody_declared_is_refused() -> None:
    registry = new_registry()
    load(registry, [sender(PING)])

    async def scenario() -> None:
        async for _ in listen(EventBus(), {"sender.pnig"}, registry):
            pass

    with pytest.raises(ValueError, match=r"not declared: sender\.pnig"):
        asyncio.run(scenario())


@pytest.mark.parametrize(
    ("event", "reason"),
    [
        (EventType("task.created", "d", "p", False), "has to start with sender."),
        (EventType("sender", "d", "p", False), "is not allowed"),
        (EventType("sender.x", "d", "p", True), "cannot reach the browser yet"),
    ],
)
def test_a_wrong_prefix_or_a_claim_on_the_browser_refuses_the_distribution(
    event: EventType, reason: str
) -> None:
    registry = new_registry()
    load(registry, [sender(event)])
    assert [r.name for r in registry.refused] == ["sender"]
    assert reason in registry.refused[0].reason
    assert event_catalogue_of(registry) == []


def test_a_declaration_around_the_helper_is_a_finding_that_names_the_distribution() -> None:
    registry = new_registry()
    load(registry, [sender(EventType("task.created", "d", "p", False), direct=True)])
    with pytest.raises(EventCatalogueError, match=r"has to start with sender\.") as failure:
        event_catalogue_of(registry)
    assert failure.value.distribution == "sender"


def test_the_host_is_exempt_from_the_prefix_and_may_reach_the_browser() -> None:
    def host(ctx: DistributionContext) -> None:
        contribute_event(ctx, EventType("task.created", "d", "p", True), host=True)

    registry = new_registry()
    load(registry, [Distribution("hosting", "0.1", host, needs=())])
    assert registry.refused == []
    assert [e.name for e in event_catalogue_of(registry, host="hosting")] == ["task.created"]
    with pytest.raises(
        EventCatalogueError
    ):  # the same contribution of a distribution that is not the host
        event_catalogue_of(registry)


def test_the_debug_bus_warns_once_about_an_undeclared_name_and_delivers_it() -> None:
    registry = new_registry()
    load(registry, [sender(PING)])
    bus = build_event_bus(registry, debug=True)
    logger = logging.getLogger("openartifact_core.events")
    records: list[str] = []

    class Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record.getMessage())

    handler = Collect()
    logger.addHandler(handler)
    try:
        queue = bus.subscribe()
        bus.publish("sender.ping", {})
        bus.publish("unknown.thing", {})
        bus.publish("unknown.thing", {})
    finally:
        logger.removeHandler(handler)
    assert queue.qsize() == 3
    assert records == [
        "The event 'unknown.thing' is published but not declared in the catalogue (slot events.types)"
    ]


def test_distribution_0_declares_its_types_into_the_core_slot_as_the_host() -> None:
    core = build_core()
    contributions = core.contributions(EVENTS_SLOT)
    assert [c.value for c in contributions] == list(EVENTS)
    assert {c.distribution for c in contributions} == {"openartifact"}
    assert {s.name: s.owner for s in core.slots()}[EVENTS_SLOT] == "core"
