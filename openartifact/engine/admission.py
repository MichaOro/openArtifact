"""The admission of the run engine: the decisions that read the emergency stop, the weighted quota, the places and the copies of the queue
together. Who may start, whether a start must queue, and whether the next action of a run gets its place in the weighted quota or waits.

It holds no state of its own: it holds the four owners (:class:`~openartifact.engine.stop_switch.StopGate`,
:class:`~openartifact.engine.quota.QuotaGate`, :class:`~openartifact.engine.slots.RunSlots`, :class:`~openartifact.engine.queue.QueueMirror`),
which do not know each other. Everything here is synchronous. The engine runs in one event loop, and a place is never given twice because a
decision and the registration that follows it have no ``await`` between them, not because of a lock. The wake-ups are in
:class:`~openartifact.engine.waker.Waker`, which holds the admission.
"""

from __future__ import annotations

import asyncio
import enum
from collections.abc import Mapping
from typing import Any

from openartifact.engine import queue as run_queue
from openartifact.engine import stop_switch
from openartifact.engine.quota import QuotaGate
from openartifact.engine.slots import RunSlots
from openartifact.exceptions import ArtifactError
from openartifact.models import NodeKind, RunStatus

#: The ``code`` of the 409 a start of a card that waits in the queue gets (ADR-129), like a card that is being processed.
QUEUED_CODE = "queued"
#: The ``code`` of the 409 a start gets while the application is shutting down: not a refusal for good (the wake service keeps its wake, ADR-182).
SHUTTING_DOWN_CODE = "shutting_down"


class StartRefusal(enum.Enum):
    """Why a start through the API does not begin now (see :meth:`Admission.try_begin_start`)."""

    #: The emergency stop is on.
    STOPPED = "stopped"
    #: The card has a start on its way, a job, a stop on its way, or a run that waits mid-pipeline for its next action (ADR-128).
    PROCESSING = "processing"
    #: The card waits in the queue or its start is being written into it.
    QUEUED = "queued"
    #: Not an error: the start must wait (others wait, or no place is free). It is not refused but queued, and the card is marked as being
    #: queued until the engine has written the start into the queue (``QueueMirror.end_queuing``).
    MUST_QUEUE = "must_queue"


class WakeHold(enum.Enum):
    """Why the head of the queue is not begun now (see :meth:`Admission.try_begin_queued`): nobody goes before it, the wake-up ends."""

    #: No place is free (a run that waits inside a called pipeline needs none).
    NO_ROOM = "no_room"
    #: The card has a start on its way or a job (a run that has just waited: its job is ending, and it wakes the queue when it is gone).
    BUSY = "busy"
    #: The card is being stopped: its stop asks for the next wake-up when it is over.
    STOPPING = "stopping"


def refusal_error(refusal: StartRefusal) -> ArtifactError:
    """The error a refusal is answered with. :attr:`StartRefusal.MUST_QUEUE` is no refusal and has none."""
    if refusal is StartRefusal.STOPPED:
        return ArtifactError(409, stop_switch.MESSAGE, stop_switch.CODE)
    if refusal is StartRefusal.PROCESSING:
        return ArtifactError(409, "The artifact is already being processed")
    if refusal is StartRefusal.QUEUED:
        return ArtifactError(409, "The artifact is already queued", QUEUED_CODE)
    raise ValueError("a start that must queue is not refused")


class Place(enum.Enum):
    """What the next action of a run needs of the weighted quota."""

    #: It needs no place: the quota is off, the run is a dry run or has no execution, the action has no agent or a weight of 0, or the run
    #: holds the place for this action already.
    NONE = "none"
    #: The place was taken now.
    TAKEN = "taken"
    #: The run must wait: somebody waits already, or the place does not fit.
    WAIT = "wait"


class Admission:
    """The one place where the four owners are read together. It holds them and owns no container."""

    def __init__(
        self,
        stop_gate: stop_switch.StopGate,
        quota_gate: QuotaGate,
        slots: RunSlots,
        queue_mirror: run_queue.QueueMirror,
    ) -> None:
        self.stop_gate = stop_gate
        self.quota_gate = quota_gate
        self.slots = slots
        self.queue_mirror = queue_mirror

    def _card_hold(self, task_id: str, *, own_job: bool = False) -> WakeHold | None:
        """Whether the card itself is not free to begin: it has a start on its way or a job (unless ``own_job``: the run that is let go on is
        the job), or its stop is on its way. The rule of the card that a start through the API and one from the queue share."""
        if not own_job and self.slots.busy(task_id):
            return WakeHold.BUSY
        if self.slots.being_stopped(task_id):
            return WakeHold.STOPPING
        return None

    def _refusal(self, task_id: str) -> StartRefusal | None:
        """What refuses a start of the card now, in this order: the emergency stop, the card itself, a run that waits mid-pipeline (ADR-128), a
        start that waits in the queue or is being written into it. Reads memory only."""
        if self.stop_gate.active:
            return StartRefusal.STOPPED
        if self._card_hold(task_id) is not None or self.queue_mirror.is_waiting(task_id):
            return StartRefusal.PROCESSING
        if self.queue_mirror.is_queued(task_id):
            return StartRefusal.QUEUED
        return None

    def check_can_start(self, task_id: str) -> None:
        """Raise what refuses a start of the card now: the emergency stop, a start on its way or a job, a run that waits mid-pipeline, a start
        that waits in the queue or is being written into it. Reads memory only and marks nothing."""
        refusal = self._refusal(task_id)
        if refusal is not None:
            raise refusal_error(refusal)

    def try_begin_start(self, task_id: str, *, dry_run: bool = False) -> StartRefusal | None:
        """Check a start through the API and mark the card in one step, with no ``await`` between the check and the mark: ``None``: the start
        goes on and the card is marked as having a start on its way (the engine ends it with ``RunSlots.end_start``); a refusal: nothing is
        marked, and the engine answers it with :func:`refusal_error`; :attr:`StartRefusal.MUST_QUEUE`: the real start must wait (a dry run never
        does), and the card is marked as being queued (the engine ends it with ``QueueMirror.end_queuing``)."""
        refusal = self._refusal(task_id)
        if refusal is not None:
            return refusal
        if not dry_run and self.must_wait():
            self.queue_mirror.begin_queuing(task_id)
            return StartRefusal.MUST_QUEUE
        self.slots.begin_start(task_id)
        return None

    def try_begin_queued(self, entry: run_queue.Entry) -> WakeHold | None:
        """Check the head of the queue and mark its card in one step, with no ``await`` between the check and the mark: ``None``: the entry
        goes on and the card is marked as having a start on its way (the waker ends it with :meth:`end_start`); a hold: nothing is marked (a card
        being stopped is noted as held back) and the wake-up ends there, nobody goes before the entry. A run that waits inside a called pipeline
        still has its job and does not count: it needs neither a place nor a free card, only that its stop is not on its way."""
        parked = entry.state == RunStatus.WAITING and entry.parked
        if not parked and not self.has_room():
            return WakeHold.NO_ROOM
        hold = self._card_hold(entry.task_id, own_job=parked)
        if hold is WakeHold.STOPPING:
            self.slots.hold_back(entry.task_id)
        if hold is not None:
            return hold
        self.slots.begin_start(entry.task_id)
        return None

    def end_start(self, task_id: str) -> None:
        """The start of the card that :meth:`try_begin_queued` marked is over: the mark goes."""
        self.slots.end_start(task_id)

    def stopped(self) -> bool:
        """Whether the emergency stop is on (as the gate last saw it): nothing is begun from the queue then."""
        return self.stop_gate.active

    def has_room(self) -> bool:
        """Whether one more execution fits under the operator's cap and the user's limit."""
        return self.slots.has_room()

    def must_wait(self) -> bool:
        """Whether a new real start has to queue: others wait already, or no place is free."""
        return self.queue_mirror.anyone_waits() or not self.has_room()

    def standing(self) -> run_queue.Standing:
        """What the notes of the entries say about the quota: the quota, what is held and the weights."""
        return run_queue.Standing(
            self.quota_gate.total, self.quota_gate.used(), self.quota_gate.weights
        )

    def first_place(
        self,
        task_id: str,
        snapshot: Mapping[str, Any],
        entry: Mapping[str, Any],
        first_action: str | None,
    ) -> str | None:
        """The place for the first action of a start (ADR-128): ``None`` when it needs none or it was taken now, else the kind that does not
        fit (nothing is taken then). A run that waits mid-pipeline goes before every start: while one waits, nothing fits."""
        gate = self.quota_gate
        if not gate.on() or entry["kind"] != NodeKind.STAGE or first_action is None:
            return None
        node = next((n for n in snapshot.get("nodes", []) if n["id"] == first_action), None)
        kind = gate.kind_of(snapshot, node) if node is not None else None
        if kind is None or gate.weights[kind] <= 0:
            return None
        if gate.try_reserve(
            task_id,
            first_action,
            kind,
            behind_waiting=self.queue_mirror.anyone_waits_mid_pipeline(),
        ):
            return None
        return kind

    def place_for(
        self,
        task_id: str,
        action: str,
        snapshot: Mapping[str, Any],
        node: Mapping[str, Any],
        *,
        counted: bool,
    ) -> tuple[Place, str | None]:
        """What the action about to begin needs of the weighted quota, and the kind of its agent (``None`` when it was not asked: the quota is
        off or the run is not ``counted``, a dry run or one without an execution). The place is taken only when nobody waits already: then the
        reservation is not even tried."""
        gate = self.quota_gate
        kind = gate.kind_of(snapshot, node) if gate.on() and counted else None
        if kind is None or gate.weights[kind] <= 0 or gate.holds(task_id, action):
            return Place.NONE, kind
        # the check and the reservation are one step: two runs on the last place cannot both get it
        if gate.try_reserve(
            task_id, action, kind, behind_waiting=self.queue_mirror.anyone_waits_mid_pipeline()
        ):
            return Place.TAKEN, kind
        return Place.WAIT, kind

    def enter_wait(
        self, task_id: str, execution_id: str, parked: asyncio.Future[None] | None
    ) -> None:
        """The run waits mid-pipeline: at once, so whoever comes after it goes after it; a run inside a called pipeline parks its job too."""
        self.queue_mirror.note_waiting(task_id, execution_id)
        if parked is not None:
            self.slots.park(execution_id, task_id, parked)

    def leave_wait(self, task_id: str, execution_id: str) -> None:
        """Undo :meth:`enter_wait` (the wait could not be stored)."""
        self.queue_mirror.drop_waiting(task_id)
        self.slots.unpark(execution_id)

    def unpark(self, execution_id: str) -> None:
        """The parked job goes on (or was cancelled): it counts again."""
        self.slots.unpark(execution_id)

    def queue_snapshot(self) -> tuple[frozenset[str], frozenset[str]]:
        """The cards that wait in the queue and those whose run waits mid-pipeline without its job, as a snapshot taken before the queue is read
        from the database (a run that waits and still has its job is not noted: its wait may be written just now, and its row is not committed
        yet). The note :meth:`reconcile_queue` needs."""
        queued, waiting = self.queue_mirror.keys()
        return queued, frozenset(task_id for task_id in waiting if not self.slots.has_job(task_id))

    def reconcile_queue(
        self, before: tuple[frozenset[str], frozenset[str]], found: Mapping[str, tuple[str, str]]
    ) -> None:
        """Bring the copies of the queue in step with what the database says (see ``QueueMirror.reconcile``)."""
        self.queue_mirror.reconcile(before, found)
