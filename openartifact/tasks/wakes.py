"""A child wakes the card above it, and the card that waits for its children goes on (ADR-182).

The node *Wait for children* ends a run and parks its card (``engine/card_waits.py``). What starts the card again, and when, is decided here:

* :meth:`CardWakes.wake_parent` (a child tells its parent that something changed; the Artifact node's operation *Wake the parent* calls it) and
  :meth:`CardWakes.wake` look at the state of the parent and do the one thing the table of ADR-182 section 2.4 says: continue it, count the wake only, remember
  it for a busy card, start it at a named place, or say why it was not woken. A wake is never an exception of the caller: the answer is a :class:`WakeResult`.
* :meth:`CardWakes.after_run` is told by the engine that a run is over (``RunEngine.on_run_over``): a run that parked and has a wake remembered is continued,
  a run that ended without parking drops the plain wake, a remembered place is started.
* :meth:`CardWakes.sweep` and :meth:`CardWakes.watch` deliver what is still remembered (a stopped emergency switch, a queue entry that vanished, a start of
  the application), once at the start and then every 30 seconds with one cheap query.

Nothing is held in memory: the state is the row of the card in ``card_waits``. The continuation is an ordinary start (``ArtifactService.start``,
``retarget=False``, with the block of the parked state and the answer kind ``wake``), so every rule of a start applies and a limit queues it. It happens once
however many children wake at the same moment: the claim of the start deletes the parked block only if it is still the block the wake was made for
(``_settle_waiting`` in ``engine/runner.py``); the wake that lost is remembered.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

from openartifact.activity import recorder as activity
from openartifact.database import SessionOpener
from openartifact.engine import card_waits, stop_switch
from openartifact.engine import queue as run_queue
from openartifact.engine.admission import QUEUED_CODE
from openartifact.engine.runner import RunEngine
from openartifact.events import EventBus
from openartifact.exceptions import ArtifactError
from openartifact.models import Execution, RunStatus, StartedBy, Task
from openartifact.tasks import card_rules
from openartifact.tasks.service import ArtifactService

logger = logging.getLogger(__name__)

#: What happened to a wake (``data.outcome`` of the node and of the entry in the history of the parent).
CONTINUED = "continued"  # the parked card was started again (or queued)
STILL_WAITING = (
    "still_waiting"  # the card waits for every child and not every child is done: counted only
)
REMEMBERED = "remembered"  # the card is busy (or the emergency stop is on): one wake is kept for it
STARTED = "started"  # a wake with a named place started the card there
NO_PARENT = "no_parent"  # the card that woke has no parent
NOT_WAITING = "not_waiting"  # the parent is free and waits for nothing: nothing runs that could reach a waiting point
NOT_WOKEN = "not_woken"  # the parent cannot be started now and keeps nothing: archived, the node is gone from the published pipeline, a refusal of a start

#: The refusals of a start that mean "not now" by their code: the card is queued, the emergency stop is on, or another wake continued it first. A 409 without a
#: code is "not now" when the card is being processed (:meth:`CardWakes._not_now`).
_NOT_NOW_CODES = (stop_switch.CODE, QUEUED_CODE, card_waits.GONE_CODE)


@dataclass(frozen=True)
class WakeResult:
    """What a wake did: ``outcome`` is one of the constants above, ``parent`` the number of the card that was woken (or ``None``), ``detail`` why not."""

    outcome: str
    parent: int | None = None
    detail: str = ""


def children_progress(session_of: SessionOpener) -> Callable[[str], Awaitable[tuple[int, int]]]:
    """``progress(task_id) -> (done, total)`` over the direct children of a card by the rules of the lanes (``card_rules.progress``, ADR-109): an archived child
    counts as it did when it was archived. ``(0, 0)`` for a card without children."""

    async def progress(task_id: str) -> tuple[int, int]:
        async with session_of() as session:
            found = (await card_rules.progress(session, [task_id])).get(task_id)
        return (found.done, found.total) if found is not None else (0, 0)

    return progress


class CardWakes:
    """The wake service (see the module text). Every method opens its own sessions and commits."""

    def __init__(
        self, session: SessionOpener, bus: EventBus, engine: RunEngine, artifacts: ArtifactService
    ) -> None:
        self._session = session
        self._bus = bus
        self._engine = engine
        self._artifacts = artifacts
        self._progress = children_progress(session)
        engine.on_run_over = (
            self.after_run
        )  # the engine tells when a run is over; what was remembered for its card is looked at then

    # ── a child wakes its parent ──────────────────────────────────────

    async def wake_parent(
        self, child_id: str, *, place: Mapping[str, str] | None = None
    ) -> WakeResult:
        """The card ``child_id`` wakes its parent. ``place`` (``pipeline_id``, ``stage_id``, ``action_id``) starts the parent there instead of continuing what
        it waits at. Never raises for the state of the parent."""
        async with self._session() as session:
            child = await session.get(Task, child_id)
            parent = (
                await session.get(Task, child.parent_id)
                if child is not None and child.parent_id
                else None
            )
            if child is None or parent is None:
                return WakeResult(NO_PARENT)
            sender, parent_id = child.number, parent.id
        return await self.wake(parent_id, sender=sender, place=place)

    async def wake(
        self, parent_id: str, *, sender: int | None, place: Mapping[str, str] | None = None
    ) -> WakeResult:
        """Wake the card ``parent_id`` (``sender``: the number of the card that does). The table of ADR-182 section 2.4."""
        async with self._session() as session:
            parent = await session.get(Task, parent_id)
            if parent is None:
                return WakeResult(NO_PARENT)
            number, archived = parent.number, parent.archived_at is not None
        if archived:
            return await self._noted(
                parent_id, number, NOT_WOKEN, sender=sender, detail="the card is archived"
            )
        if place is not None:
            return await self._start_at(parent_id, number, place, sender=sender)
        async with self._session() as session:
            row = await card_waits.read(session, parent_id)
        if row is None or not row.parked:
            if await self._busy(
                parent_id
            ):  # a run that may still reach a waiting point: one wake is kept for it
                await self._remember(parent_id, sender)
                return await self._noted(parent_id, number, REMEMBERED, sender=sender)
            return await self._noted(parent_id, number, NOT_WAITING, sender=sender)
        return await self._continue(parent_id, number, row, sender=sender, fresh=True)

    # ── the engine says that a run is over ────────────────────────────

    async def after_run(self, task_id: str, execution_id: str) -> None:
        """A run of the card is over (``RunEngine.on_run_over``): deliver what was remembered for it, or drop what it covered. Dry runs are no run of the card."""
        async with self._session() as session:
            ended = await session.get(Execution, execution_id)
            if ended is None or ended.dry_run or ended.observed:
                return
            row = await card_waits.read(session, task_id)
        if row is None or not row.remembered or await self._busy(task_id):
            return  # nothing is remembered, or the card runs again: the end of that run looks at it
        number = await self._number(task_id)
        if number is None:
            return
        if row.parked:
            if row.execution_id == execution_id and row.wake_count > 0:
                await self._continue(task_id, number, row, sender=None, fresh=False)
        elif (
            row.wake_count > 0
        ):  # it ended without parking again: it read the children or has no waiting point to go to
            async with self._session() as session:
                await card_waits.drop_plain(session, task_id)
                await session.commit()
        if row.wake_place is not None:
            await self._start_remembered_place(task_id, number)

    # ── what is still remembered ──────────────────────────────────────

    async def sweep(self, *, started: bool = False) -> int:
        """Deliver every remembered wake that can be delivered now; how many cards were looked at. ``started``: the application has just started, so no run
        goes on and a plain wake that no parked card holds is a leftover of a run that never ended well: it is dropped."""
        if started:
            async with self._session() as session:
                await card_waits.drop_unparked_plain(session)
                await session.commit()
        async with self._session() as session:
            ids = await card_waits.due(session)
        for task_id in ids:
            try:
                await self._deliver(task_id)
            except Exception:
                logger.exception(
                    "The wake remembered for artifact %s could not be delivered", task_id
                )
        return len(ids)

    async def watch(self, interval: float = run_queue.CHECK_SECONDS) -> None:
        """The pass at the start of the application and then every ``interval`` seconds, until it is cancelled; a failed pass is logged and the loop goes on."""
        started = True
        while True:
            try:
                await self.sweep(started=started)
                started = False
            except Exception:
                logger.exception("The wakes could not be looked at")
            await asyncio.sleep(interval)

    async def _deliver(self, task_id: str) -> None:
        async with self._session() as session:
            row = await card_waits.read(session, task_id)
        if row is None or await self._busy(task_id):
            return
        number = await self._number(task_id)
        if number is None:
            return
        if row.parked and row.wake_count > 0:
            await self._continue(task_id, number, row, sender=None, fresh=False)
        if row.wake_place is not None:
            await self._start_remembered_place(task_id, number)

    # ── the pieces ────────────────────────────────────────────────────

    async def _continue(
        self, task_id: str, number: int, row: card_waits.Row, *, sender: int | None, fresh: bool
    ) -> WakeResult:
        """Continue the parked card, if it is time. ``fresh``: the wake is new (it is remembered when it cannot be delivered now); otherwise it is already
        remembered in the row (the pass after a run, the sweep) and a refusal leaves it there."""
        done, total = await self._progress(task_id)
        if row.mode == card_waits.ALL_DONE and not (total > 0 and done == total):
            if not fresh:  # counted only: what was remembered is cleared, or the sweep would meet it again and again
                async with self._session() as session:
                    await card_waits.take_remembered(session, task_id)
                    await session.commit()
            return await self._noted(
                task_id,
                number,
                STILL_WAITING,
                sender=sender if sender is not None else row.wake_from,
                done=done,
                total=total,
                record=fresh or row.wake_count > 0,
            )
        block = row.block or {}
        first = row.wake_from if row.wake_from is not None else sender
        wake = {
            "from": first,
            "count": max(1, row.wake_count + (1 if fresh else 0)),
            "done": done,
            "total": total,
        }
        try:
            run = await self._artifacts.start(
                task_id,
                str(block["pipeline_id"]),
                None if block.get("stage_id") is None else str(block["stage_id"]),
                None if block.get("action_id") is None else str(block["action_id"]),
                StartedBy.SYSTEM,
                retarget=False,
                resume={"block": block, "approved": None, "text": "", "wake": wake},
            )
        except ArtifactError as error:
            return await self._refused(task_id, number, error, sender=first, fresh=fresh, row=row)
        if fresh and run.status == RunStatus.QUEUED:
            # the start waits in the queue and has not claimed the parked state yet: the wake stays in the row, so that the sweep delivers it again when the
            # entry is cancelled (the claim of the entry clears it when it begins)
            await self._remember(task_id, sender)
        return await self._noted(
            task_id,
            number,
            CONTINUED,
            sender=first,
            done=done,
            total=total,
            count=wake["count"],
            queued=run.status == RunStatus.QUEUED or None,
        )

    async def _refused(
        self,
        task_id: str,
        number: int,
        error: ArtifactError,
        *,
        sender: int | None,
        fresh: bool,
        row: card_waits.Row,
    ) -> WakeResult:
        """A start that was refused: not now (busy, queued, the emergency stop, another wake first) keeps the wake; the node gone from the published pipeline
        removes the parked state; anything else leaves the card as it is and says why."""
        if await self._not_now(task_id, error):
            if fresh:
                await self._remember(task_id, sender)
                return await self._noted(task_id, number, REMEMBERED, sender=sender)
            return WakeResult(REMEMBERED, number)  # it is in the row already; nothing new to say
        if error.code == "resume_gone":
            async with self._session() as session:
                await card_waits.release(session, task_id)
                await card_waits.take_remembered(session, task_id)
                await session.commit()
        elif not fresh:  # it will not be better next time: do not try again every 30 seconds
            async with self._session() as session:
                await card_waits.take_remembered(session, task_id)
                await session.commit()
        return await self._noted(task_id, number, NOT_WOKEN, sender=sender, detail=error.message)

    async def _start_at(
        self, task_id: str, number: int, place: Mapping[str, str], *, sender: int | None
    ) -> WakeResult:
        """A wake with a named place: an ordinary start of the card there (``retarget=False``). A card that is busy, or a stopped system, keeps the first one."""
        try:
            await self._artifacts.start(
                task_id,
                str(place["pipeline_id"]),
                None if place.get("stage_id") is None else str(place["stage_id"]),
                None if place.get("action_id") is None else str(place["action_id"]),
                StartedBy.SYSTEM,
                retarget=False,
            )
        except ArtifactError as error:
            if await self._not_now(task_id, error):
                async with self._session() as session:
                    await card_waits.remember_place(
                        session, task_id, place=dict(place), sender=sender
                    )
                    await session.commit()
                return await self._noted(task_id, number, REMEMBERED, sender=sender)
            return await self._noted(
                task_id, number, NOT_WOKEN, sender=sender, detail=error.message
            )
        return await self._noted(task_id, number, STARTED, sender=sender)

    async def _start_remembered_place(self, task_id: str, number: int) -> None:
        async with self._session() as session:
            place = await card_waits.take_place(session, task_id)
            await session.commit()
        if place is None:
            return
        sender = place.get("from")
        await self._start_at(
            task_id,
            number,
            {key: value for key, value in place.items() if key != "from"},
            sender=sender if isinstance(sender, int) else None,
        )

    async def _remember(self, task_id: str, sender: int | None) -> None:
        async with self._session() as session:
            await card_waits.remember(session, task_id, sender=sender)
            await session.commit()

    async def _not_now(self, task_id: str, error: ArtifactError) -> bool:
        """Whether a refused start is a refusal for now (the wake is kept) and not for good."""
        return error.status == 409 and (
            error.code in _NOT_NOW_CODES or (error.code is None and await self._busy(task_id))
        )

    async def _busy(self, task_id: str) -> bool:
        """Whether a run of the card is going on, a start is on its way or one waits in the queue. The emergency stop is no run."""
        try:
            self._engine.check_can_start(task_id)
        except ArtifactError as error:
            return error.code != stop_switch.CODE
        return False

    async def _number(self, task_id: str) -> int | None:
        async with self._session() as session:
            task = await session.get(Task, task_id)
        return None if task is None else task.number

    async def _noted(
        self,
        task_id: str,
        number: int,
        outcome: str,
        *,
        sender: int | None,
        detail: str = "",
        record: bool = True,
        **facts: Any,
    ) -> WakeResult:
        """The entry in the history of the woken card, and the result. ``record=False`` writes none (nothing new to say)."""
        if record:
            data: dict[str, Any] = {"outcome": outcome, "from": sender, **facts}
            if detail:
                data["reason"] = detail[:300]
            try:
                async with self._session() as session:
                    entry = await activity.record(
                        session,
                        task_id,
                        card_waits.ACTIVITY_KIND,
                        activity.SYSTEM,
                        {key: value for key, value in data.items() if value is not None},
                    )
                    await session.commit()
                self._bus.publish("activity.created", entry.model_dump(mode="json"))
            except Exception:
                logger.exception("The wake of artifact %s could not be noted", task_id)
        return WakeResult(outcome, number, detail)
