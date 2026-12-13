"""The one owner of ``card_waits`` (ADR-182, migration 0110): a card that waits for its children, and the wakes that were remembered for it.

A row has two halves, and exists only while it holds something:

* the **parked state** (``block``, ``mode``, ``execution_id``, ``parked_at``, ``continuing_id``): the resume block of the waiting node (``engine/resume.py``)
  that ended a run of the card, and the execution of the start that continues it while that start waits in the queue. A wake continues the card from it; it is
  removed by the claim of the run that continues it, or by the start of the card in any other way, or when its waiting ends for a reason of its own
  (:func:`end_waiting`).
* the **remembered wakes**: ``wake_count``, ``wake_from``, ``wake_at`` for plain wakes (the card was busy when a child woke it), ``wake_place`` for the first wake
  that named a pipeline, stage and action.

Nothing here is held in memory (ADR-136): a function decides and changes in one statement, or reads a value and changes it only if it is still what it read
(compare and set), so two of them at the same moment never act on a state the other has just changed. A function does not commit; the caller does. The module
imports no service and no other part of the engine, so the claim of a start (``RunEngine._start_run``) can use it inside its own transaction.

A plain wake and a named place are different things: a plain wake only says "something changed" and is covered by any run that reads the children after it; a
named place is a request to start the card somewhere, which no other run covers.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.models import CardWait, Execution
from openartifact.models.enums import UNFINISHED

#: The setting *Go on* of the waiting node: go on only when every child is done, or at every wake.
ALL_DONE = "all_done"
EVERY_WAKE = "every_wake"
MODES = (ALL_DONE, EVERY_WAKE)

#: What a refused continuation says (the code of the 409): the parked state it was made for is gone (another wake continued the card first, or the card was
#: started in another way meanwhile).
GONE_CODE = "wake_gone"
GONE_MESSAGE = "The card is not waiting for its children any more"

#: The kind of the entry in the history of a card that a wake leaves (``activity.recorder``), and what the engine says when a start ends the waiting.
ACTIVITY_KIND = "wake"
RELEASED = "released"

#: A compare and set that finds the value changed under it reads again; a row that changes this often is not a race any more.
_TRIES = 4


@dataclass(frozen=True)
class Remembered:
    """What the plain wakes that were taken leave: how many were collapsed and the number of the card that sent the first."""

    count: int
    first: int | None


@dataclass(frozen=True)
class Row:
    """A row as read."""

    task_id: str
    block: dict[str, Any] | None
    mode: str | None
    execution_id: str | None
    parked_at: datetime | None
    wake_count: int
    wake_from: int | None
    wake_at: datetime | None
    wake_place: dict[str, Any] | None
    #: The execution of the start that continues the parked card while it waits in the queue (migration 0111); ``None`` when none does.
    continuing_id: str | None = None

    @property
    def parked(self) -> bool:
        return self.block is not None

    @property
    def remembered(self) -> bool:
        """Whether a wake is remembered, plain or with a place."""
        return self.wake_count > 0 or self.wake_place is not None


def _json(text: str | None) -> dict[str, Any] | None:
    if not text:
        return None
    try:
        found = json.loads(text)
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def _row(entry: CardWait) -> Row:
    return Row(
        entry.task_id,
        _json(entry.block),
        entry.mode,
        entry.execution_id,
        entry.parked_at,
        entry.wake_count,
        entry.wake_from,
        entry.wake_at,
        _json(entry.wake_place),
        entry.continuing_id,
    )


#: The state of a row that holds nothing: it is removed (a row exists only while it holds something).
_EMPTY = and_(CardWait.block.is_(None), CardWait.wake_count == 0, CardWait.wake_place.is_(None))
#: What the parked half is when nothing is parked.
_NOT_PARKED: dict[str, Any] = {
    "block": None,
    "mode": None,
    "execution_id": None,
    "parked_at": None,
    "continuing_id": None,
}
#: What the plain half is when no plain wake is remembered.
_NO_PLAIN: dict[str, Any] = {"wake_count": 0, "wake_from": None, "wake_at": None}


async def _tidy(session: AsyncSession, task_id: str) -> None:
    await session.execute(delete(CardWait).where(CardWait.task_id == task_id, _EMPTY))


def _changed(result: Any) -> bool:
    return bool(getattr(result, "rowcount", 0) == 1)


async def read(session: AsyncSession, task_id: str) -> Row | None:
    """The row of a card as it is now, or ``None``."""
    found = await session.scalar(
        select(CardWait)
        .where(CardWait.task_id == task_id)
        .execution_options(populate_existing=True)
    )
    return None if found is None else _row(found)


async def parked_cards(session: AsyncSession, task_ids: list[str]) -> dict[str, Row]:
    """The rows of these cards that hold a parked block, by card (what a read of a card says about waiting for its children)."""
    if not task_ids:
        return {}
    found = await session.scalars(
        select(CardWait)
        .where(CardWait.task_id.in_(task_ids), CardWait.block.is_not(None))
        .execution_options(populate_existing=True)
    )
    return {entry.task_id: _row(entry) for entry in found}


async def all_parked(session: AsyncSession) -> list[Row]:
    """Every row that holds a parked block (what a pass over the parked cards looks at). One query; empty when no card waits."""
    found = await session.scalars(
        select(CardWait)
        .where(CardWait.block.is_not(None))
        .order_by(CardWait.parked_at, CardWait.task_id)
        .execution_options(populate_existing=True)
    )
    return [_row(entry) for entry in found]


async def due(session: AsyncSession) -> list[str]:
    """The cards that hold a wake to be delivered: a parked block with a plain wake remembered, or a remembered place. One cheap query, empty when nothing is
    held."""
    found = await session.scalars(
        select(CardWait.task_id).where(
            or_(
                and_(CardWait.block.is_not(None), CardWait.wake_count > 0),
                CardWait.wake_place.is_not(None),
            )
        )
    )
    return list(found)


async def park(
    session: AsyncSession, task_id: str, *, block: dict[str, Any], mode: str, execution_id: str
) -> None:
    """Park the card: write the block of the waiting node and the execution whose run ends here. A wake that was remembered before stays on the row (the pass
    after the end of the run delivers it)."""
    values = {
        "block": json.dumps(block),
        "mode": mode,
        "execution_id": execution_id,
        "parked_at": datetime.now(UTC),
        "continuing_id": None,
    }
    await session.execute(
        insert(CardWait)
        .values(task_id=task_id, wake_count=0, **values)
        .on_conflict_do_update(index_elements=["task_id"], set_=values)
    )


async def take_remembered(session: AsyncSession, task_id: str) -> Remembered | None:
    """Take the plain wakes that were remembered for the card (the waiting node that is reached does): they are cleared and handed back; ``None`` when there were
    none. A remembered place is not touched. A wake that is remembered while this runs is either taken with the others or stays for the next one, never lost."""
    for _ in range(_TRIES):
        seen = (
            await session.execute(
                select(CardWait.wake_count, CardWait.wake_from).where(CardWait.task_id == task_id)
            )
        ).first()
        if seen is None or seen[0] <= 0:
            return None
        taken = await session.execute(
            update(CardWait)
            .where(CardWait.task_id == task_id, CardWait.wake_count == seen[0])
            .values(**_NO_PLAIN)
        )
        if _changed(taken):
            await _tidy(session, task_id)
            return Remembered(int(seen[0]), seen[1])
    return None


async def remember(session: AsyncSession, task_id: str, *, sender: int | None) -> None:
    """Remember a plain wake for a busy card: counted, the first sender kept."""
    now = datetime.now(UTC)
    await session.execute(
        insert(CardWait)
        .values(task_id=task_id, wake_count=1, wake_from=sender, wake_at=now)
        .on_conflict_do_update(
            index_elements=["task_id"],
            set_={
                "wake_count": CardWait.wake_count + 1,
                "wake_from": func.coalesce(CardWait.wake_from, sender),
                "wake_at": func.coalesce(CardWait.wake_at, now),
            },
        )
    )


async def remember_place(
    session: AsyncSession, task_id: str, *, place: dict[str, Any], sender: int | None
) -> None:
    """Remember a wake that names a place (``pipeline_id``, ``stage_id``, ``action_id``) for a busy card: the first one is kept."""
    kept = json.dumps({**place, "from": sender})
    await session.execute(
        insert(CardWait)
        .values(task_id=task_id, wake_count=0, wake_place=kept)
        .on_conflict_do_update(
            index_elements=["task_id"],
            set_={"wake_place": func.coalesce(CardWait.wake_place, kept)},
        )
    )


async def take_place(session: AsyncSession, task_id: str) -> dict[str, Any] | None:
    """Take the remembered place of the card (cleared and handed back), ``None`` when there is none."""
    for _ in range(_TRIES):
        seen = await session.scalar(select(CardWait.wake_place).where(CardWait.task_id == task_id))
        if not seen:
            return None
        taken = await session.execute(
            update(CardWait)
            .where(CardWait.task_id == task_id, CardWait.wake_place == seen)
            .values(wake_place=None)
        )
        if _changed(taken):
            await _tidy(session, task_id)
            return _json(seen)
    return None


async def claim_continuation(session: AsyncSession, task_id: str, execution_id: str) -> bool:
    """The claim of the run that continues a parked card (the same transaction as the claim of the run): remove the parked state **only if** the row still holds
    the block of ``execution_id``, and the plain wakes with it (the run reads the children when it runs, so it covers them). ``False``: the state is gone, another
    wake continued the card first or the card was started in another way; the start is refused (``GONE_CODE``). A remembered place stays."""
    claimed = await session.execute(
        update(CardWait)
        .where(
            CardWait.task_id == task_id,
            CardWait.block.is_not(None),
            CardWait.execution_id == execution_id,
        )
        .values(**_NOT_PARKED, **_NO_PLAIN)
    )
    if not _changed(claimed):
        return False
    await _tidy(session, task_id)
    return True


async def mark_continuing(
    session: AsyncSession, task_id: str, *, parked_by: str, queued: str
) -> bool:
    """The continuation of the card waits in the queue (``queued``: its execution): remember it, **only if** the row still holds the block of ``parked_by``. The
    claim of the start, when it begins, removes the parked state with this mark; a start that began meanwhile has removed it already, and nothing is marked."""
    marked = await session.execute(
        update(CardWait)
        .where(
            CardWait.task_id == task_id,
            CardWait.block.is_not(None),
            CardWait.execution_id == parked_by,
        )
        .values(continuing_id=queued)
    )
    return _changed(marked)


async def end_waiting(session: AsyncSession, task_id: str, *, parked_by: str) -> bool:
    """The waiting of the card ends for a reason of its own (the run that parked it did not end done, the continuation that waited in the queue was cancelled):
    the parked state and the plain wakes are removed, **only if** the row still holds the block of ``parked_by``. A remembered place stays (a request to start the
    card somewhere). ``True`` when something was parked, so the caller can say so in the history of the card."""
    ended = await session.execute(
        update(CardWait)
        .where(
            CardWait.task_id == task_id,
            CardWait.block.is_not(None),
            CardWait.execution_id == parked_by,
        )
        .values(**_NOT_PARKED, **_NO_PLAIN)
    )
    if not _changed(ended):
        return False
    await _tidy(session, task_id)
    return True


async def release(session: AsyncSession, task_id: str) -> bool:
    """The card is started in a way that is not the continuation of its parked state: the waiting ends. The plain wakes and the place that are remembered stay (the
    plain ones are taken at the next waiting point or dropped when the run ends without parking). ``True`` when something was parked, so the caller can say so in
    the history of the card."""
    released = await session.execute(
        update(CardWait)
        .where(CardWait.task_id == task_id, CardWait.block.is_not(None))
        .values(**_NOT_PARKED)
    )
    ended = _changed(released)
    if ended:
        await _tidy(session, task_id)
    return ended


async def drop_plain(session: AsyncSession, task_id: str) -> bool:
    """A run of the card ended without parking again: the plain wakes that were remembered are dropped (the run covered them, or there is no waiting point to go
    to). Only on a card that is not parked. ``True`` when something was dropped."""
    dropped = await session.execute(
        update(CardWait)
        .where(CardWait.task_id == task_id, CardWait.block.is_(None), CardWait.wake_count > 0)
        .values(**_NO_PLAIN)
    )
    found = getattr(dropped, "rowcount", 0) > 0
    if found:
        await _tidy(session, task_id)
    return found


async def drop_unparked_plain(session: AsyncSession) -> int:
    """The application has just started, so no run goes on: every plain wake that no parked card holds is a leftover of a run whose end was not seen, and would
    pass a waiting node it was never meant for. Dropped; how many rows had one. Not the wake of a card that has an execution that has not ended (a queued start
    survives a restart, and a run that is not interrupted yet is looked at by its own end)."""
    dropped = await session.execute(
        update(CardWait)
        .where(
            CardWait.block.is_(None),
            CardWait.wake_count > 0,
            CardWait.task_id.not_in(
                select(Execution.task_id).where(Execution.status.in_(UNFINISHED))
            ),
        )
        .values(**_NO_PLAIN)
    )
    await session.execute(delete(CardWait).where(_EMPTY))
    return int(getattr(dropped, "rowcount", 0) or 0)
