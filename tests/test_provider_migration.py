"""Migration 0037: ``allow_private`` of a provider becomes ``allow_http`` (any address is fine now)."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path

from alembic import command
from tests.helpers import alembic_config

INSERT = (
    "INSERT INTO llm_providers (id, kind, name, base_url, allow_private, is_default, created_at, updated_at) "
    "VALUES (?, 'openai_compatible', ?, ?, ?, 0, '2026-01-01', '2026-01-01')"
)


def test_a_provider_on_http_keeps_working_after_the_upgrade_and_the_downgrade_restores_the_switch(
    at_revision: Callable[[str], Path],
) -> None:
    db = at_revision("0036")
    with sqlite3.connect(db) as conn:
        conn.execute(INSERT, ("p1", "Plain", "http://10.0.0.5:4000/v1", 1))
        conn.execute(INSERT, ("p2", "Secure", "https://llm.example/v1", 0))
        conn.execute(INSERT, ("p3", "Mixed", "HTTP://host/v1", 0))
    command.upgrade(alembic_config(), "0037")
    with sqlite3.connect(db) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(llm_providers)")}
        assert "allow_http" in columns and "allow_private" not in columns
        # an http address is confirmed by the upgrade (it worked before), an https one needs nothing
        assert dict(conn.execute("SELECT name, allow_http FROM llm_providers")) == {
            "Plain": 1,
            "Secure": 0,
            "Mixed": 1,
        }
        # the rest of the table stays as it was: names are still unique without regard to case
        found = conn.execute("SELECT id FROM llm_providers WHERE name = 'plain'").fetchall()
        assert found == [("p1",)]
    command.downgrade(alembic_config(), "0036")
    with sqlite3.connect(db) as conn:
        assert dict(conn.execute("SELECT name, allow_private FROM llm_providers")) == {
            "Plain": 1,
            "Secure": 0,
            "Mixed": 1,
        }
    command.upgrade(alembic_config(), "head")


# ── 0112: the interfaces a provider offers (ADR-184, card #665) ──────────────────────────────────────────────────────────


def _views(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'view'")}


def test_migration_0112_adds_the_column_with_the_views_installed_and_every_provider_keeps_working(
    at_revision: Callable[[str], Path],
) -> None:
    """``llm_providers.interfaces`` is text with the default ``{}`` (never empty); a provider of before has no entry, so it offers the
    one interface its own address implies. The guard views are dropped by the migration (made again at the start), the table keeps
    every other column and row, and a start after it is healthy."""
    from openartifact.engine import guard_views

    db = at_revision("0111")
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO llm_providers (id, kind, name, base_url, secret_name, allow_http, default_model, is_default, created_at, updated_at) "
            "VALUES ('p1', 'openai_compatible', 'Gateway', 'http://litellm:4000/v1', 'LLM_KEY', 1, 'small', 1, '2026-01-01', '2026-01-02')"
        )
        conn.execute(
            "INSERT INTO llm_providers (id, kind, name, is_default, created_at, updated_at) "
            "VALUES ('p2', 'openrouter', 'Router', 0, '2026-01-01', '2026-01-01')"
        )
        before = [r[1] for r in conn.execute("PRAGMA table_info(llm_providers)")]
        assert "interfaces" not in before, "0111 has no such column"
    guard_views.install(db)
    with sqlite3.connect(db) as conn:
        assert _views(conn) == set(guard_views.VIEWS), "the test has the guard views installed"

    command.upgrade(alembic_config(), "0112")
    with sqlite3.connect(db) as conn:
        columns = {r[1]: r for r in conn.execute("PRAGMA table_info(llm_providers)")}
        assert list(columns) == [*before, "interfaces"], "one column more, at the end, nothing else"
        assert columns["interfaces"][2] == "TEXT" and columns["interfaces"][3] == 1, (
            "text, never empty"
        )
        assert columns["interfaces"][4] == "'{}'", "the default is the empty mapping"
        rows = conn.execute(
            "SELECT name, base_url, secret_name, allow_http, default_model, is_default, interfaces FROM llm_providers ORDER BY name"
        ).fetchall()
        assert rows == [
            ("Gateway", "http://litellm:4000/v1", "LLM_KEY", 1, "small", 1, "{}"),
            ("Router", None, None, 0, None, 0, "{}"),
        ], "a provider of before is as it was, with no entry: its own address is its one interface"
        assert _views(conn) == set(), (
            "the views are dropped by the migration and made again at the start"
        )
        conn.execute(
            "INSERT INTO llm_providers (id, kind, name, is_default, created_at, updated_at) VALUES ('p3', 'openai_compatible', 'New', 0, '2026-01-01', '2026-01-01')"
        )
        assert conn.execute("SELECT interfaces FROM llm_providers WHERE id = 'p3'").fetchone() == (
            "{}",
        )
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == [], "no row lost its parent"
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    guard_views.install(db)
    with sqlite3.connect(db) as conn:
        assert _views(conn) == set(guard_views.VIEWS), "the views are made again without a problem"


def test_the_downgrade_of_0112_drops_the_column_with_the_views_installed_and_keeps_the_rows(
    at_revision: Callable[[str], Path],
) -> None:
    """Dropping a column rebuilds the table, which a view over it would block: the migration drops the views first. The rows stay."""
    from openartifact.engine import guard_views

    db = at_revision("0112")
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO llm_providers (id, kind, name, base_url, is_default, interfaces, created_at, updated_at) "
            "VALUES ('p1', 'openai_compatible', 'Gateway', 'https://llm.example/v1', 0, '{\"anthropic_messages\": {\"base_url\": \"https://llm.example\", \"key_header\": \"bearer\"}}', '2026-01-01', '2026-01-01')"
        )
        conn.execute(
            "INSERT INTO llm_models (id, provider_id, model_id, source, created_at, updated_at) VALUES ('m1', 'p1', 'small', 'manual', '2026-01-01', '2026-01-01')"
        )
    guard_views.install(db)
    command.downgrade(alembic_config(), "0111")
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        columns = {r[1] for r in conn.execute("PRAGMA table_info(llm_providers)")}
        assert "interfaces" not in columns and "base_url" in columns
        assert conn.execute("SELECT name, base_url FROM llm_providers").fetchall() == [
            ("Gateway", "https://llm.example/v1")
        ]
        assert conn.execute("SELECT COUNT(*) FROM llm_models").fetchone() == (1,), "the models stay"
        ondelete = {r[2]: r[6] for r in conn.execute("PRAGMA foreign_key_list(llm_models)")}
        assert ondelete == {"llm_providers": "CASCADE"}
        assert _views(conn) == set(), (
            "the views are dropped by the migration and made again at the start"
        )
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",), (
            "the rebuilt table is sound"
        )
    command.upgrade(alembic_config(), "head")
