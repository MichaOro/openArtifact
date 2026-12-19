"""The check of an event stream (ADR-194): the stream asks whether its client may still listen at every heartbeat and, at most
once per interval of an injected clock, before it yields an event, so a busy stream ends as well. No sleeps: the heartbeat is a
few milliseconds and the clock is a number the test moves."""

from __future__ import annotations

from openartifact_core.events import EventBus, event_stream


class Check:
    """A check that counts its calls and answers what the test says."""

    def __init__(self) -> None:
        self.answer = True
        self.calls = 0
        self.raises = False

    async def __call__(self) -> bool:
        self.calls += 1
        if self.raises:
            raise RuntimeError("database gone")
        return self.answer


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


async def test_an_idle_stream_ends_at_the_first_heartbeat_after_the_revoke() -> None:
    check = Check()
    stream = event_stream(EventBus(), heartbeat=0.001, check=check)
    assert (await anext(stream)).startswith("retry:")
    assert await anext(stream) == ": ping\n\n"
    assert check.calls == 1
    check.answer = False
    assert [frame async for frame in stream] == []  # no ping: the tick ended it
    assert check.calls == 2


async def test_a_busy_stream_ends_at_the_first_event_after_the_interval_without_a_heartbeat() -> (
    None
):
    bus, check, clock = EventBus(), Check(), Clock()
    stream = event_stream(bus, heartbeat=3600, check=check, clock=clock, check_every=15)
    await anext(stream)
    for n in range(3):
        bus.publish("a", {"n": n})
    assert (await anext(stream)).startswith("id: 1")
    assert check.calls == 0  # inside the interval: no call per event
    check.answer = False  # revoked now, but the clock has not reached the interval
    assert (await anext(stream)).startswith("id: 2")
    assert check.calls == 0
    clock.now += 15
    assert [frame async for frame in stream] == []  # the third event is not yielded
    assert check.calls == 1


async def test_a_busy_stream_asks_at_most_once_per_interval() -> None:
    bus, check, clock = EventBus(), Check(), Clock()
    stream = event_stream(bus, heartbeat=3600, check=check, clock=clock, check_every=15)
    await anext(stream)
    for _ in range(10):
        bus.publish("a", {})
        clock.now += 4
        await anext(stream)
    assert check.calls == 40 // 15  # 2 calls over 40 s of events, not 10


async def test_a_failing_check_closes_the_stream() -> None:
    check = Check()
    check.raises = True
    stream = event_stream(EventBus(), heartbeat=0.001, check=check)
    await anext(stream)
    assert [frame async for frame in stream] == []
    assert check.calls == 1


async def test_a_failing_check_closes_a_busy_stream_too() -> None:
    bus, check, clock = EventBus(), Check(), Clock()
    check.raises = True
    stream = event_stream(bus, heartbeat=3600, check=check, clock=clock, check_every=15)
    await anext(stream)
    bus.publish("a", {})
    clock.now += 20
    assert [frame async for frame in stream] == []


async def test_a_stream_without_a_check_keeps_the_old_behaviour() -> None:
    bus, clock = EventBus(), Clock()
    stream = event_stream(bus, heartbeat=0.001, clock=clock)
    await anext(stream)
    assert await anext(stream) == ": ping\n\n"
    bus.publish("a", {})
    clock.now += 10_000
    assert (await anext(stream)).startswith("id: 1")
    await stream.aclose()
    assert bus.subscriber_count == 0


async def test_a_usable_session_keeps_the_stream_open_over_many_heartbeats() -> None:
    check = Check()
    stream = event_stream(EventBus(), heartbeat=0.001, check=check)
    await anext(stream)
    for _ in range(5):
        assert await anext(stream) == ": ping\n\n"
    assert check.calls == 5
    await stream.aclose()
