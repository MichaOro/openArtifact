"""Migration 0106: the two tables of watching a card and of what was missed on watched cards (ADR-149)."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest

from alembic import command
from tests.helpers import alembic_config


def _tables(db: Path) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_migration_0106_makes_the_two_tables_and_the_downgrade_takes_them_away(
    at_revision: Callable[[str], Path],
) -> None:
    db = at_revision("0105")
    assert not {"card_watches", "missed_notifications"} & _tables(db)
    command.upgrade(alembic_config(), "0106")
    assert {"card_watches", "missed_notifications"} <= _tables(db)
    with sqlite3.connect(db) as conn:
        watch = [(r[1], r[5]) for r in conn.execute("PRAGMA table_info(card_watches)")]
        assert watch == [("person", 1), ("task_id", 2), ("types", 0), ("created_at", 0)]
        missed = [r[1] for r in conn.execute("PRAGMA table_info(missed_notifications)")]
        assert missed == ["id", "person", "task_id", "type", "actor_kind", "hint", "created_at"]
    command.downgrade(alembic_config(), "0105")
    assert not {"card_watches", "missed_notifications"} & _tables(db)
    command.upgrade(alembic_config(), "head")


def test_a_watch_and_a_missed_row_go_with_their_card(at_revision: Callable[[str], Path]) -> None:
    db = at_revision("0105")
    command.upgrade(alembic_config(), "0106")
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        lane = conn.execute("SELECT key FROM lanes LIMIT 1").fetchone()[0]
        conn.execute(
            "INSERT INTO tasks (id, number, title, status, created_at, updated_at) "
            "VALUES ('t1', 1, 'A card', ?, '2026-12-01 08:00:00', '2026-12-01 08:00:00')",
            (lane,),
        )
        conn.execute(
            "INSERT INTO card_watches (person, task_id, types, created_at) "
            "VALUES ('owner', 't1', '[\"lane\"]', '2026-12-01 08:00:00')"
        )
        conn.execute(
            "INSERT INTO missed_notifications (id, person, task_id, type, actor_kind, hint, created_at) "
            "VALUES ('m1', 'owner', 't1', 'lane', 'api', 'Done', '2026-12-01 08:00:00')"
        )
        with pytest.raises(sqlite3.IntegrityError):  # one watch per person and card
            conn.execute(
                "INSERT INTO card_watches (person, task_id, types, created_at) "
                "VALUES ('owner', 't1', '[]', '2026-12-01 08:00:00')"
            )
        conn.execute("DELETE FROM tasks WHERE id = 't1'")
        assert conn.execute("SELECT count(*) FROM card_watches").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM missed_notifications").fetchone() == (0,)
