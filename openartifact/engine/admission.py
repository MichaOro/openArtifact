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
from openartifact.models import NodeKind

#: The ``code`` of the 409 a start of a card that waits in the queue gets (ADR-129), like a card that is being processed.
QUEUED_CODE = "queued"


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

    def check_can_start(self, task_id: str) -> None:
        """Raise what refuses a start of the card now: the emergency stop, a start on its way or a job, a run that waits mid-pipeline, a start
        that waits in the queue or is being written into it. Reads memory only."""
        if self.stop_gate.active:
            raise ArtifactError(409, stop_switch.MESSAGE, stop_switch.CODE)
        if self.slots.busy(task_id) or self.slots.being_stopped(task_id):
            raise ArtifactError(409, "The artifact is already being processed")
        if self.queue_mirror.is_waiting(task_id):
            raise ArtifactError(
                409, "The artifact is already being processed"
            )  # mid-pipeline, waiting for its next action (ADR-128)
        if self.queue_mirror.is_queued(task_id):
            raise ArtifactError(409, "The artifact is already queued", QUEUED_CODE)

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
        if not self.queue_mirror.waiting and gate.reserve(
            task_id, first_action, kind, gate.weights[kind]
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
        if not self.queue_mirror.waiting and gate.reserve(
            task_id, action, kind, gate.weights[kind]
        ):
            return Place.TAKEN, kind
        return Place.WAIT, kind

    def enter_wait(
        self, task_id: str, execution_id: str, parked: asyncio.Future[None] | None
    ) -> None:
        """The run waits mid-pipeline: at once, so whoever comes after it goes after it; a run inside a called pipeline parks its job too."""
        self.queue_mirror.waiting[task_id] = execution_id
        if parked is not None:
            self.slots.parked[execution_id] = parked
            self.slots.parked_cards[execution_id] = task_id

    def leave_wait(self, task_id: str, execution_id: str) -> None:
        """Undo :meth:`enter_wait` (the wait could not be stored)."""
        self.queue_mirror.waiting.pop(task_id, None)
        self.slots.parked.pop(execution_id, None)
        self.slots.parked_cards.pop(execution_id, None)

    def unpark(self, execution_id: str) -> None:
        """The parked job goes on (or was cancelled): it counts again."""
        self.slots.parked.pop(execution_id, None)
        self.slots.parked_cards.pop(execution_id, None)
