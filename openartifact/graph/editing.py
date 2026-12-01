"""What every writer of a graph's draft shares: the lock that orders changes to one graph and the names a change is logged by.

The REST routes of ``api/graphs.py`` and the draft tools of the assistant (``assistant/tools_graph_edit.py``, card #260) change a graph by
the same repository calls and write the change log (ADR-126 addendum 1) with the same words; the helpers live here so neither layer imports
the other. Only names go into a log entry, never a value.
"""

from __future__ import annotations

import asyncio
import weakref
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.agents.service import artifact_inputs_mapped
from openartifact.models import GraphEdge, GraphNode, NodeKind

#: A lock per graph whose nodes are being changed, held only while a change runs (weak: an idle graph keeps none).
_writing: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()


def graph_writes(graph_id: str) -> asyncio.Lock:
    """The lock that makes changes to the nodes of one graph run one after the other."""
    lock = _writing.get(graph_id)
    if lock is None:
        lock = _writing[graph_id] = asyncio.Lock()
    return lock


#: The columns of a node a change to it is logged by (its place and size on the canvas are not: moving a node changes no definition).
LOGGED_COLUMNS = ("name", "fail_enabled", "seconds", "definition_id")


def node_state(node: GraphNode) -> dict[str, Any]:
    """What a change of a node is told by: its logged columns and the keys of its config (a copy, so a later merge cannot alter it)."""
    return {
        **{column: getattr(node, column) for column in LOGGED_COLUMNS},
        **{f"config.{k}": v for k, v in (node.config or {}).items()},
    }


def field_names(names: list[str]) -> list[str]:
    """``config.url`` as the setting's own key ``url``: the inspector calls a setting by that."""
    return [n.removeprefix("config.") for n in names]


async def edge_names(session: AsyncSession, edge: GraphEdge) -> dict[str, Any]:
    """An edge by what it joins: the names of its two nodes and the two ports."""
    source = await session.get(GraphNode, edge.source_id)
    target = await session.get(GraphNode, edge.target_id)
    return {
        "source": source.name if source else "",
        "source_port": edge.source_port,
        "target": target.name if target else "",
        "target_port": edge.target_port,
    }


async def artifact_mapping_error(
    session: AsyncSession, kind: str, agent_id: Any, config: dict[str, Any] | None
) -> str | None:
    """Why an agent node's ``inputs`` may not be saved: it maps an input that comes from the artifact, which the agent's definition fixes
    (ADR-064). ``None`` when there is nothing to refuse."""
    if kind != NodeKind.AGENT or not config or not str(config.get("inputs") or "").strip():
        return None
    if not isinstance(agent_id, str) or not agent_id:
        return None
    for name in await artifact_inputs_mapped(session, agent_id, str(config["inputs"])):
        return f"input '{name}' comes from the artifact and cannot be mapped in the action"
    return None
