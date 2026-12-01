"""The limits of the board write tools in the assistant channel (card #261, ADR-125 addendum).

The board tools (``api/board_tools.py``) are shared with the channels ``mcp`` and ``run``; their answers must not change. The limits of
the assistant therefore wrap the runners of the tools in ``build_toolbox`` (like the frame of ``assistant/frame.py``) and leave the
tools alone: every call of a write tool spends the write budget of the session (a refused call counts), and a bulk tool takes at most
:data:`ASSISTANT_BULK_MAX` cards in one call (the board's own ``BULK_MAX`` stays 50 for the other channels).
"""

from __future__ import annotations

from typing import Any

from openartifact.agents.tools import Tool
from openartifact.assistant.frame import Run
from openartifact.assistant.tool import AssistantToolError, WriteBudget

#: Cards in one call of a bulk tool (``move_artifacts``, ``archive_artifacts``, ``set_parent``, ``set_fields``, ``add_comments``).
ASSISTANT_BULK_MAX = 10
BULK_TOOLS = ("move_artifacts", "archive_artifacts", "set_parent", "set_fields", "add_comments")


def limited(run: Run, name: str, budget: WriteBudget) -> Run:
    """The runner of a write tool: it spends the budget first (so a refused call counts), then holds a bulk call to the limit."""

    async def wrapped(arguments: dict[str, Any]) -> str:
        try:
            budget.spend()
        except AssistantToolError as error:
            return f"Error: {error}"
        cards = arguments.get("artifacts")
        if name in BULK_TOOLS and isinstance(cards, list) and len(cards) > ASSISTANT_BULK_MAX:
            return (
                f"Error: at most {ASSISTANT_BULK_MAX} cards in one call (got {len(cards)}); "
                f"split the call into calls of {ASSISTANT_BULK_MAX} cards or fewer"
            )
        return await run(arguments)

    return wrapped


def limit_board_tools(tools: list[Tool], budget: WriteBudget) -> None:
    """Apply :func:`limited`, in place, to the board tools that change something."""
    for tool in tools:
        if tool.writes:
            tool.run = limited(tool.run, tool.name, budget)
