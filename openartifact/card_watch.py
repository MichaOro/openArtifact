"""Watching a card: the user chooses which kinds of change of a card they want to be told about (ADR-149).

A person watches a card and chooses the **types** (:data:`WATCH_TYPES`: the kinds of the card's history, and the end of a run). When something of a
chosen type happens to the watched card the user is told as for any notification (``notification.sent``, ADR-143), except that a change the user
made themselves in the browser tells nothing. When no page is connected at that moment the notification is kept, so that the next page that opens
shows a compact overview grouped by card, until the user has seen it. That is the one thing about notifications that is kept (ADR-149 amends
ADR-143): the card, the type, the time and a short hint, never a text of the card or of a comment.

The two hooks, :func:`entry_recorded` and :func:`run_ended`, are called where a history entry is written (``activity.recorder.record``, for
every actor alike) and where an execution gets its final status (``ExecutionHistory.close``): they work in the writer's transaction and never fail
it. The service :class:`CardWatch` is what the routes use: read and set the watch of a card, read and acknowledge what was missed. Everything is
bound to the acting person (``identity.py``, ADR-131).
"""

from __future__ import annotations

import json
import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, event, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from openartifact.database import SessionOpener
from openartifact.events import EventBus
from openartifact.exceptions import ArtifactError
from openartifact.models import CardWatch as WatchRow
from openartifact.models import MissedNotification, Task
from openartifact.notifications import Notifications

logger = logging.getLogger(__name__)

#: What can be watched, in the order the page lists it: the kinds of the card's history (a change of the description, the title, the lane, the
#: state, the labels, the parent card, a comment, a field, archiving, pinning, a guard that fired) and ``run``: an execution of the card that ended.
WATCH_TYPES = (
    "run",
    "lane",
    "state",
    "title",
    "description",
    "labels",
    "parent",
    "comment",
    "field",
    "archived",
    "pinned",
    "guard",
)
#: What is chosen when a card is watched first.
DEFAULT_TYPES = ("run", "lane", "comment", "archived")
#: The most that is kept per person of what was missed: the oldest are dropped.
MISSED_LIMIT = 200
#: The longest hint.
HINT_LIMIT = 64

#: The kind of an entry of the history -> the watch type it belongs to. ``created``, the trace of deleted executions, a deleted comment and
#: what only concerns a pipeline are not types: the action *Notify* of a rule is no type either (it hangs on the rule, not on the card).
ENTRY_TYPES = {
    "lane": "lane",
    "state": "state",
    "title": "title",
    "description": "description",
    "labels": "labels",
    "parent": "parent",
    "comment": "comment",
    "field": "field",
    "archived": "archived",
    "unarchived": "archived",
    "pinned": "pinned",
    "unpinned": "pinned",
    "guard": "guard",
}
#: The actor kind of what the user does themselves in the browser (``comments.service.author_of``): it tells nothing. An agent, a rule, a pipeline, the
#: API and MCP have their own kinds (``run``, ``system``, ``api``, ``mcp``, ``assistant``) and are told.
OWN_ACTOR = "user"
#: The keys of ``Session.info`` where the notices wait for the commit.
PENDING = "card_watch_pending"
_HOOKED = "card_watch_hooked"

_bus: EventBus | None = None


def bind(bus: EventBus | None) -> None:
    """Give the hooks the bus of the application (``None`` takes it away: the hooks then do nothing)."""
    global _bus
    _bus = bus


def history_link(number: int) -> str:
    """The page that shows a card on its History tab (the board opens it)."""
    return f"/?artifact={number}&tab=history"


def clean_types(types: object) -> list[str]:
    """``types`` as a list in the order of :data:`WATCH_TYPES`, without repeats; :class:`ArtifactError` 422 for something that is no type
    and for none at all (to stop watching a card, delete the watch)."""
    if not isinstance(types, list | tuple | set) or not types:
        raise ArtifactError(422, "Choose at least one type to be told about")
    unknown = [t for t in types if t not in WATCH_TYPES]
    if unknown:
        raise ArtifactError(
            422,
            f"Not a type of notification: {', '.join(map(str, unknown))}. Types: {', '.join(WATCH_TYPES)}",
        )
    return [t for t in WATCH_TYPES if t in types]


def _types_of(row: WatchRow) -> list[str]:
    try:
        loaded = json.loads(row.types)
    except ValueError:
        return []
    return [t for t in WATCH_TYPES if isinstance(loaded, list) and t in loaded]


def hint_of(kind: str, data: dict[str, Any]) -> str:
    """A short hint for an entry: only what the board names itself (the lane or state a card went to, whether it was archived or restored),
    never a title, a description or a comment."""
    if kind in ("lane", "state") and isinstance(data.get("to"), str):
        return str(data["to"])[:HINT_LIMIT]
    if kind in ("archived", "unarchived", "pinned", "unpinned"):
        return kind
    return ""


#: The English text of a notification of a watched card, by its kind (``card.<kind>``); ``{to}`` is the hint that names a lane or a state.
TEXTS = {
    "card.lane": 'Card #{number} moved to "{to}"',
    "card.lane_unnamed": "Card #{number} moved to another lane",
    "card.state": 'Card #{number} is now "{to}"',
    "card.state_unnamed": "Card #{number} changed its state",
    "card.title": "Card #{number}: the title changed",
    "card.description": "Card #{number}: the description changed",
    "card.labels": "Card #{number}: the labels changed",
    "card.parent": "Card #{number}: the parent card changed",
    "card.comment": "Card #{number}: a comment was added",
    "card.field": "Card #{number}: a field changed",
    "card.archived": "Card #{number} was archived",
    "card.unarchived": "Card #{number} was taken out of the archive",
    "card.pinned": "Card #{number} was pinned",
    "card.unpinned": "Card #{number} was unpinned",
    "card.guard": "Card #{number}: a guard acted",
}


def _notice(kind: str, watch_type: str, number: int, hint: str) -> dict[str, Any]:
    """What is sent when a watched card changes: the kind (``card.lane``), its params and the English text."""
    notice_kind = kind if kind in ("archived", "unarchived", "pinned", "unpinned") else watch_type
    key = f"card.{notice_kind}"
    if f"{key}_unnamed" in TEXTS:
        key = key if hint else f"{key}_unnamed"
    params: dict[str, Any] = {"number": number}
    if hint and key in ("card.lane", "card.state"):
        params["to"] = hint
    return {"kind": key, "params": params, "text": TEXTS[key].format(**{"to": hint, **params})}


def tabs_connected(bus: EventBus) -> bool:
    """Whether a page is connected to the event stream (``GET /api/events``): the measure of "someone is there"."""
    return bus.subscriber_count > 0


def _publish_after_commit(session: AsyncSession, notice: dict[str, Any]) -> None:
    """Send ``notice`` when the transaction has committed (a rolled-back change tells nothing)."""
    sync = session.sync_session
    pending: list[dict[str, Any]] = sync.info.setdefault(PENDING, [])
    pending.append(notice)
    if sync.info.get(_HOOKED):
        return
    sync.info[_HOOKED] = True

    @event.listens_for(sync, "after_commit")
    def _commit(committed: Session) -> None:
        sent, committed.info[PENDING] = committed.info.get(PENDING, []), []
        bus = _bus
        if bus is None:
            return
        for one in sent:
            Notifications(bus).send(
                "info", one["text"], kind=one["kind"], params=one["params"], link=one["link"]
            )

    @event.listens_for(sync, "after_soft_rollback")
    def _rollback(rolled: Session, previous: Any) -> None:
        if previous.parent is None:  # the whole transaction, not a savepoint
            rolled.info[PENDING] = []


async def _watchers(
    session: AsyncSession, task_id: str, watch_type: str
) -> tuple[int, list[str]] | None:
    """The number of a visible card and the persons who watch it for ``watch_type``; ``None`` when nobody does (or the card is hidden)."""
    rows = (
        await session.execute(
            select(WatchRow, Task.number)
            .join(Task, Task.id == WatchRow.task_id)
            .where(WatchRow.task_id == task_id, Task.technical.is_(False))
        )
    ).all()
    persons = [row.person for row, _ in rows if watch_type in _types_of(row)]
    return (rows[0][1], persons) if persons else None


async def _keep(
    session: AsyncSession, person: str, task_id: str, watch_type: str, actor_kind: str, hint: str
) -> None:
    session.add(
        MissedNotification(
            id=str(uuid.uuid4()),
            person=person,
            task_id=task_id,
            type=watch_type,
            actor_kind=actor_kind[:16],
            hint=hint[:HINT_LIMIT],
            created_at=datetime.now(UTC),
        )
    )
    await session.flush()
    excess = (
        await session.scalar(
            select(func.count())
            .select_from(MissedNotification)
            .where(MissedNotification.person == person)
        )
        or 0
    ) - MISSED_LIMIT
    if excess > 0:
        oldest = (
            select(MissedNotification.id)
            .where(MissedNotification.person == person)
            .order_by(MissedNotification.created_at, MissedNotification.id)
            .limit(excess)
        )
        await session.execute(delete(MissedNotification).where(MissedNotification.id.in_(oldest)))


async def entry_recorded(
    session: AsyncSession, task_id: str, kind: str, actor_kind: str, data: dict[str, Any]
) -> None:
    """A history entry of ``kind`` was written for the card (in the writer's transaction, not committed): tell whoever watches the card for
    that type, unless the entry is the user's own action in the browser. With a page connected the notice is sent when the transaction commits;
    with none it is kept. Never fails the writer."""
    bus = _bus
    watch_type = ENTRY_TYPES.get(kind)
    if bus is None or watch_type is None or actor_kind == OWN_ACTOR:
        return
    try:
        found = await _watchers(session, task_id, watch_type)
        if found is None:
            return
        number, persons = found
        hint = hint_of(kind, data)
        if tabs_connected(bus):
            notice = _notice(kind, watch_type, number, hint)
            _publish_after_commit(session, {**notice, "link": history_link(number)})
            return
        async with session.begin_nested():
            for person in persons:
                await _keep(session, person, task_id, watch_type, actor_kind, hint)
    except Exception:
        logger.debug("A watched card was not told about its change", exc_info=True)


async def run_ended(session: AsyncSession, task_id: str, status: str) -> bool:
    """An execution of the card ended with ``status`` (in the transaction that sets it): whether somebody watches the card for the end of a
    run. If so the ending that is told anyway leads to the card's history instead of the executions; with no page connected it is kept.
    Never fails the writer."""
    bus = _bus
    if bus is None:
        return False
    try:
        found = await _watchers(session, task_id, "run")
        if found is None:
            return False
        if not tabs_connected(bus):
            async with session.begin_nested():
                for person in found[1]:
                    await _keep(session, person, task_id, "run", "run", str(status))
        return True
    except Exception:
        logger.debug("A watched card was not told about its run", exc_info=True)
        return False


async def watched_ids(session: AsyncSession, person: str) -> set[str]:
    """The ids of the cards ``person`` watches, with ONE query for a whole list of cards (the board's ``watched``, addendum 1), never one per card."""
    return set(
        (await session.scalars(select(WatchRow.task_id).where(WatchRow.person == person))).all()
    )


@dataclass(frozen=True)
class MissedCard:
    """What was missed on one card: its number, how many, of which types (in the order of :data:`WATCH_TYPES`) and when the last one was."""

    number: int
    count: int
    types: list[str]
    last_at: datetime


async def _task(session: AsyncSession, ref: str) -> Task:
    """The card of ``ref`` (its id or its number); 404 when there is none."""
    from openartifact.tasks.service import (
        ArtifactService,
    )  # the service writes history, which calls the hooks of this module

    return await ArtifactService._task(session, ref)


class CardWatch:
    """Reads and sets the watch of a card and reads and acknowledges what was missed, for one person at a time."""

    def __init__(self, session: SessionOpener, bus: EventBus) -> None:
        self._session = session
        self._bus = bus

    async def get(self, person: str, ref: str) -> list[str] | None:
        """The types the person watches the card for, or ``None`` when they do not watch it."""
        async with self._session() as session:
            task = await _task(session, ref)
            row = await session.get(WatchRow, (person, task.id))
            return _types_of(row) if row else None

    async def watch(self, person: str, ref: str, types: object) -> list[str]:
        """Watch the card for ``types`` (or change the types): 422 for a type that does not exist and for none. Returns the types."""
        chosen = clean_types(types)
        async with self._session() as session:
            task = await _task(session, ref)
            row = await session.get(WatchRow, (person, task.id))
            if row is None:
                session.add(
                    WatchRow(
                        person=person,
                        task_id=task.id,
                        types=json.dumps(chosen),
                        created_at=datetime.now(UTC),
                    )
                )
            else:
                row.types = json.dumps(chosen)
            await session.commit()
        return chosen

    async def unwatch(self, person: str, ref: str) -> None:
        """Stop watching the card. What was missed on it stays until it is seen."""
        async with self._session() as session:
            task = await _task(session, ref)
            await session.execute(
                delete(WatchRow).where(WatchRow.person == person, WatchRow.task_id == task.id)
            )
            await session.commit()

    async def missed(self, person: str) -> list[MissedCard]:
        """What the person missed, grouped by card, the card with the newest first."""
        async with self._session() as session:
            rows = (
                await session.execute(
                    select(MissedNotification.type, MissedNotification.created_at, Task.number)
                    .join(Task, Task.id == MissedNotification.task_id)
                    .where(MissedNotification.person == person)
                )
            ).all()
        grouped: dict[int, list[Any]] = defaultdict(list)
        for row in rows:
            grouped[row.number].append(row)
        cards = [
            MissedCard(
                number=number,
                count=len(items),
                types=[t for t in WATCH_TYPES if any(i.type == t for i in items)],
                last_at=max(i.created_at for i in items),
            )
            for number, items in grouped.items()
        ]
        return sorted(cards, key=lambda c: (c.last_at, c.number), reverse=True)

    async def seen(self, person: str, numbers: list[int] | None = None) -> int:
        """The person has seen what was missed (of all cards, or of the cards with these numbers): forget it. Returns how many were forgotten."""
        async with self._session() as session:
            query = delete(MissedNotification).where(MissedNotification.person == person)
            if numbers is not None:
                query = query.where(
                    MissedNotification.task_id.in_(select(Task.id).where(Task.number.in_(numbers)))
                )
            result = await session.execute(query)
            await session.commit()
            return int(result.rowcount or 0)  # type: ignore[attr-defined]
