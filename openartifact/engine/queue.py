"""The queue of executions that wait for a place (ADR-129): the database side of it.

A start that meets a limit is kept as an execution with the status ``queued`` and one row in ``execution_queue`` (first in, first out by ``seq``).
This module reads and writes those rows; the decisions (who may start, when to wake the queue) are the engine's (``engine/runner.py``).

``note`` of a queued execution says where it stands, ``Queued: position N`` (1 is next). One ``UPDATE`` writes the places of all entries after
every change of the queue, and only rows whose place changed are written, so a change costs one statement however long the queue is.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.models import ExecutionQueue

#: What an execution says while it waits; ``{}`` is its place.
NOTE = "Queued: position {}"
#: Only the first ``NOTE_PLACES`` entries are told their place (the places of the others would all change with every end, one UPDATE for the
#: first few stays small); those behind say ``NOTE_LATER`` until they move up, and it is written once.
NOTE_PLACES = 10
NOTE_LATER = "Queued: it will take a while until it is your turn"
#: What a queued execution says when the user cancelled it before it began.
CANCELLED_NOTE = "Cancelled while queued"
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


def note_of(position: int) -> str:
    """The note of the execution at ``position`` (1 is next): the place for the first ``NOTE_PLACES``, else the fixed text."""
    return NOTE.format(position) if position <= NOTE_PLACES else NOTE_LATER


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
    """The oldest entry, or ``None`` when nothing waits."""
    row = await session.scalar(select(ExecutionQueue).order_by(ExecutionQueue.seq).limit(1))
    if row is None:
        return None
    return Entry(row.seq, row.execution_id, row.task_id, json.loads(row.request))


async def waiting(session: AsyncSession) -> dict[str, str]:
    """Every queued card with its execution (task id -> execution id)."""
    rows = await session.execute(select(ExecutionQueue.task_id, ExecutionQueue.execution_id))
    return {task_id: execution_id for task_id, execution_id in rows.all()}


async def position_of(session: AsyncSession, execution_id: str) -> int | None:
    """The place of an execution in the queue (1 is next), or ``None`` when it does not wait."""
    seq = await session.scalar(
        select(ExecutionQueue.seq).where(ExecutionQueue.execution_id == execution_id)
    )
    if seq is None:
        return None
    ahead = await session.scalar(
        select(func.count()).select_from(ExecutionQueue).where(ExecutionQueue.seq <= seq)
    )
    return int(ahead or 0)


async def take(session: AsyncSession, execution_id: str) -> bool:
    """Remove the entry of an execution (not committed); ``False`` when it was not there (another transaction took or cancelled it first)."""
    result = await session.execute(
        delete(ExecutionQueue).where(ExecutionQueue.execution_id == execution_id)
    )
    return bool(getattr(result, "rowcount", 0) == 1)


async def take_all(session: AsyncSession) -> list[str]:
    """Remove every entry (not committed); returns the executions that waited, oldest first."""
    rows = (
        await session.execute(select(ExecutionQueue.execution_id).order_by(ExecutionQueue.seq))
    ).scalars()
    ids = list(rows)
    if ids:
        await session.execute(delete(ExecutionQueue))
    return ids


async def renumber(session: AsyncSession) -> list[str]:
    """Write ``Queued: position N`` into the note of every queued execution whose place changed (not committed), with one statement;
    returns the ids of the executions it changed."""
    changed = await session.execute(
        text(
            "UPDATE executions SET note = p.note FROM ("
            "SELECT execution_id, CASE WHEN ROW_NUMBER() OVER (ORDER BY seq) <= :places "
            "THEN :prefix || ROW_NUMBER() OVER (ORDER BY seq) ELSE :later END AS note FROM execution_queue"
            ") AS p WHERE executions.id = p.execution_id AND executions.note IS NOT p.note "
            "RETURNING executions.id"
        ).bindparams(prefix=NOTE.removesuffix("{}"), places=NOTE_PLACES, later=NOTE_LATER)
    )
    return [row[0] for row in changed.all()]
