"""The contracts of every definition a graph places, read together (the batch of ``GET .../contracts``).

Each contract equals what ``contract.contract_of`` answers for that definition: the version that runs, ``draft_changed`` and the inputs and
outputs. ``contract_of`` asks for one definition at a time (``GET .../contract``); an editor that places eight definitions would ask eight
times. Here the rows of all of them are read with a fixed number of statements: the placements, the definitions with their published
versions, and their nodes, edges and links (``content.drafts_of``).
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.graph.content import drafts_of
from openartifact.graph.contract import PLACEMENT_KINDS, contract_in
from openartifact.graph.versions import fingerprint
from openartifact.models import Graph, GraphNode, GraphVersion


async def placed_definitions(session: AsyncSession, graph_id: str) -> tuple[str, list[str]] | None:
    """The kind of ``graph_id`` and the ids of the definitions its placements (action and pipeline nodes) run, in no order and without
    repeats; ``None`` when there is no such graph. One statement."""
    rows = (
        await session.execute(
            select(Graph.kind, GraphNode.definition_id)
            .outerjoin(
                GraphNode,
                (GraphNode.graph_id == Graph.id)
                & GraphNode.kind.in_([str(k) for k in PLACEMENT_KINDS])
                & GraphNode.definition_id.is_not(None),
            )
            .where(Graph.id == graph_id)
        )
    ).all()
    if not rows:
        return None
    return str(rows[0][0]), sorted({str(row[1]) for row in rows if row[1]})


async def contracts_of(session: AsyncSession, graph_ids: list[str]) -> dict[str, dict[str, Any]]:
    """The contract of each of ``graph_ids`` that exists, by id (one that does not is not in the answer): the shape of
    ``contract.contract_of``, for any number of graphs with the same statements."""
    if not graph_ids:
        return {}
    rows = (
        await session.execute(
            select(Graph, GraphVersion)
            .outerjoin(
                GraphVersion,
                (GraphVersion.graph_id == Graph.id)
                & (GraphVersion.number == Graph.published_number),
            )
            .where(Graph.id.in_(graph_ids))
        )
    ).all()
    drafts = await drafts_of(session, [graph for graph, _ in rows])
    found: dict[str, dict[str, Any]] = {}
    for graph, version in rows:
        if version is None:  # never published: the engine runs the draft
            content = drafts[graph.id]
            changed = False
        else:
            content = json.loads(version.content)
            content["name"], content["kind"] = graph.name, graph.kind
            changed = fingerprint(drafts[graph.id]) != version.fingerprint
        found[graph.id] = {
            "graph_id": graph.id,
            "kind": graph.kind,
            "version": version.number if version else None,
            "running": "published" if version else "draft",
            "draft_changed": changed,
            **contract_in(content),
        }
    return found
