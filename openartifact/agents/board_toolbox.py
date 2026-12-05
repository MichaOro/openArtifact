"""The tools of an OpenArtifact MCP node (ADR-079): the board tools of ``api/board_tools.py``, offered to an agent in this process.

The node has no address and no token: its tools are the very functions the MCP server registers (one set, so the two cannot drift),
called here with the arguments of the model. The schema the model sees is the one the MCP server derives from the same function, and the
arguments are validated the same way, so a call here and a call over ``/mcp`` answer the same.

*Allow writes* (off by default) holds back the tools that change something (:data:`~openartifact.agents.board_tool_names.WRITE_TOOLS` and
the ``write`` and ``run_only`` tools other distributions add to the slot ``openartifact.agent-tools``, ``agents/tool_slot.py``: they are
built from their spec here, with the same ``writes`` flag, so a dry run, the write budget and the audit of a surface treat them the same);
*Tools to include* narrows the set further (all, selected, all except). A refusal of the application (a card that is being processed,
an archived card) comes back as the tool's error text, like any tool's failure.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.server.mcpserver.tools import Tool as FunctionTool

from openartifact.agents.board_tool_names import BOARD_TOOLS, WRITE_TOOLS
from openartifact.agents.tool_config import ToolConfigError, parse_tool_names
from openartifact.agents.tool_slot import ToolEnv, ToolSpec, foreign, foreign_spec
from openartifact.agents.tools import Run, Tool

_PREFIX = "Error executing tool "


def agent_tool_names(surface: str = "agents") -> list[str]:
    """The board tools and the tools other distributions add for ``surface``, in that order."""
    return [*BOARD_TOOLS, *(s.name for s in foreign(surface))]


def _included(config: Mapping[str, Any], surface: str) -> tuple[list[str], list[str]]:
    """The tools the node's *Tools to include* names (in the order of the tool list) and the names that are no tool."""
    every = agent_tool_names(surface)
    mode = str(config.get("tools_mode") or "all")
    if mode == "all":
        return every, []
    try:
        listed = parse_tool_names(str(config.get("tool_names") or ""))
    except ToolConfigError:
        listed = []
    unknown = [n for n in listed if n not in every]
    if mode == "selected":
        return [n for n in every if n in listed], unknown
    return [n for n in every if n not in listed], unknown


def _text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)


def _reason(error: Exception) -> str:
    """What the SDK wraps (``Error executing tool NAME: reason``) as the plain reason."""
    text = str(error)
    if text.startswith(_PREFIX) and ": " in text:
        return text[len(_PREFIX) :].split(": ", 1)[1]
    return text


def _runner(tool: FunctionTool) -> Run:
    async def run(arguments: dict[str, Any]) -> str:
        try:
            result = await tool.run(arguments, context=None)  # type: ignore[arg-type]
        except (ToolError, UnexpectedToolError) as error:
            return f"Error: {_reason(error)}"
        return _text(result)

    return run


def _writes(name: str) -> bool:
    """Whether a tool of the node changes something: a board tool of ``WRITE_TOOLS`` or a tool of another distribution that is no ``read``."""
    spec = foreign_spec(name)
    return spec.writes if spec is not None else name in WRITE_TOOLS


def _own_function(spec: ToolSpec, env: ToolEnv | None) -> FunctionTool:
    if env is None or spec.factory is None:
        raise ValueError(f"the tool {spec.name} cannot be built here")
    return FunctionTool.from_function(
        spec.factory(env), name=spec.name, description=spec.description
    )


def board_tools(
    frozen: Mapping[str, Any],
    board: object,
    *,
    prefix: str,
    label: str,
    surface: str = "agents",
    env: ToolEnv | None = None,
) -> tuple[list[Tool], list[str]]:
    """The tools of a frozen OpenArtifact MCP node and what the run says about those it could not offer as asked.

    The board tools are methods of ``board``; the tools other distributions add (``surface`` says which of them are offered) are built from
    their spec with ``env``. Both are held back while *Allow writes* is off when they change something."""
    config = frozen.get("config") or {}
    names, unknown = _included(config, surface)
    allow_write = bool(config.get("allow_write"))
    offered = [n for n in names if allow_write or not _writes(n)]
    held_back = [n for n in names if n not in offered]
    notes: list[str] = []
    if unknown:
        notes.append(f"Tool {label}: no tool named {', '.join(unknown)}")
    if held_back:
        notes.append(
            f"Tool {label}: {', '.join(held_back)} not offered (it changes something and Allow writes is off)"
        )
    tools: list[Tool] = []
    for name in offered:
        spec = foreign_spec(name)
        function = (
            _own_function(spec, env)
            if spec is not None
            else FunctionTool.from_function(getattr(board, name), name=name)
        )
        tools.append(
            Tool(
                name,
                function.description,
                function.parameters,
                _runner(function),
                writes=_writes(name),
                prefix=prefix,
                node_id=str(frozen.get("node_id") or ""),
                node_name=label,
            )
        )
    return tools, notes
