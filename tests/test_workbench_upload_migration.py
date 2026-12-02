"""Migration 0101 (card #368): the uploads of the Workbench, with the guard views installed, the rows of the nodes kept, and the downgrade."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest

from alembic import command
from tests.helpers import alembic_config

TAIL = "'md', 1, 'x', x'00', '2026-01-01', '2026-01-01')"
NODE_OLD = (
    "INSERT INTO workbench_files (id, task_id, execution_id, node_id, node_name, path, path_key, format, size, sha256, content, "
    "created_at, modified_at) VALUES ('f1', 't', 'e', 'n', 'Keep', 'a.md', 'a.md', " + TAIL
)
NODE_NEW = (
    "INSERT INTO workbench_files (id, task_id, execution_id, source, node_id, node_name, path, path_key, format, size, sha256, content, "
    "created_at, modified_at) VALUES ('f1', 't', 'e', 'node', 'n', 'Keep', 'a.md', 'a.md', " + TAIL
)
ROW = (
    "INSERT INTO workbench_files (id, task_id, execution_id, source, node_id, node_name, path, path_key, format, size, sha256, content, "
    "created_at, modified_at) VALUES (?, 't', ?, ?, '', '', ?, ?, " + TAIL
)


def _card(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO tasks (id, title, status, number, created_by, created_at) "
        "VALUES ('t', 'Card', 'backlog', 1, 'mcp', '2026-01-01')"
    )
    conn.execute(
        "INSERT INTO executions (id, task_id, number, status, started_by, step_count, created_at, started_at) "
        "VALUES ('e', 't', 1, 'done', 'user', 0, '2026-01-01', '2026-01-01')"
    )


def test_migration_0101_keeps_the_node_files_and_allows_an_upload_without_an_execution(
    at_revision: Callable[[str], Path],
) -> None:
    from openartifact.engine.guard_views import install as install_guard_views

    db = at_revision("0100")
    install_guard_views(db)
    with sqlite3.connect(db) as conn:
        _card(conn)
        conn.execute(NODE_OLD)
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='view'").fetchone()[0], (
            "the test has guard views installed"
        )
    command.upgrade(alembic_config(), "0101")
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        assert conn.execute("SELECT id, source, execution_id FROM workbench_files").fetchall() == [
            ("f1", "node", "e")
        ]
        columns = {r[1]: r for r in conn.execute("PRAGMA table_info(workbench_files)")}
        assert columns["execution_id"][3] == 0, "an upload has no execution"
        assert columns["source"][3] == 1
        ondelete = {r[2]: r[6] for r in conn.execute("PRAGMA foreign_key_list(workbench_files)")}
        assert ondelete == {"tasks": "CASCADE", "executions": "CASCADE"}
        indexes = {r[1]: r[2] for r in conn.execute("PRAGMA index_list(workbench_files)")}
        assert indexes["ux_workbench_files_task_path"] == 1, "one file per card and path"
        assert "ix_workbench_files_execution" in indexes
        conn.execute(ROW, ("f2", None, "upload", "b.md", "b.md"))
        with pytest.raises(sqlite3.IntegrityError, match=r"ck_workbench_files_owner"):
            conn.execute(ROW, ("f3", None, "node", "c.md", "c.md"))
        with pytest.raises(sqlite3.IntegrityError, match=r"ck_workbench_files_owner"):
            conn.execute(ROW, ("f4", "e", "upload", "d.md", "d.md"))
        with pytest.raises(sqlite3.IntegrityError, match=r"ck_workbench_files_source"):
            conn.execute(ROW, ("f5", None, "other", "e.md", "e.md"))
        with pytest.raises(sqlite3.IntegrityError, match=r"UNIQUE constraint failed"):
            conn.execute(ROW, ("f6", None, "upload", "B.md", "b.md"))
        conn.execute("DELETE FROM executions WHERE id = 'e'")
        assert [r[0] for r in conn.execute("SELECT id FROM workbench_files")] == ["f2"], (
            "the execution takes its own files and leaves the upload"
        )
        conn.execute("DELETE FROM tasks WHERE id = 't'")
        assert conn.execute("SELECT COUNT(*) FROM workbench_files").fetchone() == (0,)


def test_the_downgrade_of_0101_drops_the_uploads_and_keeps_the_node_files(
    at_revision: Callable[[str], Path],
) -> None:
    from openartifact.engine.guard_views import install as install_guard_views

    db = at_revision("0101")
    install_guard_views(db)
    with sqlite3.connect(db) as conn:
        _card(conn)
        conn.execute(NODE_NEW)
        conn.execute(ROW, ("f2", None, "upload", "b.md", "b.md"))
    command.downgrade(alembic_config(), "0100")
    with sqlite3.connect(db) as conn:
        assert [r[0] for r in conn.execute("SELECT id FROM workbench_files")] == ["f1"]
        columns = {r[1]: r for r in conn.execute("PRAGMA table_info(workbench_files)")}
        assert "source" not in columns
        assert columns["execution_id"][3] == 1, "a file needs an execution again"
        indexes = {r[1]: r[2] for r in conn.execute("PRAGMA index_list(workbench_files)")}
        assert indexes["ux_workbench_files_task_path"] == 1
    command.upgrade(alembic_config(), "head")
