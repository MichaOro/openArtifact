"""The operations of the Artifact node that concern the family of a card (ADR-182): *Get Children*, *Start Processing* and *Wake Parent*.

*Get Children* reads the children of the run's own card or of another card: how many there are, how many are done (the progress of the board, ADR-109), and the
children that are not archived, each with its number, title, address, lane and whether it is done. A read: the dry run runs it for real.

*Start Processing* starts another card with the pipeline, stage and action it has, the way the button on the card does; it never starts the card of the run or a
card above it (going up is the wake). It writes, so the dry run skips it. A start that is refused (the card is being processed, the emergency stop is on,
the card has no pipeline) fails the node with the reason; a limit of runs at the same time queues it, and the step says so.

*Wake Parent* tells the parent of the run's own card that something changed (``tasks/wakes.py``). It writes, so the dry run skips it. What the wake did is the
answer, never an error of this step: ``data.outcome`` is ``continued``, ``still_waiting``, ``remembered``, ``started``, ``no_parent``, ``not_waiting`` or
``not_woken``, and the step passes in every case. Only a setting that is broken (a pipeline, stage or action of the parent that is not there) fails it.
``data.counted`` says whether the card of the run lies in a done lane, so that the parent counts it as done: the order in a child is to move the card first,
then wake.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol, runtime_checkable

from openartifact.engine.results import NodeResult
from openartifact.graph import artifact_operations as ops

#: The most children a read lists; the counts are always whole, ``data.left_out`` says how many are not listed.
CHILDREN_LISTED = 500

#: What a step says for each answer of the wake service (``tasks/wakes.py``); ``{parent}`` is ``#number``, ``{reason}`` what the service said.
_WAKE_WORDS = {
    "continued": "Woke the parent {parent}: it goes on",
    "still_waiting": "Woke the parent {parent}: not every child is done, it keeps waiting",
    "remembered": "The parent {parent} is busy or the system is stopped: the wake is kept for it",
    "started": "Started the parent {parent} at the place named",
    "no_parent": "This card has no parent: nobody was woken",
    "not_waiting": "The parent {parent} waits for nothing: the wake was not kept",
    "not_woken": "The parent {parent} was not woken: {reason}",
}


@runtime_checkable
class FamilyGateway(Protocol):
    """What these operations need of the artifact service beyond the ones of ``ArtifactsGateway`` (a protocol: the service imports the engine)."""

    async def children(self, ref: str) -> dict[str, Any]: ...

    async def start(self, ref: str, own: str) -> dict[str, Any]: ...

    async def wake_parent(
        self, task_id: str, place: Mapping[str, str] | None
    ) -> dict[str, Any]: ...


def children_result(found: Mapping[str, Any]) -> NodeResult:
    """The step of *Get Children*: how far the children are as text, and the numbers and the list as data."""
    total, done = int(found["children_total"]), int(found["children_done"])
    output = "No children yet" if total == 0 else f"{done} of {total} done"
    return NodeResult("pass", output=output, data=dict(found))


async def start_result(gateway: FamilyGateway, ref: str, own: str) -> NodeResult:
    """The step of *Start Processing*: the card that was started and whether its start waits in the queue."""
    started = await gateway.start(ref, own)
    queued = bool(started.get("queued"))
    verb = "Queued the start of" if queued else "Started"
    return NodeResult(
        "pass", output=f"{verb} #{started['number']} {started['title']}", data=dict(started)
    )


def place_of(config: Mapping[str, Any]) -> dict[str, str] | None:
    """Where the parent goes on, as the node names it: ``pipeline``, ``stage``, ``action`` as far as they are named (by name or id), or ``None``. The settings
    check says before the run when a stage has no pipeline or an action no stage."""
    named = {
        name: str(ops.value(config, key) or "").strip()
        for name, key in zip(("pipeline", "stage", "action"), ops.PLACE_KEYS, strict=True)
    }
    return {name: text for name, text in named.items() if text} or None


async def wake_result(
    gateway: FamilyGateway, task_id: str, place: Mapping[str, str] | None
) -> NodeResult:
    """The step of *Wake Parent*: it passes whatever the wake did; the outcome is in ``data``."""
    woken = await gateway.wake_parent(task_id, place)
    outcome = str(woken["outcome"])
    parent = woken.get("parent")
    words = _WAKE_WORDS.get(outcome, "{reason}").format(
        parent=f"#{parent}" if parent is not None else "", reason=woken.get("reason") or outcome
    )
    data: dict[str, Any] = {
        "outcome": outcome,
        "parent": "" if parent is None else str(parent),
        "counted": bool(woken.get("counted")),
    }
    if woken.get("reason"):
        data["reason"] = woken["reason"]
    note = None
    if not data["counted"] and outcome != "no_parent":
        note = (
            "Note: this card does not lie in a done lane, so the parent does not count it as done; "
            "move it to a done lane first, then wake the parent"
        )
    return NodeResult("pass", output=words, data=data, reason=note)
