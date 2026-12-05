"""The tools of distribution 0 as contributions to its slot ``openartifact.agent-tools`` (ADR-131, addendum 16).

The board tools are declared in ``agents/tool_slot.py`` (``BOARD_SPECS``); the tools of the assistant stay in their modules (``assistant/``)
and are named here, in the order ``assistant/registry.py`` lists them. Both are contributed 100 apart, so a tool of another distribution
takes a number between two of them (though the surfaces list the tools of other distributions after distribution 0's).
"""

from __future__ import annotations

from openartifact.agents.tool_slot import ToolSpec, contribute
from openartifact.assistant import registry
from openartifact_core import DistributionContext


def assistant_specs() -> tuple[ToolSpec, ...]:
    """The tools of the assistant that are not board tools, as specs: they are the assistant's only (``factory`` is the module's own)."""
    return tuple(
        ToolSpec(tool.name, "write" if tool.writes else "read", ("assistant",), tool.description)
        for tool in (*registry.ASSISTANT_READ_TOOLS, *registry.ASSISTANT_WRITE_TOOLS)
    )


def contribute_agent_tools(ctx: DistributionContext) -> None:
    contribute(ctx, assistant_specs())
