"""The wake-ups of the queue of executions (ADR-129, ADR-128): a wake-up reads the queue from the database into the copies in memory, makes
the notes say their places and begins what waits, oldest first, as far as places are free.

The waker holds the lock that lets one wake-up at a time work on the queue, and the wake-ups that were asked for without waiting for them.
Whether the application is shutting down is not its own: it reads and sets the :class:`~openartifact.engine.state.EngineState`. None of it
mirrors the database. It asks :class:`~openartifact.engine.admission.Admission` and the
four owners it holds. What it needs of the engine (a session, publishing the places, beginning a queued start, letting a waiting run go on,
the wake-up nobody waits for) it gets as callables that look the engine's attribute up when they are called, so that what is put on the engine
later is what runs. A place is never given twice because the check of the room and the registration of the start have no ``await`` between
them; the lock does not provide that.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.engine import queue as run_queue
from openartifact.engine.admission import Admission
from openartifact.engine.state import EngineState
from openartifact.models import RunStatus


class Waker:
    """Wakes the queue: one wake-up at a time, and none is asked for once the application is shutting down."""

    def __init__(
        self,
        admission: Admission,
        *,
        open_session: Callable[[], AsyncSession],
        publish_places: Callable[[], Awaitable[None]],
        start_entry: Callable[[run_queue.Entry], Awaitable[str]],
        wake_waiting: Callable[[run_queue.Entry], Awaitable[str]],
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
        async with self.lock:
            await self.sync_queued()
            await self._publish_places()
            while not self.admission.stop_gate.active:
                if self.state.closing:
                    break  # the application shut down while this wake-up was working: what waits stays in the queue
                async with self._open_session() as session:
                    entry = await run_queue.head(session)
                if entry is None:
                    break
                waiting = entry.state == RunStatus.WAITING
                if not (waiting and entry.parked) and not self.admission.has_room():
                    break  # a run that waits inside a called pipeline still has its job, the others need a place for one
                if not (waiting and entry.parked) and self.admission.slots.busy(entry.task_id):
                    break  # a run that has just waited: its job is ending (it wakes the queue when it is gone), never start one card twice
                if self.admission.slots.being_stopped(entry.task_id):
                    self.admission.slots.held_back.add(entry.task_id)
                    break  # not begun while its stop is on its way, and nobody goes before it: the stop wakes the queue when it is over
                self.admission.slots.starting.add(entry.task_id)
                try:
                    outcome = await (
                        self._wake_waiting(entry) if waiting else self._start_entry(entry)
                    )
                finally:
                    self.admission.slots.starting.discard(entry.task_id)
                if outcome in ("kept", "blocked"):
                    break  # first in first out: nobody goes before the entry that cannot go on
                if outcome == "started":
                    started += 1
        return started

    async def sync_queued(self) -> None:
        """Read the queue from the database into the copy in memory (what is gone from the database goes; what was added meanwhile stays; what
        was removed meanwhile is not written back). A run that waits and still has its job is not noted: its wait may be written just now, and
        its row is not committed yet."""
        queued, waiting = self.admission.queue_mirror.keys()
        jobs = self.admission.slots.jobs
        before = (queued, frozenset(task_id for task_id in waiting if task_id not in jobs))
        async with self._open_session() as session:
            found = await run_queue.states(session)
        self.admission.queue_mirror.reconcile(before, found)

    async def close(self) -> None:
        """The application shuts down: no more wake-ups are asked for, and those on their way are cancelled and waited for."""
        self.state.closing = True
        wakes = list(self.wakes)
        for wake in wakes:
            wake.cancel()
        await asyncio.gather(*wakes, return_exceptions=True)
