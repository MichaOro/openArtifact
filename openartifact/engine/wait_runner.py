"""The node *Wait for children* (ADR-182): what the node does, as pure decisions.

The node does not wait itself. Its executor only checks the setting *Go on* and hands the engine a mark (:data:`MARK`); the engine does the rest where it
may (``RunEngine._wait_for_children``): refuse the node where it cannot end the run (a called pipeline, the branch of a loop, the action a guard runs), take
the wakes that were remembered for the card (``engine/card_waits.py``), read how far the children are and ask :func:`arrive` what follows. Either the node
passes at once, or the card is parked: the resume block is stored (``engine/resume.py``, ``answer: "wake"``) and the run ends as a finished one, to be
continued by the wake of a child (``tasks/wakes.py``).

The two settings of *Go on*: ``all_done`` (the default) passes when the card has children and every one is done, ``every_wake`` passes at every wake. A
card without children parks in both: nothing can wake it before a child exists, and the first child wakes it. Pure: no database, no engine.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

from openartifact.database import SessionOpener
from openartifact.engine import card_waits
from openartifact.engine import resume as resume_block
from openartifact.engine.card_waits import ALL_DONE, MODES, Remembered
from openartifact.engine.results import NodeResult, failed

#: The key of ``data`` of the result the executor gives; its value is the setting *Go on*. The engine takes the node's step over where it sees it.
MARK = "wait_children"
#: What the output of a node says that passed at every wake only because no child was left to wake it.
ALREADY_DONE = "every child is already done"


def run_wait_children(config: Mapping[str, Any]) -> NodeResult:
    """The result of the node as the executor gives it: a pass that carries the mark, or the refusal of a setting that is none of the two."""
    mode = str(config.get("go_on") or ALL_DONE)
    if mode not in MODES:
        return failed(
            f'Go on is "{mode}": it can be "{MODES[0]}" (when every child is done) or "{MODES[1]}" (at every wake)',
            kind="invalid_input",
        )
    return NodeResult("pass", data={MARK: mode})


@dataclass(frozen=True)
class Arrival:
    """What follows when a run reaches the node: ``passes`` (go on at once) with the node's result (``output``, ``data``), or the card is parked."""

    passes: bool
    output: str
    data: dict[str, Any]


def arrive(mode: str, done: int, total: int, taken: Remembered | None) -> Arrival:
    """Whether the node passes at once. ``taken`` is what the card had remembered while it was busy (a child woke it before this node was reached).

    ``all_done``: passes when the card has children and every one is done. ``every_wake``: passes when a wake was taken, and also when every child is done
    already: no child is left that could wake the card, and a wake that came while the card was free was not kept, so it would wait for ever. Otherwise it parks."""
    every_done = total > 0 and done == total
    passes = every_done if mode == ALL_DONE else (taken is not None or every_done)
    already = (
        mode != ALL_DONE and taken is None and every_done
    )  # it passes for the children, not for a wake
    return Arrival(
        passes,
        f"{ALREADY_DONE}: {resume_block.summary(done, total)}"
        if already
        else resume_block.summary(done, total),
        {
            "waited": False,
            "woken_by": taken.first if taken is not None else None,
            "wakes": taken.count if taken is not None else 0,
            "done": done,
            "total": total,
        },
    )


@dataclass(frozen=True)
class Reached:
    """What reaching the node did: how it arrived (:func:`arrive`) and how far the children were."""

    arrival: Arrival
    done: int
    total: int


async def reach(
    session_of: SessionOpener,
    task_id: str,
    execution_id: str,
    mode: str,
    progress: Callable[[str], Awaitable[tuple[int, int]]],
    make_block: Callable[[], Awaitable[dict[str, Any]]],
) -> Reached:
    """A run reached the node: take the wakes that were remembered for the card, read how far the children are (after the wakes were taken, so that a child
    done before one of them is counted), and either pass or park the card with the block ``make_block`` makes. A wake that comes after the taking is
    remembered again and delivered when this run has ended (``tasks/wakes.py``); it is never lost. Each write is committed by itself."""
    async with session_of() as session:
        taken = await card_waits.take_remembered(session, task_id)
        await session.commit()
    done, total = await progress(task_id)
    arrival = arrive(mode, done, total, taken)
    if not arrival.passes:
        block = (
            await make_block()
        )  # may refuse (the block would be too large): then nothing is parked
        async with session_of() as session:
            await card_waits.park(
                session, task_id, block=block, mode=mode, execution_id=execution_id
            )
            await session.commit()
    return Reached(arrival, done, total)


def waiting_note(name: str, done: int, total: int) -> str:
    """The note of the run that ends at the node (the step and the run say it): ``Waiting for children at "Wait": 1 of 3 done``."""
    return f'Waiting for children at "{name}": {resume_block.summary(done, total)}'
