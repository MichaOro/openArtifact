"""Migration 0107 (card #633, ADR-176): the pools of tags of the management pages, with the guard views installed; the tags pipelines and
actions carried become tags of the pool of their page, and the downgrade writes them back into ``graphs.tags``."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest

from alembic import command
from tests.helpers import alembic_config

STAMP = "2026-01-01 10:00:00.000000"
GRAPH = (
    "INSERT INTO graphs (id, name, status, kind, slug, purpose, description, tags, created_at, updated_at) "
    "VALUES (?, ?, 'draft', ?, ?, 'pipeline', '', ?, ?, ?)"
)


def _graph(conn: sqlite3.Connection, graph_id: str, kind: str, tags: object, created: str) -> None:
    raw = tags if isinstance(tags, str) else json.dumps(tags)
    conn.execute(GRAPH, (graph_id, graph_id, kind, graph_id, raw, created, STAMP))


def _views_installed(db: Path) -> None:
    from openartifact.engine.guard_views import install as install_guard_views

    install_guard_views(db)
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='view'").fetchone()[0], (
            "the test has guard views installed"
        )


def _carried(conn: sqlite3.Connection) -> dict[str, list[str]]:
    rows = conn.execute(
        "SELECT l.graph_id, t.name FROM page_tag_links l JOIN page_tags t ON t.id = l.tag_id "
        "ORDER BY l.graph_id, l.position"
    ).fetchall()
    found: dict[str, list[str]] = {}
    for graph_id, name in rows:
        found.setdefault(graph_id, []).append(name)
    return found


def test_migration_0107_carries_the_tags_of_pipelines_and_actions_into_the_pool_of_their_page(
    at_revision: Callable[[str], Path],
) -> None:
    db = at_revision("0106")
    _views_installed(db)
    with sqlite3.connect(db) as conn:
        _graph(conn, "p-old", "pipeline", ["Epic", "Release"], "2026-01-01 08:00:00.000000")
        _graph(
            conn,
            "p-new",
            "pipeline",
            ["epic", " analysis  team ", "EPIC"],
            "2026-01-02 08:00:00.000000",
        )
        _graph(conn, "a-one", "action", ["Epic"], "2026-01-01 09:00:00.000000")
        _graph(conn, "a-none", "action", [], "2026-01-01 09:00:00.000000")
        _graph(conn, "a-junk", "action", "not json", "2026-01-01 09:00:00.000000")
    command.upgrade(alembic_config(), "0107")
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        pools = sorted(conn.execute("SELECT page, name FROM page_tags").fetchall())
        assert pools == [
            ("actions", "Epic"),
            ("pipelines", "Epic"),
            ("pipelines", "Release"),
            ("pipelines", "analysis team"),
        ], (
            "one tag per page and name ignoring case, spelt as the oldest graph spelt it; the same name on two pages is two tags"
        )
        assert _carried(conn) == {
            "a-one": ["Epic"],
            "p-new": ["Epic", "analysis team"],
            "p-old": ["Epic", "Release"],
        }
        mirrors = dict(conn.execute("SELECT id, tags FROM graphs").fetchall())
        assert json.loads(mirrors["p-new"]) == ["Epic", "analysis team"], (
            "the list the API reads is the pool's spelling"
        )
        assert json.loads(mirrors["a-none"]) == []
        assert json.loads(mirrors["a-junk"]) == [], (
            "a value that is no list (the code could not read it) becomes an empty list and carries no tag"
        )
        assert {r[0] for r in conn.execute("SELECT updated_at FROM graphs")} == {STAMP}, (
            "the change order of the pages does not move"
        )
        with pytest.raises(sqlite3.IntegrityError, match=r"UNIQUE constraint failed"):
            conn.execute(
                "INSERT INTO page_tags (id, page, name, created_at) VALUES ('x', 'pipelines', 'RELEASE', ?)",
                (STAMP,),
            )
        with pytest.raises(sqlite3.IntegrityError, match=r"ck_page_tags_page"):
            conn.execute(
                "INSERT INTO page_tags (id, page, name, created_at) VALUES ('y', 'cards', 'x', ?)",
                (STAMP,),
            )
        tag_id = conn.execute("SELECT id FROM page_tags WHERE page = 'actions'").fetchone()[0]
        with pytest.raises(sqlite3.IntegrityError, match=r"ck_page_tag_links_one_element"):
            conn.execute(
                "INSERT INTO page_tag_links (id, tag_id, position) VALUES ('l1', ?, 0)", (tag_id,)
            )
        conn.execute("DELETE FROM graphs WHERE id = 'a-one'")
        assert "a-one" not in _carried(conn), "a deleted graph takes its links along"
        conn.execute("DELETE FROM page_tags WHERE page = 'pipelines' AND name = 'Release'")
        assert _carried(conn)["p-old"] == ["Epic"], "a deleted tag takes its links along"


def test_the_downgrade_of_0107_writes_the_tags_back_into_the_graphs_and_drops_the_tables(
    at_revision: Callable[[str], Path],
) -> None:
    db = at_revision("0106")
    with sqlite3.connect(db) as conn:
        _graph(conn, "p", "pipeline", ["Epic", "Release"], STAMP)
        _graph(conn, "a", "action", ["Mail"], STAMP)
    command.upgrade(alembic_config(), "0107")
    _views_installed(db)
    with sqlite3.connect(db) as conn:
        # a change after the upgrade, as the code makes it: the pipeline lost "Epic", the action carries a new tag first
        conn.execute(
            "DELETE FROM page_tag_links WHERE graph_id = 'p' AND tag_id = "
            "(SELECT id FROM page_tags WHERE page = 'pipelines' AND name = 'Epic')"
        )
        conn.execute(
            "INSERT INTO page_tags (id, page, name, created_at) VALUES ('t-new', 'actions', 'Urgent', ?)",
            (STAMP,),
        )
        conn.execute(
            "INSERT INTO page_tag_links (id, tag_id, graph_id, position) VALUES ('l-new', 't-new', 'a', -1)"
        )
        conn.execute(
            "INSERT INTO page_tags (id, page, name, created_at) VALUES ('t-agent', 'agents', 'Lost', ?)",
            (STAMP,),
        )
    command.downgrade(alembic_config(), "0106")
    with sqlite3.connect(db) as conn:
        tags = {r[0]: json.loads(r[1]) for r in conn.execute("SELECT id, tags FROM graphs")}
        assert tags == {"p": ["Release"], "a": ["Urgent", "Mail"]}, (
            "the links decide, in their order"
        )
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert not {"page_tags", "page_tag_links"} & tables
    command.upgrade(alembic_config(), "head")
    with sqlite3.connect(db) as conn:
        assert _carried(conn) == {"a": ["Urgent", "Mail"], "p": ["Release"]}, "and up again"
