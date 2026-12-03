"""Several actions in one rule, the action *Remove a mark* and what happens to a stored rule that no longer fits (ADR-071 addendum 8)."""

from __future__ import annotations

import logging
from collections.abc import Generator
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.tasks import card_rules
from openartifact.tasks.card_rules import Rule
from tests.test_integration import HEADERS, TOKEN
from tests.test_lane_labels import label_id, store_raw
from tests.test_lane_meaning import state_id

NO_CONDITION: dict[str, Any] = {"type": "group", "mode": "all", "items": []}


@pytest.fixture
def client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(
        update={"api_token": TOKEN, "secret_key": "k" * 40, "card_sweep_interval_seconds": 0}
    )
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


def act(action: str, **params: Any) -> dict[str, Any]:
    return {"action": action, "params": params}


def rule(*actions: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"when": NO_CONDITION, "actions": list(actions), **extra}


def put_lane(client: TestClient, lane: str, *rules: dict[str, Any]) -> Any:
    return client.put(f"/api/lanes/{lane}/rules", json={"rules": list(rules)})


def put_board(client: TestClient, *rules: dict[str, Any]) -> Any:
    return client.put("/api/board/rules", json={"rules": list(rules)})


def card(client: TestClient, title: str, lane: str = "backlog", **extra: Any) -> dict[str, Any]:
    reply = client.post("/api/tasks", json={"title": title, "status": lane, **extra})
    assert reply.status_code == 201, reply.text
    return cast(dict[str, Any], reply.json())


def read(client: TestClient, made: dict[str, Any]) -> dict[str, Any]:
    return cast(dict[str, Any], client.get(f"/api/tasks/{made['id']}").json())


def mark_texts(client: TestClient, made: dict[str, Any]) -> list[str]:
    marks = read(client, made)["marks"] or {}
    return [m["text"] for m in marks.get("labels", [])]


# ── the shape of a rule ──


def test_the_old_shape_is_accepted_and_answered_as_one_action(client: TestClient) -> None:
    old = {"when": NO_CONDITION, "action": "label", "params": {"text": "Old", "tone": "red"}}
    reply = put_lane(client, "backlog", old)
    assert reply.status_code == 200, reply.text
    [stored] = reply.json()["rules"]
    assert stored["actions"] == [{"action": "label", "params": {"text": "Old", "tone": "red"}}]
    assert "action" not in stored and "params" not in stored, "only the new shape is answered"
    assert client.get("/api/lanes/backlog/rules").json()["rules"] == [stored]
    assert Rule.model_validate({"action": "archive"}).actions[0].params == {}


def test_a_rule_that_gives_both_shapes_is_refused() -> None:
    with pytest.raises(ValidationError, match="either actions or the single action"):
        Rule.model_validate({"action": "archive", "actions": [act("archive")]})


def test_a_rule_has_one_to_six_actions() -> None:
    marks = [act("label", text=f"M{i}", tone="blue") for i in range(6)]
    assert len(Rule.model_validate({"actions": marks}).actions) == 6
    with pytest.raises(ValidationError, match="1 to 6 actions, not 7"):
        Rule.model_validate({"actions": [*marks, act("label", text="M7", tone="blue")]})
    with pytest.raises(ValidationError, match="1 to 6 actions, not 0"):
        Rule.model_validate({"actions": []})


@pytest.mark.parametrize(
    "once",
    [
        act("set_state", state="s"),
        act("phase", phase="done"),
        act("colour", tone="red"),
        act("format", title={"bold": True}),
        act("archive"),
        act("labels", labels={"a": "add"}),
    ],
)
def test_an_action_that_would_contradict_itself_may_appear_only_once(once: dict[str, Any]) -> None:
    with pytest.raises(
        ValidationError, match=f"a rule can have the action {once['action']} only once"
    ):
        Rule.model_validate({"actions": [once, act("label", text="x", tone="red"), once]})


def test_delete_twice_is_refused_and_marks_may_be_several() -> None:
    with pytest.raises(ValidationError, match="the action delete only once"):
        Rule.model_validate({"when": _title("x"), "actions": [act("delete"), act("delete")]})
    several = Rule.model_validate(
        {
            "actions": [
                act("label", text="A", tone="red"),
                act("label", text="B", tone="blue"),
                act("unmark", text="C"),
                act("unmark", text="D"),
            ]
        }
    )
    assert len(several.actions) == 4


def test_the_api_refuses_a_duplicate_with_its_reason(client: TestClient) -> None:
    reply = put_lane(client, "backlog", rule(act("colour", tone="red"), act("colour", tone="blue")))
    assert reply.status_code == 422
    assert "a rule can have the action colour only once" in str(reply.json()["detail"])


def _title(value: str) -> dict[str, Any]:
    item = {"type": "condition", "field": "title", "op": "contains", "value": value}
    return {"type": "group", "mode": "all", "items": [item]}


def test_a_rule_with_a_delete_action_is_off_until_switched_on() -> None:
    made = Rule.model_validate({"when": _title("x"), "actions": [act("archive"), act("delete")]})
    assert made.enabled is False
    with pytest.raises(ValidationError, match="give at least one condition"):
        Rule.model_validate({"actions": [act("label", text="x", tone="red"), act("delete")]})


def test_every_action_of_a_rule_must_be_one_the_place_offers(client: TestClient) -> None:
    refused = put_board(
        client, rule(act("label", text="x", tone="red"), act("phase", phase="done"))
    )
    assert refused.status_code == 422 and "not 'phase'" in refused.text
    lane = put_lane(client, "backlog", rule(act("archive"), act("delete")))
    assert lane.status_code == 422


# ── what several actions do ──


def test_the_stored_changes_run_in_the_order_of_the_rule_and_the_marks_from_the_same_condition(
    client: TestClient,
) -> None:
    closed, shipped = state_id(client, "Closed"), label_id(client, "Shipped")
    both = [act("set_state", state=closed), act("labels", labels={shipped: "add"})]
    reply = put_lane(
        client,
        "done",
        rule(*both, act("colour", tone="green"), act("label", text="Done", tone="blue")),
    )
    assert reply.status_code == 200, reply.text
    made = card(client, "mine")
    assert client.patch(f"/api/tasks/{made['id']}", json={"status": "done"}).status_code == 200
    now = read(client, made)
    assert now["state_name"] == "Closed" and [x["name"] for x in now["labels"]] == ["Shipped"]
    assert now["marks"]["colour"]["tone"] == "green"
    assert [m["text"] for m in now["marks"]["labels"]] == ["Done"]

    def entry_kinds(item: dict[str, Any]) -> list[str]:
        items = client.get(f"/api/tasks/{item['id']}/activity").json()["items"]
        return [e["kind"] for e in items if e["actor_name"] == "lane rule"]

    first = entry_kinds(made)
    assert sorted(first) == ["labels", "state"]
    put_lane(client, "In Progress", rule(*reversed(both)))
    other = card(client, "other")
    client.patch(f"/api/tasks/{other['id']}", json={"status": "In Progress"})
    assert entry_kinds(other) == list(reversed(first)), (
        "the order of the list is the order of the changes"
    )


def test_a_state_set_by_a_later_action_of_the_same_rule_does_not_override_the_request(
    client: TestClient,
) -> None:
    closed, shipped = state_id(client, "Closed"), label_id(client, "Shipped")
    review = state_id(client, "Review")
    put_lane(
        client, "done", rule(act("labels", labels={shipped: "add"}), act("set_state", state=closed))
    )
    made = card(client, "mine")
    client.patch(f"/api/tasks/{made['id']}", json={"status": "done", "state": "Review"})
    now = read(client, made)
    assert (
        now["state_name"] == "Review"
        and [x["name"] for x in now["labels"]] == ["Shipped"]
        and review
    )


def test_a_second_action_that_archives_hides_the_card_too(client: TestClient) -> None:
    made = card(client, "old news")
    reply = put_lane(client, "backlog", rule(act("label", text="Old", tone="red"), act("archive")))
    assert reply.status_code == 200, reply.text
    assert client.get(f"/api/tasks/{made['id']}").json()["archived_at"] is not None


def test_the_state_and_label_checks_read_every_action_of_a_rule(client: TestClient) -> None:
    closed, shipped = state_id(client, "Closed"), label_id(client, "Shipped")
    unknown = put_lane(
        client, "done", rule(act("phase", phase="done"), act("set_state", state="no"))
    )
    assert unknown.status_code == 422
    assert unknown.json()["detail"] == "A rule sets a state that does not exist."
    ok = put_lane(
        client,
        "done",
        rule(
            act("phase", phase="done"),
            act("set_state", state=closed),
            act("labels", labels={shipped: "remove"}),
        ),
    )
    assert ok.status_code == 200, ok.text
    assert client.delete(f"/api/board/states/{closed}").status_code == 409
    assert client.delete(f"/api/board/labels/{shipped}").status_code == 409


# ── Remove a mark ──


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({}, "unmark: give a text of 1 to 24 characters"),
        ({"text": "   "}, "unmark: give a text of 1 to 24 characters"),
        ({"text": "x" * 25}, "unmark: give a text of 1 to 24 characters"),
        ({"text": "Draft", "tone": "red"}, "unmark: unknown parameter 'tone'"),
    ],
)
def test_a_remove_a_mark_action_needs_a_short_text(params: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        Rule.model_validate({"actions": [{"action": "unmark", "params": params}]})


def test_a_lane_rule_hides_a_mark_that_a_board_rule_gives(client: TestClient) -> None:
    assert (
        put_board(
            client,
            rule(act("label", text="Draft", tone="blue"), act("label", text="Keep", tone="red")),
        ).status_code
        == 200
    )
    assert put_lane(client, "backlog", rule(act("unmark", text="Draft"))).status_code == 200
    made = card(client, "mine")
    assert mark_texts(client, made) == ["Keep"], "the other marks stay"
    elsewhere = card(client, "elsewhere", "done")
    assert mark_texts(client, elsewhere) == ["Draft", "Keep"], "the lane rule is for its own lane"


def test_removing_wins_over_adding_whatever_the_order_of_the_rules(client: TestClient) -> None:
    # the board's rule that removes comes after the lane's rule that gives, and the other way round
    put_lane(client, "backlog", rule(act("label", text="Draft", tone="blue")))
    put_board(client, rule(act("unmark", text="Draft")))
    assert mark_texts(client, card(client, "one")) == []
    put_lane(client, "backlog", rule(act("unmark", text="Draft")))
    put_board(client, rule(act("label", text="Draft", tone="blue")))
    assert mark_texts(client, card(client, "two")) == []
    put_lane(
        client,
        "backlog",
        rule(act("unmark", text="Draft"), act("label", text="Draft", tone="blue")),
    )
    put_board(client)
    assert mark_texts(client, card(client, "three")) == [], "also within one rule"


def test_the_text_of_a_mark_to_remove_is_compared_trimmed_and_ignoring_case(
    client: TestClient,
) -> None:
    put_board(client, rule(act("label", text="Draft", tone="blue")))
    put_lane(client, "backlog", rule(act("unmark", text="  dRAFT ")))
    assert mark_texts(client, card(client, "mine")) == []


def test_a_mark_comes_back_where_the_condition_of_the_removal_does_not_hold(
    client: TestClient,
) -> None:
    put_board(client, rule(act("label", text="Draft", tone="blue")))
    put_lane(
        client, "backlog", {"when": _title("urgent"), "actions": [act("unmark", text="Draft")]}
    )
    assert mark_texts(client, card(client, "urgent one")) == []
    assert mark_texts(client, card(client, "plain")) == ["Draft"]


def test_both_places_offer_remove_a_mark(client: TestClient) -> None:
    schemas = {s["purpose"]: s for s in client.get("/api/rules/schemas").json()}
    for purpose in ("lane", "board"):
        assert "unmark" in {c["key"] for c in schemas[purpose]["consequences"]}


# ── a rule that no longer fits disables only itself ──


def test_one_rule_with_an_unknown_action_is_skipped_and_the_others_stay_on(
    client: TestClient, migrated_settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    good = {"when": NO_CONDITION, "actions": [act("label", text="Kept", tone="blue")]}
    broken = {"when": NO_CONDITION, "actions": [{"action": "explode", "params": {}}]}
    old_shape = {"when": NO_CONDITION, "action": "colour", "params": {"tone": "green"}}
    store_raw(
        migrated_settings,
        {"lanes": {"backlog": [good, broken, old_shape]}, "board": [broken, good]},
    )
    card_rules._WARNED.clear()
    with caplog.at_level(logging.WARNING, logger="openartifact.tasks.card_rules"):
        lane = client.get("/api/lanes/backlog/rules").json()["rules"]
        client.get("/api/board/rules")
    assert [r["actions"][0]["action"] for r in lane] == ["label", "colour"]
    assert len(client.get("/api/board/rules").json()["rules"]) == 1
    made = card(client, "mine")
    marks = read(client, made)["marks"]
    assert [m["text"] for m in marks["labels"]] == ["Kept"] and marks["colour"]["tone"] == "green"
    skipped = [r.getMessage() for r in caplog.records if "skipped" in r.getMessage()]
    backlog = next(x["id"] for x in client.get("/api/lanes").json() if x["title"] == "Backlog")
    assert any(
        f"lane {backlog} rule 2" in m and "unknown action 'explode'" in m for m in skipped
    ), "the log names the lane by its id: the rules of a lane are stored under it (migration 0096)"
    assert any("board rule 1" in m for m in skipped)
    assert len(skipped) == len(set(skipped)), "a problem is logged once, not on every read"
