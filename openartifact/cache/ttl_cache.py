"""``TtlCache``: immutable, serialized answers kept for a bounded time (ADR-192, 5.1).

One instance per application (``app.state.cache``), never a module global. What it gives:

* **Single flight.** Concurrent ``get_or_load`` calls of one key share one loader run. The loader runs in a task the cache owns, so
  the cancellation of the first caller does not cancel it for the others.
* **A TTL** on an injectable monotonic clock, and an LRU bound by entries and by bytes.
* **Explicit invalidation with a generation guard.** ``invalidate_key`` drops the entry and retires the load that is running for the
  key: its result still reaches the callers that waited for it, but it is not stored, and a caller that comes after the invalidation
  starts a new load (``stale_rejected`` counts the retired ones). A load that began before a write can therefore never put the old
  value back after the write has invalidated it.
* **The TTL counts from the moment a load completes**, not from its start, so a slow load can serve data up to TTL plus the load time old.
* **A required scope.** A key is ``(namespace, scope, *parts)`` and the scope (``Global``, ``Person`` or ``Session``) has no default,
  so an answer that depends on a person cannot be cached without saying whose it is.
* **Exceptions are not cached.** Every waiter gets the exception; the next call loads again.

Values are :class:`Rendered` (bytes), never a live object: no caller can change what another caller receives. The counters hold no key
part and no value.
"""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Hashable, Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Global:
    """The answer is the same for everyone who may ask."""


@dataclass(frozen=True)
class Person:
    """The answer depends on the person (the id of the acting person)."""

    id: str


@dataclass(frozen=True)
class Session:
    """The answer depends on one browser session."""

    id: str


Scope = Global | Person | Session
GLOBAL = Global()
Key = tuple[Hashable, ...]


@dataclass(frozen=True)
class Rendered:
    """An answer already serialized."""

    body: bytes
    media_type: str = "application/json"
    etag: str | None = None


@dataclass
class NamespaceStats:
    """The counters of one namespace."""

    hits: int = 0
    misses: int = 0
    loads: int = 0
    coalesced: int = 0
    invalidations: int = 0
    stale_rejected: int = 0
    evicted: int = 0
    bytes: int = 0


def key_of(namespace: str, scope: Scope, *parts: Hashable) -> Key:
    """The key of an entry. ``scope`` is required: leaving it out is a ``TypeError``."""
    _check_scope(scope)
    return (namespace, scope, *parts)


def _check_scope(scope: object) -> None:
    if not isinstance(scope, Global | Person | Session):
        raise TypeError(f"a cache key needs a scope (Global, Person or Session), not {scope!r}")


@dataclass
class _Entry:
    value: Rendered
    expires: float


@dataclass(eq=False)
class _Flight:
    task: asyncio.Task[Rendered]
    #: Set by ``invalidate_key``: the result is returned to its waiters and not stored.
    retired: bool = False


class TtlCache:
    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        max_entries: int = 512,
        max_bytes: int = 16 << 20,
    ) -> None:
        self._clock = clock
        self._max_entries = max_entries
        self._max_bytes = max_bytes
        self._entries: OrderedDict[Key, _Entry] = OrderedDict()
        self._flights: dict[Key, _Flight] = {}
        self._stats: dict[str, NamespaceStats] = {}
        self._bytes = 0

    # ── reading ───────────────────────────────────────────────────────────

    async def get_or_load(
        self, key: Key, loader: Callable[[], Awaitable[Rendered]], *, ttl: float
    ) -> Rendered:
        """The stored answer of ``key``, or the one ``loader`` makes (once, however many callers ask at the same time)."""
        _check_scope(key[1] if len(key) > 1 else None)
        stats = self._stat(key)
        entry = self._live(key)
        if entry is not None:
            self._entries.move_to_end(key)
            stats.hits += 1
            return entry.value
        flight = self._flights.get(key)
        if flight is None:
            stats.misses += 1
            stats.loads += 1
            flight = self._flights[key] = self._start(key, loader, ttl)
        else:
            stats.coalesced += 1
        # shield: a waiter that is cancelled leaves the load, and the other waiters, alone
        return await asyncio.shield(flight.task)

    def peek(self, key: Key) -> Rendered | None:
        """What is stored under ``key`` now, without counting (for tests)."""
        entry = self._live(key)
        return entry.value if entry is not None else None

    def stats(self) -> Mapping[str, NamespaceStats]:
        """A copy of the counters per namespace (for the logs and the test hook; no key part and no value is in it)."""
        found = {name: NamespaceStats(**vars(stat)) for name, stat in self._stats.items()}
        for key, entry in self._entries.items():
            self._counters(found, key).bytes += len(entry.value.body)
        return found

    # ── writing ───────────────────────────────────────────────────────────

    def invalidate_key(self, key: Key) -> bool:
        """Drop the entry of ``key`` and retire the load that is running for it. ``True`` when there was an entry or a load."""
        entry = self._entries.pop(key, None)
        if entry is not None:
            self._bytes -= len(entry.value.body)
        flight = self._flights.pop(key, None)
        if flight is not None:
            flight.retired = True
        found = entry is not None or flight is not None
        if found:
            self._stat(key).invalidations += 1
        return found

    def clear(self, namespace: str) -> int:
        """Drop every entry and retire every load of ``namespace``; the number of keys affected."""
        keys = {k for k in (*self._entries, *self._flights) if k and k[0] == namespace}
        for key in keys:
            self.invalidate_key(key)
        return len(keys)

    # ── inside ────────────────────────────────────────────────────────────

    def _start(self, key: Key, loader: Callable[[], Awaitable[Rendered]], ttl: float) -> _Flight:
        async def load() -> Rendered:
            return await loader()

        flight = _Flight(asyncio.ensure_future(load()))
        flight.task.add_done_callback(lambda task: self._done(key, flight, ttl, task))
        return flight

    def _done(self, key: Key, flight: _Flight, ttl: float, task: asyncio.Task[Rendered]) -> None:
        if self._flights.get(key) is flight:
            del self._flights[key]
        if task.cancelled() or task.exception() is not None:
            return  # an exception is not cached (and is read here, so it is never "never retrieved")
        if flight.retired:
            self._stat(key).stale_rejected += 1
            return
        self._store(key, task.result(), ttl)

    def _store(self, key: Key, value: Rendered, ttl: float) -> None:
        old = self._entries.pop(key, None)
        if old is not None:
            self._bytes -= len(old.value.body)
        self._entries[key] = _Entry(value, self._clock() + ttl)
        self._bytes += len(value.body)
        while len(self._entries) > 1 and (
            len(self._entries) > self._max_entries or self._bytes > self._max_bytes
        ):
            oldest, dropped = self._entries.popitem(last=False)
            self._bytes -= len(dropped.value.body)
            self._stat(oldest).evicted += 1

    def _live(self, key: Key) -> _Entry | None:
        entry = self._entries.get(key)
        if entry is not None and entry.expires <= self._clock():
            del self._entries[key]
            self._bytes -= len(entry.value.body)
            return None
        return entry

    def _stat(self, key: Key) -> NamespaceStats:
        return self._counters(self._stats, key)

    @staticmethod
    def _counters(table: dict[str, NamespaceStats], key: Key) -> NamespaceStats:
        return table.setdefault(str(key[0]), NamespaceStats())
