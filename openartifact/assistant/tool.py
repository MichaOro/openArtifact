"""What a tool of the assistant is (card #259, ADR-125 addendum): a name, a description, JSON-schema arguments and a handler.

The tools of the assistant that are not board tools (``api/board_tools.py``) live in modules of their own (``tools_graphs.py`` ...) and are
listed in ``assistant/registry.py``. A handler gets a :class:`ToolContext` (a way to a database session of its own and to the values of the
stored credentials) and the arguments the model sent; it returns a plain dict and refuses with :class:`AssistantToolError`. It calls the
services and repositories the REST routes call: a tool never carries a rule of its own.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.agents.tools import Tool
from openartifact.comments.schemas import Author

if TYPE_CHECKING:
    from openartifact.agents.service import AgentService
    from openartifact.guards.service import GuardService


class AssistantToolError(ValueError):
    """A call that cannot be done; the message goes back to the model as the tool's error text (``not_found: ...``)."""


@dataclass(frozen=True)
class ToolContext:
    """What a handler may use: a new database session (``async with ctx.session() as db``) and the values of the stored credentials.

    The values are for comparing only (the publication check finds one typed into a node); a handler never returns them."""

    session: Callable[[], AbstractAsyncContextManager[AsyncSession]]
    secret_values: Callable[[], Awaitable[Mapping[str, str]]]
    #: The services a write tool changes things through and the author they record (`Author("assistant", name)`, card #270); without
    #: them (a context of a read-only caller) a write tool refuses.
    agents: AgentService | None = None
    guards: GuardService | None = None
    actor: Author | None = None


Handler = Callable[[ToolContext, dict[str, Any]], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class AssistantTool:
    """One tool of the assistant. The first sentence of ``description`` is the line the settings page shows."""

    name: str
    description: str
    parameters: dict[str, Any]
    handler: Handler
    #: The tool changes something: it is offered only while *Allow writes* is on.
    writes: bool = False
    #: The arguments are text of a definition that is only stored (a prompt with `${input.NAME}`), so the toolbox does not refuse a
    #: reference in them as an unresolved one (card #270).
    data_only: bool = False


def as_tool(
    tool: AssistantTool, context: ToolContext, *, prefix: str, node_id: str, label: str
) -> Tool:
    """The tool as the toolbox of a session offers it; its answer is the JSON of the dict, a refusal is ``Error: ...``."""

    async def run(arguments: dict[str, Any]) -> str:
        try:
            result = await tool.handler(context, arguments)
        except AssistantToolError as error:
            return f"Error: {error}"
        return json.dumps(result, ensure_ascii=False, default=str)

    return Tool(
        tool.name,
        tool.description,
        tool.parameters,
        run,
        writes=tool.writes,
        data_only=tool.data_only,
        prefix=prefix,
        node_id=node_id,
        node_name=label,
    )


__all__ = ["AssistantTool", "AssistantToolError", "Handler", "ToolContext", "as_tool"]
