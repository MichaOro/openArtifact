"""The order of a pipeline and the way through it. Pure functions over plain node/edge dicts.

A node is ``{"id", "kind", "stage_id", "name", "label", "definition_id", "seconds", "x", "y"}``, an
edge ``{"source_id", "source_port", "target_id", "target_port"}`` (see :mod:`.snapshot`). Every
output has one edge, so the stages from trigger to complete form a chain, unless a branch node sends the line two ways.
"""

from __future__ import annotations

from typing import Any

from openartifact.graph.node_types import Ports, node_type
from openartifact.models import NodeKind

Node = dict[str, Any]
Edge = dict[str, Any]


def edge_from(edges: list[Edge], node_id: str, port: str) -> Edge | None:
    """The edge leaving ``node_id`` at ``port``, if it is connected."""
    return next((e for e in edges if e["source_id"] == node_id and e["source_port"] == port), None)


def is_branch(node: Node) -> bool:
    """Whether a node decides which way the line of a pipeline goes on (an If or a Switch between the stages, ADR-168): a kind that lists a place
    in a pipeline (``pipeline_places``) and sits outside a stage."""
    return node.get("stage_id") is None and bool(node_type(node["kind"]).pipeline_places)


def decides(node: Node) -> bool:
    """Whether a node of the line chooses between ways: an If or a Switch. A Timer between the stages waits and goes on by its one output, so
    it decides nothing, and a way round that only a Timer lies on is no loop (ADR-168)."""
    return is_branch(node) and not any(
        open_end(port) for port in node_type(node["kind"]).leaving_outputs(node.get("config"))
    )


def open_end(port: str) -> bool:
    """Whether an output that is taken and has no connection is an open end and no failure: the output ``out`` of a Timer (ADR-168), as the ``end`` of a
    stage: the stage, or the line, ends there as passed. Every other output a run leaves a branch node by must be connected."""
    return port == Ports.OUT


class Line:
    """The line of a pipeline from its Trigger: the stages, the pipeline nodes and the branch nodes between them, as a graph (ADR-168).

    A stage leaves by its ``end``, a pipeline node by its ``out``, a branch node by the outputs its kind has for its settings (in the order of
    the kind, the error output last). Everything else (a Complete, an open end, a node of another kind) ends the line. Without a branch node
    the line is a path, and every answer is the one the chain gave before there were branch nodes.
    """

    def __init__(self, nodes: list[Node], edges: list[Edge]) -> None:
        self.nodes, self.edges = nodes, edges
        self.by_id = {n["id"]: n for n in nodes}
        self.trigger = next((n for n in nodes if n["kind"] == "trigger"), None)

    def on_line(self, node: Node | None) -> bool:
        """Whether the line goes through this node: a stage, a pipeline node or a branch node outside a stage."""
        return node is not None and (
            node["kind"] in (NodeKind.STAGE, NodeKind.PIPELINE) or is_branch(node)
        )

    def first(self) -> Node | None:
        """The node the Trigger leads to (of any kind)."""
        link = edge_from(self.edges, self.trigger["id"], Ports.OUT) if self.trigger else None
        return self.by_id.get(link["target_id"]) if link else None

    def ports(self, node: Node) -> list[str]:
        """The outputs the line may leave ``node`` by, in the order the walk takes them."""
        if node["kind"] == NodeKind.STAGE:
            return [Ports.END]
        if node["kind"] == NodeKind.PIPELINE:
            return [Ports.OUT]
        kind = node_type(node["kind"])
        config = node.get("config")
        ports = list(kind.leaving_outputs(config))
        if any(p.name == Ports.FAIL for p in kind.outputs) and not kind.port_hidden(
            config, Ports.FAIL
        ):
            ports.append(Ports.FAIL)
        return ports

    def after(self, node: Node, port: str) -> Node | None:
        """The node the output ``port`` of ``node`` leads to (``None``: nothing is connected)."""
        link = edge_from(self.edges, node["id"], port)
        return self.by_id.get(link["target_id"]) if link else None

    def reach(self, starts: list[Node | None]) -> list[Node]:
        """The nodes of the line a run can come to from ``starts`` (themselves included), each once, in the order of a walk that takes the outputs
        of a branch node in the order of its kind."""
        found: list[Node] = []
        seen: set[str] = set()
        stack = list(reversed(starts))
        while stack:
            node = stack.pop()
            if node is None or node["id"] in seen or not self.on_line(node):
                continue
            seen.add(node["id"])
            found.append(node)
            stack.extend(reversed([self.after(node, port) for port in self.ports(node)]))
        return found

    def has_branch(self) -> bool:
        """Whether a node that decides is on the line from the Trigger: the line is a graph then, and a loop through it can be valid."""
        return any(decides(n) for n in self.reach([self.first()]))

    def shape(self) -> tuple[list[tuple[Node, Node]], dict[str, list[Node]]]:
        """How the line from the Trigger is connected, for the check: ``(loops, joins)``.

        ``loops`` are the connections that lead back to a node the walk is still in (``(from, to)``), counted only when a branch node lies on the
        way round: a way back that no decision lies on is no loop, the walk stops there. ``joins`` are the nodes (stages, pipeline nodes, branch
        nodes) that more than one connection leads to, with the node each comes from (a way back is not one of them; a Complete is not on the
        line). A depth-first walk in the order of :meth:`reach`.
        """
        first = self.first()
        loops: list[tuple[Node, Node]] = []
        into: dict[str, list[Node]] = {}
        if first is None or not self.on_line(first):
            return loops, {}
        on_path = {first["id"]: 0}
        path = [first]
        seen = {first["id"]}
        stack = [(first, iter(self._targets(first)))]
        while stack:
            node, targets = stack[-1]
            target = next(targets, None)
            if target is None:
                stack.pop()
                path.pop()
                on_path.pop(node["id"], None)
                continue
            if target["id"] in on_path:  # a way back to a node the walk is in
                if any(decides(n) for n in path[on_path[target["id"]] :]):
                    loops.append((node, target))
                continue
            into.setdefault(target["id"], []).append(node)
            if target["id"] not in seen:
                seen.add(target["id"])
                on_path[target["id"]] = len(path)
                path.append(target)
                stack.append((target, iter(self._targets(target))))
        return loops, {i: sources for i, sources in into.items() if len(sources) > 1}

    def _targets(self, node: Node) -> list[Node]:
        """The nodes of the line the outputs of ``node`` lead to, one for each connection."""
        found = [self.after(node, port) for port in self.ports(node)]
        return [n for n in found if n is not None and self.on_line(n)]

    def entries_ahead(self, chain: list[dict[str, Any]], start_id: str | None) -> set[str]:
        """The ids of the entries a run that begins at the entry ``start_id`` (``None``: at the Trigger) can still come to, of the entries in
        ``chain``. Without a branch node that is the rest of the chain from ``start_id`` on, as it always was; with one it is what the line leads
        to from there (a loop may lead back to an entry before it)."""
        if start_id is None:
            return {entry["id"] for entry in chain}
        if not self.has_branch():
            at = next((i for i, entry in enumerate(chain) if entry["id"] == start_id), 0)
            return {entry["id"] for entry in chain[at:]}
        return {n["id"] for n in self.reach([self.by_id.get(start_id)]) if not is_branch(n)}

    def chain(self) -> list[dict[str, Any]]:
        """The entries a run can be at: the stages (with their actions) and the pipeline nodes of :meth:`reach` from the Trigger."""
        return [self.entry(n) for n in self.reach([self.first()]) if not is_branch(n)]

    def entry(self, node: Node) -> dict[str, Any]:
        """A stage or a pipeline node as an entry of the chain."""
        if node["kind"] == NodeKind.PIPELINE:
            return {
                "id": node["id"],
                "kind": NodeKind.PIPELINE,
                "name": node["label"],
                "pipeline_id": node["definition_id"],
                "first_action_id": None,
                "actions": [],
            }
        actions = sorted(
            (n for n in self.nodes if n["stage_id"] == node["id"] and n["kind"] == NodeKind.ACTION),
            key=lambda n: (n["x"], n["y"]),
        )
        start = edge_from(self.edges, node["id"], Ports.START)
        first = (
            start["target_id"]
            if start and self.by_id.get(start["target_id"], {}).get("stage_id") == node["id"]
            else (actions[0]["id"] if actions else None)
        )
        return {
            "id": node["id"],
            "kind": NodeKind.STAGE,
            "name": node["name"],
            "first_action_id": first,
            "actions": [{"id": a["id"], "name": a["label"]} for a in actions],
        }


class LoopRule:
    """When the walk of a line (the engine's, and the replay of it) must not go on to a node: the one rule for both.

    A line without a branch node is a path: a connection back to a node that was run, or that lies before the entry the walk began at, ends it.
    With a branch node a loop is valid: a node may be run again as long as a decision was taken since it was last run (a loop with no decision on
    it could never end). The step limit ends a loop that does not end.
    """

    def __init__(self, line: Line, chain: list[dict[str, Any]], start: str | None) -> None:
        self._visited: dict[str, int] = {}
        self._decided = 0
        at = next((i for i, entry in enumerate(chain) if entry["id"] == start), None)
        self._behind = (
            {entry["id"] for entry in chain[:at]}
            if at is not None and not line.has_branch()
            else set()
        )

    def decide(self) -> None:
        """A node that decides (an If or a Switch) decided."""
        self._decided += 1

    def enter(self, node_id: str) -> bool:
        """Whether the walk goes on to the node (and notes that it did)."""
        if node_id in self._behind or self._visited.get(node_id) == self._decided:
            return False
        self._visited[node_id] = self._decided
        return True


def pipeline_chain(nodes: list[Node], edges: list[Edge]) -> list[dict[str, Any]]:
    """The places a run of the pipeline can be at: its stages (with their actions) and pipeline nodes, each once.

    Follows trigger → stage or pipeline node → ... and, at a branch node (an If or a Switch between the stages), every output in the order of
    its kind. It stops at a complete, an open end or a node it has already seen. Without a branch node that is the order of the line, as it
    always was; with one it is the list of places in the order of a walk that takes the first output first. Stages that no path from the trigger
    leads to are not part of the pipeline. A pipeline node is an entry of kind ``pipeline`` named after the pipeline it calls (``pipeline_id``,
    ``None`` if none is set).
    """
    return Line(nodes, edges).chain()


def node_after(nodes: list[Node], edges: list[Edge], node_id: str, port: str) -> Node | None:
    """The node that follows ``node_id`` when the line leaves it by ``port`` (the ``end`` of a stage, the ``out`` of a pipeline node, the port a
    branch node decided on); ``None`` where nothing is connected or the node is not there."""
    line = Line(nodes, edges)
    node = line.by_id.get(node_id)
    return line.after(node, port) if node else None


def locate(snapshot: dict[str, Any], node_id: str | None) -> dict[str, Any]:
    """Where a node of a run is: the pipeline it belongs to, and the entry of the run's own pipeline
    that leads there (the node itself in the outermost pipeline, else the pipeline node that calls it)."""
    pipelines: dict[str, Any] = snapshot.get("pipelines", {})
    if node_id is None or any(n["id"] == node_id for n in snapshot["nodes"]):
        return {"pipeline_id": None, "pipeline_name": snapshot["name"], "entry_id": node_id}
    owner = next(
        (
            pid
            for pid, graph in pipelines.items()
            if any(n["id"] == node_id for n in graph["nodes"])
        ),
        None,
    )

    def reaches(pipeline_id: str, seen: frozenset[str]) -> bool:
        if pipeline_id == owner:
            return True
        graph = pipelines.get(pipeline_id)
        if graph is None or pipeline_id in seen:
            return False
        return any(
            n["kind"] == NodeKind.PIPELINE
            and n["definition_id"]
            and reaches(n["definition_id"], seen | {pipeline_id})
            for n in graph["nodes"]
        )

    entry = next(
        (
            e["id"]
            for e in pipeline_chain(snapshot["nodes"], snapshot["edges"])
            if e["kind"] == NodeKind.PIPELINE
            and e["pipeline_id"]
            and reaches(e["pipeline_id"], frozenset())
        ),
        None,
    )
    return {
        "pipeline_id": owner,
        "pipeline_name": pipelines[owner]["name"] if owner else snapshot["name"],
        "entry_id": entry,
    }
