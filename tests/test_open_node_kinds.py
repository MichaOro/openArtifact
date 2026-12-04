"""The kind of a stored node is open (ADR-131, addendum 7, A5): the database no longer lists the kinds; the application accepts a kind on
write only if it is registered, and reads a stored node of an unregistered kind (its distribution was removed) as an unknown kind."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker

from alembic import command
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.database import create_engine_for
from openartifact.distribution import DISTRIBUTION
from openartifact.engine.guard_views import install as install_guard_views
from openartifact.engine.runner import _unknown_kind
from openartifact.graph import kind_slots
from openartifact.graph.node_types import node_type, step_icon, unknown_type
from openartifact.graph.repository import GraphRepository, NodeError
from openartifact.graph.schemas import NodeCreate
from openartifact.models import GraphKind
from tests.helpers import alembic_config, graph_url, post
from tests.test_node_kinds_slots import NOTE as SHIPPED_NOTE
from tests.test_node_kinds_slots import directory, extra

NOTE: dict[str, Any] = {
    **SHIPPED_NOTE,
    "settings": [
        {**cast(list[dict[str, Any]], SHIPPED_NOTE["settings"])[0], "stored_in": "config"}
    ],
}

INSERT = "INSERT INTO graph_nodes (id, graph_id, kind, name) VALUES (?, 'g', ?, ?)"


@pytest.fixture(autouse=True)
def _clean_tables() -> Iterator[None]:
    yield
    kind_slots.activate(kind_slots.KindSet())


@pytest.fixture
def with_distributions(monkeypatch: pytest.MonkeyPatch) -> Callable[[list[Any]], None]:
    def announce(found: list[Any]) -> None:
        monkeypatch.setattr("openartifact.distribution.discover", lambda group: found)

    return announce


def _views(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")}


# ── the migration ─────────────────────────────────────────────────────


def test_migration_0103_removes_the_check_keeps_the_rows_and_the_views_come_back(
    at_revision: Callable[[str], Path],
) -> None:
    db = at_revision("0102")
    install_guard_views(db)
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO graphs (id, name, slug, kind) VALUES ('g', 'G', 'g', 'action')")
        conn.execute(INSERT, ("c", "code", "C"))
        with pytest.raises(sqlite3.IntegrityError, match=r"ck_graph_nodes_kind"):
            conn.execute(INSERT, ("x", "extra_note", "X"))
        views = _views(conn)
    assert views, "the test has guard views installed"
    command.upgrade(alembic_config(), "0103")
    with sqlite3.connect(db) as conn:
        (sql,) = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'graph_nodes'").fetchone()
        assert "ck_graph_nodes_kind" not in sql
        conn.execute(INSERT, ("x", "extra_note", "X"))
        assert {r[0] for r in conn.execute("SELECT id FROM graph_nodes")} == {"c", "x"}
        conn.execute("DELETE FROM graph_nodes WHERE id = 'x'")


def test_the_downgrade_puts_the_check_back_and_refuses_while_a_foreign_kind_is_stored(
    at_revision: Callable[[str], Path],
) -> None:
    db = at_revision("0103")
    install_guard_views(db)
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO graphs (id, name, slug, kind) VALUES ('g', 'G', 'g', 'action')")
        conn.execute(INSERT, ("c", "workbench", "C"))
        conn.execute(INSERT, ("x", "extra_note", "X"))
    with pytest.raises(RuntimeError, match=r"Nothing was deleted.*|extra_note"):
        command.downgrade(alembic_config(), "0102")
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchall() == [("0103",)]
        assert conn.execute("SELECT count(*) FROM graph_nodes").fetchone() == (2,)
        conn.execute("DELETE FROM graph_nodes WHERE id = 'x'")
    command.downgrade(alembic_config(), "0102")
    with sqlite3.connect(db) as conn:
        assert {r[0] for r in conn.execute("SELECT id FROM graph_nodes")} == {"c"}
        with pytest.raises(sqlite3.IntegrityError, match=r"ck_graph_nodes_kind"):
            conn.execute(INSERT, ("y", "extra_note", "Y"))
        conn.execute(INSERT, ("z", "repeat", "Z"))
    command.upgrade(alembic_config(), "head")


def test_the_refusal_names_the_foreign_kinds(at_revision: Callable[[str], Path]) -> None:
    db = at_revision("0103")
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO graphs (id, name, slug, kind) VALUES ('g', 'G', 'g', 'action')")
        conn.execute(INSERT, ("x", "extra_note", "X"))
    with pytest.raises(RuntimeError, match=r"\(extra_note\)"):
        command.downgrade(alembic_config(), "0102")


# ── a kind of a distribution is stored and read back ──────────────────


def _client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(_create_app(settings)) as c:
        yield c


def test_a_node_of_a_foreign_kind_is_saved_and_read_back(
    migrated_settings: Settings,
    with_distributions: Callable[[list[Any]], None],
    tmp_path: Path,
) -> None:
    with_distributions([extra(directory(tmp_path / "n", NOTE)), DISTRIBUTION])
    for c in _client(migrated_settings):
        action = post(c, "/api/actions", name="A", purpose="pipeline")
        created = c.post(f"{graph_url(action)}/nodes", json={"kind": "extra_note"})
        assert created.status_code == 201, created.text
        assert created.json()["kind"] == "extra_note"
        content = c.get(graph_url(action)).json()
        assert "extra_note" in {n["kind"] for n in content["nodes"]}
        patched = c.patch(
            f"{graph_url(action)}/nodes/{created.json()['id']}", json={"config": {"text": "hi"}}
        )
        assert patched.status_code == 200, patched.text
    with sqlite3.connect(migrated_settings.data_dir / migrated_settings.database_filename) as conn:
        assert conn.execute(
            "SELECT count(*) FROM graph_nodes WHERE kind = 'extra_note'"
        ).fetchone() == (1,)


# ── a stored kind nobody registers any more ───────────────────────────


def test_a_stored_node_of_an_unregistered_kind_is_shown_as_unknown_and_kept(
    migrated_settings: Settings,
    with_distributions: Callable[[list[Any]], None],
    tmp_path: Path,
) -> None:
    with_distributions([extra(directory(tmp_path / "n", NOTE)), DISTRIBUTION])
    for c in _client(migrated_settings):
        action = post(c, "/api/actions", name="A", purpose="pipeline")
        node = post(c, f"{graph_url(action)}/nodes", kind="extra_note", name="Kept")
    # the distribution is gone at the next start
    with_distributions([DISTRIBUTION])
    for c in _client(migrated_settings):
        got = c.get(graph_url(action))
        assert got.status_code == 200, got.text
        kept = next(n for n in got.json()["nodes"] if n["id"] == node["id"])
        assert (kept["kind"], kept["name"]) == ("extra_note", "Kept")
        assert c.get("/api/actions").status_code == 200
        assert c.get("/").status_code == 200
        for part in ("check", "neighbours", "contract", "uses", "versions"):
            answer = c.get(f"{graph_url(action)}/{part}")
            assert answer.status_code == 200, (part, answer.text)
        checked = c.get(f"{graph_url(action)}/check").json()
        assert checked  # the check answers instead of failing
        refused_publish = c.post(f"{graph_url(action)}/publish", json={})
        assert refused_publish.status_code in (409, 422), refused_publish.text
        assert "extra_note" in refused_publish.text
        moved = c.patch(f"{graph_url(action)}/nodes/{node['id']}", json={"x": 5})
        assert moved.status_code == 200, moved.text
        refused = c.post(f"{graph_url(action)}/nodes", json={"kind": "extra_note"})
        assert refused.status_code == 422  # a new node of it is not accepted
    assert step_icon("extra_note") is None
    with sqlite3.connect(migrated_settings.data_dir / migrated_settings.database_filename) as conn:
        assert conn.execute(
            "SELECT kind FROM graph_nodes WHERE id = ?", (node["id"],)
        ).fetchone() == ("extra_note",)


def test_the_repository_stores_only_a_registered_kind(
    migrated_settings: Settings,
    with_distributions: Callable[[list[Any]], None],
) -> None:

    with_distributions([DISTRIBUTION])
    for c in _client(migrated_settings):
        action = post(c, "/api/actions", name="A", purpose="pipeline")

    async def attempt() -> str:
        engine = create_engine_for(migrated_settings)
        try:
            async with async_sessionmaker(engine)() as session:
                repo = GraphRepository(session)
                graph = await repo.get(action["id"])
                assert graph is not None and graph.kind == GraphKind.ACTION
                body = NodeCreate.model_construct(kind="extra_note", name=None, x=0.0, y=0.0)
                try:
                    await repo.add_node(graph, body)
                except NodeError as error:
                    return str(error)
                return ""
        finally:
            await engine.dispose()

    assert asyncio.run(attempt()) == "The node kind 'extra_note' is not registered"


def test_a_node_of_an_unregistered_kind_fails_its_step_and_the_check_names_it() -> None:

    result = asyncio.run(_unknown_kind({"kind": "extra_note"}, None))  # type: ignore[arg-type]
    assert result.outcome == "fail"
    assert "'extra_note' is not registered" in (result.reason or "")
    assert (
        node_type("extra_note").label
        == unknown_type("extra_note").label
        == "Unknown kind 'extra_note'"
    )
