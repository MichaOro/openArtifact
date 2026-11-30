"""A lane rule *Put labels on the card* with no label chosen clears the labels of a card that enters the lane (ADR-109, addendum 3)."""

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


def test_an_empty_selection_takes_every_label_off_and_writes_history(client: TestClient) -> None:
    label_id(client, "Shipped")
    label_id(client, "Another")
    made = card(client, "Test card", labels=["Shipped", "Another"])
    assert len(read(client, made["id"])["labels"]) == 2
    assert lane_rules(client, {"action": "add_labels", "params": {"labels": []}}).status_code == 200

    assert move_to_done(client, made)["labels"] == []

    entry = [
        e
        for e in activity(client, made)
        if e["kind"] == "labels" and e["actor_name"] == "lane rule"
    ]
    assert len(entry) == 1
    assert entry[0]["data"]["added"] == []
    assert sorted(entry[0]["data"]["removed"]) == ["Another", "Shipped"]


def test_an_empty_selection_on_a_card_without_labels_writes_nothing(client: TestClient) -> None:
    made = card(client, "Test card")
    lane_rules(client, {"action": "add_labels", "params": {"labels": []}})
    assert move_to_done(client, made)["labels"] == []
    assert [e for e in activity(client, made) if e["kind"] == "labels"] == []


def test_an_empty_selection_stays_empty_when_stored_and_read_back(client: TestClient) -> None:
    lane_rules(client, {"action": "add_labels", "params": {"labels": []}})
    stored = client.get("/api/lanes/done/rules").json()["rules"]
    assert [(r["action"], r["params"]) for r in stored] == [("add_labels", {"labels": []})]
    labels = client.get("/api/board/labels").json()["labels"]
    assert all(x["rule_count"] == 0 for x in labels), "an empty rule names no label"


def test_a_chosen_label_is_still_only_added(client: TestClient) -> None:
    shipped = label_id(client, "Shipped")
    label_id(client, "Another")
    made = card(client, "Test card", labels=["Another"])
    lane_rules(client, {"action": "add_labels", "params": {"labels": [shipped]}})

    assert sorted(x["name"] for x in move_to_done(client, made)["labels"]) == ["Another", "Shipped"]


def test_an_empty_rule_and_a_named_one_on_one_lane_replace_the_labels(client: TestClient) -> None:
    shipped = label_id(client, "Shipped")
    label_id(client, "Another")
    made = card(client, "Test card", labels=["Another"])
    # the order of the rules does not matter: the clearing always comes first
    lane_rules(
        client,
        {"action": "add_labels", "params": {"labels": [shipped]}},
        {"action": "add_labels", "params": {"labels": []}},
    )

    assert [x["name"] for x in move_to_done(client, made)["labels"]] == ["Shipped"]


@pytest.mark.parametrize("action", ["clear_state", "clear_labels"])
def test_the_dropped_actions_are_unknown_actions(client: TestClient, action: str) -> None:
    reply = lane_rules(client, {"action": action})
    assert reply.status_code == 422
    assert f"unknown action {action!r}" in reply.text


def test_an_empty_selection_only_acts_where_its_condition_holds(client: TestClient) -> None:
    label_id(client, "Shipped")
    when = {
        "type": "group",
        "mode": "all",
        "items": [{"type": "condition", "field": "title", "op": "contains", "value": "urgent"}],
    }
    lane_rules(client, {"action": "add_labels", "params": {"labels": []}, "when": when})
    normal = card(client, "Normal card", labels=["Shipped"])
    urgent = card(client, "URGENT card", labels=["Shipped"])

    assert [x["name"] for x in move_to_done(client, normal)["labels"]] == ["Shipped"]
    assert move_to_done(client, urgent)["labels"] == []
