"""Which pipeline, stage and action an artifact starts with."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.engine.chain import Line, is_branch, pipeline_chain
from openartifact.engine.snapshot import build_action_snapshot, build_snapshot
from openartifact.graph.publishing import graph_for_run
from openartifact.models import Graph, GraphKind, NodeKind


class TargetError(ValueError):
    """The chosen pipeline, stage or action does not exist or does not fit together."""


async def load_pipeline(session: AsyncSession, pipeline_id: str) -> Graph:
    """The pipeline with this id (an action definition is not one)."""
    pipeline = await session.get(Graph, pipeline_id)
    if pipeline is None or pipeline.kind != GraphKind.PIPELINE:
        raise TargetError("That pipeline does not exist")
    return pipeline


async def load_action(session: AsyncSession, action_id: str) -> Graph:
    """The action definition with this id (a pipeline is not one)."""
    action = await session.get(Graph, action_id)
    if action is None or action.kind != GraphKind.ACTION:
        raise TargetError("That action does not exist")
    return action


@dataclass(frozen=True)
class StartPlan:
    """What a start runs: the graph that is named as the pipeline of the run, its frozen snapshot, and the stage and action to begin at
    (``None``: the first)."""

    pipeline_id: str
    snapshot: dict[str, Any]
    stage_id: str | None
    action_id: str | None


async def plan_start(
    session: AsyncSession,
    *,
    pipeline_id: str,
    stage_id: str | None,
    action_id: str | None,
    definition_id: str | None,
    inputs: Mapping[str, Any] | None,
    draft: bool,
) -> StartPlan:
    """The snapshot of a start and where it begins: an action definition by itself (``definition_id``, a dry run, ADR-089) is wrapped in its own
    pipeline-shaped root and begins at its one placement when it is given ``inputs`` (the inputs are the action's), else a pipeline is frozen
    and begins where it was asked to. The placement is found in the wrapper by what it is, not by its place in the list of nodes."""
    if definition_id is None:
        pipeline = await load_pipeline(session, pipeline_id)
        snapshot = await build_snapshot(session, pipeline, draft=draft)
        return StartPlan(pipeline_id, snapshot, stage_id, action_id)
    snapshot = await build_action_snapshot(
        session, await load_action(session, definition_id), draft=draft
    )
    placed: str | None = None
    if inputs is not None:
        (placed,) = (
            node["id"]
            for node in snapshot["nodes"]
            if node["kind"] == NodeKind.ACTION and node["definition_id"] == definition_id
        )
    return StartPlan(definition_id, snapshot, None, placed)


def pick_start(
    chain: list[dict[str, Any]], stage_id: str | None, action_id: str | None
) -> tuple[int, dict[str, Any], str | None]:
    """The entry of a pipeline's chain to start at, as (index, entry, action id).

    The first entry and, in a stage, that stage's first action are the defaults; a pipeline node
    has no action. Every check of "does this stage and action fit this pipeline" is here.
    """
    if not chain:
        raise TargetError("The pipeline has no stages from its trigger on")
    index = (
        0 if stage_id is None else next((i for i, s in enumerate(chain) if s["id"] == stage_id), -1)
    )
    if index < 0:
        raise TargetError("That stage is not part of the pipeline")
    entry = chain[index]
    if action_id is None:
        return index, entry, entry["first_action_id"]
    if action_id not in {a["id"] for a in entry["actions"]}:
        raise TargetError("That action is not in the stage")
    return index, entry, action_id


def starts_at_trigger(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    stage_id: str | None,
    action_id: str | None,
) -> bool:
    """Whether a start that names no stage and no action begins at the Trigger of the pipeline, because a branch node (an If or a Switch between the
    stages, ADR-168) follows it: that node decides which stage the run begins in. A start at a stage is a start at that stage."""
    if stage_id is not None or action_id is not None:
        return False
    first = Line(nodes, edges).first()
    return first is not None and is_branch(first)


async def resolve_target(
    session: AsyncSession,
    pipeline_id: str | None,
    stage_id: str | None = None,
    action_id: str | None = None,
) -> tuple[str | None, str | None, str | None]:
    """Complete a choice: the first stage of the pipeline and that stage's first action by default.

    No pipeline means no stage and no action either.
    """
    if pipeline_id is None:
        if stage_id or action_id:
            raise TargetError("A stage or an action needs a pipeline")
        return None, None, None
    await load_pipeline(session, pipeline_id)
    graph = await graph_for_run(
        session, pipeline_id
    )  # the place is chosen in what the run will read (ADR-070)
    _, entry, action = pick_start(
        pipeline_chain(graph["nodes"], graph["edges"]), stage_id, action_id
    )
    if starts_at_trigger(graph["nodes"], graph["edges"], stage_id, action_id):
        return (
            pipeline_id,
            None,
            None,
        )  # the branch node after the Trigger decides, the artifact keeps no stage of its own
    return pipeline_id, entry["id"], action
