"""The contracts of every definition a graph places, read together (the batch of ``GET .../contracts``).

Each contract equals what ``contract.contract_of`` answers for that definition: the version that runs, ``draft_changed`` and the inputs and
outputs. ``contract_of`` asks for one definition at a time (``GET .../contract``); an editor that places eight definitions would ask eight
times. Here the rows of all of them are read with a fixed number of statements: the placements, the definitions with their published
versions, and their nodes, edges and links (``content.drafts_of``).
"""

from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.graph.content import drafts_of
from openartifact.graph.contract import PLACEMENT_KINDS, contract_in
from openartifact.graph.versions import fingerprint
from openartifact.models import Graph, GraphNode, GraphVersion

logger = logging.getLogger(__name__)


async def placed_definitions(
    session: AsyncSession, graph_id: str
) -> tuple[str, dict[str, set[str]]] | None:
    """The kind of ``graph_id`` and, by the id of each definition its placements (action and pipeline nodes) run, the kinds those
    nodes claim for it; ``None`` when there is no such graph. One statement."""
    rows = (
        await session.execute(
            select(Graph.kind, GraphNode.definition_id, GraphNode.kind)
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
    claimed: dict[str, set[str]] = {}
    for _, definition, node_kind in rows:
        if definition:
            claimed.setdefault(str(definition), set()).add(str(node_kind))
    return str(rows[0][0]), claimed


def of_the_claimed_kind(
    found: dict[str, dict[str, Any]], claimed: dict[str, set[str]]
) -> dict[str, dict[str, Any]]:
    """``found`` without the definitions whose kind no placing node claims: an action node whose definition is a pipeline (or the
    reverse) is refused by the single endpoint (404), so the batch leaves it out."""
    return {d: c for d, c in found.items() if c["kind"] in claimed.get(d, ())}


async def contracts_of(session: AsyncSession, graph_ids: list[str]) -> dict[str, dict[str, Any]]:
    """The contract of each of ``graph_ids`` that exists, by id (one that does not is not in the answer): the shape of
    ``contract.contract_of``, for any number of graphs with the same statements. A graph whose contract cannot be made (its published version
    does not parse, or no contract can be derived from it) is not in the answer either; one warning names its id and the kind of failure."""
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
        try:
            found[graph.id] = _contract_of(graph, version, drafts[graph.id])
        except Exception as error:
            # the reason is the kind of failure only: the message of a parse error or a missing key can quote the stored content
            logger.warning(
                "the contract of graph %s is left out of the batch: %s",
                graph.id,
                type(error).__name__,
            )
    return found


def _contract_of(
    graph: Graph, version: GraphVersion | None, draft: dict[str, Any]
) -> dict[str, Any]:
    """The entry of one graph: the shape of ``contract.contract_of``, from rows already read."""
    if version is None:  # never published: the engine runs the draft
        content = draft
        changed = False
    else:
        content = json.loads(version.content)
        content["name"], content["kind"] = graph.name, graph.kind
        changed = fingerprint(draft) != version.fingerprint
    return {
        "graph_id": graph.id,
        "kind": graph.kind,
        "version": version.number if version else None,
        "running": "published" if version else "draft",
        "draft_changed": changed,
        **contract_in(content),
    }
