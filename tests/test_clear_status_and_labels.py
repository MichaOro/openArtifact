"""Lane rules that reset the state and clear the labels of a card that enters the lane (ADR-109).

These tests verify:
1. Clear status via the separate clear_state action
2. Clear labels via the separate clear_labels action
3. Backward compatibility for add_labels (legacy support)
4. Edge cases and validation
"""

from __future__ import annotations

from collections.abc import Generator
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from tests.test_integration import HEADERS, TOKEN


@pytest.fixture
def client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(
        update={"api_token": TOKEN, "secret_key": "k" * 40, "card_sweep_interval_seconds": 0}
    )
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


def state_id(client: TestClient, name: str) -> str:
    """The id of a state (created when it is not there yet)."""
    states = client.get("/api/board/states").json()["states"]
    found = next((s for s in states if s["name"] == name), None)
    if found is None:
        assert client.post("/api/board/states", json={"name": name}).status_code in (200, 201)
        found = next(
            s for s in client.get("/api/board/states").json()["states"] if s["name"] == name
        )
    return str(found["id"])


def label_id(client: TestClient, name: str) -> str:
    labels = client.get("/api/board/labels").json()["labels"]
    found = next((x for x in labels if x["name"] == name), None)
    if found is None:
        assert client.post("/api/board/labels", json={"name": name}).status_code in (200, 201)
        found = next(
            x for x in client.get("/api/board/labels").json()["labels"] if x["name"] == name
        )
    return str(found["id"])


def card(client: TestClient, title: str, lane: str = "backlog", **extra: Any) -> dict[str, Any]:
    reply = client.post("/api/tasks", json={"title": title, "status": lane, **extra})
    assert reply.status_code == 201, reply.text
    return cast(dict[str, Any], reply.json())


def read(client: TestClient, task_id: str) -> dict[str, Any]:
    return cast(dict[str, Any], client.get(f"/api/tasks/{task_id}").json())


def activity(client: TestClient, made: dict[str, Any]) -> list[dict[str, Any]]:
    return cast(
        list[dict[str, Any]], client.get(f"/api/tasks/{made['id']}/activity").json()["items"]
    )


NO_CONDITION: dict[str, Any] = {"type": "group", "mode": "all", "items": []}


def lane_rules(client: TestClient, *rules: dict[str, Any]) -> Any:
    return client.put(
        "/api/lanes/done/rules", json={"rules": [{"when": NO_CONDITION, **r} for r in rules]}
    )


def move_to_done(client: TestClient, made: dict[str, Any]) -> dict[str, Any]:
    assert client.patch(f"/api/tasks/{made['id']}", json={"status": "done"}).status_code == 200
    return read(client, made["id"])


def test_reset_state_gives_the_card_the_default_state_and_writes_history(
    client: TestClient,
) -> None:
    closed = state_id(client, "Closed")
    made = card(client, "Test card")
    assert client.patch(f"/api/tasks/{made['id']}", json={"state": closed}).status_code == 200
    assert lane_rules(client, {"action": "clear_state"}).status_code == 200

    after = move_to_done(client, made)

    assert after["state_name"] == "Open", "the default value, a card never has no state"
    entry = [
        e for e in activity(client, made) if e["kind"] == "state" and e["actor_name"] == "lane rule"
    ]
    assert [e["data"] for e in entry] == [{"from": "Closed", "to": "Open"}]


def test_reset_state_does_nothing_on_a_card_that_has_the_default(client: TestClient) -> None:
    made = card(client, "Test card")
    lane_rules(client, {"action": "clear_state"})
    move_to_done(client, made)
    assert [e for e in activity(client, made) if e["kind"] == "state"] == []


def test_a_set_state_rule_wins_over_a_reset_on_the_same_lane(client: TestClient) -> None:
    closed = state_id(client, "Closed")
    made = card(client, "Test card")
    lane_rules(
        client, {"action": "clear_state"}, {"action": "set_state", "params": {"state": closed}}
    )
    assert move_to_done(client, made)["state_id"] == closed


def test_clear_labels_takes_every_label_off_and_writes_history(client: TestClient) -> None:
    label_id(client, "Shipped")
    label_id(client, "Another")
    made = card(client, "Test card", labels=["Shipped", "Another"])
    assert len(read(client, made["id"])["labels"]) == 2
    assert lane_rules(client, {"action": "clear_labels"}).status_code == 200

    assert move_to_done(client, made)["labels"] == []

    entry = [
        e for e in activity(client, made) if e["kind"] == "labels" and e["actor_name"] == "lane rule"
    ]
    assert len(entry) == 1
    assert entry[0]["data"]["added"] == []
    assert sorted(entry[0]["data"]["removed"]) == ["Another", "Shipped"]


def test_clear_labels_on_a_card_without_labels_writes_nothing(client: TestClient) -> None:
    made = card(client, "Test card")
    lane_rules(client, {"action": "clear_labels"})
    assert move_to_done(client, made)["labels"] == []
    assert [e for e in activity(client, made) if e["kind"] == "labels"] == []


def test_clear_then_put_on_replaces_the_labels_of_the_card(client: TestClient) -> None:
    shipped = label_id(client, "Shipped")
    label_id(client, "Another")
    made = card(client, "Test card", labels=["Another"])
    # the order of the rules does not matter: the clear always comes first
    lane_rules(
        client,
        {"action": "add_labels", "params": {"labels": [shipped]}},
        {"action": "clear_labels"},
    )

    assert [x["name"] for x in move_to_done(client, made)["labels"]] == ["Shipped"]


@pytest.mark.parametrize("action", ["clear_state", "clear_labels"])
def test_a_clearing_rule_takes_no_parameters(client: TestClient, action: str) -> None:
    reply = lane_rules(client, {"action": action, "params": {"foo": "bar"}})
    assert reply.status_code == 422
    assert f"{action}: unknown parameter" in reply.text


def test_a_clearing_rule_is_a_lane_action_only(client: TestClient) -> None:
    for action in ("clear_state", "clear_labels"):
        reply = client.put("/api/board/rules", json={"rules": [{"action": action}]})
        assert reply.status_code == 422, action


def test_a_clearing_rule_only_acts_where_its_condition_holds(client: TestClient) -> None:
    closed = state_id(client, "Closed")
    when = {
        "type": "group",
        "mode": "all",
        "items": [{"type": "condition", "field": "title", "op": "contains", "value": "urgent"}],
    }
    lane_rules(client, {"action": "clear_state", "when": when})
    normal, urgent = card(client, "Normal card"), card(client, "URGENT card")
    for made in (normal, urgent):
        client.patch(f"/api/tasks/{made['id']}", json={"state": closed})

    assert move_to_done(client, normal)["state_id"] == closed
    assert move_to_done(client, urgent)["state_name"] == "Open"
