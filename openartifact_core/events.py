"""The in-process event bus and its catalogue: the slot ``events.types`` (ADR-131, addendum 30).

The core hosts a neutral bus and holds no event of its own: the sum of what the distributions declare is the catalogue. With no
distribution the catalogue has zero types. It is the same shape as ``http.routers``: the core hosts, the distributions fill.

``events.types`` (additive). A contribution is an :class:`EventType`: a name, one sentence, the payload as a sentence and whether the event
reaches the browser. Use :func:`contribute_event`: the key is the name, so a name that is taken is the registry's refusal of a duplicate.
A distribution's names start with ``<distribution>.`` (two distributions never meet); the host (distribution 0, ``host=True``) is exempt
and keeps the names it always had. A foreign event cannot reach the browser yet (``browser`` must be false): the list of the page client is
a static file, not filled from the catalogue. A declaration made around the helper (a plain ``ctx.contribute``) is an
:class:`EventCatalogueError` when :func:`catalogue_of` reads the slot (fail closed, the host refuses that distribution as a whole).

**Listening.** Any declared type can be listened to, whoever declared it: :func:`listen` yields the events of the types asked for,
:meth:`EventBus.subscribe` gives the queue of every event. Publishing a name that is not declared is never refused; the bus only says so
in the log when it was told to (:func:`build_event_bus` with ``debug``).

The bus is process-local: with several worker processes each worker would only reach its own clients (see arc42 chapter 11). Where it
lives on the application (the service ``event_bus``) is the host's choice.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Collection
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from openartifact_core.contract import FailClosedError

if TYPE_CHECKING:
    from openartifact_core.contract import DistributionContext
    from openartifact_core.registry import Registry

logger = logging.getLogger(__name__)

EVENTS_SLOT = "events.types"
#: The slots of this module with the sentence that describes each (the registry declares them).
SLOTS = {
    EVENTS_SLOT: "the event types of the in-process bus: an EventType (name, one sentence, the payload, whether it reaches the browser); the name is the key; a distribution's names start with its own",
}
#: The shape of an event name: lower case words joined by dots and underscores, with at least one dot.
NAME_PATTERN = re.compile(r"[a-z][a-z0-9_-]*(\.[a-z0-9_-]+)+")


@dataclass(frozen=True)
class EventType:
    """One event type: ``payload`` describes the data as text (the keys, or the name of the model the page reads)."""

    name: str
    description: str
    payload: str
    browser: bool


class EventCatalogueError(FailClosedError):
    """A declaration of the catalogue that breaks the rules (fail closed: the distribution is refused as a whole)."""


def _problem(distribution: str, event: object, *, host: bool) -> str | None:
    if not isinstance(event, EventType):
        return f"{event!r} is no EventType"
    if not NAME_PATTERN.fullmatch(event.name):
        return (
            f"the event name {event.name!r} is not allowed: it has to match {NAME_PATTERN.pattern}"
        )
    if not host and not event.name.startswith(f"{distribution}."):
        return f"the event {event.name!r} has to start with {distribution}.: names of events start with their distribution"
    if not host and event.browser:
        return f"the event {event.name!r} cannot reach the browser yet: the list of the page client is not filled from the catalogue"
    return None


def contribute_event(
    ctx: DistributionContext, event: EventType, *, order: int = 0, host: bool = False
) -> None:
    """Declare ``event`` in the catalogue, its name as the key. A name that does not start with ``<distribution>.`` and an event that
    claims the browser raise :class:`ValueError`, which refuses the distribution; a name that is declared twice is the registry's
    refusal. ``host=True`` (the distribution that owns the application) is exempt from both rules."""
    problem = _problem(ctx.distribution, event, host=host)
    if problem:
        raise ValueError(problem)
    ctx.contribute(EVENTS_SLOT, event.name, event, order=order)


def catalogue_of(registry: Registry, *, host: str | None = None) -> list[EventType]:
    """The declared event types in the order of the slot. A contribution of a distribution other than ``host`` that breaks the rules
    (made around :func:`contribute_event`) raises :class:`EventCatalogueError`, naming it."""
    found: list[EventType] = []
    if not registry.has_slot(EVENTS_SLOT):
        return found
    for contribution in registry.contributions(EVENTS_SLOT):
        who = contribution.distribution
        problem = _problem(who, contribution.value, host=who == host)
        if problem or contribution.key != getattr(contribution.value, "name", None):
            raise EventCatalogueError(
                who,
                f"event {contribution.key!r} of {who} refused: {problem or 'its key is not its name'}",
                summary=f"its event {contribution.key!r} breaks the rules of the catalogue",
            )
        found.append(contribution.value)
    return found


def build_event_bus(
    registry: Registry,
    *,
    host: str | None = None,
    debug: bool = False,
    max_queue: int = 100,
    max_subscribers: int = 50,
) -> EventBus:
    """The bus of an application. With ``debug`` it knows the catalogue and logs one warning per undeclared name (the behaviour is the
    same); without it nothing is checked. With no distribution the catalogue, and so the set of declared names, is empty."""
    declared = {event.name for event in catalogue_of(registry, host=host)} if debug else None
    return EventBus(max_queue=max_queue, max_subscribers=max_subscribers, declared=declared)


async def listen(
    bus: EventBus,
    types: Collection[str],
    registry: Registry | None = None,
    *,
    host: str | None = None,
) -> AsyncGenerator[Event, None]:
    """Yield the events of the given ``types`` as they are published, whoever declared them; the others are skipped. It ends when the bus
    closes, and it unsubscribes when the caller stops (``aclose``). With a ``registry`` a type that is not declared raises
    :class:`ValueError` at the first read, before anything is subscribed (a typo would never hear anything). It subscribes at that first
    read; to be subscribed earlier use the queue of :meth:`EventBus.subscribe`."""
    wanted = frozenset(types)
    if registry is not None:
        unknown = wanted - {event.name for event in catalogue_of(registry, host=host)}
        if unknown:
            raise ValueError(f"event types that are not declared: {', '.join(sorted(unknown))}")
    queue = bus.subscribe()
    try:
        while True:
            event = await queue.get()
            if event is None:
                return
            if event.type in wanted:
                yield event
    finally:
        bus.unsubscribe(queue)


# Sentinel placed in a subscriber queue to end its stream.
_CLOSE = None
type _Queue = asyncio.Queue[Event | None]


@dataclass(frozen=True, slots=True)
class Event:
    """A single server-sent event."""

    id: int
    type: str
    data: dict[str, Any]

    def encode(self) -> str:
        """Serialize to the SSE wire format."""
        payload = json.dumps(self.data, separators=(",", ":"))
        return f"id: {self.id}\nevent: {self.type}\ndata: {payload}\n\n"


class EventBus:
    """Fan-out of events to subscriber queues."""

    def __init__(
        self,
        max_queue: int = 100,
        max_subscribers: int = 50,
        declared: Collection[str] | None = None,
    ) -> None:
        #: The names of the catalogue (the slot ``events.types``). Given only in development and tests: publishing another
        #: name is logged once as a warning. It is never refused, and without ``declared`` nothing is checked.
        self._declared = frozenset(declared) if declared is not None else None
        self._warned: set[str] = set()
        self._max_queue = max_queue
        self._max_subscribers = max_subscribers
        self._subscribers: set[_Queue] = set()
        self._next_id = 1
        self._closed = False

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    @property
    def full(self) -> bool:
        """Whether no further client may subscribe."""
        return len(self._subscribers) >= self._max_subscribers

    def subscribe(self) -> _Queue:
        queue: _Queue = asyncio.Queue(maxsize=self._max_queue)
        if self._closed:
            queue.put_nowait(_CLOSE)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: _Queue) -> None:
        self._subscribers.discard(queue)

    def publish(self, event_type: str, data: dict[str, Any]) -> Event:
        """Deliver an event to every subscriber. Never blocks."""
        if (
            self._declared is not None
            and event_type not in self._declared
            and event_type not in self._warned
        ):
            self._warned.add(event_type)
            logger.warning(
                "The event %r is published but not declared in the catalogue (slot events.types)",
                event_type,
            )
        event = Event(id=self._next_id, type=event_type, data=data)
        self._next_id += 1
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                # A client that stopped reading must not hold memory forever. Ending its
                # stream makes the browser reconnect and resync from the REST API.
                logger.warning("Dropping slow SSE subscriber")
                self._end(queue)
        return event

    def close(self) -> None:
        """End all streams (application shutdown)."""
        self._closed = True
        for queue in list(self._subscribers):
            self._end(queue)

    def _end(self, queue: _Queue) -> None:
        self._subscribers.discard(queue)
        while not queue.empty():
            queue.get_nowait()
        queue.put_nowait(_CLOSE)


#: A stream asks whether its session is still usable at most this often while events keep it busy (a quiet one asks at every heartbeat).
CHECK_EVERY = 15.0

#: A check that raises is no answer: the stream stays open and asks again at the next occasion. This many failures in a row end it
#: (one answer, true or false, ends the count), so a database that is gone does not keep streams nobody can vouch for.
CHECK_FAILURES_BEFORE_END = 3

#: ``() -> still allowed``: the caller's own test (the core does not know sessions); ``None`` means no test.
StreamCheck = Callable[[], Awaitable[bool]]


async def event_stream(
    bus: EventBus,
    heartbeat: float = 15.0,
    check: StreamCheck | None = None,
    clock: Callable[[], float] = time.monotonic,
    check_every: float = CHECK_EVERY,
    opening: Callable[[], Awaitable[str | None]] | None = None,
) -> AsyncGenerator[str, None]:
    """Yield SSE frames for one client until the bus closes or the client disconnects.

    A comment line is sent every ``heartbeat`` seconds so proxies keep the
    connection open. Disconnects cancel this generator; ``finally`` unsubscribes.

    ``check`` says whether the client may still listen (its session was not revoked or has not expired). It is asked at every
    heartbeat and, so that a busy stream ends too, before an event is yielded when ``check_every`` seconds of ``clock`` have gone
    by since the last asking. A ``False`` ends the stream at once. A check that raises is no answer (the database may be locked for a
    moment): the stream stays open and the check is asked again at the next occasion; ``CHECK_FAILURES_BEFORE_END`` failures in a row
    end it, and any answer resets the count.

    How long a revoked session can keep listening, counted from its last check before the revoke. A quiet stream asks at every
    ``heartbeat`` (``CHECK_EVERY`` does not matter there): one answer false ends it at the next heartbeat (15 s), one raise and then an
    answer false at the second (30 s), and ``CHECK_FAILURES_BEFORE_END`` raises at the third (45 s), each plus the time the checks take.
    A busy stream asks before an event once ``check_every`` has passed, so two asks are at most just under twice ``check_every``
    apart (events a little less than a heartbeat apart keep the heartbeat from firing): an answer false ends it within 30 s, a raise
    and then an answer false within 60 s, and ``CHECK_FAILURES_BEFORE_END`` raises within 90 s (none of these bounds is reached).

    ``opening`` is asked once, after the client is subscribed and before the first event: a frame it returns is sent first. What it
    reads therefore cannot change unseen between the read and the first event (the page that asked says what it already knows, and
    gets what differs). A failing ``opening`` is logged and the stream goes on.
    """
    queue = bus.subscribe()
    asked = clock()
    failures = 0

    async def allowed() -> bool:
        nonlocal asked, failures
        asked = clock()
        if check is None:
            return True
        try:
            answer = await check()
        except Exception:
            failures += 1
            if failures >= CHECK_FAILURES_BEFORE_END:
                logger.warning(
                    "The check of an event stream failed %d times in a row, ending the stream",
                    failures,
                    exc_info=True,
                )
                return False
            logger.warning(
                "The check of an event stream failed (%d in a row), the stream stays open",
                failures,
                exc_info=True,
            )
            return True
        failures = 0
        return answer

    try:
        yield "retry: 3000\n\n"
        if opening is not None:
            try:
                first = await opening()
            except Exception:
                logger.warning("The opening frame of an event stream failed", exc_info=True)
                first = None
            if first:
                yield first
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=heartbeat)
            except TimeoutError:
                if not await allowed():
                    return
                yield ": ping\n\n"
                continue
            if event is _CLOSE:
                return
            if check is not None and clock() - asked >= check_every and not await allowed():
                return
            yield event.encode()
    finally:
        bus.unsubscribe(queue)
