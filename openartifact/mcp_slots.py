"""Distribution 0's contributions to the MCP server of the core (ADR-131, addendum 28): its instructions, its tools in the order
``tools/list`` has always had, and its gate.

The core hosts a server with no function of its own; here the board tools, the tools of the server alone and the MCP surface of the
slot ``openartifact.agent-tools`` (one set: the board tools and the tools of other distributions) are added to ``mcp.tools``, 100 apart,
and the API token is the gate, ``locked``: the layout cannot hide it, and the core serves nothing without a gate.
"""

from __future__ import annotations

from openartifact.agents.board_tool_names import RUN_ONLY_TOOLS
from openartifact.api.board_tools import BOARD_TOOLS
from openartifact.api.mcp import INSTRUCTIONS, OWN_TOOLS, board_tool, gate, slot_tools
from openartifact_core import DistributionContext, McpToolSet
from openartifact_core.mcp import INSTRUCTIONS_SLOT, TOOLS_SLOT, contribute_gate, contribute_tool

NAME = "openartifact"


def contribute_mcp(ctx: DistributionContext) -> None:
    """Fill the slots of the core's MCP server: the instructions, the tools in the order of ``tools/list`` (the board tools, the tools
    of the server alone, the MCP surface of ``openartifact.agent-tools``), 100 apart, and the gate, which is ``locked``."""
    ctx.contribute(INSTRUCTIONS_SLOT, NAME, INSTRUCTIONS, order=100)
    tools = [
        *(
            board_tool(n) for n in BOARD_TOOLS if n not in RUN_ONLY_TOOLS
        ),  # only an agent inside a run asks the user (ADR-111)
        *OWN_TOOLS,
    ]
    for number, tool in enumerate(tools, start=1):
        contribute_tool(ctx, tool, order=number * 100)
    ctx.contribute(TOOLS_SLOT, "agent-tools", McpToolSet(slot_tools), order=(len(tools) + 1) * 100)
    contribute_gate(ctx, "api-token", gate, order=100)
