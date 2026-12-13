"""Migrations 0110 and 0111 (card #653, ADR-182): the table of the cards that wait for their children, made with the guard views installed (they are dropped and
made again at the start), a row that goes with its card, and a downgrade that drops the table and nothing else; the column of the queued continuation."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest

from alembic import command
from tests.helpers import alembic_config

ROW = (
    "INSERT INTO card_waits (task_id, block, mode, execution_id, parked_at, wake_count, wake_from, wake_at, wake_place) "
    "VALUES ('t', '{}', 'all_done', 'e', '2026-01-01', 2, 7, '2026-01-02', NULL)"
)


def _card(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO tasks (id, title, status, number, created_by, created_at) "
        "VALUES ('t', 'Card', 'backlog', 1, 'mcp', '2026-01-01')"
    )


def _views(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='view'").fetchone()[0])


def test_migration_0110_makes_the_table_with_the_guard_views_installed_and_the_row_goes_with_its_card(
    at_revision: Callable[[str], Path],
) -> None:
    from openartifact.engine.guard_views import install as install_guard_views

    db = at_revision("0109")
    install_guard_views(db)
    with sqlite3.connect(db) as conn:
        _card(conn)
        assert _views(conn), "the test has guard views installed"
        assert not conn.execute("PRAGMA table_info(card_waits)").fetchall(), (
            "0109 has no such table"
        )
    command.upgrade(alembic_config(), "0110")
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        assert _views(conn) == 0, "the views are dropped; the start makes them again"
        columns = {r[1]: r for r in conn.execute("PRAGMA table_info(card_waits)")}
        assert list(columns) == [
            "task_id",
            "block",
            "mode",
            "execution_id",
            "parked_at",
            "wake_count",
            "wake_from",
            "wake_at",
            "wake_place",
        ]
        assert columns["task_id"][5] == 1, "the card is the primary key: one row for a card"
        assert columns["wake_count"][3] == 1, "a count is never empty"
        conn.execute("INSERT INTO card_waits (task_id) VALUES ('t')")
        assert conn.execute("SELECT wake_count FROM card_waits").fetchone() == (0,), (
            "no wake is the default"
        )
        conn.execute("DELETE FROM card_waits")
        conn.execute(ROW)
        with pytest.raises(sqlite3.IntegrityError, match=r"UNIQUE constraint failed"):
            conn.execute(ROW)
        ondelete = {r[2]: r[6] for r in conn.execute("PRAGMA foreign_key_list(card_waits)")}
        assert ondelete == {"tasks": "CASCADE"}
        conn.execute("DELETE FROM tasks WHERE id = 't'")
        assert conn.execute("SELECT COUNT(*) FROM card_waits").fetchone() == (0,)
        with pytest.raises(sqlite3.IntegrityError, match=r"FOREIGN KEY constraint failed"):
            conn.execute(ROW)


def test_the_downgrade_of_0110_drops_the_table_and_leaves_the_cards(
    at_revision: Callable[[str], Path],
) -> None:
    from openartifact.engine.guard_views import install as install_guard_views

    db = at_revision("0110")
    install_guard_views(db)
    with sqlite3.connect(db) as conn:
        _card(conn)
        conn.execute(ROW)
        assert _views(conn), "the test has guard views installed"
    command.downgrade(alembic_config(), "0109")
    with sqlite3.connect(db) as conn:
        assert not conn.execute("PRAGMA table_info(card_waits)").fetchall()
        assert conn.execute("SELECT COUNT(*) FROM tasks").fetchone() == (1,), "the card stays"
    command.upgrade(alembic_config(), "head")
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM card_waits").fetchone() == (0,)


def test_migration_0111_adds_the_continuation_to_a_row_that_is_there_and_keeps_the_rest(
    at_revision: Callable[[str], Path],
) -> None:
    from openartifact.engine.guard_views import install as install_guard_views

    db = at_revision("0110")
    install_guard_views(db)
    with sqlite3.connect(db) as conn:
        _card(conn)
        conn.execute(ROW)
        assert _views(conn), "the test has guard views installed"
    command.upgrade(alembic_config(), "0111")
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        assert _views(conn) == 0, "the views are dropped; the start makes them again"
        columns = {r[1]: r for r in conn.execute("PRAGMA table_info(card_waits)")}
        assert list(columns)[-1] == "continuing_id" and len(columns) == 10
        assert columns["continuing_id"][3] == 0, "it is empty while nothing is queued"
        assert conn.execute(
            "SELECT wake_count, wake_from, mode, continuing_id FROM card_waits"
        ).fetchone() == (2, 7, "all_done", None), "the row that was there is as it was"
        conn.execute("UPDATE card_waits SET continuing_id = 'queued-run'")
        ondelete = {r[2]: r[6] for r in conn.execute("PRAGMA foreign_key_list(card_waits)")}
        assert ondelete == {"tasks": "CASCADE"}
        conn.execute("DELETE FROM tasks WHERE id = 't'")
        assert conn.execute("SELECT COUNT(*) FROM card_waits").fetchone() == (0,)


def test_the_downgrade_of_0111_drops_the_column_and_keeps_the_rows(
    at_revision: Callable[[str], Path],
) -> None:
    from openartifact.engine.guard_views import install as install_guard_views

    db = at_revision("0111")
    install_guard_views(db)
    with sqlite3.connect(db) as conn:
        _card(conn)
        conn.execute(ROW)
        conn.execute("UPDATE card_waits SET continuing_id = 'queued-run'")
        assert _views(conn), "the test has guard views installed"
    command.downgrade(alembic_config(), "0110")
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        columns = [r[1] for r in conn.execute("PRAGMA table_info(card_waits)")]
        assert "continuing_id" not in columns and len(columns) == 9
        assert conn.execute("SELECT wake_count, mode FROM card_waits").fetchone() == (2, "all_done")
        ondelete = {r[2]: r[6] for r in conn.execute("PRAGMA foreign_key_list(card_waits)")}
        assert ondelete == {"tasks": "CASCADE"}, "the rebuild keeps the row with its card"
    command.upgrade(alembic_config(), "head")
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT continuing_id FROM card_waits").fetchone() == (None,)
