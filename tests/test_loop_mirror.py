"""The editor's mirror of ``graph/loops.py`` (``static/js/editor/loop-model.js``) is held equal to the server's function (card #238, stage B): both read the
cases of ``tests/js/fixtures/loop-bodies.json``; ``tests/js/loop-model.test.mjs`` runs the JavaScript side."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from openartifact.graph.loops import LOOP_KINDS, bodies, body_of

FIXTURE = json.loads(
    (Path(__file__).parent / "js" / "fixtures" / "loop-bodies.json").read_text(encoding="utf-8")
)


def _graph(spec: dict[str, Any]) -> tuple[list[dict[str, str]], list[Mapping[str, Any]]]:
    nodes = []
    for text in spec["nodes"]:
        node_id, kind = text.split(":")
        nodes.append({"id": node_id, "kind": kind, "name": node_id})
    edges: list[Mapping[str, Any]] = [
        {"source_id": s, "source_port": sp, "target_id": t, "target_port": tp}
        for s, sp, t, tp in spec["edges"]
    ]
    return nodes, edges


def test_the_table_of_the_loop_kinds_is_the_one_the_editor_has() -> None:
    server = {
        kind: {"port": str(port), "names": list(names)}
        for kind, (port, names) in LOOP_KINDS.items()
    }
    assert server == FIXTURE["kinds"]


@pytest.mark.parametrize("spec", FIXTURE["cases"], ids=[c["name"] for c in FIXTURE["cases"]])
def test_the_server_finds_the_branch_the_editor_finds(spec: dict[str, Any]) -> None:
    nodes, edges = _graph(spec)
    for loop_id, expected in spec["body"].items():
        assert body_of(edges, loop_id, "each") == set(expected), loop_id
    assert {k: sorted(v) for k, v in bodies(nodes, edges).items()} == {
        k: sorted(v) for k, v in spec["body"].items()
    }
