"""The queue of executions that wait for a place (ADR-129, ADR-128): the database side of it, and its copies in memory (``QueueMirror``).

A start that meets a limit is kept as an execution with the status ``queued`` and one row in ``execution_queue`` (first in, first out by ``seq``).
A run that has to wait in the middle of its pipeline for the weighted quota is an execution with the status ``waiting`` and a row of its own, whose
``request`` says where it goes on and of which kind its next agent is. The ``waiting`` rows come before every ``queued`` one (a run that is under
way goes before a new start), each group first in, first out by ``seq``. This module reads and writes those rows; the decisions (who may start,
whether a start must queue) are made by ``Admission`` (``engine/admission.py``), the wake-ups are held by ``Waker`` (``engine/waker.py``), and what
a wake-up does with the engine is in ``engine/runner.py``.

``note`` of an entry says where it stands, ``Queued: position N`` or ``Waiting: position N`` (1 is next), and for the first places what it waits
for (its weight, the quota and what is in use). Only the places up to ``NOTE_PLACES`` are told; a change of the queue costs one ``UPDATE`` for all
the others and one statement for each of the first places whose note changed.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import case, delete, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.engine import quota as weighted
from openartifact.models import Execution, ExecutionQueue, RunStatus

#: What an execution says while it waits; ``{}`` is its place.
NOTE = "Queued: position {}"
#: Only the first ``NOTE_PLACES`` entries are told their place (the places of the others would all change with every end, one UPDATE for the
#: first few stays small); those behind say ``NOTE_LATER`` until they move up, and it is written once.
NOTE_PLACES = 10
NOTE_LATER = "Queued: it will take a while until it is your turn"
#: The same for a run that waits in the middle of its pipeline (``waiting``, ADR-128).
WAITING_NOTE = "Waiting: position {}"
WAITING_LATER = "Waiting: it will take a while until it is your turn"
#: What a queued execution says when the user cancelled it before it began, and what a waiting one says.
CANCELLED_NOTE = "Cancelled while queued"
CANCELLED_WAITING_NOTE = "Cancelled while waiting"
#: What the first places say they wait for: ``Queued: position 1 · weight 0.75 of quota 2 (in use 1.75)``; a weight more than the whole quota says
#: ``TOO_HEAVY`` instead of what is in use (it never runs while the quota stays as it is).
WEIGHT_PART = " · weight {weight} of quota {quota}"
IN_USE_PART = " (in use {used})"
TOO_HEAVY = ": more than the whole quota, it waits until the quota is raised"
#: How often the queue is looked at although nothing woke it (a safety net for a missed wake-up), in seconds.
CHECK_SECONDS = 30.0
#: At most this many executions get an ``execution.updated`` event when their place changed (the list of a page that is open reads the rest
#: when it is opened again); the notes in the database are all written.
EVENT_LIMIT = 200


@dataclass(frozen=True)
class Entry:
    """The head of the queue: which execution of which card, and what its start was asked with."""

    seq: int
    execution_id: str
    task_id: str
    request: dict[str, Any]
    #: ``queued`` (a start that has not begun) or ``waiting`` (a run in the middle of its pipeline).
    state: str = RunStatus.QUEUED.value

    @property
    def kind(self) -> str | None:
        """The kind of agent this entry waits for, once known (its next action with an agent)."""
        value = self.request.get("kind")
        return str(value) if value else None

    @property
    def parked(self) -> bool:
        """The run waits inside a called pipeline: its job stays alive and is let go on (it cannot be started again at that place)."""
        return bool(self.request.get("parked"))


@dataclass(frozen=True)
class Standing:
    """What the notes say about the quota: the quota (``None``: off), what is held now and the weights."""

    quota: Decimal | None = None
    used: Decimal = Decimal(0)
    weights: Mapping[str, Decimal] | None = None


_ORDER = (case((Execution.status == RunStatus.WAITING.value, 0), else_=1), ExecutionQueue.seq)
#: The same order in SQL text: the runs under way first, then the new starts, each by ``seq``.
_ORDER_SQL = "(e.status <> 'waiting'), q.seq"


class QueueMirror:
    """The copies of the queue in the engine's memory, and the only place that holds them.

    ``queued`` and ``waiting`` mirror the rows of ``execution_queue`` by the state of their execution; the database has the truth, and every
    wake-up brings them in step (:meth:`keys` before the read, :meth:`reconcile` after it). ``queuing`` lives in the process only. Nothing here
    opens a session or awaits: the engine decides with these values and registers what follows with no ``await`` in between.
    """

    def __init__(self) -> None:
        #: The cards that wait in the queue for a place, task id -> execution id (the executions that are ``queued``).
        self.queued: dict[str, str] = {}
        #: The starts that are being written into the queue, until their commit.
        self.queuing: set[str] = set()
        #: The cards whose run waits in the middle of its pipeline for the weighted quota, task id -> execution id (the executions that are
        #: ``waiting``). They hold no job and no place, but the card is in processing, and nobody who comes later goes before them.
        self.waiting: dict[str, str] = {}

    def begin_queuing(self, task_id: str) -> None:
        """The card's start is being written into the queue: it is not let go of again until :meth:`end_queuing`. The engine calls it before it
        lets go of the card's start mark, with no ``await`` in between, so no second start of the card slips into the gap."""
        self.queuing.add(task_id)

    def end_queuing(self, task_id: str) -> None:
        """The queue row of the card is committed (or the start failed): the mark goes."""
        self.queuing.discard(task_id)

    def note_queued(self, task_id: str, execution_id: str) -> None:
        """The card waits in the queue with this execution (noted after its row is committed)."""
        self.queued[task_id] = execution_id

    def drop_queued(self, task_id: str) -> bool:
        """The card does not wait in the queue any more. Whether it was noted."""
        if task_id not in self.queued:
            return False
        del self.queued[task_id]
        return True

    def drop_all_queued(self) -> None:
        """No card waits in the queue any more (the emergency stop ended them all): ``queued`` is emptied in place, ``waiting`` and
        ``queuing`` are left as they are."""
        self.queued.clear()

    def note_waiting(self, task_id: str, execution_id: str) -> None:
        """The card's run waits mid-pipeline with this execution (noted at once, before its wait is stored, so whoever comes after it goes after
        it)."""
        self.waiting[task_id] = execution_id

    def drop_waiting(self, task_id: str) -> bool:
        """The card's run does not wait mid-pipeline any more. Whether it was noted."""
        if task_id not in self.waiting:
            return False
        del self.waiting[task_id]
        return True

    def anyone_waits(self) -> bool:
        """Whether a card waits in the queue or mid-pipeline (a start that is being queued is not counted)."""
        return bool(self.queued) or bool(self.waiting)

    def anyone_waits_mid_pipeline(self) -> bool:
        """Whether the run of some card waits in the middle of its pipeline: nobody who comes later goes before it, so no place is taken then."""
        return bool(self.waiting)

    def is_waiting(self, task_id: str) -> bool:
        """Whether the card's run waits mid-pipeline for the weighted quota."""
        return task_id in self.waiting

    def is_queued(self, task_id: str) -> bool:
        """Whether the card waits in the queue or its start is being written into it."""
        return task_id in self.queued or task_id in self.queuing

    def keys(self) -> tuple[frozenset[str], frozenset[str]]:
        """The cards of ``queued`` and of ``waiting`` now, as a snapshot: the note :meth:`reconcile` needs, taken before the database is read."""
        return frozenset(self.queued), frozenset(self.waiting)

    def reconcile(
        self, before: tuple[frozenset[str], frozenset[str]], found: Mapping[str, tuple[str, str]]
    ) -> None:
        """Bring both copies in step with ``found`` (what :func:`states` read): a card noted in ``before`` and not found in that state goes,
        everything found is written, and a card added while the database was read stays. A card that was noted in ``before`` and was taken out
        of the copy while the database was read is not written back: what was read may be older than its removal."""
        copies = ((self.queued, RunStatus.QUEUED), (self.waiting, RunStatus.WAITING))
        for (copy, state), earlier in zip(copies, before, strict=True):
            now = {task_id: found[task_id][0] for task_id in found if found[task_id][1] == state}
            removed = earlier - copy.keys()
            for task_id in earlier - set(now):
                copy.pop(task_id, None)
            copy.update({task_id: now[task_id] for task_id in now if task_id not in removed})


def note_of(position: int, state: str = "queued") -> str:
    """The note of the execution at ``position`` (1 is next): the place for the first ``NOTE_PLACES``, else the fixed text."""
    if state == RunStatus.WAITING.value:
        return WAITING_NOTE.format(position) if position <= NOTE_PLACES else WAITING_LATER
    return NOTE.format(position) if position <= NOTE_PLACES else NOTE_LATER


def full_note(position: int, state: str, kind: str | None, standing: Standing) -> str:
    """The note of an entry: its place and, for the first places, what it waits for (its weight against the quota and what is in use)."""
    note = note_of(position, state)
    if position > NOTE_PLACES or kind is None or standing.quota is None or not standing.weights:
        return note
    if standing.quota == 0 or kind not in standing.weights:
        return note
    weight = standing.weights[kind]
    note += WEIGHT_PART.format(weight=weighted.show(weight), quota=weighted.show(standing.quota))
    if weight > standing.quota:
        return note + TOO_HEAVY
    return note + IN_USE_PART.format(used=weighted.show(standing.used))


async def add(
    session: AsyncSession, execution_id: str, task_id: str, request: dict[str, Any]
) -> int:
    """Put an execution at the end of the queue (not committed); returns its place. The unique ``task_id`` refuses a second entry of a card."""
    session.add(
        ExecutionQueue(execution_id=execution_id, task_id=task_id, request=json.dumps(request))
    )
    await session.flush()
    return await position_of(session, execution_id) or 1


async def head(session: AsyncSession) -> Entry | None:
    """The entry that is next: the oldest ``waiting`` one, else the oldest ``queued`` one; ``None`` when nothing waits."""
    row = (
        await session.execute(
            select(ExecutionQueue, Execution.status)
            .join(Execution, Execution.id == ExecutionQueue.execution_id)
            .order_by(*_ORDER)
            .limit(1)
        )
    ).first()
    if row is None:
        return None
    entry, state = row
    return Entry(entry.seq, entry.execution_id, entry.task_id, json.loads(entry.request), state)


async def entry_of(session: AsyncSession, task_id: str) -> Entry | None:
    """The entry of a card (any state), or ``None``."""
    row = (
        await session.execute(
            select(ExecutionQueue, Execution.status)
            .join(Execution, Execution.id == ExecutionQueue.execution_id)
            .where(ExecutionQueue.task_id == task_id)
        )
    ).first()
    if row is None:
        return None
    entry, state = row
    return Entry(entry.seq, entry.execution_id, entry.task_id, json.loads(entry.request), state)


async def states(session: AsyncSession) -> dict[str, tuple[str, str]]:
    """Every card that waits with its execution and its state (task id -> (execution id, ``queued`` or ``waiting``))."""
    rows = await session.execute(
        select(ExecutionQueue.task_id, ExecutionQueue.execution_id, Execution.status).join(
            Execution, Execution.id == ExecutionQueue.execution_id
        )
    )
    return {task_id: (execution_id, state) for task_id, execution_id, state in rows.all()}


async def position_of(session: AsyncSession, execution_id: str) -> int | None:
    """The place of an execution in the queue (1 is next; the runs that wait go before the new starts), or ``None`` when it does not wait."""
    row = (
        await session.execute(
            text(
                "SELECT COUNT(*) FROM execution_queue q JOIN executions e ON e.id = q.execution_id "
                "WHERE EXISTS (SELECT 1 FROM execution_queue m JOIN executions me ON me.id = m.execution_id "
                "WHERE m.execution_id = :id AND (e.status <> 'waiting', q.seq) <= (me.status <> 'waiting', m.seq))"
            ),
            {"id": execution_id},
        )
    ).scalar_one()
    return int(row) or None


async def set_request(session: AsyncSession, execution_id: str, **values: Any) -> None:
    """Add to what the entry keeps of its request (not committed): the kind it waits for, where a waiting run goes on."""
    row = await session.scalar(
        select(ExecutionQueue.request).where(ExecutionQueue.execution_id == execution_id)
    )
    if row is None:
        return
    request = {**json.loads(row), **values}
    await session.execute(
        update(ExecutionQueue)
        .where(ExecutionQueue.execution_id == execution_id)
        .values(request=json.dumps(request))
    )


async def take(session: AsyncSession, execution_id: str) -> bool:
    """Remove the entry of an execution (not committed); ``False`` when it was not there (another transaction took or cancelled it first)."""
    result = await session.execute(
        delete(ExecutionQueue).where(ExecutionQueue.execution_id == execution_id)
    )
    return bool(getattr(result, "rowcount", 0) == 1)


async def take_all(session: AsyncSession) -> list[str]:
    """Remove every entry of a start that has not begun (not committed); returns the executions that waited, oldest first. The entries of the runs
    that wait in the middle of their pipeline stay: the emergency stop ends those as running runs."""
    rows = (
        await session.execute(
            select(ExecutionQueue.execution_id)
            .join(Execution, Execution.id == ExecutionQueue.execution_id)
            .where(Execution.status == RunStatus.QUEUED.value)
            .order_by(ExecutionQueue.seq)
        )
    ).scalars()
    ids = list(rows)
    if ids:
        await session.execute(delete(ExecutionQueue).where(ExecutionQueue.execution_id.in_(ids)))
    return ids


async def renumber(session: AsyncSession, standing: Standing | None = None) -> list[str]:
    """Write the note of every entry whose note changed (not committed): its place and, for the first places, what it waits for. One statement
    writes the fixed text of all places behind the first ``NOTE_PLACES``, the first ones are written one by one when their note differs.
    Returns the ids of the executions it changed."""
    standing = standing or Standing()
    # the statement that writes comes first: a read before it would hold a snapshot that another writer can outdate (SQLite then refuses the
    # upgrade to a write at once, "database is locked"), as the single UPDATE of the queue never did
    later = await session.execute(
        text(
            "UPDATE executions SET note = p.note FROM ("
            "SELECT q.execution_id AS execution_id, "
            "CASE WHEN e.status = 'waiting' THEN :waiting ELSE :queued END AS note, "
            f"ROW_NUMBER() OVER (ORDER BY {_ORDER_SQL}) AS place "
            "FROM execution_queue q JOIN executions e ON e.id = q.execution_id"
            ") AS p WHERE executions.id = p.execution_id AND p.place > :places "
            "AND executions.note IS NOT p.note RETURNING executions.id"
        ).bindparams(waiting=WAITING_LATER, queued=NOTE_LATER, places=NOTE_PLACES)
    )
    changed: list[str] = [row[0] for row in later.all()]
    rows = (
        await session.execute(
            text(
                "SELECT q.execution_id, e.status, e.note, q.request FROM execution_queue q "
                f"JOIN executions e ON e.id = q.execution_id ORDER BY {_ORDER_SQL} LIMIT :places"
            ),
            {"places": NOTE_PLACES},
        )
    ).all()
    for position, (execution_id, state, current, request) in enumerate(rows, start=1):
        kind = json.loads(request).get("kind")
        note = full_note(position, state, kind, standing)
        if current != note:
            await session.execute(
                update(Execution).where(Execution.id == execution_id).values(note=note)
            )
            changed.append(execution_id)
    return changed
