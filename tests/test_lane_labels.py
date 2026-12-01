"""The lane action *Labels* (ADR-071 addendum 8, ADR-109 addendum 3): a matrix of Add / Remove / Keep per label and what happens to all the others, run when
a card enters the lane; the old action ``add_labels`` is still read as it."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Generator
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.tasks.card_rules import Rule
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


def matrix(effects: dict[str, str], others: str = "keep") -> dict[str, Any]:
    return {"action": "labels", "params": {"labels": effects, "others": others}}


def names(client: TestClient, made: dict[str, Any]) -> list[str]:
    return sorted(x["name"] for x in read(client, made["id"])["labels"])


def lane_entries(client: TestClient, made: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        e["data"]
        for e in activity(client, made)
        if e["kind"] == "labels" and e["actor_name"] == "lane rule"
    ]


def test_add_only_puts_the_label_on_and_keeps_the_others(client: TestClient) -> None:
    shipped = label_id(client, "Shipped")
    label_id(client, "Another")
    made = card(client, "Test card", labels=["Another"])
    assert lane_rules(client, matrix({shipped: "add"})).status_code == 200

    move_to_done(client, made)
    assert names(client, made) == ["Another", "Shipped"]
    assert lane_entries(client, made) == [{"added": ["Shipped"], "removed": []}]


def test_remove_only_takes_the_label_off_and_keeps_the_others(client: TestClient) -> None:
    bug = label_id(client, "Bug")
    label_id(client, "Another")
    made = card(client, "Test card", labels=["Bug", "Another"])
    assert lane_rules(client, matrix({bug: "remove"})).status_code == 200

    move_to_done(client, made)
    assert names(client, made) == ["Another"]
    assert lane_entries(client, made) == [{"added": [], "removed": ["Bug"]}]


def test_a_mix_adds_removes_and_keeps_in_one_history_entry(client: TestClient) -> None:
    shipped, bug = label_id(client, "Shipped"), label_id(client, "Bug")
    label_id(client, "Another")
    made = card(client, "Test card", labels=["Bug", "Another"])
    assert lane_rules(client, matrix({shipped: "add", bug: "remove"})).status_code == 200

    move_to_done(client, made)
    assert names(client, made) == ["Another", "Shipped"]
    assert lane_entries(client, made) == [{"added": ["Shipped"], "removed": ["Bug"]}]


def test_all_others_removed_keeps_only_what_the_map_adds_or_names(client: TestClient) -> None:
    shipped = label_id(client, "Shipped")
    label_id(client, "Another")
    label_id(client, "Third")
    made = card(client, "Test card", labels=["Another", "Third", "Shipped"])
    assert lane_rules(client, matrix({shipped: "add"}, others="remove")).status_code == 200

    move_to_done(client, made)
    assert names(client, made) == ["Shipped"], (
        "a label that is named (here: add) is not one of the others"
    )
    [entry] = lane_entries(client, made)
    assert entry["added"] == [] and sorted(entry["removed"]) == ["Another", "Third"]


def test_a_label_created_after_the_rule_is_removed_by_all_others_too(client: TestClient) -> None:
    assert lane_rules(client, matrix({}, others="remove")).status_code == 200
    later = label_id(client, "Created later")
    made = card(client, "Test card", labels=["Created later"])
    assert later in [x["id"] for x in read(client, made["id"])["labels"]]

    assert move_to_done(client, made)["labels"] == []
    assert lane_entries(client, made) == [{"added": [], "removed": ["Created later"]}]


def test_nothing_changed_writes_no_history_entry(client: TestClient) -> None:
    shipped, bug = label_id(client, "Shipped"), label_id(client, "Bug")
    made = card(client, "Test card", labels=["Shipped"])
    assert lane_rules(client, matrix({shipped: "add", bug: "remove"})).status_code == 200

    move_to_done(client, made)
    assert names(client, made) == ["Shipped"]
    assert lane_entries(client, made) == []


@pytest.mark.parametrize(
    "params",
    [{"labels": {}}, {"labels": {}, "others": "keep"}, {}],
)
def test_a_labels_action_without_an_effect_is_refused(
    client: TestClient, params: dict[str, Any]
) -> None:
    reply = lane_rules(client, {"action": "labels", "params": params})
    assert reply.status_code == 422
    assert "the rule has no effect" in str(reply.json()["detail"])


def store_raw(settings: Settings, rules: dict[str, Any]) -> None:
    """Write the stored rules as they are (the way a rule of an older version, or one written by hand, is stored). The rules of a lane are stored
    under its **id** (migration 0096): a lane given by its title here (``done`` for *Done*) is stored under its id."""
    with sqlite3.connect(settings.data_dir / settings.database_filename) as conn:
        ids = {title.casefold(): key for key, title in conn.execute("SELECT key, title FROM lanes")}
        rules = {
            **rules,
            "lanes": {ids.get(k.casefold(), k): v for k, v in rules.get("lanes", {}).items()},
        }
        conn.execute("DELETE FROM app_settings WHERE key = 'cards.rules'")
        conn.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES ('cards.rules', ?, datetime('now'))",
            (json.dumps(rules),),
        )


def test_the_map_has_at_most_fifty_entries() -> None:
    fifty = {f"l{i}": "add" for i in range(50)}
    assert len(Rule.model_validate({"action": "labels", "params": {"labels": fifty}}).actions) == 1
    with pytest.raises(ValidationError, match="name at most 50 labels"):
        Rule.model_validate(
            {"action": "labels", "params": {"labels": {**fifty, "one more": "add"}}}
        )


def test_a_label_named_twice_after_trimming_is_refused() -> None:
    with pytest.raises(ValidationError, match="is named twice"):
        Rule.model_validate(
            {"action": "labels", "params": {"labels": {"a": "add", " a ": "remove"}}}
        )


def test_a_label_that_is_not_defined_any_more_does_nothing(
    client: TestClient, migrated_settings: Settings
) -> None:
    """The API refuses a rule that names an unknown label and a used label cannot be deleted; a rule stored before (or by hand) may still name one."""
    shipped = label_id(client, "Shipped")
    made = card(client, "Test card", labels=["Shipped"])
    unknown = {"gone": "add", "gone too": "remove"}
    action = {"action": "labels", "params": {"labels": unknown, "others": "keep"}}
    store_raw(
        migrated_settings,
        {"lanes": {"done": [{"when": NO_CONDITION, "actions": [action]}]}, "board": []},
    )
    move_to_done(client, made)
    assert names(client, made) == ["Shipped"] and shipped
    assert lane_entries(client, made) == []


def test_the_labels_of_the_map_cannot_be_deleted_while_a_rule_names_them(
    client: TestClient,
) -> None:
    shipped, bug = label_id(client, "Shipped"), label_id(client, "Bug")
    assert lane_rules(client, matrix({shipped: "add", bug: "remove"})).status_code == 200
    for named in (shipped, bug):
        reply = client.delete(f"/api/board/labels/{named}")
        assert reply.status_code == 409, "a rule names it, as an add as well as a remove"
    listed = {x["id"]: x for x in client.get("/api/board/labels").json()["labels"]}
    assert listed[shipped]["rule_count"] == 1 and listed[bug]["deletable"] is False


def test_a_rule_that_names_an_unknown_label_in_the_map_is_refused(client: TestClient) -> None:
    reply = lane_rules(client, matrix({"no-such": "add"}))
    assert reply.status_code == 422
    assert reply.json()["detail"] == "A rule asks for a label that does not exist."


# ── the old action add_labels is read as labels ──


def test_the_old_add_labels_with_ids_is_stored_and_answered_as_labels_that_add(
    client: TestClient,
) -> None:
    shipped = label_id(client, "Shipped")
    made = card(client, "Test card")
    reply = lane_rules(client, {"action": "add_labels", "params": {"labels": [shipped]}})
    assert reply.status_code == 200, reply.text
    stored = client.get("/api/lanes/done/rules").json()["rules"]
    assert [r["actions"] for r in stored] == [
        [{"action": "labels", "params": {"labels": {shipped: "add"}, "others": "keep"}}]
    ]
    assert all("action" not in r and "params" not in r for r in stored), (
        "only the new shape is answered"
    )
    move_to_done(client, made)
    assert names(client, made) == ["Shipped"]


def test_the_old_empty_add_labels_means_remove_all_labels(client: TestClient) -> None:
    label_id(client, "Shipped")
    label_id(client, "Another")
    made = card(client, "Test card", labels=["Shipped", "Another"])
    assert lane_rules(client, {"action": "add_labels", "params": {"labels": []}}).status_code == 200
    stored = client.get("/api/lanes/done/rules").json()["rules"]
    assert [r["actions"] for r in stored] == [
        [{"action": "labels", "params": {"labels": {}, "others": "remove"}}]
    ]
    assert move_to_done(client, made)["labels"] == []
    assert [sorted(e["removed"]) for e in lane_entries(client, made)] == [["Another", "Shipped"]]
    labels = client.get("/api/board/labels").json()["labels"]
    assert all(x["rule_count"] == 0 for x in labels), "removing all the others names no label"


def test_an_old_stored_add_labels_rule_is_read_as_labels(
    client: TestClient, migrated_settings: Settings
) -> None:
    """A rule stored before this change (``action`` + ``params``, ``add_labels`` with ids) works as the new action."""
    shipped = label_id(client, "Shipped")
    made = card(client, "Test card")
    old = {"when": NO_CONDITION, "action": "add_labels", "params": {"labels": [shipped]}}
    store_raw(migrated_settings, {"lanes": {"done": [old]}, "board": []})
    [rule] = client.get("/api/lanes/done/rules").json()["rules"]
    assert rule["actions"] == [
        {"action": "labels", "params": {"labels": {shipped: "add"}, "others": "keep"}}
    ]
    move_to_done(client, made)
    assert names(client, made) == ["Shipped"]


def test_the_dropped_actions_are_unknown_actions(client: TestClient) -> None:
    for action in ("clear_state", "clear_labels"):
        reply = lane_rules(client, {"action": action})
        assert reply.status_code == 422
        assert f"unknown action {action!r}" in reply.text


def test_a_labels_action_only_acts_where_its_condition_holds(client: TestClient) -> None:
    label_id(client, "Shipped")
    when = {
        "type": "group",
        "mode": "all",
        "items": [{"type": "condition", "field": "title", "op": "contains", "value": "urgent"}],
    }
    lane_rules(client, {**matrix({}, others="remove"), "when": when})
    normal = card(client, "Normal card", labels=["Shipped"])
    urgent = card(client, "URGENT card", labels=["Shipped"])

    assert [x["name"] for x in move_to_done(client, normal)["labels"]] == ["Shipped"]
    assert move_to_done(client, urgent)["labels"] == []
