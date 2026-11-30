"""Every kind the "+" menu offers can be created in a graph of a scope it is offered in (the menu, the registry and the
database check agree); a kind in the menu that the database refuses is a node that cannot be added."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from alembic import command
from openartifact.graph.node_types import NODE_TYPES
from tests.helpers import alembic_config, graph_url, post

_MENU = [
    (t.kind.value, scope.value) for t in NODE_TYPES.values() if t.addable for scope in t.scopes
]
_GUARD_ONLY = {
    "sqlite",
    "sqlite_tool",
}  # offered only in the action of a guard (their manifest's purposes)


@pytest.mark.parametrize(("kind", "scope"), _MENU)
def test_each_menu_entry_can_be_added(client: TestClient, kind: str, scope: str) -> None:
    if scope == "pipeline":
        graph = post(client, "/api/pipelines", name="P")
    else:
        purpose = "guard" if kind in _GUARD_ONLY else "pipeline"
        graph = post(client, "/api/actions", name="A", purpose=purpose)
    created = client.post(f"{graph_url(graph)}/nodes", json={"kind": kind})
    assert created.status_code == 201, created.text
    assert created.json()["kind"] == kind


def test_migration_0086_allows_keenable_search_and_the_downgrade_removes_it(
    at_revision: Callable[[str], Path],
) -> None:
    db = at_revision("0085")
    insert = "INSERT INTO graph_nodes (id, graph_id, kind, name) VALUES (?, 'g', ?, ?)"
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO graphs (id, name, slug, kind) VALUES ('g', 'G', 'g', 'action')")
        with pytest.raises(
            sqlite3.IntegrityError, match=r"CHECK constraint failed: ck_graph_nodes_kind"
        ):
            conn.execute(insert, ("k", "keenable_search", "K"))
    command.upgrade(alembic_config(), "0086")
    with sqlite3.connect(db) as conn:
        conn.execute(insert, ("k", "keenable_search", "K"))
        conn.execute(insert, ("t", "tavily_tool", "T"))
    command.downgrade(alembic_config(), "0085")
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT id FROM graph_nodes").fetchall() == [("t",)]
    command.upgrade(alembic_config(), "head")


def test_migration_0087_allows_script_and_the_downgrade_removes_it(
    at_revision: Callable[[str], Path],
) -> None:
    db = at_revision("0086")
    insert = "INSERT INTO graph_nodes (id, graph_id, kind, name) VALUES (?, 'g', ?, ?)"
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO graphs (id, name, slug, kind) VALUES ('g', 'G', 'g', 'action')")
        with pytest.raises(
            sqlite3.IntegrityError, match=r"CHECK constraint failed: ck_graph_nodes_kind"
        ):
            conn.execute(insert, ("s", "script", "S"))
    command.upgrade(alembic_config(), "0087")
    with sqlite3.connect(db) as conn:
        conn.execute(insert, ("s", "script", "S"))
        conn.execute(insert, ("c", "code", "C"))
        conn.execute(
            "INSERT INTO graph_edges (id, graph_id, source_id, source_port, target_id, target_port) "
            "VALUES ('e', 'g', 'c', 'pass', 's', 'in')"
        )
    command.downgrade(alembic_config(), "0086")
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT id FROM graph_nodes").fetchall() == [("c",)]
        assert conn.execute("SELECT count(*) FROM graph_edges").fetchone() == (0,)
    command.upgrade(alembic_config(), "head")
