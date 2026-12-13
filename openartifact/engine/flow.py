"""The flow of one execution: its frozen graphs and the path it took through them.

The nodes of action definitions are recorded as steps (trigger, timers, Code, HTTP, output), and so are the If and Switch nodes
that sit between the actions of a stage (ADR-168), without a definition. The path through the pipelines (stages, actions without a definition, called pipelines, the edges between
them) is therefore *replayed* here from the frozen snapshot with the same rules as the engine's walk:
start at the entry the execution started at, take the action's On Pass or On Error edge by what its
steps say (or the step of an If or a Switch of the stage: its port), and hand each run through an action
definition the next group of steps. A group starts at a ``trigger`` step. Where the steps run out the replay stops; the open end is ``running`` while the
execution runs. An action without a definition passes at once and leaves no step, so it is on the
path only if the replay reaches it.

Snapshots frozen before the flow existed lack ids, names, sizes and edge ids; they are filled in
here (see ``_graph``).
"""

from __future__ import annotations

import json
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from itertools import pairwise
from typing import Any, Literal

from openartifact.engine.chain import (
    Line,
    LoopRule,
    decides,
    edge_from,
    is_branch,
    open_end,
    pipeline_chain,
)
from openartifact.engine.flow_schemas import (
    EnteredVia,
    ExecutionFlow,
    FlowAttachedGuard,
    FlowEdge,
    FlowGraph,
    FlowNode,
    FlowReached,
    FlowStepRead,
    FlowVisit,
    TraversedEdge,
)
from openartifact.engine.limits import MAX_STEPS_MAX
from openartifact.engine.schemas import ExecutionRead, ExecutionStepRead
from openartifact.graph.node_types import Ports, node_type
from openartifact.graph.placements import numbers_of
from openartifact.models import NodeKind, RunStatus

#: The highest step limit an execution can have (engine/limits.py): the engine fails a run before it, so the
#: replay of what was recorded never needs more; it only guards against a malformed snapshot.
MAX_ACTIONS = MAX_STEPS_MAX

Outcome = Literal["pass", "fail", "running"] | None
Raw = dict[str, Any]


def _edge_id(edge: Raw) -> str:
    return str(
        edge.get("id")
        or f"{edge['source_id']}:{edge['source_port']}>{edge['target_id']}:{edge['target_port']}"
    )


def _default_size(kind: str) -> tuple[float | None, float | None]:
    try:
        size = node_type(kind).size
    except (KeyError, ValueError):
        return None, None
    return size if size else (None, None)


def _normal_graph(graph_id: str, kind: str, name: str, raw: Raw) -> Raw:
    """A snapshot graph with every field the editor's shape needs, defaults for older snapshots."""
    edges = [
        {
            "style": "curved",
            "source_slot": 0,
            "target_slot": 0,
            **e,
            "id": _edge_id(e),
        }
        for e in raw.get("edges", [])
    ]
    nodes = []
    for n in raw.get("nodes", []):
        label = n.get("label") or n.get("name") or ""
        width, height = _default_size(n.get("kind", ""))
        fail = n.get("fail_enabled")
        if fail is None:  # old snapshot: an output offers On Fail if something is connected to it
            fail = any(e["target_id"] == n["id"] and e["target_port"] == Ports.FAIL for e in edges)
        nodes.append(
            {
                "stage_id": None,
                "name": label,
                "label": label,
                "definition_id": None,
                "seconds": None,
                "config": {},
                "x": 0.0,
                "y": 0.0,
                **n,
                "width": n.get("width") or width,
                "height": n.get("height") or height,
                "fail_enabled": bool(fail),
            }
        )
    return {"id": graph_id, "kind": kind, "name": name, "nodes": nodes, "edges": edges}


def _graphs(snapshot: Raw, root_id: str) -> dict[str, Raw]:
    """Every graph of the snapshot, normalised, by id; names fall back to the label of a node linking to it."""
    raws = {
        root_id: ("pipeline", snapshot),
        **{i: ("pipeline", g) for i, g in snapshot.get("pipelines", {}).items()},
        **{i: ("action", g) for i, g in snapshot.get("definitions", {}).items()},
    }
    called: dict[str, str] = {}
    for _, raw in raws.values():
        for n in raw.get("nodes", []):
            if n.get("definition_id"):
                called.setdefault(n["definition_id"], n.get("label") or "")
    fallback = {"pipeline": "Pipeline", "action": "Action"}
    graphs = {
        i: _normal_graph(i, kind, raw.get("name") or called.get(i) or fallback[kind], raw)
        for i, (kind, raw) in raws.items()
    }
    for graph in graphs.values():
        numbers = numbers_of(graph["nodes"])
        for n in graph["nodes"]:
            target = graphs.get(n["definition_id"] or "")
            n["placement_number"] = numbers.get(str(n["id"]))
            n["definition_name"] = n["label"] if target else None
            outputs = [m for m in target["nodes"] if m["kind"] == NodeKind.OUTPUT] if target else []
            n["definition_fail_enabled"] = (
                outputs[0]["fail_enabled"] if outputs and n["kind"] == NodeKind.ACTION else None
            )
    return graphs


@dataclass
class _Visit:
    graph_id: str
    level: int
    parent: int | None
    via: EnteredVia | None
    nodes: list[str] = field(default_factory=list)
    edges: list[Raw] = field(default_factory=list)
    #: How many times each edge (by its id) was gone along: a loop leads back along the same edge once for every item (card #238).
    counts: dict[str, int] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)
    outcome: Outcome = None
    left_port: Literal["pass", "error"] | None = None
    steps: list[ExecutionStepRead] = field(default_factory=list)

    def add_edge(self, edge: Raw | None) -> None:
        """The edge was gone along: it is listed once, however often, and counted every time."""
        if edge is None:
            return
        if all(e["id"] != edge["id"] for e in self.edges):
            self.edges.append(edge)
        self.counts[edge["id"]] = self.counts.get(edge["id"], 0) + 1


def _ended_on_purpose(step: ExecutionStepRead) -> bool:
    """Whether a step ended its action as passed by leaving through no connection: a Switch whose fallback is *None* (ADR-167)."""
    return step.kind == NodeKind.SWITCH and step.port == Ports.NONE and step.outcome == "pass"


def _groups(steps: list[ExecutionStepRead]) -> list[list[ExecutionStepRead]]:
    """The steps cut at every trigger: one group per run through an action definition. A step with no definition is a node of the pipeline
    (an If or a Switch between the actions of a stage, ADR-168): it is no part of a group (see :func:`_branch_steps`)."""
    groups: list[list[ExecutionStepRead]] = []
    for step in steps:
        if step.definition_id is None:
            continue
        if step.kind == NodeKind.TRIGGER or not groups:
            groups.append([])
        groups[-1].append(step)
    return groups


def _branch_steps(steps: list[ExecutionStepRead]) -> dict[str, deque[ExecutionStepRead]]:
    """The steps of the nodes of a pipeline (no definition), by node id, in the order they were taken: a node that the run passes again (a loop)
    has one for each pass."""
    found: dict[str, deque[ExecutionStepRead]] = {}
    for step in steps:
        if step.definition_id is None:
            found.setdefault(step.node_id, deque()).append(step)
    return found


def _in_stage(node: Raw) -> bool:
    """Whether the walk of a stage goes on in this node: an action, or an If or a Switch of the stage; the end of the stage is none."""
    return bool(node["kind"] == NodeKind.ACTION or node.get("stage_id"))


class _Replay:
    def __init__(
        self,
        graphs: dict[str, Raw],
        root_id: str,
        steps: list[ExecutionStepRead],
        status: RunStatus,
        start: tuple[str | None, str | None],
    ) -> None:
        self.graphs, self.root_id, self.status = graphs, root_id, status
        self.groups = _groups(steps)
        self.branches = _branch_steps(steps)
        self.cursor = 0
        self.visits: list[_Visit] = []
        self.start = start

    def run_standalone(self, action_id: str) -> None:
        """A dry run of one action by itself (ADR-089): the root of the flow is the action's own graph, one visit through it, from its
        Trigger to its Output; the wrapper the engine walks is not drawn."""
        definition = self.graphs[action_id]
        steps = [s for group in self.groups for s in group]
        visit = _Visit(action_id, 0, None, None, steps=steps)
        self.visits.append(visit)
        for step, following in pairwise(steps):
            edge = edge_from(definition["edges"], step.node_id, step.port or "")
            if edge and edge["target_id"] == following.node_id:
                visit.add_edge(edge)
        visit.nodes = [s.node_id for s in steps]
        last = steps[-1] if steps else None
        if last is not None and last.kind == NodeKind.OUTPUT:
            visit.outcome = "pass" if last.outcome == "pass" else "fail"
            visit.left_port = "pass" if last.outcome == "pass" else "error"
        elif last is not None and _ended_on_purpose(last):
            visit.outcome = "pass"
            visit.left_port = "pass"
        else:
            visit.outcome = self._open_outcome()
            if last is not None and self.status == RunStatus.RUNNING:
                # the run is in the node the last step's edge leads to, as in a run through a pipeline (`_definition`): it is drawn as
                # working, and the edge to it carries the bubbles
                onward = edge_from(definition["edges"], last.node_id, last.port or "")
                if onward is not None:
                    visit.add_edge(onward)
                    visit.nodes.append(onward["target_id"])

    def _open_outcome(self) -> Outcome:
        """The outcome of a visit the steps do not finish."""
        if self.status == RunStatus.RUNNING:
            return "running"
        return "fail" if self.status == RunStatus.FAILED else None

    def run(self) -> None:
        root = self.graphs[self.root_id]
        chain = pipeline_chain(root["nodes"], root["edges"])
        stage_id, action_id = self.start
        start = stage_id if any(e["id"] == stage_id for e in chain) else None
        result = self._pipeline(root, chain, start, action_id, 0, None, None)
        visit = self.visits[0]
        if result == "fail":
            visit.outcome = "fail"
        elif result == "done" and self.status == RunStatus.DONE:
            visit.outcome = "pass"
        else:
            visit.outcome = self._open_outcome()

    def _pipeline(
        self,
        graph: Raw,
        chain: list[Raw],
        start: str | None,
        action_id: str | None,
        level: int,
        parent: int | None,
        via: EnteredVia | None,
    ) -> Literal["done", "fail", "stop"]:
        """Replay a pipeline along its line from the entry ``start`` (``None``: from the Trigger); ``stop`` is: the steps end in or before it. At a
        stage or a pipeline node the line goes on by its end or its output, at a branch node (ADR-168) by the port its step says."""
        visit = _Visit(graph["id"], level, parent, via)
        index = len(self.visits)
        self.visits.append(visit)
        edges, nodes = graph["edges"], {n["id"]: n for n in graph["nodes"]}
        line = Line(graph["nodes"], edges)
        entries = {e["id"]: e for e in chain}
        if start is not None:
            ahead = line.entries_ahead(chain, start)
            for entry in chain:
                if entry["id"] not in ahead:
                    visit.skipped += [entry["id"], *(a["id"] for a in entry["actions"])]
        trigger = next((n for n in graph["nodes"] if n["kind"] == NodeKind.TRIGGER), None)
        previous: tuple[str, str] | None = None
        # the line begins at the Trigger when the run does, and so does a start at the node the Trigger leads to (as it always did)
        after_trigger = line.first()
        from_trigger = start is None or (after_trigger is not None and start == after_trigger["id"])
        if from_trigger and trigger:
            visit.nodes.append(trigger["id"])
            previous = (trigger["id"], Ports.OUT)
        node = nodes[start] if start is not None else line.first()
        rule = LoopRule(
            line, chain, start
        )  # the rule of the engine's walk: where a line that comes back ends
        result: Literal["done", "fail", "stop"] = "done"
        ended = False
        for _ in range(MAX_ACTIONS):
            if node is None or not line.on_line(node) or not rule.enter(node["id"]):
                break
            if previous:
                visit.add_edge(edge_from(edges, *previous))
            visit.nodes.append(node["id"])
            if is_branch(node):
                taken = self.branches.get(node["id"])
                step = taken.popleft() if taken else None
                if (
                    step is None or step.port is None
                ):  # the run is in it, or an observed run ended there
                    result, ended = "stop", True
                    break
                visit.steps.append(step)
                if decides(node):
                    rule.decide()
                if _ended_on_purpose(step):
                    ended = True
                    break
                edge = edge_from(edges, node["id"], step.port)
                if edge is None:
                    result, ended = ("done" if open_end(step.port) else "fail"), True
                    break
                previous = (node["id"], step.port)
                node = nodes.get(edge["target_id"])
                continue
            entry = entries[node["id"]]
            if entry["kind"] == NodeKind.PIPELINE:
                called = self.graphs.get(entry["pipeline_id"] or "")
                if called is None:
                    result, ended = "stop", True
                    break
                inner = pipeline_chain(called["nodes"], called["edges"])
                sub = self._pipeline(
                    called,
                    inner,
                    None,
                    None,
                    level + 1,
                    index,
                    EnteredVia(graph_id=graph["id"], node_id=entry["id"]),
                )
                if sub != "done":
                    result, ended = sub, True
                    break
                previous = (entry["id"], Ports.OUT)
            else:
                first, action_id = action_id or entry["first_action_id"], None
                result = self._actions(visit, graph, nodes, entry, first, level, index)
                if result != "done":
                    ended = True
                    break
                previous = (entry["id"], Ports.END)
            node = line.after(node, previous[1])
        if not ended:
            end = edge_from(edges, *previous) if previous else None
            if end and nodes.get(end["target_id"], {}).get("kind") == NodeKind.COMPLETE:
                visit.add_edge(end)
                visit.nodes.append(end["target_id"])
        if level > 0:
            visit.outcome = (
                "pass" if result == "done" else "fail" if result == "fail" else self._open_outcome()
            )
        return result

    def _actions(
        self,
        visit: _Visit,
        graph: Raw,
        nodes: dict[str, Raw],
        stage: Raw,
        first: str | None,
        level: int,
        index: int,
    ) -> Literal["done", "fail", "stop"]:
        """The actions of a stage from ``first`` on along On Pass / On Error, like the engine does."""
        edges = graph["edges"]
        start = edge_from(edges, stage["id"], Ports.START)
        if first and start and start["target_id"] == first:
            visit.add_edge(start)
        action = first
        for _ in range(MAX_ACTIONS):
            if action is None:
                return "done"
            node = nodes[action]
            visit.nodes.append(action)
            if (
                node["kind"] != NodeKind.ACTION
            ):  # an If or a Switch between the actions (ADR-168): the step it left says the port
                taken = self.branches.get(action)
                step = taken.popleft() if taken else None
                if (
                    step is None or step.port is None
                ):  # the run is in it, or an observed run ended there
                    return "stop"
                visit.steps.append(step)
                if _ended_on_purpose(step):
                    return "done"
                edge = edge_from(edges, action, step.port)
                if edge is None:
                    return "done" if open_end(step.port) else "fail"
                visit.add_edge(edge)
                target = nodes[edge["target_id"]]
                action = target["id"] if _in_stage(target) else None
                continue
            if node["definition_id"]:
                run = self._take(action, node["definition_id"])
                if run is None:
                    if self.status == RunStatus.RUNNING and self.cursor >= len(self.groups):
                        self._definition(graph, node, [], level + 1, index)
                    return "stop"
                passed = self._definition(graph, node, run, level + 1, index)
                if passed is None:
                    return "stop"
            else:
                passed = True
            edge = edge_from(edges, action, Ports.PASS if passed else Ports.ERROR)
            if edge is None:
                return "fail"
            visit.add_edge(edge)
            target = nodes[edge["target_id"]]
            action = target["id"] if _in_stage(target) else None
        return "stop"

    def _take(self, action_id: str, definition_id: str) -> list[ExecutionStepRead] | None:
        if self.cursor >= len(self.groups):
            return None
        group = self.groups[self.cursor]
        if group[0].action_id != action_id or group[0].definition_id != definition_id:
            return None
        self.cursor += 1
        return group

    def _definition(
        self, graph: Raw, action: Raw, group: list[ExecutionStepRead], level: int, parent: int
    ) -> bool | None:
        """Add the visit of one run through an action definition; True/False: it passed/failed,
        None: it did not come to its end."""
        definition = self.graphs[action["definition_id"]]
        visit = _Visit(
            definition["id"],
            level,
            parent,
            EnteredVia(graph_id=graph["id"], node_id=action["id"]),
            steps=group,
        )
        self.visits.append(visit)
        edges = definition["edges"]
        for step, following in pairwise(group):
            edge = edge_from(edges, step.node_id, step.port or "")
            if edge and edge["target_id"] == following.node_id:
                visit.add_edge(edge)
        visit.nodes = [s.node_id for s in group]
        if not group:
            visit.outcome = "running"
            return None
        last = group[-1]
        passed: bool | None
        if last.kind == NodeKind.OUTPUT:
            passed = last.outcome == "pass"
        else:
            onward = edge_from(edges, last.node_id, last.port or "")
            # no edge: the action ended in a dead end, or where a Switch ended it on purpose (the fallback None, ADR-167)
            passed = _ended_on_purpose(last) if onward is None else None
            if onward is not None and self.status == RunStatus.RUNNING:
                visit.add_edge(onward)  # it is in the node the edge leads to
                visit.nodes.append(onward["target_id"])
        if passed is None:
            visit.outcome = self._open_outcome()
        else:
            visit.outcome = "pass" if passed else "fail"
            visit.left_port = "pass" if passed else "error"
        return passed


def build_flow(
    execution: ExecutionRead,
    snapshot_json: str,
    steps: list[ExecutionStepRead],
    outputs: bool,
    start: tuple[str | None, str | None],
    guard_state: str | None = None,
    enabled_now: dict[str, bool] | None = None,
) -> ExecutionFlow:
    """The flow of an execution from its snapshot, its steps and where it started (stage id, action id)."""
    try:
        snapshot: Raw = json.loads(snapshot_json)
    except ValueError:
        snapshot = {}
    snapshot.setdefault("nodes", [])
    root_id = snapshot.get("id") or execution.pipeline_id or "root"
    snapshot.setdefault("name", execution.pipeline_name)
    graphs = _graphs(snapshot, root_id)
    # a run that waits for the weighted quota is drawn as it stands: working, where its next action is (ADR-128)
    status = RunStatus.RUNNING if execution.status == RunStatus.WAITING else execution.status
    standalone = snapshot.get("standalone")
    if (
        standalone and standalone in graphs
    ):  # one action run by itself: its own graph is the root (ADR-089)
        graphs.pop(root_id, None)
        root_id = str(standalone)
        replay = _Replay(graphs, root_id, steps, status, start)
        replay.run_standalone(root_id)
    else:
        replay = _Replay(graphs, root_id, steps, status, start)
        replay.run()
    visits = _finish(replay.visits, execution)
    reached: dict[str, FlowReached] = {}
    for visit in visits:
        entry = reached.setdefault(visit.graph_id, FlowReached(nodes=[], edges=[]))
        entry.nodes += [n for n in dict.fromkeys(visit.nodes) if n not in entry.nodes]
        entry.edges += [e.id for e in visit.edges if e.id not in entry.edges]
    try:
        guards = json.loads(guard_state or "{}")
    except ValueError:
        guards = {}
    attached = [
        FlowAttachedGuard(
            id=str(g["id"]),
            guard_id=str(g.get("guard_id") or ""),
            name=str(g.get("name") or ""),
            scope_type=str(g.get("scope_type") or ""),
            scope_id=str(g.get("scope_id") or ""),
            graph_id=str(g.get("graph_id") or ""),
            enabled=(enabled_now or {}).get(str(g["id"]), bool(g.get("enabled", True))),
        )
        for g in snapshot.get("guards", [])
        if isinstance(g, dict) and g.get("id") and g.get("scope_id")
    ]
    return ExecutionFlow(
        attached_guards=attached,
        guards=guards if isinstance(guards, dict) else {},
        execution=execution,
        root_graph_id=root_id,
        graphs={
            i: FlowGraph(
                id=i,
                kind=g["kind"],
                name=g["name"],
                nodes=[FlowNode.model_validate(n) for n in g["nodes"]],
                edges=[FlowEdge.model_validate(e) for e in g["edges"]],
            )
            for i, g in graphs.items()
        },
        steps=[
            FlowStepRead(
                **{**s.model_dump(), "output": s.output if outputs else ""},
                output_length=len(s.output),
                output_included=outputs,
            )
            for s in steps
        ],
        visits=visits,
        reached=reached,
    )


def _finish(replayed: list[_Visit], execution: ExecutionRead) -> list[FlowVisit]:
    """The visits as models; a pipeline visit spans the steps of everything entered from it."""
    spans: list[list[ExecutionStepRead]] = [list(v.steps) for v in replayed]
    for i in range(len(replayed) - 1, 0, -1):
        parent = replayed[i].parent
        if parent is not None:
            spans[parent] += spans[i]
    out = []
    for i, v in enumerate(replayed):
        steps = spans[i]
        started: datetime | None = min((s.started_at for s in steps), default=None)
        finished: datetime | None = max((s.finished_at for s in steps), default=None)
        if i == 0:
            started, finished = execution.started_at, execution.finished_at
        out.append(
            FlowVisit(
                index=i,
                parent=v.parent,
                graph_id=v.graph_id,
                level=v.level,
                entered_via=v.via,
                nodes=v.nodes,
                edges=[
                    TraversedEdge.model_validate({**e, "count": v.counts.get(e["id"], 1)})
                    for e in v.edges
                ],
                skipped_nodes=v.skipped,
                outcome=v.outcome,
                left_port=v.left_port,
                first_seq=min((s.seq for s in steps), default=None),
                last_seq=max((s.seq for s in steps), default=None),
                started_at=started,
                finished_at=finished,
            )
        )
    return out
