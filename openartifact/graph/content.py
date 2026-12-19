"""A graph as plain data: id, name, kind, its nodes and its edges (what a snapshot, a published version and the API's *Show* use)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.graph.mock import CASES_KEY, MOCK_KEY
from openartifact.graph.node_types import node_type
from openartifact.graph.observe import stored_observe
from openartifact.graph.placements import KEY
from openartifact.graph.readable_references import labels_of, resolve_config
from openartifact.graph.repository import GraphRepository
from openartifact.models import Graph, GraphEdge, GraphNode


def _node(node: GraphNode, label: str, mocks: bool = False) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": node.id,
        "kind": node.kind,
        "stage_id": node.stage_id,
        "name": node.name,
        "label": label,
        "definition_id": node.definition_id,
        "seconds": node.seconds,
        "config": node_type(node.kind).effective_config(node.config),
        "number": (node.config or {}).get(KEY),
        "x": node.x,
        "y": node.y,
        "width": node.width,
        "height": node.height,
        "fail_enabled": node.fail_enabled,
    }
    if mocks:  # the draft of a dry run only (ADR-087): never in a published version or the snapshot of a real run
        stored = node.config or {}
        data["mock"] = stored.get(MOCK_KEY)
        data["cases"] = stored.get(CASES_KEY)
    return data


def _edge(edge: GraphEdge) -> dict[str, Any]:
    return {
        "id": edge.id,
        "style": edge.style,
        "source_slot": edge.source_slot,
        "target_slot": edge.target_slot,
        "source_id": edge.source_id,
        "source_port": edge.source_port,
        "target_id": edge.target_id,
        "target_port": edge.target_port,
    }


def _content(
    graph: Graph | None,
    graph_id: str,
    nodes: Sequence[GraphNode],
    edges: Sequence[GraphEdge],
    described: Mapping[str, Any],
    mocks: bool,
) -> dict[str, Any]:
    """The plain data of one graph from its rows; ``described`` is what ``GraphRepository.describe`` answered for its nodes."""
    content: dict[str, Any] = {
        "id": graph_id,
        "name": graph.name if graph else "",
        "kind": graph.kind if graph else "",
        "nodes": [
            _node(n, described[n.id].name if n.id in described else n.name, mocks) for n in nodes
        ],
        "edges": [_edge(e) for e in edges],
    }
    # a reference written with the name of a node (a draft saved by a client that did not convert it) reads with the node's id: what the check,
    # a publication and a run see names the node (ADR-082, update of 2026-12-06)
    labels = labels_of(content["nodes"])
    for each in content["nodes"]:
        each["config"] = resolve_config(each["config"], labels)
    if graph is not None and graph.kind == "pipeline":
        # the observe mode (ADR-088) is part of the publication: carried only when set, so a graph that never had one keeps its fingerprint
        trigger = next((n for n in nodes if n.kind == "trigger"), None)
        observe = stored_observe(trigger.config if trigger else None)
        if observe is not None:
            content["observe"] = observe
    return content


async def graph_of(session: AsyncSession, graph_id: str, *, mocks: bool = False) -> dict[str, Any]:
    """Id, name, kind, nodes (an action labelled with its definition's name) and edges of a graph as dicts. With ``mocks`` the nodes carry
    their mock and test cases (ADR-087): only the draft of a dry run (and the publish check) asks for them."""
    repo = GraphRepository(session)
    nodes, edges = await repo.graph(graph_id)
    described = await repo.describe(nodes)
    graph = await session.get(Graph, graph_id)
    return _content(graph, graph_id, nodes, edges, described, mocks)


async def drafts_of(session: AsyncSession, graphs: Sequence[Graph]) -> dict[str, dict[str, Any]]:
    """``graph_of`` of each of ``graphs`` (by id), read with three statements however many there are: the nodes, the edges and the
    definitions the nodes link to."""
    repo = GraphRepository(session)
    nodes, edges = await repo.graphs(g.id for g in graphs)
    described = await repo.describe([n for each in nodes.values() for n in each])
    return {
        g.id: _content(g, g.id, nodes.get(g.id, []), edges.get(g.id, []), described, False)
        for g in graphs
    }
