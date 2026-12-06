"""Golden of the event bus and its catalogue (ADR-131, addendum 30): written before the bus moved into the core and unchanged after it.

The 42 types of distribution 0 with their order and browser flag, a digest of their sentences, the wire form of a frame and the stream
of one published event."""

from __future__ import annotations

import asyncio
import hashlib

from openartifact.distribution import build_core
from openartifact.event_catalogue import EVENTS_SLOT, catalogue_of

TYPES: list[tuple[str, int, bool]] = [
    ("activity.created", 100, True),
    ("agent.tool_call", 200, True),
    ("agent.turn", 300, True),
    ("agents.changed", 400, True),
    ("artifact_fields.changed", 500, True),
    ("assistant.context_request", 600, True),
    ("assistant.notice", 700, False),
    ("assistant.tool_call", 800, False),
    ("assistant.turn", 900, True),
    ("board.labels", 1000, True),
    ("board.lane_header", 1100, True),
    ("board.lanes", 1200, True),
    ("board.resync", 1300, True),
    ("board.sort", 1400, True),
    ("board.states", 1500, True),
    ("board.updated", 1600, True),
    ("cards.rules.changed", 1700, True),
    ("comment.created", 1800, True),
    ("comment.deleted", 1900, True),
    ("comment.updated", 2000, True),
    ("credentials.changed", 2100, True),
    ("definition.changed", 2200, True),
    ("execution.deleted", 2300, True),
    ("execution.updated", 2400, True),
    ("executions.acknowledged", 2500, True),
    ("executions.uncontrolled", 2600, True),
    ("graph.changed", 2700, True),
    ("graph.contract_changed", 2800, True),
    ("guard.fired", 2900, False),
    ("guards.changed", 3000, False),
    ("providers.changed", 3100, True),
    ("run.updated", 3200, True),
    ("settings.changed", 3300, True),
    ("startup_findings.acknowledged", 3400, True),
    ("startup_findings.changed", 3500, True),
    ("storage.cleaned", 3600, True),
    ("task.created", 3700, True),
    ("task.deleted", 3800, True),
    ("task.moved", 3900, True),
    ("task.questions", 4000, True),
    ("task.updated", 4100, True),
    ("notification.sent", 4200, True),
]
SENTENCES_DIGEST = "a307bb2c7bd73d5834b9ef91e7466d27a1f5fb6b248b207df98beeaa59c39bec"


def test_the_catalogue_of_distribution_0_is_unchanged_in_names_order_and_flags() -> None:
    core = build_core()
    found = [
        (e.name, c.order, e.browser)
        for c, e in zip(core.contributions(EVENTS_SLOT), catalogue_of(core), strict=True)
    ]
    assert found == TYPES
    assert {c.distribution for c in core.contributions(EVENTS_SLOT)} == {"openartifact"}


def test_the_sentences_and_payloads_of_the_catalogue_are_unchanged() -> None:
    text = "\n".join(f"{e.name}|{e.description}|{e.payload}" for e in catalogue_of(build_core()))
    assert hashlib.sha256(text.encode()).hexdigest() == SENTENCES_DIGEST


def test_the_stream_of_a_published_event_is_unchanged() -> None:
    from openartifact.events import EventBus, event_stream

    async def scenario() -> list[str]:
        bus = EventBus()
        stream = event_stream(bus, heartbeat=0.01)
        frames = [await anext(stream)]
        bus.publish("task.created", {"id": 7, "title": "a"})
        frames.append(await anext(stream))
        frames.append(await anext(stream))  # a heartbeat
        bus.close()
        await stream.aclose()
        return frames

    assert asyncio.run(scenario()) == [
        "retry: 3000\n\n",
        'id: 1\nevent: task.created\ndata: {"id":7,"title":"a"}\n\n',
        ": ping\n\n",
    ]
