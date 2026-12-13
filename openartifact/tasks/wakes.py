"""A child wakes the card above it, and the card that waits for its children goes on (ADR-182).

The node *Wait for children* ends a run and parks its card (``engine/card_waits.py``). What starts the card again, and when, is decided here:

* :meth:`CardWakes.wake_parent` (a child tells its parent that something changed; the Artifact node's operation *Wake the parent* calls it) and
  :meth:`CardWakes.wake` look at the state of the parent and do the one thing the table of ADR-182 section 2.4 says: continue it, count the wake only, remember
  it for a busy card, start it at a named place, or say why it was not woken. A wake is never an exception of the caller: the answer is a :class:`WakeResult`,
  also when the database fails (the wake is then kept as well as it can be).
* :meth:`CardWakes.after_run` is told by the engine that a run is over (``RunEngine.on_run_over``): a run that parked and has a wake remembered is continued,
  a run that ended without parking drops the plain wake, a remembered place is started, and a run that parked the card but did not end done releases it.
* :meth:`CardWakes.sweep` and :meth:`CardWakes.watch` look at the cards that wait, at the start of the application and then every 30 seconds: they deliver what
  is still remembered (a stopped emergency switch, a shutdown, a queue entry that vanished), continue a card that waits for ``all_done`` when every child is done
  (the done lane is the signal, the wake only makes it immediate), and end the waiting of a card whose run did not end done or whose continuation was cancelled.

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

from sqlalchemy import select

from openartifact.activity import recorder as activity
from openartifact.database import SessionOpener
from openartifact.engine import card_waits, stop_switch
from openartifact.engine import queue as run_queue
from openartifact.engine.admission import QUEUED_CODE, SHUTTING_DOWN_CODE
from openartifact.engine.resume import PLACE_GONE_CODE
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

#: The refusals of a start that mean "not now" by their code: the card is queued, the emergency stop is on, the application is shutting down, or another wake
#: continued it first. A 409 without a code is "not now" when the card is being processed (:meth:`CardWakes._not_now`).
_NOT_NOW_CODES = (stop_switch.CODE, QUEUED_CODE, SHUTTING_DOWN_CODE, card_waits.GONE_CODE)
#: The codes of a refusal after which nothing runs, so nobody tells the wake service that the card is free (it looks again itself).
_QUIET_CODES = (stop_switch.CODE, SHUTTING_DOWN_CODE)
#: The refusals for good of a continuation: the waiting point is gone from the published pipeline, or the pipeline, stage or action is not there any more. A new
#: try does not help, so the waiting ends once, with the reason.
_GONE_CODES = ("resume_gone", PLACE_GONE_CODE)

#: Why the waiting of a card ended for a reason of its own (the ``reason`` of the entry ``released`` in its history).
NOT_DONE = "waiting ended: the run that parked the card did not end done"
CANCELLED = "waiting ended: the continuation was cancelled"
NOT_BEGUN = "waiting ended: the continuation could not begin"
#: What the entry says when a card that waits for ``all_done`` goes on without a wake because every child is done.
EVERY_CHILD_DONE = "every child is done"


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


def ended_reason(row: card_waits.Row, status_of: Mapping[str, RunStatus]) -> str | None:
    """Why the waiting of a parked card has ended for a reason of its own, or ``None`` (``status_of``: the statuses of the executions that are known). A card is
    parked only by a run that ended done at the node: when that run did not (it failed or was stopped after it parked the card), nothing is waiting any more. A
    continuation that waited in the queue and was cancelled (or ended without beginning) ends the waiting too: the card is then started by hand."""
    if not row.parked:
        return None
    parked = status_of.get(row.execution_id or "")
    if parked is not None and parked != RunStatus.DONE:
        return NOT_DONE
    queued = status_of.get(row.continuing_id or "")
    if queued == RunStatus.STOPPED:
        return CANCELLED
    if queued == RunStatus.FAILED:
        return NOT_BEGUN
    return None


def _failed(error: Exception) -> str:
    return f"the wake could not be delivered ({type(error).__name__})"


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
        it waits at. Never raises: what went wrong is the answer."""
        try:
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
        except Exception as error:
            logger.exception("The parent of artifact %s could not be read", child_id)
            return WakeResult(NOT_WOKEN, None, _failed(error))
        return await self.wake(parent_id, sender=sender, place=place)

    async def wake(
        self, parent_id: str, *, sender: int | None, place: Mapping[str, str] | None = None
    ) -> WakeResult:
        """Wake the card ``parent_id`` (``sender``: the number of the card that does). The table of ADR-182 section 2.4. Never raises: a failure is logged, the
        wake is kept as well as it can be (the pass delivers it) and the answer says ``not_woken`` with the reason."""
        try:
            result = await self._wake(parent_id, sender=sender, place=place)
        except Exception as error:
            logger.exception("The wake of artifact %s failed", parent_id)
            await self._keep(parent_id, sender, place)
            return WakeResult(NOT_WOKEN, await self._known_number(parent_id), _failed(error))
        if result.outcome in (
            REMEMBERED,
            STILL_WAITING,
        ):  # what a read says of the card changed: a wake is kept for it
            await self._announce(parent_id)
        return result

    async def _wake(
        self, parent_id: str, *, sender: int | None, place: Mapping[str, str] | None
    ) -> WakeResult:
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
            return await self._start_at(parent_id, number, place, sender=sender, fresh=True)
        row = await self._row(parent_id)
        if (
            row is not None
            and row.parked
            and not await self._busy(parent_id)
            and (reason := await self._ended_reason(row))
        ):  # parked by a run that did not end done, or by one whose continuation was cancelled
            await self._end_waiting(parent_id, number, row, reason)
            row = await self._row(parent_id)
        if row is None or not row.parked:
            if await self._busy(
                parent_id
            ):  # a run that may still reach a waiting point: one wake is kept for it
                await self._remember(parent_id, sender)
                return await self._remembered(parent_id, number, sender)
            return await self._noted(parent_id, number, NOT_WAITING, sender=sender)
        return await self._continue(parent_id, number, row, sender=sender, fresh=True)

    # ── the engine says that a run is over ────────────────────────────

    async def after_run(self, task_id: str, execution_id: str) -> None:
        """The end of a run (see :meth:`_after_run`), and then the open pages are told how the card stands when it may have changed: the run parked it, or it
        was a continuation (started by the system, or one that waited in the queue and claimed the parked state when it began)."""
        waits = await self._after_run(task_id, execution_id)
        if waits:
            await self._announce(task_id)

    async def _after_run(self, task_id: str, execution_id: str) -> bool:
        """A run of the card is over (``RunEngine.on_run_over``): end the waiting of a card that this run parked but did not end done, deliver what was
        remembered for it, or drop what it covered. A dry run (or an observed one) is no run of the card: it changes nothing of what is parked or remembered,
        and a wake that came while it ran is delivered by the next pass. ``True`` when what the card shows of its waiting may have changed."""
        async with self._session() as session:
            ended = await session.get(Execution, execution_id)
            if ended is None or ended.dry_run or ended.observed:
                return False
            status = ended.status
            row = await card_waits.read(session, task_id)
            changed = (
                row is not None
                or ended.started_by == StartedBy.SYSTEM
                or ended.queued_at is not None
            )
        if row is None or await self._busy(task_id):
            return changed  # nothing waits or is remembered, or the card runs again: the end of that run looks at it
        number = await self._number(task_id)
        if number is None:
            return False
        if row.parked and row.execution_id == execution_id and status != RunStatus.DONE:
            await self._end_waiting(task_id, number, row, NOT_DONE)
            found = await self._row(task_id)
            if found is None:
                return True
            row = found
        if not row.remembered:
            return True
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
        return True

    # ── what the cards that wait are looked at for ────────────────────

    async def start_up(self) -> None:
        """The pass at the start of the application: no run goes on, so a plain wake that no parked card holds is a leftover of a run whose end was not seen,
        and it would pass a waiting node it was never meant for: it is dropped (not the wake of a card that has a start that survived the restart)."""
        async with self._session() as session:
            await card_waits.drop_unparked_plain(session)
            await session.commit()

    async def sweep(self) -> int:
        """Look at the cards that hold something now and do what can be done: deliver a wake that is remembered, end the waiting of a card whose run did not end
        done or whose continuation was cancelled, and continue a card whose children are all done, in both settings of *Go on* (the done lane is the signal: the
        arrival rule of the node passes in both, and a last child that was moved by hand or whose wake was cut off would leave the card waiting for ever). A card at
        ``every_wake`` with children that are still open goes on only by a wake. One query for the rows, one for the executions they name and one for the
        progress of the cards that wait; nothing more when no card waits. Returns how many cards were looked at."""
        async with self._session() as session:
            held = await card_waits.due(session)
            parked = await card_waits.all_parked(session)
            seen = set(held)
            ids = list(held)
            if parked:
                known = await self._statuses(session, parked)
                quiet = [r.task_id for r in parked if r.task_id not in seen]
                found = await card_rules.progress(session, [r.task_id for r in parked])
                for row in parked:
                    every = found.get(row.task_id)
                    if row.task_id in quiet and (
                        ended_reason(row, known)
                        or (every is not None and every.total > 0 and every.done == every.total)
                    ):
                        ids.append(row.task_id)
        for task_id in ids:
            try:
                await self._deliver(task_id)
            except Exception:
                logger.exception("The card %s that waits could not be looked at", task_id)
        return len(ids)

    async def watch(self, interval: float = run_queue.CHECK_SECONDS) -> None:
        """The pass at the start of the application and then every ``interval`` seconds, until it is cancelled; a failed pass is logged and the loop goes on
        (the start-up pass is made again until it has succeeded)."""
        started = False
        while True:
            try:
                if not started:
                    await self.start_up()
                    started = True
                await self.sweep()
            except Exception:
                logger.exception("The wakes could not be looked at")
            await asyncio.sleep(interval)

    async def _deliver(self, task_id: str) -> None:
        row = await self._row(task_id)
        if row is None or await self._busy(task_id):
            return
        number = await self._number(task_id)
        if number is None:
            return
        if row.parked and (reason := await self._ended_reason(row)):
            await self._end_waiting(task_id, number, row, reason)
            found = await self._row(task_id)
            if found is None:
                return
            row = found
        if row.parked and (
            row.wake_count > 0
            or row.mode == card_waits.ALL_DONE
            or await self._every_child_done(task_id)
        ):
            await self._continue(task_id, number, row, sender=None, fresh=False)
        if row.wake_place is not None:
            await self._start_remembered_place(task_id, number)
        await self._announce(task_id)

    # ── the pieces ────────────────────────────────────────────────────

    async def _every_child_done(self, task_id: str) -> bool:
        """Whether the card has children and every one of them is done (the progress by the rules of the lanes)."""
        done, total = await self._progress(task_id)
        return total > 0 and done == total

    async def _continue(
        self, task_id: str, number: int, row: card_waits.Row, *, sender: int | None, fresh: bool
    ) -> WakeResult:
        """Continue the parked card, if it is time. ``fresh``: the wake is new (it is remembered when it cannot be delivered now); otherwise it is already
        remembered in the row (the pass after a run, the sweep) or there is none (every child is done) and a refusal leaves the row as it is."""
        done, total = await self._progress(task_id)
        by_children = not fresh and row.wake_count == 0  # no wake: the children are all done
        if (row.mode == card_waits.ALL_DONE or by_children) and not (total > 0 and done == total):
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
            "count": row.wake_count + (1 if fresh else 0),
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
        if run.status == RunStatus.QUEUED and run.execution_id and row.execution_id:
            # the start waits in the queue and has not claimed the parked state yet: the row says that a continuation is on its way, so that one that is
            # cancelled ends the waiting (the claim of the entry, when it begins, removes the parked state with this mark)
            async with self._session() as session:
                await card_waits.mark_continuing(
                    session, task_id, parked_by=row.execution_id, queued=run.execution_id
                )
                await session.commit()
        return await self._noted(
            task_id,
            number,
            CONTINUED,
            sender=first,
            detail=EVERY_CHILD_DONE if by_children else "",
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
        """A start that was refused: not now (busy, queued, the emergency stop, a shutdown, another wake first) keeps the wake; for good (the node gone from the
        published pipeline, or the pipeline, stage or action gone) ends the waiting once and says why, so that the pass does not try again every 30 seconds;
        anything else leaves the card as it is and says why."""
        if await self._not_now(task_id, error):
            if fresh:
                await self._remember(task_id, sender)
                return await self._remembered(
                    task_id, number, sender, stopped=error.code in _QUIET_CODES
                )
            return WakeResult(REMEMBERED, number)  # it is in the row already; nothing new to say
        gone = error.code in _GONE_CODES
        if gone:
            async with self._session() as session:
                await card_waits.release(session, task_id)
                await card_waits.take_remembered(session, task_id)
                await session.commit()
        elif not fresh:  # it will not be better next time: do not try again every 30 seconds
            async with self._session() as session:
                await card_waits.take_remembered(session, task_id)
                await session.commit()
        speak = fresh or row.wake_count > 0 or gone
        return await self._noted(
            task_id, number, NOT_WOKEN, sender=sender, detail=error.message, record=speak
        )

    async def _remembered(
        self, task_id: str, number: int, sender: int | None, *, stopped: bool = False
    ) -> WakeResult:
        """A wake was just written into the row of a card that was busy (or could not be started now). The run that made it busy may have ended while it was
        written, and its end looked at the row before: if the card is free now (and the cause is not a stop or a shutdown) the wake is delivered at once and
        not at the pass 30 seconds later."""
        if stopped or await self._busy(task_id):
            return await self._noted(task_id, number, REMEMBERED, sender=sender)
        row = await self._row(task_id)
        if row is not None and row.parked and not await self._ended_reason(row):
            result = await self._continue(task_id, number, row, sender=sender, fresh=False)
            if result.outcome != REMEMBERED:
                return result
            return await self._noted(task_id, number, REMEMBERED, sender=sender)
        if row is not None and row.parked:  # it was parked by a run that did not end done
            await self._end_waiting(task_id, number, row, NOT_DONE)
        async with self._session() as session:
            await card_waits.drop_plain(session, task_id)
            await session.commit()
        return await self._noted(task_id, number, NOT_WAITING, sender=sender)

    async def _start_at(
        self,
        task_id: str,
        number: int,
        place: Mapping[str, str],
        *,
        sender: int | None,
        fresh: bool,
    ) -> WakeResult:
        """A wake with a named place: an ordinary start of the card there (``retarget=False``). A card that is busy, or a stopped system, keeps the first one;
        ``fresh=False`` is the delivery of a place that was kept: it is kept again without a new entry in the history."""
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
                if not fresh:
                    return WakeResult(REMEMBERED, number)
                if error.code not in _QUIET_CODES and not await self._busy(task_id):
                    delivered = await self._start_remembered_place(
                        task_id, number
                    )  # the run that made it busy ended while the place was written
                    if delivered is not None and delivered.outcome != REMEMBERED:
                        return delivered
                return await self._noted(task_id, number, REMEMBERED, sender=sender)
            return await self._noted(
                task_id, number, NOT_WOKEN, sender=sender, detail=error.message
            )
        return await self._noted(task_id, number, STARTED, sender=sender)

    async def _start_remembered_place(self, task_id: str, number: int) -> WakeResult | None:
        """Start the place that was remembered for the card; what it did, or ``None`` when no place is remembered. Whatever goes wrong other than a refusal
        of the start, the place is kept again before the error goes on, so that it is not lost."""
        async with self._session() as session:
            place = await card_waits.take_place(session, task_id)
            await session.commit()
        if place is None:
            return None
        sender = place.get("from")
        where = {key: value for key, value in place.items() if key != "from"}
        from_card = sender if isinstance(sender, int) else None
        try:
            return await self._start_at(task_id, number, where, sender=from_card, fresh=False)
        except Exception:
            await self._keep(task_id, from_card, where)
            raise

    async def _keep(
        self, task_id: str, sender: int | None, place: Mapping[str, str] | None
    ) -> None:
        """Remember a wake (a plain one, or the place) as well as it can be done, when the wake itself could not be: the pass delivers it. Never raises."""
        try:
            async with self._session() as session:
                if place is None:
                    await card_waits.remember(session, task_id, sender=sender)
                else:
                    await card_waits.remember_place(
                        session, task_id, place=dict(place), sender=sender
                    )
                await session.commit()
        except Exception:
            logger.exception("The wake for artifact %s could not be kept", task_id)

    async def _end_waiting(
        self, task_id: str, number: int, row: card_waits.Row, reason: str
    ) -> None:
        """The waiting of the card ends for ``reason``: the parked state and the plain wakes go, an entry in its history says why."""
        if row.execution_id is None:
            return
        async with self._session() as session:
            ended = await card_waits.end_waiting(session, task_id, parked_by=row.execution_id)
            await session.commit()
        if ended:
            await self._noted(task_id, number, card_waits.RELEASED, sender=None, detail=reason)

    async def _ended_reason(self, row: card_waits.Row) -> str | None:
        async with self._session() as session:
            known = await self._statuses(session, [row])
        return ended_reason(row, known)

    @staticmethod
    async def _statuses(session: Any, rows: list[card_waits.Row]) -> dict[str, RunStatus]:
        """The statuses of the executions the rows name (the one that parked the card and the one that continues it): one query."""
        ids = {i for r in rows for i in (r.execution_id, r.continuing_id) if i}
        if not ids:
            return {}
        found = await session.execute(
            select(Execution.id, Execution.status).where(Execution.id.in_(ids))
        )
        return {i: RunStatus(status) for i, status in found.all()}

    async def _announce(self, task_id: str) -> None:
        """Tell the open pages how the card stands now (the chip and the line of the card window follow); never raises."""
        try:
            await self._artifacts.announce(task_id)
        except Exception:
            logger.warning("The card %s could not be announced", task_id, exc_info=True)

    async def _row(self, task_id: str) -> card_waits.Row | None:
        async with self._session() as session:
            return await card_waits.read(session, task_id)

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

    async def _known_number(self, task_id: str) -> int | None:
        """The number of the card, or ``None`` when it cannot be read (the answer of a wake that failed names the card when it can)."""
        try:
            return await self._number(task_id)
        except Exception:
            return None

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
