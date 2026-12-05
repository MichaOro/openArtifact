"""The places of the run engine: the starts on their way, the running jobs, the jobs that wait inside a called pipeline, the cards being
stopped, the operator's cap and the user's limit. No database and no engine.

Everything here is synchronous. The engine runs in one event loop, and a start is safe against a second start of the same card because
the check of these values and the registration that follows it have no ``await`` between them, not because of a lock.
"""

from __future__ import annotations

import asyncio
import enum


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
    process only. The engine calls the operations below; the containers are
    the same objects that the engine's old private names return.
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
        #: The cards being stopped at which a wake-up stopped: their stop asks for a wake-up when it is over.
        self.held_back: set[str] = set()

    def begin_start(self, task_id: str) -> None:
        """Mark the card as having a start on its way. The engine calls it with no ``await`` after the check that let the start through, and
        the mark stays across the awaits of the start until :meth:`end_start`: that is what keeps a second start of the card out."""
        self.starting.add(task_id)

    def end_start(self, task_id: str) -> None:
        """The start of the card is over (it has its job, it was queued or it failed): the mark goes."""
        self.starting.discard(task_id)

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

    def anything_runs(self) -> bool:
        """Whether a start is on its way or a job is registered (the shutdown goes on while this holds)."""
        return bool(self.jobs or self.starting)

    def job_ids(self) -> set[str]:
        """The cards that have a job now, as a copy: a later change of the registry does not reach it."""
        return set(self.jobs)

    def jobs_snapshot(self) -> dict[str, asyncio.Task[None]]:
        """The registered jobs now, as a copy: a later change of the registry does not reach it, a change of the copy does not reach the
        registry."""
        return dict(self.jobs)

    def forget_job(self, task_id: str, job: asyncio.Task[None]) -> bool:
        """Take the card's entry out of the registry if it still is ``job`` (a run that replaced the job keeps its entry). Whether it did."""
        if self.jobs.get(task_id) is job:
            del self.jobs[task_id]
            return True
        return False

    def set_parallel_limit(self, limit: int | None) -> None:
        """Remember the user's limit of executions at the same time (``None``: none). A start that is on its way is not touched, and nothing
        is woken here: the engine does that."""
        self.parallel_limit = limit

    def has_room(self) -> bool:
        """Whether one more execution fits under the operator's cap and the user's limit. A run that waits inside a called pipeline keeps
        its job alive, but does not count; once a stop took that job out of the registry, its entry does not count either (it goes in the
        job's own finally, after the cancel, and until then the registry has one job fewer already)."""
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
        """A stop takes the card's job out of the registry, and notes that it took it (one step: no await in between)."""
        job = self.jobs.pop(task_id, None)
        if job is not None:
            self.taken.add(task_id)
        return job

    def took_job(self, task_id: str) -> bool:
        """Whether a stop took the card's job: then the stop applies the end action, not the job."""
        return task_id in self.taken

    def end_stop(self, task_id: str) -> bool:
        """The stop of the card is over: its marks go. Whether a wake-up stopped at the card meanwhile."""
        self.stopping.discard(task_id)
        self.taken.discard(task_id)
        if task_id in self.held_back:
            self.held_back.discard(task_id)
            return True
        return False

    def release_own(self, task_id: str) -> None:
        """Forget the card's job if the task that calls this is that job (a run that replaced it keeps its entry)."""
        if self.jobs.get(task_id) is asyncio.current_task():
            del self.jobs[task_id]
