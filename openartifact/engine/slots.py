"""The places of the run engine: the starts on their way, the running jobs, the jobs that wait inside a called pipeline, the cards being
stopped, the operator's cap and the user's limit. No database and no engine.

Everything here is synchronous. The engine runs in one event loop, and a start is safe against a second start of the same card because
the check of these values and the registration that follows it have no ``await`` between them, not because of a lock.
"""

from __future__ import annotations

import asyncio
import enum


def _keep_as_tail(tails: set[asyncio.Task[None]], job: asyncio.Task[None]) -> None:
    """A job that leaves the registry while it still runs is kept in ``tails`` until it ends (a done callback takes it out)."""
    if asyncio.isfuture(job) and not job.done():
        tails.add(job)
        job.add_done_callback(tails.discard)


class StopRefusal(enum.Enum):
    """Why a stop of a card is not let through (see :meth:`RunSlots.begin_stop`)."""

    #: The card has a start on its way.
    STARTING = "starting"
    #: Another stop of the card is on its way.
    STOPPING = "stopping"
    #: The caller is the card's own job (it would cancel and await itself).
    OWN_JOB = "own_job"


class RunSlots:
    """The registry of what runs in this process, and the only place that holds it.

    Only :attr:`parallel_limit` mirrors the database (the operator's personal setting ``max_parallel_executions``); the rest lives in the
    process only. The engine calls the operations below and writes none of the
    containers itself.
    """

    def __init__(self, max_runs: int) -> None:
        #: The operator's cap of executions at the same time (``max_concurrent_runs``).
        self.max_runs = max_runs
        #: The user's limit of executions at the same time (ADR-100), as this process last saw it; ``None``: no limit of the user.
        self.parallel_limit: int | None = None
        #: The cards whose start is between its check and the registration of its job, or whose queue entry a wake-up is working on.
        self.starting: set[str] = set()
        #: The running jobs, by task id.
        self.jobs: dict[str, asyncio.Task[None]] = {}
        #: The tasks that left :attr:`jobs` while they still run: the end of their run is saved and its card is free, but the last steps (close
        #: the monitor, remove the files, apply the end action) are not done. They take no place (:meth:`has_room` does not count them) and a
        #: new start of their card is let through; the shutdown waits for them and does not cancel them. A done callback removes a task.
        self.tails: set[asyncio.Task[None]] = set()
        #: The jobs whose run has saved its end, while they are still registered (a paused run keeps its job until its last steps): the
        #: shutdown does not cancel them, it waits for them like for the tails. A done callback removes a job.
        self.saved: set[asyncio.Task[None]] = set()
        #: The runs that wait inside a called pipeline (the job stays, it cannot be started again there), by execution id: the wake-up lets
        #: them go.
        self.parked: dict[str, asyncio.Future[None]] = {}
        #: The card of each parked run, by execution id (written with :attr:`parked`): it tells which parked entries belong to a card whose job
        #: a stop took.
        self.parked_cards: dict[str, str] = {}
        #: The cards whose run is being stopped by hand: such a card is not begun until its stop is over (a wake-up stops at it and a start
        #: is refused).
        self.stopping: set[str] = set()
        #: The cards whose job the stop took (popped from :attr:`jobs` and cancelled): that job leaves its end action to the stop.
        self.taken: set[str] = set()
        #: The job each of those stops took, by card: an earlier run of the card may still be finishing its last steps, and the stop of the
        #: new run did not take that one.
        self._taken_jobs: dict[str, asyncio.Task[None]] = {}
        #: The cards being stopped at which a wake-up stopped: their stop asks for a wake-up when it is over.
        self.held_back: set[str] = set()

    def begin_start(self, task_id: str) -> None:
        """Mark the card as having a start on its way. The engine calls it with no ``await`` after the check that let the start through, and
        the mark stays across the awaits of the start until :meth:`end_start`: that is what keeps a second start of the card out."""
        self.starting.add(task_id)

    def end_start(self, task_id: str) -> None:
        """The start of the card is over (it has its job, it was queued or it failed): the mark goes."""
        self.starting.discard(task_id)

    def park(self, execution_id: str, task_id: str, future: asyncio.Future[None]) -> None:
        """The run waits inside a called pipeline: its job stays, it does not count, and the wake-up lets it go on by completing ``future``. The
        card is kept with it, so that a stop that takes the card's job is known to have taken this one."""
        self.parked[execution_id] = future
        self.parked_cards[execution_id] = task_id

    def unpark(self, execution_id: str) -> None:
        """The parked job goes on (or was cancelled): it counts again. An execution that is not parked is left alone."""
        self.parked.pop(execution_id, None)
        self.parked_cards.pop(execution_id, None)

    def hold_back(self, task_id: str) -> None:
        """A wake-up stopped at the card because its stop is on its way: its stop asks for the next wake-up when it is over (:meth:`end_stop`)."""
        self.held_back.add(task_id)

    def release_hold(self, task_id: str) -> bool:
        """Forget that a wake-up stopped at the card. Whether one did."""
        if task_id in self.held_back:
            self.held_back.discard(task_id)
            return True
        return False

    def has_job(self, task_id: str) -> bool:
        """Whether the card has a registered job."""
        return task_id in self.jobs

    def register_job(self, task_id: str, job: asyncio.Task[None]) -> None:
        """Register the job of the card (the engine makes the task: this owner never does). A job that is already registered under the id is
        replaced, as an assignment does."""
        self.jobs[task_id] = job

    def parked_future(self, execution_id: str) -> asyncio.Future[None] | None:
        """The future a parked run waits on, or ``None`` when the execution is not parked. The caller reads it where it needs the value to stay
        the one it saw, before its own awaits."""
        return self.parked.get(execution_id)

    def begin_stop(self, task_id: str) -> StopRefusal | None:
        """Check whether a stop of the card is let through and, if it is, mark the card as being stopped: one step, so no ``await`` can come
        between the checks and the mark. The checks are made in this order: a start on its way, a stop on its way, the caller being the
        card's own job (read here, with ``asyncio.current_task()``). The first that applies is returned and nothing is marked then; ``None``:
        the card is marked and the stop goes on (the engine raises the errors; this owner raises none)."""
        if task_id in self.starting:
            return StopRefusal.STARTING
        if self.being_stopped(task_id):
            return StopRefusal.STOPPING
        if self.jobs.get(task_id) is asyncio.current_task():
            return StopRefusal.OWN_JOB
        self.stopping.add(task_id)
        return None

    def any_starting(self) -> bool:
        """Whether a start is on its way. Read again at each turn of a loop that waits for the starts: the answer is of this moment."""
        return bool(self.starting)

    def starting_count(self) -> int:
        """How many starts are on their way now."""
        return len(self.starting)

    def anything_runs(self) -> bool:
        """Whether a start is on its way, a job is registered or a task is still finishing (the shutdown goes on while this holds)."""
        return bool(self.jobs or self.starting or any(not task.done() for task in self.tails))

    def job_ids(self) -> set[str]:
        """The cards that have a job now, as a copy: a later change of the registry does not reach it."""
        return set(self.jobs)

    def jobs_snapshot(self) -> dict[str, asyncio.Task[None]]:
        """The registered jobs now, as a copy: a later change of the registry does not reach it, a change of the copy does not reach the
        registry."""
        return dict(self.jobs)

    def tails_snapshot(self) -> set[asyncio.Task[None]]:
        """The tasks that are still finishing now, as a copy."""
        return {task for task in self.tails if not task.done()}

    def mark_end_saved(self, task_id: str) -> None:
        """The end of the run is saved (the commit that closes it has returned): the shutdown must not cancel its job any more, wherever the job
        is registered. Only the card's own job marks itself; the engine calls this with no ``await`` after the commit, so a cancel that
        arrives inside the commit leaves the job unmarked, which is the safe direction (its end action is forgotten, never applied for an end
        nobody saw)."""
        job, current = self.jobs.get(task_id), asyncio.current_task()
        if current is not None and job is current:
            self.saved.add(job)
            job.add_done_callback(self.saved.discard)

    def end_is_saved(self, job: asyncio.Task[None]) -> bool:
        """Whether the job marked its run's end as saved."""
        return job in self.saved

    def forget_job(self, task_id: str, job: asyncio.Task[None]) -> bool:
        """Take the card's entry out of the registry if it still is ``job`` (a run that replaced the job keeps its entry). Whether it did. A job
        that still runs goes to ``tails`` in the same step."""
        if self.jobs.get(task_id) is job:
            del self.jobs[task_id]
            _keep_as_tail(self.tails, job)
            return True
        return False

    def set_parallel_limit(self, limit: int | None) -> None:
        """Remember the user's limit of executions at the same time (``None``: none). A start that is on its way is not touched, and nothing
        is woken here: the engine does that."""
        self.parallel_limit = limit

    def has_room(self) -> bool:
        """Whether one more execution fits under the operator's cap and the user's limit. A run that waits inside a called pipeline keeps
        its job alive, but does not count; once a stop took that job out of the registry, its entry does not count either (it goes in the
        job's own finally, after the cancel, and until then the registry has one job fewer already). A task that only finishes (``tails``: its end is
        saved, the registry no longer holds it) takes no place."""
        parked = sum(
            1
            for execution_id in self.parked
            if self.parked_cards.get(execution_id) not in self.taken
        )
        active = len(self.starting) + len(self.jobs) - parked
        limit = self.parallel_limit
        return active < self.max_runs and (limit is None or active < limit)

    def busy(self, task_id: str) -> bool:
        """Whether the card has a start on its way or a job."""
        return task_id in self.starting or task_id in self.jobs

    def being_stopped(self, task_id: str) -> bool:
        """Whether the card is being stopped: it is not begun until the stop is over."""
        return task_id in self.stopping

    def take_job(self, task_id: str) -> asyncio.Task[None] | None:
        """A stop takes the card's job out of the registry, and notes that it took it (one step: no await in between). The job, which the stop
        cancels and awaits, goes to ``tails`` while it ends."""
        job = self.jobs.pop(task_id, None)
        if job is not None:
            self.taken.add(task_id)
            self._taken_jobs[task_id] = job
            _keep_as_tail(self.tails, job)
        return job

    def took_job(self, task_id: str, job: asyncio.Task[None] | None = None) -> bool:
        """Whether a stop took the card's job: then the stop applies the end action, not the job. With ``job`` (the task that asks): whether
        the stop took that very job, not the job of a later run of the card."""
        if task_id not in self.taken:
            return False
        return job is None or self._taken_jobs.get(task_id) is job

    def end_stop(self, task_id: str) -> bool:
        """The stop of the card is over: its marks go. Whether a wake-up stopped at the card meanwhile."""
        self.stopping.discard(task_id)
        self.taken.discard(task_id)
        self._taken_jobs.pop(task_id, None)
        return self.release_hold(task_id)

    def release_own(self, task_id: str) -> None:
        """Forget the card's job if the task that calls this is that job (a run that replaced it keeps its entry). The task goes on, so it moves
        to ``tails`` in the same step: the card is free, the last steps of the old run are not over."""
        job, current = self.jobs.get(task_id), asyncio.current_task()
        if current is not None and job is current:
            del self.jobs[task_id]
            _keep_as_tail(self.tails, job)
