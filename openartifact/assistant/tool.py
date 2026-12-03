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
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.agents.tools import Tool
from openartifact.assistant.frame import frame_run
from openartifact.comments.schemas import Author

if TYPE_CHECKING:
    from openartifact.agents.service import AgentService
    from openartifact.assistant.audit import SessionAudit
    from openartifact.assistant.notices import NoticeBoard
    from openartifact.comments.service import CommentService
    from openartifact.guards.service import GuardService
    from openartifact.tasks.service import ArtifactService
from openartifact.events import EventBus

#: The name the assistant writes under (``Author("assistant", ACTOR)``): the board tools and the draft tools of graphs.
ACTOR = "Assistant"
#: How many write calls one session may make (card #260): a loop that keeps editing is stopped by this, not by the user.
WRITE_LIMIT = 30


class AssistantToolError(ValueError):
    """A call that cannot be done; the message goes back to the model as the tool's error text (``not_found: ...``).

    ``reason`` is set for a refusal the security events record (``assistant/audit.py`` ``REASONS``: a start without confirmation, the
    write limit, arguments of the wrong shape); an error that is only "not found" or "cannot be done now" has none and leaves no event."""

    def __init__(self, message: str, reason: str | None = None) -> None:
        super().__init__(message)
        self.reason = reason


class WriteBudget:
    """The write calls of one session: every call of a write tool counts, a refused one too (a loop of refused edits is a loop)."""

    def __init__(self, limit: int = WRITE_LIMIT) -> None:
        self.limit = limit
        self.used = 0

    def spend(self) -> None:
        if self.used >= self.limit:
            raise AssistantToolError(
                f"write limit: a session may make at most {self.limit} write calls and this one has used them; "
                "tell the user what is done and what is left",
                "write_limit",
            )
        self.used += 1


@dataclass(frozen=True)
class ToolContext:
    """What a handler may use: a new database session (``async with ctx.session() as db``) and the values of the stored credentials.

    The values are for comparing only (the publication check finds one typed into a node); a handler never returns them."""

    session: Callable[[], AbstractAsyncContextManager[AsyncSession]]
    secret_values: Callable[[], Awaitable[Mapping[str, str]]]
    #: The event bus: the draft tools announce the entries they wrote after the commit (``None`` in a test of a handler alone).
    bus: EventBus | None = None
    #: The write calls of the session; ``None``: no limit (a test of a handler alone).
    budget: WriteBudget | None = None
    #: The services a write tool changes things through and the author they record (`Author("assistant", name)`, card #270); without
    #: them (a context of a read-only caller) a write tool refuses.
    agents: AgentService | None = None
    guards: GuardService | None = None
    actor: Author | None = None
    #: The cards and their runs (the start tool, card #271), and the id of the session the call belongs to (whose confirmation it needs).
    artifacts: ArtifactService | None = None
    session_id: str = ""
    #: The comments of the cards (``get_comment``, card #429).
    comments: CommentService | None = None
    #: The reading GitHub tools (card #290): the name of the credential the user assigned (``""``: none, the public interface), the notices
    #: they post (``None`` in a test of a handler alone) and, for the tests only, the scheme and host the requests go to instead of GitHub's.
    github_credential: str = ""
    notices: NoticeBoard | None = None
    github_base: str | None = None


Handler = Callable[[ToolContext, dict[str, Any]], Awaitable[dict[str, Any]]]

#: The areas of OpenArtifact's own tools, in the order the settings page shows them (a level between access and tool). A provider
#: without areas (GitHub) has none.
AREAS: tuple[str, ...] = ("cards", "pipelines", "agents", "guards", "handbook")


@dataclass(frozen=True)
class AssistantTool:
    """One tool of the assistant. The first sentence of ``description`` is the line the settings page shows."""

    name: str
    description: str
    parameters: dict[str, Any]
    handler: Handler
    #: The tool changes something: it is offered only while *Allow writes* is on.
    writes: bool = False
    #: The arguments are text that is written into the application's own data and goes nowhere else (the settings of a node in a draft):
    #: the toolbox does not refuse a ``${node.x.output}`` in them as an unresolved reference (``Tool.data_only``, ADR-080).
    data_only: bool = False
    #: The answer carries text of a user or of a run (names, prompts, texts in a definition): where it comes from, for the frame
    #: (``assistant/frame.py``). Empty: the answer is the application's own and goes back as it is.
    frames: str = ""
    #: Who offers the tool, for the settings page that groups the tools by provider and access (card #292): a key of
    #: ``registry.PROVIDERS``. A tool of the assistant is OpenArtifact's own unless its module says otherwise.
    provider: str = "openartifact"
    #: The area of the tool inside its provider and access, a key of :data:`AREAS`. Every OpenArtifact tool names one (there is no default:
    #: a new tool must be placed); a provider without areas (GitHub) passes ``None``.
    area: str | None = field(kw_only=True)

    def __post_init__(self) -> None:
        if self.provider != "openartifact":
            if self.area is not None:
                raise ValueError(f"tool {self.name}: provider {self.provider} has no areas")
        elif self.area is None:
            raise ValueError(f"tool {self.name}: an OpenArtifact tool needs an area")
        elif self.area not in AREAS:
            raise ValueError(f"tool {self.name}: unknown area {self.area!r}")


def as_tool(
    tool: AssistantTool,
    context: ToolContext,
    *,
    prefix: str,
    node_id: str,
    label: str,
    audit: SessionAudit | None = None,
) -> Tool:
    """The tool as the toolbox of a session offers it; its answer is the JSON of the dict, a refusal is ``Error: ...``."""

    async def run(arguments: dict[str, Any]) -> str:
        try:
            if tool.writes and context.budget is not None:
                context.budget.spend()
            result = await tool.handler(context, arguments)
        except AssistantToolError as error:
            if audit is not None and error.reason:
                await audit.refused(tool.name, error.reason)
            return f"Error: {error}"
        return json.dumps(result, ensure_ascii=False, default=str)

    return Tool(
        tool.name,
        tool.description,
        tool.parameters,
        frame_run(run, tool.frames) if tool.frames else run,
        writes=tool.writes,
        data_only=tool.data_only,
        prefix=prefix,
        node_id=node_id,
        node_name=label,
    )


__all__ = [
    "ACTOR",
    "AREAS",
    "WRITE_LIMIT",
    "AssistantTool",
    "AssistantToolError",
    "Handler",
    "ToolContext",
    "WriteBudget",
    "as_tool",
]
