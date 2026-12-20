"""Shared by the tests of the board's structure facts: a few cards in lanes, bulk seeding by SQL and a statement counter."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from typing import Any, cast

from fastapi.testclient import TestClient
from sqlalchemy import event

from openartifact import database
from openartifact.config import Settings

HTML = {"Accept": "text/html"}


def lanes_of(client: TestClient) -> list[dict[str, Any]]:
    return cast(list[dict[str, Any]], client.get("/api/lanes").json())


def card(client: TestClient, title: str, lane: str | None = None) -> dict[str, Any]:
    reply = client.post("/api/tasks", json={"title": title, **({"status": lane} if lane else {})})
    assert reply.status_code == 201, reply.text
    return cast(dict[str, Any], reply.json())


def fold(client: TestClient, lane: str, collapsed: bool = True) -> None:
    assert client.put(f"/api/lanes/{lane}", json={"collapsed": collapsed}).status_code == 200


def seed_cards(settings: Settings, lane: str, count: int, archived: int = 0) -> None:
    """``count`` cards in ``lane`` by SQL, the last ``archived`` of them archived (the API makes one card per request)."""
    db = sqlite3.connect(settings.data_dir / settings.database_filename, timeout=30)
    try:
        start = (db.execute("SELECT COALESCE(MAX(number), 0) FROM tasks").fetchone()[0]) + 1
        rows = [
            (
                f"seed-{start + n}",
                f"Seeded {start + n}",
                lane,
                start + n,
                float(n),
                "2026-01-01 00:00:00" if n >= count - archived else None,
            )
            for n in range(count)
        ]
        db.executemany(
            "INSERT INTO tasks (id, title, status, number, position, pinned, created_by, execution_seq, field_values, technical, "
            "archived_at, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 0, 'user', 0, '{}', 0, ?, "
            "'2026-01-01 00:00:00', '2026-01-01 00:00:00')",
            rows,
        )
        db.commit()
    finally:
        db.close()


def statements(call: Callable[[], object]) -> list[str]:
    """The SQL statements the database ran while ``call`` ran."""
    seen: list[str] = []

    def count(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        seen.append(statement)

    sync = database._engine.sync_engine  # type: ignore[union-attr]
    event.listen(sync, "before_cursor_execute", count)
    try:
        call()
    finally:
        event.remove(sync, "before_cursor_execute", count)
    return seen
