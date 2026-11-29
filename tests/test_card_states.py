"""The card state (ADR-097): the values and the title of the field, a state on every card, the activity entry, the rule condition *State is*,
the integration API, the MCP tools, the events, and migration 0070 with the guard views installed."""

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

TOKEN = "states-token-" + "x" * 30
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json, text/event-stream"}


@pytest.fixture
def client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(
        update={"api_token": TOKEN, "secret_key": "k" * 40, "card_sweep_interval_seconds": 0}
    )
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


def states(client: TestClient) -> dict[str, Any]:
    reply = client.get("/api/board/states")
    assert reply.status_code == 200, reply.text
    return cast(dict[str, Any], reply.json())


def names(client: TestClient) -> list[str]:
    return [s["name"] for s in states(client)["states"]]


def by_name(client: TestClient, name: str) -> dict[str, Any]:
    return next(s for s in states(client)["states"] if s["name"] == name)


def card(client: TestClient, title: str, **extra: Any) -> dict[str, Any]:
    reply = client.post("/api/tasks", json={"title": title, **extra})
    assert reply.status_code == 201, reply.text
    return cast(dict[str, Any], reply.json())


def when_state(*ids: str, op: str = "is") -> dict[str, Any]:
    return {
        "type": "group",
        "mode": "all",
        "items": [{"type": "condition", "field": "state", "op": op, "value": list(ids)}],
    }


# ── the values ────────────────────────────────────────────────────────


def test_a_board_starts_with_one_state_called_open_and_the_title_status(
    client: TestClient,
) -> None:
    listed = states(client)
    assert listed["title"] == "Status"
    assert [(s["name"], s["is_default"], s["deletable"]) for s in listed["states"]] == [
        ("Open", True, False)
    ]


def test_a_value_is_added_renamed_toned_and_ordered_and_its_id_stays(client: TestClient) -> None:
    created = client.post("/api/board/states", json={"name": "MVP", "tone": "blue"})
    assert created.status_code == 201
    mvp = by_name(client, "MVP")
    assert mvp["tone"] == "blue" and mvp["position"] == 1

    renamed = client.put(f"/api/board/states/{mvp['id']}", json={"name": "Must have"})
    assert renamed.status_code == 200
    assert by_name(client, "Must have")["id"] == mvp["id"], "a rename keeps the id"

    ordered = client.post("/api/board/states/order", json={"states": ["Must have", "Open"]})
    assert ordered.status_code == 200
    assert [s["name"] for s in ordered.json()["states"]] == ["Must have", "Open"]


@pytest.mark.parametrize(
    ("payload", "match"),
    [
        ({"name": "  "}, "needs a text"),
        ({"name": "x" * 41}, "at most 40"),
        ({"name": "open"}, "already called"),
        ({"name": "Fine", "tone": "purple"}, "tone is one of"),
    ],
)
def test_a_bad_value_is_refused_and_says_why(
    client: TestClient, payload: dict[str, Any], match: str
) -> None:
    reply = client.post("/api/board/states", json=payload)
    assert reply.status_code == 422
    assert match in reply.json()["detail"]


def test_one_value_is_the_default_and_the_default_can_only_be_moved(client: TestClient) -> None:
    client.post("/api/board/states", json={"name": "Closed"})
    closed = by_name(client, "Closed")
    moved = client.put(f"/api/board/states/{closed['id']}", json={"default": True})
    assert moved.status_code == 200
    assert [s["name"] for s in moved.json()["states"] if s["is_default"]] == ["Closed"]
    refused = client.put(f"/api/board/states/{closed['id']}", json={"default": False})
    assert refused.status_code == 422 and "another state" in refused.json()["detail"]
    assert card(client, "new")["state_name"] == "Closed", "a new card gets the default"


def test_a_value_is_found_by_name_ignoring_case_and_by_id(client: TestClient) -> None:
    client.post("/api/board/states", json={"name": "Review"})
    review = by_name(client, "Review")
    assert client.put("/api/board/states/review", json={"tone": "green"}).status_code == 200
    assert client.put(f"/api/board/states/{review['id']}", json={"tone": "red"}).status_code == 200
    assert by_name(client, "Review")["tone"] == "red"
    unknown = client.put("/api/board/states/nothing", json={"tone": "red"})
    assert unknown.status_code == 404


def test_the_title_of_the_field_is_renamed_and_kept_as_typed(client: TestClient) -> None:
    reply = client.put("/api/board/states/title", json={"title": "Bereich"})
    assert reply.status_code == 200 and reply.json()["title"] == "Bereich"
    assert states(client)["title"] == "Bereich"
    assert client.put("/api/board/states/title", json={"title": " "}).status_code == 422


def test_a_value_that_a_card_or_a_rule_uses_cannot_be_deleted_the_default_never(
    client: TestClient,
) -> None:
    client.post("/api/board/states", json={"name": "Used"})
    client.post("/api/board/states", json={"name": "Asked"})
    client.post("/api/board/states", json={"name": "Free"})
    used, asked = by_name(client, "Used"), by_name(client, "Asked")
    mine = card(client, "mine", state="Used")
    assert mine["state_name"] == "Used"
    saved = client.put(
        "/api/board/rules",
        json={
            "rules": [
                {"action": "colour", "when": when_state(asked["id"]), "params": {"tone": "green"}}
            ]
        },
    )
    assert saved.status_code == 200, saved.text

    on_card = client.delete(f"/api/board/states/{used['id']}")
    assert on_card.status_code == 409 and "1 card(s)" in on_card.json()["detail"]
    in_rule = client.delete(f"/api/board/states/{asked['id']}")
    assert in_rule.status_code == 409 and "1 rule(s)" in in_rule.json()["detail"]
    default = client.delete(f"/api/board/states/{by_name(client, 'Open')['id']}")
    assert default.status_code == 409 and "default" in default.json()["detail"]
    assert client.delete("/api/board/states/Free").status_code == 200
    assert "Free" not in names(client)


# ── on a card ─────────────────────────────────────────────────────────


def test_a_card_gets_the_default_state_and_one_is_chosen_by_name_or_id(client: TestClient) -> None:
    client.post("/api/board/states", json={"name": "Closed"})
    closed = by_name(client, "Closed")
    plain = card(client, "plain")
    assert plain["state_name"] == "Open" and plain["state_id"] == by_name(client, "Open")["id"]
    chosen = card(client, "chosen", state=closed["id"])
    assert chosen["state_name"] == "Closed"
    changed = client.patch(f"/api/tasks/{plain['id']}", json={"state": "closed"})
    assert changed.status_code == 200 and changed.json()["state_name"] == "Closed"
    bad = client.patch(f"/api/tasks/{plain['id']}", json={"state": "Nope"})
    assert bad.status_code == 422 and "Unknown state" in bad.json()["detail"]
    nothing = client.patch(f"/api/tasks/{plain['id']}", json={"state": None})
    assert nothing.status_code == 422


def test_a_rename_shows_on_the_cards_and_a_state_change_goes_into_the_history(
    client: TestClient,
) -> None:
    client.post("/api/board/states", json={"name": "Closed"})
    mine = card(client, "mine")
    client.patch(f"/api/tasks/{mine['id']}", json={"state": "Closed"})
    client.put("/api/board/states/Closed", json={"name": "Done"})
    assert client.get(f"/api/tasks/{mine['id']}").json()["state_name"] == "Done"
    activity = client.get(f"/api/tasks/{mine['id']}/activity").json()["items"]
    entry = next(a for a in activity if a["kind"] == "state")
    assert entry["data"] == {"from": "Open", "to": "Closed"}


def test_an_archived_card_keeps_its_state_and_refuses_a_change(client: TestClient) -> None:
    mine = card(client, "mine")
    client.post("/api/board/states", json={"name": "Closed"})
    assert client.post(f"/api/tasks/{mine['id']}/archive").status_code == 200
    refused = client.patch(f"/api/tasks/{mine['id']}", json={"state": "Closed"})
    assert refused.status_code == 409 and refused.json()["detail"] == "archived"


def test_the_events_carry_the_new_list(client: TestClient) -> None:
    seen: list[tuple[str, Any]] = []
    bus = client.app.state.event_bus  # type: ignore[attr-defined]
    queue = bus.subscribe()
    client.post("/api/board/states", json={"name": "Closed"})
    while not queue.empty():
        event = queue.get_nowait()
        seen.append((event.type, event.data))
    kinds = [kind for kind, _ in seen]
    assert "board.states" in kinds and "board.resync" in kinds
    listed = next(data for kind, data in seen if kind == "board.states")
    assert [s["name"] for s in listed["states"]] == ["Open", "Closed"]


# ── the rule condition ────────────────────────────────────────────────


def test_a_rule_state_is_colours_the_cards_in_that_state_and_follows_a_rename(
    client: TestClient,
) -> None:
    client.post("/api/board/states", json={"name": "MVP"})
    mvp = by_name(client, "MVP")
    inside, outside = card(client, "in", state="MVP"), card(client, "out")
    saved = client.put(
        "/api/board/rules",
        json={
            "rules": [
                {"action": "colour", "when": when_state(mvp["id"]), "params": {"tone": "blue"}}
            ]
        },
    )
    assert saved.status_code == 200, saved.text
    marks = {c["id"]: c["marks"] for c in client.get("/api/tasks").json()}
    assert marks[inside["id"]]["colour"]["tone"] == "blue"
    assert marks[outside["id"]] is None
    client.put("/api/board/states/MVP", json={"name": "Must have"})
    again = {c["id"]: c["marks"] for c in client.get("/api/tasks").json()}
    assert again[inside["id"]]["colour"]["tone"] == "blue", "the rule points at the id"


def test_state_is_not_holds_for_the_other_states(client: TestClient) -> None:
    client.post("/api/board/states", json={"name": "MVP"})
    mvp = by_name(client, "MVP")
    inside, outside = card(client, "in", state="MVP"), card(client, "out")
    client.put(
        "/api/board/rules",
        json={
            "rules": [
                {
                    "action": "colour",
                    "when": when_state(mvp["id"], op="is_not"),
                    "params": {"tone": "red"},
                }
            ]
        },
    )
    marks = {c["id"]: c["marks"] for c in client.get("/api/tasks").json()}
    assert marks[outside["id"]]["colour"]["tone"] == "red"
    assert marks[inside["id"]] is None


def test_a_rule_that_asks_for_a_state_that_does_not_exist_is_refused(client: TestClient) -> None:
    reply = client.put(
        "/api/board/rules",
        json={
            "rules": [
                {"action": "colour", "when": when_state("no-such-id"), "params": {"tone": "blue"}}
            ]
        },
    )
    assert reply.status_code == 422 and "does not exist" in reply.json()["detail"]
    lane = client.put(
        "/api/lanes/backlog/rules",
        json={
            "rules": [
                {
                    "action": "label",
                    "when": when_state("x"),
                    "params": {"text": "a", "tone": "blue"},
                }
            ]
        },
    )
    assert lane.status_code == 422


def test_the_schema_offers_the_state_field_as_a_choice_without_fixed_options(
    client: TestClient,
) -> None:
    for purpose in ("board", "lane"):
        schema = client.get(f"/api/rules/schemas/{purpose}").json()
        field = next(f for f in schema["fields"] if f["key"] == "state")
        assert field["kind"] == "choice" and field["options"] == []


def test_a_rule_with_a_state_condition_as_text_is_refused(client: TestClient) -> None:
    reply = client.put(
        "/api/board/rules",
        json={
            "rules": [
                {
                    "action": "colour",
                    "when": {
                        "type": "group",
                        "mode": "all",
                        "items": [
                            {"type": "condition", "field": "state", "op": "is", "value": "Open"}
                        ],
                    },
                    "params": {"tone": "blue"},
                }
            ]
        },
    )
    assert reply.status_code == 422


# ── the integration API and the MCP tools ─────────────────────────────


def test_the_integration_api_manages_the_states_and_sets_one_on_a_card(client: TestClient) -> None:
    created = client.post("/api/v1/states", json={"name": "Closed", "tone": "green"})
    assert created.status_code == 201
    assert [s["name"] for s in client.get("/api/v1/states").json()["states"]] == ["Open", "Closed"]
    made = client.post("/api/v1/artifacts", json={"title": "via api", "state": "Closed"})
    assert made.status_code == 201 and made.json()["state_name"] == "Closed"
    assert client.delete("/api/v1/states/Closed").status_code == 409


# ── migration 0070 ────────────────────────────────────────────────────

GUARD_VIEWS = ("v_guard_runs", "v_guard_steps", "v_guard_tool_calls", "v_guard_artifacts")


def test_migration_0070_gives_every_card_the_default_with_the_guard_views_installed(
    at_revision: Callable[[str], Path], unmigrated_settings: Settings
) -> None:
    db = at_revision("0069")
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        for number in (1, 2):
            conn.execute(
                "INSERT INTO tasks (id, title, status, number, position, created_at, updated_at) "
                "VALUES (?, 'old', 'backlog', ?, 0, '2026-01-01', '2026-01-01')",
                (f"old-{number}", number),
            )
        # the views the guard actions read stand on tasks and lanes: a rebuild of tasks would fail with them installed
        conn.execute("CREATE VIEW v_guard_lanes AS SELECT key FROM lanes")
        conn.execute("CREATE VIEW v_guard_artifacts AS SELECT id, status FROM tasks")
    command.upgrade(alembic_config(), "0070")
    with sqlite3.connect(db) as conn:
        values = conn.execute("SELECT id, name, is_default FROM card_states").fetchall()
        assert [(v[1], v[2]) for v in values] == [("Open", 1)]
        found = conn.execute("SELECT DISTINCT state_id FROM tasks").fetchall()
        assert found == [(values[0][0],)], "every card that existed has the default"
        leftover = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")}
        assert not leftover & set(GUARD_VIEWS), "the guard views are made again at the next start"
    command.downgrade(alembic_config(), "0069")
    with sqlite3.connect(db) as conn:
        columns = {r[1] for r in conn.execute("PRAGMA table_info(tasks)")}
        assert "state_id" not in columns
        assert conn.execute("SELECT COUNT(*) FROM tasks").fetchone() == (2,)
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "card_states" not in tables
