"""``TtlCache`` (ADR-192, 5.1): single flight, the TTL, the generation guard, the required scope, no cached exception, the bounds.
No sleep and no wall clock: the clock is a counter and every race is held on an ``asyncio.Event``."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from openartifact.cache import GLOBAL, Person, Rendered, Session, TtlCache, key_of


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def value(text: str) -> Rendered:
    return Rendered(text.encode())


def run(scenario: Callable[[], Awaitable[Any]]) -> Any:
    return asyncio.run(scenario())  # type: ignore[arg-type]


def test_a_hit_inside_the_ttl_and_a_miss_after_it() -> None:
    clock = Clock()
    cache = TtlCache(clock=clock)
    key = key_of("ns", GLOBAL)
    calls: list[int] = []

    async def load() -> Rendered:
        calls.append(1)
        return value(f"v{len(calls)}")

    async def scenario() -> list[bytes]:
        seen = [(await cache.get_or_load(key, load, ttl=10)).body]
        clock.now = 9.9
        seen.append((await cache.get_or_load(key, load, ttl=10)).body)
        clock.now = 10.0
        seen.append((await cache.get_or_load(key, load, ttl=10)).body)
        return seen

    assert run(scenario) == [b"v1", b"v1", b"v2"]
    stats = cache.stats()["ns"]
    assert (stats.hits, stats.misses, stats.loads) == (1, 2, 2)


def test_50_concurrent_callers_run_one_load() -> None:
    cache = TtlCache()
    key = key_of("ns", GLOBAL)
    release = asyncio.Event
    loads: list[int] = []

    async def scenario() -> list[Rendered]:
        gate = release()

        async def load() -> Rendered:
            loads.append(1)
            await gate.wait()
            return value("once")

        callers = [asyncio.ensure_future(cache.get_or_load(key, load, ttl=10)) for _ in range(50)]
        await asyncio.sleep(0)  # let every caller reach the cache; this is a yield, not a delay
        gate.set()
        return await asyncio.gather(*callers)

    found = run(scenario)
    assert len(loads) == 1
    assert {r.body for r in found} == {b"once"}
    stats = cache.stats()["ns"]
    assert (stats.loads, stats.coalesced) == (1, 49)


def test_an_exception_is_not_cached_and_reaches_every_waiter() -> None:
    cache = TtlCache()
    key = key_of("ns", GLOBAL)
    attempts: list[int] = []

    async def scenario() -> list[Any]:
        gate = asyncio.Event()

        async def broken() -> Rendered:
            attempts.append(1)
            await gate.wait()
            raise RuntimeError("no way")

        async def fine() -> Rendered:
            attempts.append(1)
            return value("ok")

        callers = [asyncio.ensure_future(cache.get_or_load(key, broken, ttl=10)) for _ in range(3)]
        await asyncio.sleep(0)
        gate.set()
        failed = await asyncio.gather(*callers, return_exceptions=True)
        assert cache.peek(key) is None
        return [*failed, await cache.get_or_load(key, fine, ttl=10)]

    *failed, last = run(scenario)
    assert [type(f) for f in failed] == [RuntimeError] * 3
    assert last.body == b"ok" and len(attempts) == 2


def test_cancelling_the_first_caller_does_not_cancel_the_load_for_the_others() -> None:
    cache = TtlCache()
    key = key_of("ns", GLOBAL)

    async def scenario() -> bytes:
        gate = asyncio.Event()

        async def load() -> Rendered:
            await gate.wait()
            return value("kept")

        first = asyncio.ensure_future(cache.get_or_load(key, load, ttl=10))
        second = asyncio.ensure_future(cache.get_or_load(key, load, ttl=10))
        await asyncio.sleep(0)
        first.cancel()
        await asyncio.sleep(0)
        gate.set()
        return (await second).body

    assert run(scenario) == b"kept"


def test_invalidate_key_drops_exactly_that_entry() -> None:
    cache = TtlCache()
    one, two = key_of("ns", GLOBAL, "one"), key_of("ns", GLOBAL, "two")

    async def scenario() -> None:
        for key in (one, two):
            await cache.get_or_load(key, lambda: _constant("x"), ttl=10)

    async def _constant(text: str) -> Rendered:
        return value(text)

    run(scenario)
    assert cache.invalidate_key(one) is True
    assert cache.invalidate_key(one) is False
    assert cache.peek(one) is None and cache.peek(two) is not None


def test_a_load_that_began_before_an_invalidation_is_returned_but_not_stored() -> None:
    cache = TtlCache()
    key = key_of("ns", GLOBAL)

    async def scenario() -> tuple[bytes, bytes, bytes]:
        gate, started = asyncio.Event(), asyncio.Event()
        state = {"v": "old"}

        async def load() -> Rendered:
            seen = state["v"]  # read before the write, as a query that began before it would
            started.set()
            await gate.wait()
            return value(seen)

        first = asyncio.ensure_future(cache.get_or_load(key, load, ttl=10))
        await started.wait()
        state["v"] = "new"  # the write
        cache.invalidate_key(key)  # and its invalidation
        # a caller after the invalidation starts its own load: it never joins the old one
        after = await cache.get_or_load(key, lambda: _now(state), ttl=10)
        gate.set()
        old = await first
        return old.body, after.body, cache.peek(key).body  # type: ignore[union-attr]

    async def _now(state: dict[str, str]) -> Rendered:
        return value(state["v"])

    returned_to_the_old_caller, after, stored = run(scenario)
    assert returned_to_the_old_caller == b"old"
    assert after == b"new" and stored == b"new"  # the old result did not replace it
    assert cache.stats()["ns"].stale_rejected == 1


def test_a_load_retired_by_an_invalidation_is_not_stored_when_nobody_else_loaded() -> None:
    cache = TtlCache()
    key = key_of("ns", GLOBAL)

    async def scenario() -> None:
        gate = asyncio.Event()

        async def load() -> Rendered:
            await gate.wait()
            return value("old")

        first = asyncio.ensure_future(cache.get_or_load(key, load, ttl=10))
        await asyncio.sleep(0)
        cache.invalidate_key(key)
        gate.set()
        assert (await first).body == b"old"

    run(scenario)
    assert cache.peek(key) is None
    assert cache.stats()["ns"].stale_rejected == 1


def test_a_missing_scope_is_a_type_error() -> None:
    with pytest.raises(TypeError):
        key_of("ns")  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        key_of("ns", "person-1")  # type: ignore[arg-type]
    cache = TtlCache()

    async def load() -> Rendered:
        return value("x")

    with pytest.raises(TypeError):
        run(lambda: cache.get_or_load(("ns", "not a scope"), load, ttl=1))
    with pytest.raises(TypeError):
        run(lambda: cache.get_or_load(("ns",), load, ttl=1))


def test_the_scopes_do_not_share_an_entry() -> None:
    cache = TtlCache()

    async def scenario() -> list[bytes]:
        found = []
        for scope, text in (
            (Person("a"), "a"),
            (Person("b"), "b"),
            (Session("a"), "s"),
            (GLOBAL, "g"),
        ):

            async def load(text: str = text) -> Rendered:
                return value(text)

            found.append((await cache.get_or_load(key_of("ns", scope), load, ttl=10)).body)
        # asking again for each scope returns its own answer
        for scope in (Person("a"), Person("b"), Session("a"), GLOBAL):
            found.append(cache.peek(key_of("ns", scope)).body)  # type: ignore[union-attr]
        return found

    assert run(scenario) == [b"a", b"b", b"s", b"g"] * 2


def test_the_least_recently_used_entry_goes_first_by_count_and_by_bytes() -> None:
    by_count = TtlCache(max_entries=2)
    by_bytes = TtlCache(max_bytes=10)

    async def fill(cache: TtlCache, texts: list[str]) -> None:
        for name in texts:

            async def load(name: str = name) -> Rendered:
                return value(name * 4)

            await cache.get_or_load(key_of("ns", GLOBAL, name), load, ttl=10)

    run(lambda: fill(by_count, ["a", "b", "c"]))
    assert by_count.peek(key_of("ns", GLOBAL, "a")) is None
    assert by_count.peek(key_of("ns", GLOBAL, "c")) is not None
    assert by_count.stats()["ns"].evicted == 1

    run(lambda: fill(by_bytes, ["a", "b", "c"]))  # 4 bytes each, 10 allowed: two stay
    assert [by_bytes.peek(key_of("ns", GLOBAL, n)) is not None for n in "abc"] == [
        False,
        True,
        True,
    ]
    assert by_bytes.stats()["ns"].bytes == 8


def test_clear_drops_a_namespace_only() -> None:
    cache = TtlCache()

    async def scenario() -> None:
        for ns in ("one", "two"):

            async def load(ns: str = ns) -> Rendered:
                return value(ns)

            await cache.get_or_load(key_of(ns, GLOBAL), load, ttl=10)

    run(scenario)
    assert cache.clear("one") == 1
    assert (
        cache.peek(key_of("one", GLOBAL)) is None and cache.peek(key_of("two", GLOBAL)) is not None
    )


def test_the_counters_hold_neither_a_value_nor_a_key_part() -> None:
    cache = TtlCache()

    async def load() -> Rendered:
        return value("a-secret-value")

    run(lambda: cache.get_or_load(key_of("ns", Person("someone-id"), "part"), load, ttl=10))
    assert "a-secret-value" not in repr(cache.stats()) and "someone-id" not in repr(cache.stats())


def test_a_retired_load_that_ends_after_the_next_one_started_leaves_that_one_registered() -> None:
    cache = TtlCache()
    key = key_of("ns", GLOBAL)

    async def scenario() -> tuple[list[int], list[bytes]]:
        gate_one, gate_two = asyncio.Event(), asyncio.Event()
        started_one, started_two = asyncio.Event(), asyncio.Event()
        loads: list[int] = []

        async def load_one() -> Rendered:
            loads.append(1)
            started_one.set()
            await gate_one.wait()
            return value("one")

        async def load_two() -> Rendered:
            loads.append(2)
            started_two.set()
            await gate_two.wait()
            return value("two")

        async def load_three() -> Rendered:
            loads.append(3)
            return value("three")

        first = asyncio.ensure_future(cache.get_or_load(key, load_one, ttl=10))
        await started_one.wait()
        cache.invalidate_key(key)
        second = asyncio.ensure_future(cache.get_or_load(key, load_two, ttl=10))
        await started_two.wait()
        gate_one.set()  # the retired load ends while the second one is still running
        await first
        third = asyncio.ensure_future(cache.get_or_load(key, load_three, ttl=10))
        await asyncio.sleep(0)  # let the third caller reach the registry
        gate_two.set()
        return loads, [(await second).body, (await third).body]

    loads, bodies = run(scenario)
    assert loads == [1, 2]  # no third load: the third caller joined the second flight
    assert bodies == [b"two", b"two"]
