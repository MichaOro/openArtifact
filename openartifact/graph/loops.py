"""Which nodes of an action definition belong to the branch of a loop (card #238, ADR-121). Pure functions over plain node and edge dicts, no
database access: the check before a graph is published reads them, and the editor has a mirror of :func:`body_of` that a test holds equal.

A For Each leaves by ``each`` into its **branch** and the branch comes back to the input ``next``. The branch is everything the walk can reach
from the connection at ``each`` without going through the For Each itself: the nodes that run once for every item (and, where the branch can
leave early, whatever such an exit leads to).
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Mapping
from typing import Any, Final

from openartifact.graph.node_types import Ports
from openartifact.models import NodeKind

Edge = Mapping[str, Any]

#: The loop kinds, the output each leaves its branch by, and the names of ``${loop.NAME}`` the branch may read (cards #238 and #239).
LOOP_KINDS: Final[dict[str, tuple[str, tuple[str, ...]]]] = {
    NodeKind.FOR_EACH.value: (Ports.EACH, ("item", "index", "count")),
    NodeKind.REPEAT.value: (Ports.ROUND, ("round", "max_rounds")),
}
#: The loop kind that makes each name of ``${loop.NAME}``: ``round`` and ``max_rounds`` belong to a Repeat.
NAME_OF_KIND: Final[dict[str, str]] = {
    "item": NodeKind.FOR_EACH.value,
    "index": NodeKind.FOR_EACH.value,
    "count": NodeKind.FOR_EACH.value,
    "round": NodeKind.REPEAT.value,
    "max_rounds": NodeKind.REPEAT.value,
}


def body_of(edges: Iterable[Edge], loop_id: str, port: str) -> set[str]:
    """The ids of the nodes reached from the connection at ``port`` of ``loop_id``, without going through ``loop_id`` itself."""
    onward: dict[str, list[str]] = {}
    for edge in edges:
        onward.setdefault(str(edge["source_id"]), []).append(str(edge["target_id"]))
    seen: set[str] = set()
    queue = deque(
        str(e["target_id"])
        for e in edges
        if str(e["source_id"]) == loop_id and e["source_port"] == port
    )
    while queue:
        node = queue.popleft()
        if node in seen or node == loop_id:
            continue
        seen.add(node)
        queue.extend(onward.get(node, []))
    return seen


def loop_nodes(nodes: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The loop nodes of a graph."""
    return [n for n in nodes if str(n["kind"]) in LOOP_KINDS]


def bodies(nodes: Iterable[Mapping[str, Any]], edges: list[Edge]) -> dict[str, set[str]]:
    """The branch of every loop node of the graph, by the id of the loop node."""
    return {
        str(n["id"]): body_of(edges, str(n["id"]), LOOP_KINDS[str(n["kind"])][0])
        for n in loop_nodes(nodes)
    }
