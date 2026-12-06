"""The copies of the queue of executions in the engine's memory (ADR-129, ADR-128, ADR-136): ``QueueMirror`` is the only place that holds them.

It imports nothing of the application, so that it is a leaf the other owners and the admission can use without a cycle: it knows the two states
of an execution that wait as words (:data:`QUEUED`, :data:`WAITING`, the values of ``RunStatus``). The rows of the queue and their notes are in
``engine/queue.py``, which hands this class out too.
"""

from __future__ import annotations

from collections.abc import Mapping

#: The states of an execution that waits in the queue (the values of ``RunStatus``).
QUEUED = "queued"
WAITING = "waiting"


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
        copies = ((self.queued, QUEUED), (self.waiting, WAITING))
        for (copy, state), earlier in zip(copies, before, strict=True):
            now = {task_id: found[task_id][0] for task_id in found if found[task_id][1] == state}
            removed = earlier - copy.keys()
            for task_id in earlier - set(now):
                copy.pop(task_id, None)
            copy.update({task_id: now[task_id] for task_id in now if task_id not in removed})
