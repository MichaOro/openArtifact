"""The option "Show on card" of a state value and of a label (ADR-097 and ADR-098, additions): the flag is off for everything that is made now, it is set
and read through the REST API (web and integration), the MCP tools say it, the events carry it, and migration 0072 keeps what the board showed before
(the states that are not the default, every label) with the guard views installed."""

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


def state(client: TestClient, name: str) -> dict[str, Any]:
    listed = client.get("/api/board/states").json()["states"]
    return cast(dict[str, Any], next(s for s in listed if s["name"] == name))


def label(client: TestClient, name: str) -> dict[str, Any]:
    listed = client.get("/api/board/labels").json()["labels"]
    return cast(dict[str, Any], next(x for x in listed if x["name"] == name))


# ── the states ────────────────────────────────────────────────────────


def test_a_state_is_not_shown_on_the_card_until_the_owner_says_so(client: TestClient) -> None:
    assert state(client, "Open")["show_on_card"] is False, "the preset value starts off"
    assert client.post("/api/board/states", json={"name": "Review"}).status_code == 201
    assert state(client, "Review")["show_on_card"] is False, "a value made now starts off"
    on = client.post("/api/board/states", json={"name": "Closed", "show_on_card": True})
    assert on.status_code == 201
    assert state(client, "Closed")["show_on_card"] is True


def test_the_flag_of_a_state_is_set_alone_and_the_rest_stays(client: TestClient) -> None:
    client.post("/api/board/states", json={"name": "Review", "tone": "yellow"})
    changed = client.put("/api/board/states/Review", json={"show_on_card": True})
    assert changed.status_code == 200, changed.text
    review = state(client, "Review")
    assert (review["show_on_card"], review["tone"], review["name"]) == (True, "yellow", "Review")
    assert client.put("/api/board/states/Review", json={"show_on_card": False}).status_code == 200
    assert state(client, "Review")["show_on_card"] is False
    # the default value may be shown too: the box belongs to the value, not to the default
    assert client.put("/api/board/states/Open", json={"show_on_card": True}).status_code == 200
    assert state(client, "Open")["show_on_card"] is True


def test_an_update_of_a_state_that_names_nothing_is_refused_with_the_new_option_named(
    client: TestClient,
) -> None:
    refused = client.put("/api/board/states/Open", json={})
    assert refused.status_code == 422
    assert "show_on_card" in refused.text
    wrong = client.put("/api/board/states/Open", json={"show_on_card": "maybe"})
    assert wrong.status_code == 422, "a flag is a boolean"


def test_the_integration_api_reads_and_sets_the_flag_of_a_state(client: TestClient) -> None:
    made = client.post("/api/v1/states", json={"name": "Closed", "show_on_card": True})
    assert made.status_code == 201
    listed = {s["name"]: s["show_on_card"] for s in client.get("/api/v1/states").json()["states"]}
    assert listed == {"Open": False, "Closed": True}
    assert client.put("/api/v1/states/Closed", json={"show_on_card": False}).status_code == 200
    assert state(client, "Closed")["show_on_card"] is False


# ── the labels ────────────────────────────────────────────────────────


def test_a_label_is_not_shown_on_the_card_until_the_owner_says_so(client: TestClient) -> None:
    assert client.post("/api/board/labels", json={"name": "Bug", "tone": "red"}).status_code == 201
    assert label(client, "Bug")["show_on_card"] is False
    on = client.post("/api/board/labels", json={"name": "Idea", "show_on_card": True})
    assert on.status_code == 201
    assert label(client, "Idea")["show_on_card"] is True


def test_the_flag_of_a_label_is_set_alone_and_the_rest_stays(client: TestClient) -> None:
    client.post("/api/board/labels", json={"name": "Bug", "tone": "red"})
    assert client.put("/api/board/labels/Bug", json={"show_on_card": True}).status_code == 200
    bug = label(client, "Bug")
    assert (bug["show_on_card"], bug["tone"], bug["name"]) == (True, "red", "Bug")
    refused = client.put("/api/board/labels/Bug", json={})
    assert refused.status_code == 422 and "show_on_card" in refused.text


def test_the_integration_api_reads_and_sets_the_flag_of_a_label(client: TestClient) -> None:
    assert client.post("/api/v1/labels", json={"name": "Bug"}).status_code == 201
    assert client.put("/api/v1/labels/Bug", json={"show_on_card": True}).status_code == 200
    listed = {x["name"]: x["show_on_card"] for x in client.get("/api/v1/labels").json()["labels"]}
    assert listed == {"Bug": True}


# ── the MCP tools and the events ──────────────────────────────────────


def test_the_mcp_tools_say_whether_a_value_and_a_label_show_on_the_card(client: TestClient) -> None:
    client.post("/api/board/states", json={"name": "Review", "show_on_card": True})
    client.post("/api/board/labels", json={"name": "Bug", "show_on_card": True})
    client.post("/api/board/labels", json={"name": "Idea"})
    states = _content(_tool(client, "list_states"))
    assert {s["name"]: s["show_on_card"] for s in states["states"]} == {
        "Open": False,
        "Review": True,
    }
    labels = _content(_tool(client, "list_labels"))
    assert {x["name"]: x["show_on_card"] for x in labels} == {"Bug": True, "Idea": False}


def test_the_events_carry_the_flag_so_an_open_board_draws_its_chips_again(
    client: TestClient,
) -> None:
    bus = client.app.state.event_bus  # type: ignore[attr-defined]
    queue = bus.subscribe()
    client.post("/api/board/states", json={"name": "Review"})
    client.put("/api/board/states/Review", json={"show_on_card": True})
    client.post("/api/board/labels", json={"name": "Bug"})
    client.put("/api/board/labels/Bug", json={"show_on_card": True})
    seen: list[tuple[str, Any]] = []
    while not queue.empty():
        event = queue.get_nowait()
        seen.append((event.type, event.data))
    last_states = [data for kind, data in seen if kind == "board.states"][-1]
    last_labels = [data for kind, data in seen if kind == "board.labels"][-1]
    assert {s["name"]: s["show_on_card"] for s in last_states["states"]}["Review"] is True
    assert {x["name"]: x["show_on_card"] for x in last_labels["labels"]}["Bug"] is True


# ── migration 0072 ────────────────────────────────────────────────────

GUARD_VIEWS = ("v_guard_runs", "v_guard_steps", "v_guard_tool_calls", "v_guard_artifacts")


def test_migration_0072_keeps_what_the_board_showed_with_the_guard_views_installed(
    at_revision: Callable[[str], Path], unmigrated_settings: Settings
) -> None:
    db = at_revision("0071")
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(
            "INSERT INTO card_states (id, name, tone, position, is_default) VALUES ('s-mvp', 'MVP', 'blue', 5, 0)"
        )
        conn.execute(
            "INSERT INTO card_labels (id, name, tone, position) VALUES ('l-a', 'Bug', 'red', 0)"
        )
        conn.execute(
            "INSERT INTO card_labels (id, name, tone, position) VALUES ('l-b', 'Idea', 'green', 1)"
        )
        # the views the guard actions read stand on tasks and lanes: a rebuild of a table under them would fail
        conn.execute("CREATE VIEW v_guard_lanes AS SELECT key FROM lanes")
        conn.execute("CREATE VIEW v_guard_artifacts AS SELECT id, status FROM tasks")
    command.upgrade(alembic_config(), "0072")
    with sqlite3.connect(db) as conn:
        states = dict(conn.execute("SELECT name, show_on_card FROM card_states").fetchall())
        assert states == {"Open": 0, "MVP": 1}, (
            "the default says nothing (as before); another value shows (as before)"
        )
        labels = dict(conn.execute("SELECT name, show_on_card FROM card_labels").fetchall())
        assert labels == {"Bug": 1, "Idea": 1}, "every label was shown before"
        leftover = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")}
        assert not leftover & set(GUARD_VIEWS), "the guard views are made again at the next start"
    command.downgrade(alembic_config(), "0071")
    with sqlite3.connect(db) as conn:
        for table in ("card_states", "card_labels"):
            columns = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            assert "show_on_card" not in columns
        assert conn.execute("SELECT COUNT(*) FROM card_labels").fetchone() == (2,)
        assert conn.execute("SELECT COUNT(*) FROM card_states").fetchone() == (2,)
