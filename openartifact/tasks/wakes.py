"""A child wakes the card above it, and the card that waits for its children goes on (ADR-182).

What is here now: how far the children of a card are (:func:`children_progress`), which the node *Wait for children* reads when a run reaches it. The wake
service follows in the same module.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from openartifact.database import SessionOpener
from openartifact.tasks import card_rules


def children_progress(session_of: SessionOpener) -> Callable[[str], Awaitable[tuple[int, int]]]:
    """``progress(task_id) -> (done, total)`` over the direct children of a card by the rules of the lanes (``card_rules.progress``, ADR-109): an archived child
    counts as it did when it was archived. ``(0, 0)`` for a card without children."""

    async def progress(task_id: str) -> tuple[int, int]:
        async with session_of() as session:
            found = (await card_rules.progress(session, [task_id])).get(task_id)
        return (found.done, found.total) if found is not None else (0, 0)

    return progress
