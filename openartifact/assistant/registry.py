"""The tools of the assistant that are not board tools: the one place that lists them (card #259, ADR-125 addendum).

``allowed_tools()`` (``assistant/config.py``) is the board tools without those only a run has, plus the names listed here; the toolbox of a
session offers a registered tool only when the frozen definition names it. A later card adds its own module of tools (changes, agents and
guards, draft writing) by one line in :data:`ASSISTANT_READ_TOOLS` or :data:`ASSISTANT_WRITE_TOOLS`; nothing else needs to know of it. A tool
that is not listed here is not there for the model, whatever the prompt says.
"""

from __future__ import annotations

from openartifact.assistant import (
    tools_definitions,
    tools_defs_edit,
    tools_github,
    tools_graph_edit,
    tools_graphs,
    tools_screen,
    tools_start,
    tools_updates,
)
from openartifact.assistant.tool import AssistantTool

#: The tools that only read.
ASSISTANT_READ_TOOLS: tuple[AssistantTool, ...] = (
    *tools_graphs.TOOLS,
    *tools_definitions.TOOLS,
    *tools_updates.TOOLS,
    *tools_screen.TOOLS,
    *tools_github.TOOLS,
)
#: The tools that change something (offered only with *Allow writes*): the draft tools of graphs (card #260) and of agents and guards (card #270), and the start of a published pipeline on the user's confirmation (card #271). None publishes.
ASSISTANT_WRITE_TOOLS: tuple[AssistantTool, ...] = (
    *tools_graph_edit.TOOLS,
    *tools_defs_edit.TOOLS,
    *tools_start.TOOLS,
)


def read_names() -> tuple[str, ...]:
    return tuple(t.name for t in ASSISTANT_READ_TOOLS)


def write_names() -> tuple[str, ...]:
    return tuple(t.name for t in ASSISTANT_WRITE_TOOLS)


def registered(name: str) -> AssistantTool | None:
    """The registered tool of this name (read or write), or ``None``."""
    return next(
        (t for t in (*ASSISTANT_READ_TOOLS, *ASSISTANT_WRITE_TOOLS) if t.name == name), None
    )


#: The providers a tool can belong to, in the order the settings page shows them (card #292).
PROVIDERS: tuple[str, ...] = ("openartifact", "github")


def provider_of(name: str) -> str:
    """The provider of a tool of the assistant: the registered tool's own, OpenArtifact for a board tool; ``KeyError`` for no tool at all."""
    own = registered(name)
    if own is not None:
        return own.provider
    from openartifact.assistant import config  # config imports this module

    if name in config.allowed_tools():
        return "openartifact"
    raise KeyError(name)
