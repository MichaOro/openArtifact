"""Migration 0109 (card #631, ADR-179): a persisted file of the Workbench, with the guard views installed, the rows of the nodes and the uploads
kept as they were, the new rules of the two checks, and the downgrade that keeps a persisted file as an upload."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest

from alembic import command
from tests.helpers import alembic_config

TAIL = "'md', 1, 'x', x'00', '2026-01-01', '2026-01-01')"
COLUMNS = (
    "id, task_id, execution_id, source, node_id, node_name, path, path_key, format, size, sha256, content, created_at, "
    "modified_at"
)
#: A row of 0108: a file a node wrote and an upload, both real.
ROW_OLD = f"INSERT INTO workbench_files ({COLUMNS}) VALUES (?, 't', ?, ?, ?, ?, ?, ?, " + TAIL
#: A row of 0109, with where a persisted file came from.
ROW_NEW = (
    f"INSERT INTO workbench_files ({COLUMNS}, origin_number, persisted_at) "
    "VALUES (?, 't', ?, ?, ?, ?, ?, ?, 'md', 1, 'x', x'00', '2026-01-01', '2026-01-01', ?, ?)"
)


def _card(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO tasks (id, title, status, number, created_by, created_at) "
        "VALUES ('t', 'Card', 'backlog', 1, 'mcp', '2026-01-01')"
    )
    conn.execute(
        "INSERT INTO executions (id, task_id, number, status, started_by, step_count, created_at, started_at) "
        "VALUES ('e', 't', 12, 'done', 'user', 0, '2026-01-01', '2026-01-01')"
    )


def _views(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='view'").fetchone()[0])


def test_migration_0109_keeps_the_rows_and_allows_a_persisted_file_without_an_execution(
    at_revision: Callable[[str], Path],
) -> None:
    from openartifact.engine.guard_views import install as install_guard_views

    db = at_revision("0108")
    install_guard_views(db)
    with sqlite3.connect(db) as conn:
        _card(conn)
        conn.execute(ROW_OLD, ("f1", "e", "node", "n", "Keep", "a.md", "a.md"))
        conn.execute(ROW_OLD, ("f2", None, "upload", "", "", "b.md", "b.md"))
        assert _views(conn), "the test has guard views installed"
    command.upgrade(alembic_config(), "0109")
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        rows = conn.execute(
            "SELECT id, source, execution_id, node_name, origin_number, persisted_at FROM workbench_files ORDER BY id"
        ).fetchall()
        assert rows == [
            ("f1", "node", "e", "Keep", None, None),
            ("f2", "upload", None, "", None, None),
        ]
        columns = {r[1]: r for r in conn.execute("PRAGMA table_info(workbench_files)")}
        assert columns["origin_number"][3] == 0 and columns["persisted_at"][3] == 0
        ondelete = {r[2]: r[6] for r in conn.execute("PRAGMA foreign_key_list(workbench_files)")}
        assert ondelete == {"tasks": "CASCADE", "executions": "CASCADE"}
        indexes = {r[1]: r[2] for r in conn.execute("PRAGMA index_list(workbench_files)")}
        assert indexes["ux_workbench_files_task_path"] == 1, "one file per card and path"
        assert "ix_workbench_files_execution" in indexes
        conn.execute(
            ROW_NEW, ("f3", None, "persisted", "n", "Keep", "c.md", "c.md", 12, "2026-02-01")
        )
        with pytest.raises(sqlite3.IntegrityError, match=r"ck_workbench_files_owner"):
            conn.execute(
                ROW_NEW, ("f4", "e", "persisted", "n", "Keep", "d.md", "d.md", 12, "2026-02-01")
            )
        with pytest.raises(sqlite3.IntegrityError, match=r"ck_workbench_files_owner"):
            conn.execute(ROW_NEW, ("f5", None, "node", "n", "Keep", "e.md", "e.md", None, None))
        with pytest.raises(sqlite3.IntegrityError, match=r"ck_workbench_files_source"):
            conn.execute(ROW_NEW, ("f6", None, "kept", "n", "Keep", "f.md", "f.md", None, None))
        with pytest.raises(sqlite3.IntegrityError, match=r"UNIQUE constraint failed"):
            conn.execute(
                ROW_NEW, ("f7", None, "persisted", "n", "Keep", "C.md", "c.md", 12, "2026-02-01")
            )
        conn.execute("DELETE FROM executions WHERE id = 'e'")
        assert [r[0] for r in conn.execute("SELECT id FROM workbench_files ORDER BY id")] == [
            "f2",
            "f3",
        ], "the execution takes its own file and leaves the upload and the persisted file"
        conn.execute("DELETE FROM tasks WHERE id = 't'")
        assert conn.execute("SELECT COUNT(*) FROM workbench_files").fetchone() == (0,)


def test_the_downgrade_of_0109_keeps_a_persisted_file_as_an_upload_and_the_rest_as_it_was(
    at_revision: Callable[[str], Path],
) -> None:
    from openartifact.engine.guard_views import install as install_guard_views

    db = at_revision("0109")
    install_guard_views(db)
    with sqlite3.connect(db) as conn:
        _card(conn)
        conn.execute(ROW_NEW, ("f1", "e", "node", "n", "Keep", "a.md", "a.md", None, None))
        conn.execute(ROW_NEW, ("f2", None, "upload", "", "", "b.md", "b.md", None, None))
        conn.execute(
            ROW_NEW, ("f3", None, "persisted", "n", "Keep", "c.md", "c.md", 12, "2026-02-01")
        )
        assert _views(conn), "the test has guard views installed"
    command.downgrade(alembic_config(), "0108")
    with sqlite3.connect(db) as conn:
        rows = conn.execute(
            "SELECT id, source, execution_id FROM workbench_files ORDER BY id"
        ).fetchall()
        assert rows == [("f1", "node", "e"), ("f2", "upload", None), ("f3", "upload", None)]
        columns = {r[1] for r in conn.execute("PRAGMA table_info(workbench_files)")}
        assert "origin_number" not in columns and "persisted_at" not in columns
        with pytest.raises(sqlite3.IntegrityError, match=r"ck_workbench_files_source"):
            conn.execute(ROW_OLD, ("f4", None, "persisted", "", "", "d.md", "d.md"))
        indexes = {r[1]: r[2] for r in conn.execute("PRAGMA index_list(workbench_files)")}
        assert indexes["ux_workbench_files_task_path"] == 1
    command.upgrade(alembic_config(), "head")
