"""Pinned cards (ADR-108): migration 0078 with the guard views installed, the placement rules (pin, unpin, reorder the pins, a ``before_id`` that points
into the other block, a move into another lane), the list order, the API and MCP fields, the archived card (409) and the activity."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from alembic import command
from openartifact.app import _create_app
from openartifact.config import Settings
from tests.helpers import alembic_config
from tests.test_integration import HEADERS, TOKEN, _content, _tool


@pytest.fixture
def client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(
        update={"api_token": TOKEN, "secret_key": "k" * 40, "card_sweep_interval_seconds": 0}
    )
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


def make(client: TestClient, title: str, lane: str = "backlog") -> dict[str, Any]:
    reply = client.post("/api/tasks", json={"title": title, "status": lane})
    assert reply.status_code == 201, reply.text
    return cast(dict[str, Any], reply.json())


def patch(client: TestClient, card: dict[str, Any], **changes: Any) -> Any:
    return client.patch(f"/api/tasks/{card['id']}", json=changes)


def order(client: TestClient, lane: str = "Backlog") -> list[str]:
    cards = [t for t in client.get("/api/tasks").json() if t["lane_name"] == lane]
    return [t["title"] for t in cards]


def four(client: TestClient) -> dict[str, dict[str, Any]]:
    """A, B, C, D in the lane; a new card lands on top, so the lane reads D, C, B, A."""
    cards = {title: make(client, title) for title in "ABCD"}
    assert order(client) == ["D", "C", "B", "A"]
    return cards


# ── migration ────────────────────────────────────────────────────────


def test_migration_0078_adds_the_column_with_the_views_installed_and_goes_down(
    at_revision: Callable[[str], Path],
) -> None:
    path = at_revision("0077")
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(
            "INSERT INTO tasks (id, title, status, position, number, created_by, created_at, updated_at) "
            "SELECT 't1', 'kept', key, 0, 1, 'user', '2026-01-01', '2026-01-01' FROM lanes LIMIT 1"
        )
        conn.execute("CREATE VIEW v_guard_artifacts AS SELECT id, status FROM tasks")
    command.upgrade(alembic_config(), "0078")
    with sqlite3.connect(path) as conn:
        columns = {r[1]: r for r in conn.execute("PRAGMA table_info(tasks)")}
        assert "pinned" in columns and columns["pinned"][3] == 1, "NOT NULL"
        assert conn.execute("SELECT pinned FROM tasks").fetchall() == [(0,)], "unpinned"
        conn.execute("UPDATE tasks SET pinned = 1")
    command.downgrade(alembic_config(), "0077")
    with sqlite3.connect(path) as conn:
        assert "pinned" not in {r[1] for r in conn.execute("PRAGMA table_info(tasks)")}
        assert conn.execute("SELECT title FROM tasks").fetchall() == [("kept",)]
    command.upgrade(alembic_config(), "0078")


# ── pin and unpin ────────────────────────────────────────────────────


def test_a_new_card_is_unpinned_and_the_read_model_says_so(client: TestClient) -> None:
    card = make(client, "fresh")
    assert card["pinned"] is False
    assert client.get(f"/api/tasks/{card['id']}").json()["pinned"] is False
    assert client.get("/api/v1/artifacts").json()[0]["pinned"] is False


def test_a_card_created_pinned_joins_the_end_of_the_pinned_block(client: TestClient) -> None:
    cards = four(client)
    patch(client, cards["B"], pinned=True)
    made = client.post("/api/tasks", json={"title": "E", "status": "backlog", "pinned": True})
    assert made.status_code == 201, made.text
    assert made.json()["pinned"] is True
    assert order(client) == ["B", "E", "D", "C", "A"], (
        "after the pin that was there, above the rest"
    )
    again = client.post("/api/tasks", json={"title": "F", "status": "backlog", "pinned": False})
    assert again.json()["pinned"] is False
    assert order(client) == ["B", "E", "F", "D", "C", "A"]


def test_the_first_card_of_a_lane_can_be_created_pinned(client: TestClient) -> None:
    made = client.post("/api/tasks", json={"title": "alone", "status": "backlog", "pinned": True})
    assert made.status_code == 201, made.text
    assert made.json()["pinned"] is True
    assert client.get(f"/api/tasks/{made.json()['id']}").json()["pinned"] is True


def test_created_pinned_must_not_be_null(client: TestClient) -> None:
    reply = client.post("/api/tasks", json={"title": "x", "pinned": None})
    assert reply.status_code == 422
    assert "pinned" in reply.text


def test_pinning_puts_the_card_at_the_end_of_the_pinned_block(client: TestClient) -> None:
    cards = four(client)
    assert patch(client, cards["B"], pinned=True).json()["pinned"] is True
    assert order(client) == ["B", "D", "C", "A"]
    patch(client, cards["A"], pinned=True)
    assert order(client) == ["B", "A", "D", "C"], "the second pin joins after the first"


def test_unpinning_puts_the_card_at_the_top_of_the_unpinned_part(client: TestClient) -> None:
    cards = four(client)
    patch(client, cards["A"], pinned=True)
    patch(client, cards["B"], pinned=True)
    assert order(client) == ["A", "B", "D", "C"]
    patch(client, cards["A"], pinned=False)
    assert order(client) == ["B", "A", "D", "C"], "below the pins, above the rest"


def test_a_pin_that_changes_nothing_is_no_change(client: TestClient) -> None:
    cards = four(client)
    patch(client, cards["A"], pinned=True)
    before = client.get(f"/api/tasks/{cards['A']['id']}").json()["updated_at"]
    assert patch(client, cards["A"], pinned=True).json()["updated_at"] == before
    assert patch(client, cards["B"], pinned=False).status_code == 200


def test_pinned_must_not_be_null(client: TestClient) -> None:
    card = make(client, "x")
    assert patch(client, card, pinned=None).status_code == 422


# ── ordering ─────────────────────────────────────────────────────────


def test_the_pins_are_reordered_among_themselves(client: TestClient) -> None:
    cards = four(client)
    for title in "ABC":
        patch(client, cards[title], pinned=True)
    assert order(client) == ["A", "B", "C", "D"]
    patch(client, cards["C"], before_id=cards["A"]["id"])
    assert order(client) == ["C", "A", "B", "D"]
    patch(client, cards["C"], before_id=None)  # the end: of the pinned block, not under D
    assert order(client) == ["A", "B", "C", "D"]


def test_a_pinned_card_dropped_before_an_unpinned_one_stays_below_the_last_pin(
    client: TestClient,
) -> None:
    cards = four(client)
    patch(client, cards["A"], pinned=True)
    patch(client, cards["B"], pinned=True)
    patch(client, cards["A"], before_id=cards["C"]["id"])  # C is unpinned: corrected
    assert order(client) == ["B", "A", "D", "C"]
    assert client.get(f"/api/tasks/{cards['A']['id']}").json()["pinned"] is True


def test_an_unpinned_card_dropped_into_the_pins_lands_below_the_last_pin(
    client: TestClient,
) -> None:
    cards = four(client)
    patch(client, cards["A"], pinned=True)
    patch(client, cards["B"], pinned=True)
    patch(client, cards["C"], before_id=cards["A"]["id"])  # A is pinned: below the pins instead
    assert order(client) == ["A", "B", "C", "D"]
    patch(client, cards["D"], before_id=cards["B"]["id"])
    assert order(client) == ["A", "B", "D", "C"]
    assert client.get(f"/api/tasks/{cards['D']['id']}").json()["pinned"] is False


def test_the_unpinned_part_still_orders_by_drag(client: TestClient) -> None:
    cards = four(client)
    patch(client, cards["A"], pinned=True)
    patch(client, cards["B"], before_id=cards["D"]["id"])  # unpinned to unpinned
    assert order(client) == ["A", "B", "D", "C"]
    patch(client, cards["B"], before_id=None)
    assert order(client) == ["A", "D", "C", "B"]


def test_a_pinned_card_moved_to_another_lane_stays_pinned_after_the_pins_there(
    client: TestClient,
) -> None:
    cards = four(client)
    other = make(client, "there", "In Progress")
    make(client, "free", "In Progress")
    patch(client, other, pinned=True)
    patch(client, cards["A"], pinned=True)
    moved = patch(client, cards["A"], status="In Progress").json()
    assert moved["pinned"] is True
    assert order(client, "In Progress") == ["there", "A", "free"], "the end of the pinned block"
    assert order(client) == ["D", "C", "B"]


def test_an_unpinned_card_moved_to_another_lane_lands_below_that_lanes_pins(
    client: TestClient,
) -> None:
    cards = four(client)
    other = make(client, "there", "In Progress")
    patch(client, other, pinned=True)
    free = make(client, "free", "In Progress")
    moved = patch(client, cards["A"], status="In Progress").json()
    assert moved["pinned"] is False
    assert order(client, "In Progress") == ["there", "A", free["title"]]


def test_the_lists_give_the_pinned_cards_first(client: TestClient) -> None:
    cards = four(client)
    patch(client, cards["B"], pinned=True)
    assert [t["title"] for t in client.get("/api/tasks").json()][:2] == ["B", "D"]
    listed = client.get("/api/v1/artifacts").json()
    assert [t["title"] for t in listed][:2] == ["B", "D"]
    assert [t["pinned"] for t in listed][:2] == [True, False]


def test_a_crowded_pinned_block_is_renumbered_without_touching_the_rest(
    client: TestClient,
) -> None:
    cards = four(client)
    for title in "AB":
        patch(client, cards[title], pinned=True)
    for _ in range(60):  # halving the gap again and again until the repository renumbers
        patch(client, cards["B"], before_id=cards["A"]["id"])
        patch(client, cards["A"], before_id=cards["B"]["id"])
    assert order(client)[-2:] == ["D", "C"]
    assert sorted(order(client)[:2]) == ["A", "B"]


# ── archived, activity, MCP ──────────────────────────────────────────


def test_an_archived_card_cannot_be_pinned(client: TestClient) -> None:
    card = make(client, "old")
    assert client.post(f"/api/tasks/{card['id']}/archive").status_code == 200
    reply = patch(client, card, pinned=True)
    assert reply.status_code == 409 and "archived" in reply.text


def test_pinning_and_unpinning_are_recorded_in_the_history(client: TestClient) -> None:
    card = make(client, "noted")
    patch(client, card, pinned=True)
    patch(client, card, pinned=False)
    kinds = [e["kind"] for e in client.get(f"/api/tasks/{card['id']}/activity").json()["items"]]
    assert "pinned" in kinds and "unpinned" in kinds


def test_pin_over_mcp_and_in_the_short_records(client: TestClient) -> None:
    card = make(client, "agent")
    made = _content(_tool(client, "update_artifact", artifact=str(card["number"]), pinned=True))
    assert made["pinned"] is True
    short = _content(_tool(client, "list_artifacts"))
    assert [a["pinned"] for a in short if a["number"] == card["number"]] == [True]
    unpinned = _content(
        _tool(client, "update_artifact", artifact=str(card["number"]), pinned=False)
    )
    assert unpinned["pinned"] is False


def test_the_last_activity_is_on_the_card(client: TestClient) -> None:
    card = make(client, "busy")
    assert card["last_activity"]
    commented = client.post(f"/api/tasks/{card['id']}/comments", json={"body": "hello"})
    assert commented.status_code in (200, 201), commented.text
    after = client.get(f"/api/tasks/{card['id']}").json()
    assert after["last_activity"] >= card["last_activity"]
    listed = next(t for t in client.get("/api/tasks").json() if t["id"] == card["id"])
    assert listed["last_activity"] == after["last_activity"]
