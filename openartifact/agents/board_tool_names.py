"""The names of the board tools, apart from the tools themselves (``api/board_tools.py``) so that a setting rule can check a name
without loading the services (ADR-079).

It lives in ``agents`` (the agent tool node is the domain that consumes the names), not in ``api``: the API depends on the domain,
never the reverse (``tests/test_import_structure.py``)."""

from __future__ import annotations

from openartifact.agents.tool_slot import BOARD_SPECS, NOT_FOR_ASSISTANT

#: The tools that only read. The node offers them always. (Views of the slot ``openartifact.agent-tools``, ``agents/tool_slot.py``: the
#: declaration of a board tool is its :class:`~openartifact.agents.tool_slot.ToolSpec`; these are the tools of distribution 0 only.)
READ_TOOLS = tuple(s.name for s in BOARD_SPECS if s.classification == "read")
#: The tools that change something: the node holds them back while *Allow writes* is off.
WRITE_TOOLS = tuple(s.name for s in BOARD_SPECS if s.writes)
BOARD_TOOLS = READ_TOOLS + WRITE_TOOLS
#: The tools only an agent inside a run has (ADR-111): the MCP server of the application does not offer them, there is no run to end.
RUN_ONLY_TOOLS = tuple(s.name for s in BOARD_SPECS if s.classification == "run_only")
#: The tools that start or stop work (ADR-125 addendum, card #261): the assistant channel offers none of them (card #271 gives it one
#: safe start tool); the channels ``mcp`` and ``run`` keep them.
ASSISTANT_EXCLUDED_TOOLS = tuple(
    n
    for n in NOT_FOR_ASSISTANT
    if "assistant" not in next(s for s in BOARD_SPECS if s.name == n).surfaces
)
