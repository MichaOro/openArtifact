"""The tools of the assistant that are not board tools: the one place that lists them (card #259, ADR-125 addendum).

``allowed_tools()`` (``assistant/config.py``) is the board tools without those only a run has, plus the names listed here; the toolbox of a
session offers a registered tool only when the frozen definition names it. A later card adds its own module of tools (changes, agents and
guards, draft writing) by one line in :data:`ASSISTANT_READ_TOOLS` or :data:`ASSISTANT_WRITE_TOOLS`; nothing else needs to know of it. A tool
that is not listed here is not there for the model, whatever the prompt says.
"""

from __future__ import annotations

from openartifact.agents.tool_slot import active, foreign, foreign_spec
from openartifact.assistant import (
    tools_cards,
    tools_definitions,
    tools_defs_edit,
    tools_github,
    tools_graph_edit,
    tools_graphs,
    tools_screen,
    tools_start,
    tools_updates,
)
from openartifact.assistant.tool import AREAS as AREAS
from openartifact.assistant.tool import AssistantTool

#: The tools that only read.
ASSISTANT_READ_TOOLS: tuple[AssistantTool, ...] = (
    *tools_graphs.TOOLS,
    *tools_definitions.TOOLS,
    *tools_updates.TOOLS,
    *tools_screen.TOOLS,
    *tools_cards.TOOLS,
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


def foreign_names() -> tuple[str, ...]:
    """The tools other distributions add for the assistant (slot ``openartifact.agent-tools``), in the order of the slot."""
    return tuple(s.name for s in foreign("assistant"))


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
    added = active().owner(name)
    if added is not None and foreign_spec(name) is not None:
        return added  # the distribution that made it: a provider of its own on the settings page
    from openartifact.assistant import config  # config imports this module

    if name in config.allowed_tools():
        return "openartifact"
    raise KeyError(name)


#: The area of every board tool (``api/board_tools.py``); the tools of the registry carry their own in ``AssistantTool.area``. A board tool
#: on the allow-list that is not named here fails ``tests/test_assistant_tool_areas.py``, so a new one must be placed.
BOARD_AREAS: dict[str, str] = {
    **dict.fromkeys(
        (
            "list_lanes",
            "list_states",
            "get_sort_rules",
            "list_labels",
            "list_artifact_fields",
            "list_artifacts",
            "count_artifacts",
            "search_artifacts",
            "get_artifact",
            "get_artifacts",
            "list_comments",
            "list_open_questions",
            "list_activity",
            "list_workbench",
            "get_workbench_file",
            "create_artifact",
            "update_artifact",
            "add_comment",
            "add_comments",
            "archive_artifact",
            "archive_artifacts",
            "unarchive_artifact",
            "move_artifacts",
            "set_parent",
            "set_fields",
        ),
        "cards",
    ),
    **dict.fromkeys(
        (
            "list_pipelines",
            "get_processing_status",
            "get_processing_results",
            "list_executions",
            "list_all_executions",
            "list_uncontrolled_executions",
            "get_execution",
            "get_execution_flow",
            "get_execution_position",
            "get_graph_neighbours",
            "dry_run_graph",
        ),
        "pipelines",
    ),
    **dict.fromkeys(("search_docs", "read_doc"), "handbook"),
}


def area_of(name: str) -> str | None:
    """The area of a tool of the assistant inside its provider (``AREAS``); ``None`` for a provider without areas; ``KeyError`` for no tool."""
    own = registered(name)
    if own is not None:
        return own.area
    if name in BOARD_AREAS:
        return BOARD_AREAS[name]
    if foreign_spec(name) is not None:
        return None  # a tool of another distribution has no area
    provider_of(
        name
    )  # no tool at all is a KeyError; a board tool that no area names is a bug the test reports
    raise KeyError(f"{name}: a board tool without an area")
