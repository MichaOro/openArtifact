"""The wake-ups of the queue of executions (ADR-129, ADR-128): a wake-up reads the queue from the database into the copies in memory, makes
the notes say their places and begins what waits, oldest first, as far as places are free.

The waker holds the lock that lets one wake-up at a time work on the queue, and the wake-ups that were asked for without waiting for them.
Whether the application is shutting down is not its own: it reads and sets the :class:`~openartifact.engine.state.EngineState`. None of it
mirrors the database. It asks :class:`~openartifact.engine.admission.Admission` and reaches none of the four owners it holds: the check and
the mark of a start from the queue are one synchronous operation of the admission. What it needs of the engine (a session, publishing the places, beginning a queued start, letting a waiting run go on,
the wake-up nobody waits for) it gets as callables that look the engine's attribute up when they are called, so that what is put on the engine
later is what runs. A place is never given twice because the check of the room and the registration of the start have no ``await`` between
them; the lock does not provide that.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Coroutine
from enum import StrEnum
from typing import Any, assert_never

from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.engine import queue as run_queue
from openartifact.engine.admission import Admission
from openartifact.engine.state import EngineState
from openartifact.models import RunStatus

logger = logging.getLogger(__name__)


class WakeOutcome(StrEnum):
    """What the start of one entry of the queue came to; the wake loop handles each member (mypy reports one that it does not)."""

    #: The run began.
    STARTED = "started"
    #: The entry is over without a run beginning (cancelled meanwhile, or ended as failed with its reason): the next one goes.
    GONE = "gone"
    #: The entry stays where it is (the emergency stop came on, or the database did not answer): nobody goes before it.
    KEPT = "kept"
    #: The quota has no room for it: nobody goes before it.
    BLOCKED = "blocked"


async def _remove_orphan(open_session: Callable[[], AsyncSession], entry: run_queue.Entry) -> bool:
    """The row of an execution that is neither queued nor waiting stops every entry behind it: it is removed (the row only, the execution
    has ended already), and what was removed is said once. ``False`` when the row stays: the execution is alive after all, or the database
    refused; the wake-up then ends at the entry and says why."""
    try:
        async with open_session() as session:
            removed = await run_queue.drop_orphan(session, entry.execution_id)
    except Exception:
        logger.exception(
            "The queue entry %s of artifact %s (execution %s, status %s) is a row of an execution that is neither queued nor waiting, and "
            "removing it failed. The entry is not removed: it blocks the queue behind it (first in, first out) until it is removed.",
            entry.seq,
            entry.task_id,
            entry.execution_id,
            entry.state,
        )
        return False
    if not removed:
        logger.error(
            "The queue entry %s of artifact %s (execution %s, status %s) was found gone by its start, but its row is still there: "
            "the execution is neither queued nor waiting. The entry is not removed: it blocks the queue behind it (first in, "
            "first out) until somebody removes it.",
            entry.seq,
            entry.task_id,
            entry.execution_id,
            entry.state,
        )
        return False
    logger.warning(
        "The queue entry %s of artifact %s (execution %s) was removed: its execution is %s, neither queued nor waiting, so it could "
        "not start and would have blocked the queue behind it.",
        entry.seq,
        entry.task_id,
        entry.execution_id,
        entry.state,
    )
    return True


class Waker:
    """Wakes the queue: one wake-up at a time, and none is asked for once the application is shutting down."""

    def __init__(
        self,
        admission: Admission,
        *,
        open_session: Callable[[], AsyncSession],
        publish_places: Callable[[], Awaitable[None]],
        start_entry: Callable[[run_queue.Entry], Awaitable[WakeOutcome]],
        wake_waiting: Callable[[run_queue.Entry], Awaitable[WakeOutcome]],
        quiet_wake: Callable[[], Coroutine[Any, Any, None]],
        state: EngineState | None = None,
    ) -> None:
        self.admission = admission
        self._open_session = open_session
        self._publish_places = publish_places
        self._start_entry = start_entry
        self._wake_waiting = wake_waiting
        self._quiet_wake = quiet_wake
        #: One wake-up at a time takes a place for a queued start; the check of the room and the registration of the start are one step.
        self.lock = asyncio.Lock()
        #: Whether the application is shutting down is read from here and set by :meth:`close`: no more wake-ups are asked for and none
        #: begins anything (the runs that are cancelled then must not start what waits). The engine reads the same object.
        self.state = state if state is not None else EngineState()
        #: The wake-ups that were asked for without waiting for them (kept so they are not collected before they ran).
        self.wakes: set[asyncio.Task[Any]] = set()

    def wake_soon(self) -> None:
        """Ask for a wake-up without waiting for it; nothing happens while closing or without a running loop."""
        if self.state.closing:
            return
        try:
            task = asyncio.get_running_loop().create_task(self._quiet_wake())
        except RuntimeError:
            return
        self.wakes.add(task)
        task.add_done_callback(self.wakes.discard)

    async def wake(self) -> int:
        """Start what waits as far as places are free, oldest first; returns how many began. Once the application is shutting down
        nothing more begins: a wake-up that is asked for after :meth:`close` returns 0, and one that is working stops at its next turn."""
        started = 0
        if self.state.closing:
            return started
        gone: set[str] = set()
        async with self.lock:
            await self.sync_queued()
            await self._publish_places()
            while not self.admission.stopped():
                if self.state.closing:
                    break  # the application shut down while this wake-up was working: what waits stays in the queue
                async with self._open_session() as session:
                    entry = await run_queue.head(session)
                if entry is None:
                    break
                if entry.execution_id in gone:
                    # its row is still there (the start was rolled back): it is not tried again while this wake-up holds the lock
                    if await _remove_orphan(self._open_session, entry):
                        await self._publish_places()  # the places of the entries behind it moved up
                        continue
                    break
                waiting = entry.state == RunStatus.WAITING
                if self.admission.try_begin_queued(entry) is not None:
                    break  # no place, the card has a start or a job, or its stop is on its way: nobody goes before the entry
                try:
                    outcome = await (
                        self._wake_waiting(entry) if waiting else self._start_entry(entry)
                    )
                finally:
                    self.admission.end_start(entry.task_id)
                match outcome:
                    case WakeOutcome.KEPT | WakeOutcome.BLOCKED:
                        break  # first in first out: nobody goes before the entry that cannot go on
                    case WakeOutcome.STARTED:
                        started += 1
                    case WakeOutcome.GONE:
                        gone.add(entry.execution_id)
                    case _:
                        assert_never(outcome)
        return started

    async def sync_queued(self) -> None:
        """Read the queue from the database into the copy in memory (what is gone from the database goes; what was added meanwhile stays; what
        was removed meanwhile is not written back). A run that waits and still has its job is not noted: its wait may be written just now, and
        its row is not committed yet."""
        before = self.admission.queue_snapshot()
        async with self._open_session() as session:
            found = await run_queue.states(session)
        self.admission.reconcile_queue(before, found)

    async def close(self) -> None:
        """The application shuts down: no more wake-ups are asked for, and those on their way are cancelled and waited for."""
        self.state.closing = True
        wakes = list(self.wakes)
        for wake in wakes:
            wake.cancel()
        await asyncio.gather(*wakes, return_exceptions=True)
