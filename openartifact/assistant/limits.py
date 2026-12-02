"""The limits of the board write tools in the assistant channel (card #261, ADR-125 addendum).

The board tools (``api/board_tools.py``) are shared with the channels ``mcp`` and ``run``; their answers must not change. The limits of
the assistant therefore wrap the runners of the tools in ``build_toolbox`` (like the frame of ``assistant/frame.py``) and leave the
tools alone: every call of a write tool spends the write budget of the session (a refused call counts), and a bulk tool takes at most
:data:`ASSISTANT_BULK_MAX` cards in one call (the board's own ``BULK_MAX`` stays 50 for the other channels).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from openartifact.agents.tools import Tool
from openartifact.assistant.frame import Run
from openartifact.assistant.tool import AssistantToolError, WriteBudget

if TYPE_CHECKING:
    from openartifact.assistant.audit import SessionAudit

#: Cards in one call of a bulk tool (``move_artifacts``, ``archive_artifacts``, ``set_parent``, ``set_fields``, ``add_comments``).
ASSISTANT_BULK_MAX = 10
DRAFT_NOT_RUN = "A draft is not run by the assistant: use check_graph to verify it; the user tries a draft in the editor."
DRAFT_NOTE = "\nIn the assistant only the published version is run: a draft is not (verify it with check_graph; the user tries a draft in the editor)."
BULK_TOOLS = ("move_artifacts", "archive_artifacts", "set_parent", "set_fields", "add_comments")


def limited(run: Run, name: str, budget: WriteBudget, audit: SessionAudit | None = None) -> Run:
    """The runner of a write tool: it spends the budget first (so a refused call counts), then holds a bulk call to the limit."""

    async def wrapped(arguments: dict[str, Any]) -> str:
        try:
            budget.spend()
        except AssistantToolError as error:
            if audit is not None and error.reason:
                await audit.refused(name, error.reason)
            return f"Error: {error}"
        cards = arguments.get("artifacts")
        if name in BULK_TOOLS and isinstance(cards, list) and len(cards) > ASSISTANT_BULK_MAX:
            return (
                f"Error: at most {ASSISTANT_BULK_MAX} cards in one call (got {len(cards)}); "
                f"split the call into calls of {ASSISTANT_BULK_MAX} cards or fewer"
            )
        return await run(arguments)

    return wrapped


def limit_board_tools(
    tools: list[Tool], budget: WriteBudget, audit: SessionAudit | None = None
) -> None:
    """Apply :func:`limited`, in place, to the board tools that change something."""
    for tool in tools:
        if tool.writes:
            tool.run = limited(tool.run, tool.name, budget, audit)


#: Whether the graph that a reference names has never been published (``True``), or is unknown (``None``).
NeverPublished = Callable[[str], Awaitable[bool | None]]


def without_draft_run(run: Run, never_published: NeverPublished) -> Run:
    """The runner of ``dry_run_graph`` in the assistant channel: it refuses to run a DRAFT (card #272, finding 1).

    A dry run does what only reads (ADR-086): a GET request, a Code node flagged read only. A deceived assistant could write such a node into
    a draft and run it without a click. A published version (``published``) was reviewed by the user, so it stays allowed. The board tool's
    default ``published`` runs the draft while nothing is published (ADR-070), so a graph that was never published is refused too.
    ``api/board_tools.py`` is not touched: the channels ``mcp`` and ``run`` answer as before.
    """

    async def wrapped(arguments: dict[str, Any]) -> str:
        version = arguments.get("version")
        wanted = str(version).strip().lower() if version is not None else ""
        if wanted == "draft":
            return f"Error: {DRAFT_NOT_RUN}"
        graph = arguments.get("graph")
        if isinstance(graph, str) and await never_published(graph) is True:
            return f"Error: {DRAFT_NOT_RUN}"
        return await run(arguments)

    return wrapped


def refuse_draft_dry_runs(tools: list[Tool], never_published: NeverPublished) -> None:
    """Apply :func:`without_draft_run`, in place, to ``dry_run_graph``."""
    for tool in tools:
        if tool.name == "dry_run_graph":
            tool.run = without_draft_run(tool.run, never_published)
            tool.description += DRAFT_NOTE
