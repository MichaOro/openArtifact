"""The card rule action *Move card to lane* (card #369; ADR-071 addendum 9, ADR-109 and ADR-111 addenda): a rule moves a card after every saved
change when its condition holds, lane rules before board rules, the first matching rule wins, the entry rules of the target lane run in the same
chain, a lane is visited once per chain, a card in processing or in the archive is skipped with a visible entry, and five moves by rules within
thirty seconds without a person in between switch the rules off and raise a finding of the system window."""

from __future__ import annotations

import sqlite3
from collections.abc import Generator
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from openartifact.app import _create_app
from openartifact.comments.schemas import BROWSER, Author
from openartifact.config import Settings
from openartifact.startup_findings import rule_loop
from openartifact.tasks import rule_moves
from openartifact.tasks.card_rules import Rule
from openartifact.tasks.schemas import TaskUpdate
from tests.helpers import slow_pipeline
from tests.test_integration import HEADERS, TOKEN, _tool

DAY = 86400.0


@pytest.fixture
def client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(
        update={"api_token": TOKEN, "secret_key": "k" * 40, "card_sweep_interval_seconds": 0}
    )
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


@pytest.fixture
def db(migrated_settings: Settings) -> Path:
    return migrated_settings.data_dir / migrated_settings.database_filename


def lane_ids(client: TestClient) -> dict[str, str]:
    return {lane["title"]: lane["id"] for lane in client.get("/api/lanes").json()}


def add_lane(client: TestClient, title: str) -> str:
    assert client.post("/api/lanes", json={"title": title}).status_code in (200, 201)
    return lane_ids(client)[title]


def label_id(client: TestClient, name: str) -> str:
    labels = client.get("/api/board/labels").json()["labels"]
    found = next((x for x in labels if x["name"] == name), None)
    if found is None:
        assert client.post("/api/board/labels", json={"name": name}).status_code in (200, 201)
        found = next(
            x for x in client.get("/api/board/labels").json()["labels"] if x["name"] == name
        )
    return str(found["id"])


def has_label(label: str) -> dict[str, Any]:
    return {
        "type": "group",
        "mode": "all",
        "items": [{"type": "condition", "field": "label", "op": "has", "value": [label]}],
    }


def move_rule(target: str, when: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"actions": [{"action": "move", "params": {"lane_id": target}}]}
    if when is not None:
        body["when"] = when
    return {**body, **extra}


def put_lane(client: TestClient, lane: str, *rules: dict[str, Any]) -> Any:
    return client.put(f"/api/lanes/{lane}/rules", json={"rules": list(rules)})


def put_board(client: TestClient, *rules: dict[str, Any]) -> Any:
    return client.put("/api/board/rules", json={"rules": list(rules)})


def card(client: TestClient, title: str, lane: str = "Backlog", **extra: Any) -> dict[str, Any]:
    reply = client.post("/api/tasks", json={"title": title, "status": lane, **extra})
    assert reply.status_code == 201, reply.text
    return cast(dict[str, Any], reply.json())


def read(client: TestClient, made: dict[str, Any]) -> dict[str, Any]:
    return cast(dict[str, Any], client.get(f"/api/tasks/{made['id']}").json())


def lane_of(client: TestClient, made: dict[str, Any]) -> str:
    return str(read(client, made)["lane_name"])


def patch(client: TestClient, made: dict[str, Any], **body: Any) -> dict[str, Any]:
    reply = client.patch(f"/api/tasks/{made['id']}", json=body)
    assert reply.status_code == 200, reply.text
    return cast(dict[str, Any], reply.json())


def activity(
    client: TestClient, made: dict[str, Any], kind: str | None = None
) -> list[dict[str, Any]]:
    items = client.get(f"/api/tasks/{made['id']}/activity").json()["items"]
    return [i for i in items if kind is None or i["kind"] == kind]


def ping_pong(client: TestClient) -> tuple[str, str]:
    """Backlog and Review move every card to each other after every change: one move per change, never a chain."""
    review = add_lane(client, "Review")
    backlog = lane_ids(client)["Backlog"]
    assert put_lane(client, "Backlog", move_rule(review)).status_code == 200
    assert put_lane(client, "Review", move_rule(backlog)).status_code == 200
    return backlog, review


def as_person(client: TestClient, made: dict[str, Any], **body: Any) -> None:
    """A change by the browser's user (the one actor that counts as a person)."""
    service = client.app.state.artifacts  # type: ignore[attr-defined]
    assert client.portal is not None
    client.portal.call(lambda: service.update(made["id"], TaskUpdate(**body), BROWSER))


def as_script(client: TestClient, made: dict[str, Any], **body: Any) -> None:
    service = client.app.state.artifacts  # type: ignore[attr-defined]
    assert client.portal is not None
    client.portal.call(lambda: service.update(made["id"], TaskUpdate(**body), Author("api", "bot")))


# ── the rule is checked when it is saved ──────────────────────────────


def test_a_move_rule_names_a_lane_by_its_id_or_its_title_and_stores_the_id(
    client: TestClient,
) -> None:
    ids = lane_ids(client)
    assert put_lane(client, "Backlog", move_rule("done")).status_code == 200
    stored = client.get("/api/lanes/Backlog/rules").json()["rules"]
    assert stored[0]["actions"] == [{"action": "move", "params": {"lane_id": ids["Done"]}}]


@pytest.mark.parametrize(
    ("params", "reason"),
    [
        ({}, "move: name the lane"),
        ({"lane_id": ""}, "move: name the lane"),
        ({"lane_id": "x", "extra": 1}, "move: unknown parameter"),
    ],
)
def test_a_move_rule_without_a_lane_is_refused_with_its_reason(
    client: TestClient, params: dict[str, Any], reason: str
) -> None:
    reply = put_lane(client, "Backlog", {"actions": [{"action": "move", "params": params}]})
    assert reply.status_code == 422, reply.text
    assert reason in str(reply.json()["detail"])


def test_a_move_rule_to_a_lane_that_does_not_exist_is_refused(client: TestClient) -> None:
    rule = move_rule("no-such-lane")
    for reply in (put_lane(client, "Backlog", rule), put_board(client, rule)):
        assert reply.status_code == 422, reply.text
        assert "Unknown lane 'no-such-lane'" in str(reply.json()["detail"])


def test_a_lane_rule_that_moves_to_its_own_lane_is_refused_but_a_board_rule_may_name_any_lane(
    client: TestClient,
) -> None:
    reply = put_lane(client, "Backlog", move_rule(lane_ids(client)["Backlog"]))
    assert reply.status_code == 422, reply.text
    assert "its own lane" in str(reply.json()["detail"])
    assert put_board(client, move_rule(lane_ids(client)["Backlog"])).status_code == 200


def test_a_move_action_appears_once_in_a_rule() -> None:
    action = {"action": "move", "params": {"lane_id": "a"}}
    with pytest.raises(ValidationError, match="only once"):
        Rule.model_validate({"actions": [action, action]})


def test_a_rule_switched_on_again_forgets_why_it_was_off() -> None:
    off = Rule.model_validate(
        {
            "actions": [{"action": "move", "params": {"lane_id": "a"}}],
            "enabled": False,
            "disabled_reason": "loop",
        }
    )
    assert off.disabled_reason == "loop"
    on = Rule.model_validate({**off.model_dump(), "enabled": True})
    assert on.disabled_reason is None, "a rule that is on carries no reason"
    with pytest.raises(ValidationError, match="disabled_reason"):
        Rule.model_validate(
            {
                "actions": [{"action": "move", "params": {"lane_id": "a"}}],
                "enabled": False,
                "disabled_reason": "x",
            }
        )


# ── what a rule does ──────────────────────────────────────────────────


def test_a_label_moves_the_card_when_the_rule_holds(client: TestClient) -> None:
    ready = label_id(client, "Ready")
    done = lane_ids(client)["Done"]
    assert put_lane(client, "Backlog", move_rule(done, has_label(ready))).status_code == 200
    made = card(client, "Item")
    patch(client, made, title="Item, renamed")
    assert lane_of(client, made) == "Backlog", "the condition does not hold: the card stays"
    answer = patch(client, made, labels_add=[ready])
    assert answer["lane_name"] == "Done", "the answer of the change shows where the card is now"
    assert lane_of(client, made) == "Done"


def test_an_always_rule_moves_the_card_after_any_change(client: TestClient) -> None:
    done = lane_ids(client)["Done"]
    assert put_board(client, move_rule(done)).status_code == 200
    made = card(client, "Item", "In Progress")
    assert lane_of(client, made) == "Done", "creating a card in a lane is entering it"
    other = card(client, "Other")
    assert lane_of(client, other) == "Done"


def test_a_rule_with_several_criteria_needs_all_of_them(client: TestClient) -> None:
    ready = label_id(client, "Ready")
    states = client.get("/api/board/states").json()["states"]
    first_state = states[0]["id"]
    second = client.post("/api/board/states", json={"name": "Reviewed"})
    assert second.status_code in (200, 201)
    reviewed = next(
        s["id"] for s in client.get("/api/board/states").json()["states"] if s["name"] == "Reviewed"
    )
    when = {
        "type": "group",
        "mode": "all",
        "items": [
            {"type": "condition", "field": "label", "op": "has", "value": [ready]},
            {"type": "condition", "field": "state", "op": "is", "value": [reviewed]},
        ],
    }
    assert put_lane(client, "Backlog", move_rule(lane_ids(client)["Done"], when)).status_code == 200
    made = card(client, "Item")
    patch(client, made, labels_add=[ready])
    assert lane_of(client, made) == "Backlog", "only one of the two criteria holds"
    assert read(client, made)["state_id"] == first_state
    patch(client, made, state=reviewed)
    assert lane_of(client, made) == "Done"


def test_the_rules_of_the_lane_come_before_the_rules_of_the_board(client: TestClient) -> None:
    ids = lane_ids(client)
    in_backlog = {
        "type": "group",
        "mode": "all",
        "items": [{"type": "condition", "field": "lane", "op": "is", "value": "Backlog"}],
    }
    assert put_board(client, move_rule(ids["Done"], in_backlog)).status_code == 200
    assert put_lane(client, "Backlog", move_rule(ids["In Progress"])).status_code == 200
    made = card(client, "Item")
    assert lane_of(client, made) == "In Progress", "the lane's rule won over the board's"
    other = card(client, "Other", "In Progress")
    assert lane_of(client, other) == "In Progress", "the board's rule asks for a card in Backlog"
    assert put_lane(client, "Backlog").status_code == 200
    third = card(client, "Third")
    assert lane_of(client, third) == "Done", "without the lane's rule the board's decides"


def test_the_first_matching_rule_wins_and_a_rule_that_no_longer_fits_is_passed_over(
    client: TestClient,
) -> None:
    ids = lane_ids(client)
    gone = add_lane(client, "Gone")
    assert put_board(client, move_rule(gone)).status_code == 200
    assert client.delete(f"/api/lanes/{gone}").status_code == 200
    assert (
        put_board(client, move_rule(ids["In Progress"]), move_rule(ids["Done"])).status_code == 200
    )
    first = card(client, "First")
    assert lane_of(client, first) == "In Progress"
    # the stored rule that names the deleted lane does nothing, the next one decides
    assert (
        put_board(client, move_rule(ids["Done"]), move_rule(ids["In Progress"])).status_code == 200
    )
    second = card(client, "Second")
    assert lane_of(client, second) == "Done"


def test_a_board_rule_that_names_the_cards_own_lane_holds_but_keeps_the_card(
    client: TestClient,
) -> None:
    ids = lane_ids(client)
    assert put_board(client, move_rule(ids["Backlog"]), move_rule(ids["Done"])).status_code == 200
    made = card(client, "Item")
    assert lane_of(client, made) == "Backlog", (
        "the first holding rule wins, the later one is not tried"
    )
    assert not activity(client, made, "rule_move_skipped")


def test_the_entry_rules_of_the_target_lane_run_and_may_move_the_card_on(
    client: TestClient,
) -> None:
    ids = lane_ids(client)
    ready, shipped = label_id(client, "Ready"), label_id(client, "Shipped")
    closed = client.post("/api/board/states", json={"name": "Closed"})
    assert closed.status_code in (200, 201)
    closed_id = next(
        s["id"] for s in client.get("/api/board/states").json()["states"] if s["name"] == "Closed"
    )
    assert (
        put_lane(client, "Backlog", move_rule(ids["In Progress"], has_label(ready))).status_code
        == 200
    )
    assert (
        put_lane(
            client,
            "In Progress",
            {"actions": [{"action": "labels", "params": {"labels": {shipped: "add"}}}]},
            move_rule(ids["Done"], has_label(shipped)),
        ).status_code
        == 200
    )
    assert (
        put_lane(
            client, "Done", {"actions": [{"action": "set_state", "params": {"state": closed_id}}]}
        ).status_code
        == 200
    )
    made = card(client, "Item")
    patch(client, made, labels_add=[ready])
    final = read(client, made)
    assert final["lane_name"] == "Done", "two moves in one chain"
    assert final["state_id"] == closed_id, "the entry rules of the last lane ran"
    assert {x["name"] for x in final["labels"]} == {"Ready", "Shipped"}, (
        "the entry rules of the middle lane ran"
    )
    moves = [e["data"]["to"] for e in reversed(activity(client, made, "lane"))]
    assert moves == ["In Progress", "Done"]


def test_the_history_names_the_rule_as_the_author_of_the_move(client: TestClient) -> None:
    done = lane_ids(client)["Done"]
    assert put_lane(client, "Backlog", move_rule(done, name="Ship it")).status_code == 200
    made = card(client, "Item")
    entry = activity(client, made, "lane")[0]
    assert (entry["actor_kind"], entry["actor_name"]) == ("system", "card rule")
    assert entry["data"]["from"] == "Backlog" and entry["data"]["to"] == "Done"
    assert entry["data"]["rule"] == {
        "place": "lane",
        "lane": "Backlog",
        "lane_id": lane_ids(client)["Backlog"],
        "index": 1,
        "name": "Ship it",
        "key": entry["data"]["rule"]["key"],
    }


def test_a_move_by_a_rule_publishes_the_events_of_any_move(client: TestClient) -> None:
    ready = label_id(client, "Ready")
    assert (
        put_lane(
            client, "Backlog", move_rule(lane_ids(client)["Done"], has_label(ready))
        ).status_code
        == 200
    )
    made = card(client, "Item")
    seen: list[tuple[str, Any]] = []
    bus = client.app.state.event_bus  # type: ignore[attr-defined]
    original = bus.publish

    def spy(name: str, data: Any) -> None:
        seen.append((name, data))
        original(name, data)

    bus.publish = spy
    patch(client, made, labels_add=[ready])
    names = [n for n, _ in seen]
    assert "task.updated" in names, "the change that was asked for"
    moved = [d for n, d in seen if n == "task.moved"]
    assert [d["status"] for d in moved] == [lane_ids(client)["Done"]]
    created = [d for n, d in seen if n == "activity.created" and d["kind"] == "lane"]
    assert len(created) == 1 and created[0]["actor_name"] == "card rule"


def test_a_done_lane_is_a_target_and_the_progress_of_the_parent_follows(client: TestClient) -> None:
    ids = lane_ids(client)
    ready = label_id(client, "Ready")
    assert (
        client.put(
            "/api/lanes/Done/rules",
            json={"rules": [{"actions": [{"action": "phase", "params": {"phase": "done"}}]}]},
        ).status_code
        == 200
    )
    assert put_lane(client, "Backlog", move_rule(ids["Done"], has_label(ready))).status_code == 200
    parent = card(client, "Parent")
    child = card(client, "Child", parent_id=parent["id"])
    assert read(client, parent)["children_done"] == 0
    patch(client, child, labels_add=[ready])
    assert read(client, child)["phase"] == "done"
    assert (read(client, parent)["children_done"], read(client, parent)["all_children_done"]) == (
        1,
        True,
    )


def test_the_tool_that_moves_cards_triggers_the_rules_of_the_lane_the_card_comes_into(
    client: TestClient,
) -> None:
    ids = lane_ids(client)
    assert put_lane(client, "In Progress", move_rule(ids["Done"])).status_code == 200
    made = card(client, "Item")
    patch(client, made, status="In Progress")
    assert lane_of(client, made) == "Done", (
        "a move saved through PATCH, as the tool move_artifacts does it"
    )
    other = card(client, "Other")
    result = _tool(client, "move_artifacts", artifacts=[other["id"]], lane="In Progress")
    assert not result.get("isError"), result
    assert lane_of(client, other) == "Done"


def test_a_rule_does_not_move_the_cards_that_were_there_when_it_was_made(
    client: TestClient,
) -> None:
    ready = label_id(client, "Ready")
    made = card(client, "Item", labels=[ready])
    assert (
        put_lane(
            client, "Backlog", move_rule(lane_ids(client)["Done"], has_label(ready))
        ).status_code
        == 200
    )
    assert lane_of(client, made) == "Backlog", "creating the rule moves nothing"
    patch(client, made, labels_remove=[ready])
    assert lane_of(client, made) == "Backlog"
    patch(client, made, labels_add=[ready])
    assert lane_of(client, made) == "Done", "take the label off and put it back to do it later"


def test_a_rule_that_is_off_moves_nothing(client: TestClient) -> None:
    assert put_board(client, move_rule(lane_ids(client)["Done"], enabled=False)).status_code == 200
    assert lane_of(client, card(client, "Item")) == "Backlog"


# ── a card that cannot be moved now ───────────────────────────────────


def test_a_card_in_processing_is_not_moved_and_the_skip_is_written_down(client: TestClient) -> None:
    ready = label_id(client, "Ready")
    assert (
        put_board(client, move_rule(lane_ids(client)["Done"], has_label(ready))).status_code == 200
    )
    pipeline = slow_pipeline(client)
    made = card(client, "Item", pipeline_id=pipeline["id"])
    assert (
        client.post(
            f"/api/tasks/{made['id']}/run", json={"pipeline_id": pipeline["id"]}
        ).status_code
        == 201
    )
    patch(client, made, labels_add=[ready])  # labels stay changeable while a run works on the card
    assert lane_of(client, made) == "Backlog"
    skipped = activity(client, made, "rule_move_skipped")
    assert len(skipped) == 1
    assert skipped[0]["data"]["reason"] == "processing"
    assert skipped[0]["data"]["to"] == "Done"
    assert skipped[0]["actor_name"] == "card rule"
    client.post(f"/api/tasks/{made['id']}/stop")


def test_an_archived_card_is_not_moved_and_the_skip_is_written_down(client: TestClient) -> None:
    ready = label_id(client, "Ready")
    assert (
        put_board(client, move_rule(lane_ids(client)["Done"], has_label(ready))).status_code == 200
    )
    other = card(client, "Other")
    patch(client, other, labels_add=[ready], archive=True)
    skipped = activity(client, other, "rule_move_skipped")
    assert [s["data"]["reason"] for s in skipped] == ["archived"]
    assert read(client, other)["archived_at"] is not None
    assert read(client, other)["archived_from_lane"] == "Backlog"


# ── the loop guard: one chain ─────────────────────────────────────────


def test_a_circle_is_broken_after_the_first_round_and_the_skip_is_written_down(
    client: TestClient,
) -> None:
    review = add_lane(client, "Review")
    backlog = lane_ids(client)["Backlog"]
    one, two = label_id(client, "One"), label_id(client, "Two")
    assert put_lane(client, "Backlog", move_rule(review, has_label(one))).status_code == 200
    assert put_lane(client, "Review", move_rule(backlog, has_label(two))).status_code == 200
    made = card(client, "Item")
    patch(client, made, labels_add=[one, two])
    assert lane_of(client, made) == "Review", "the card stays where the chain stopped"
    skipped = activity(client, made, "rule_move_skipped")
    assert [(s["data"]["reason"], s["data"]["to"]) for s in skipped] == [("cycle", "Backlog")]
    assert len(activity(client, made, "lane")) == 1


def test_a_move_the_user_made_is_not_undone_by_a_rule_that_sends_the_card_back(
    client: TestClient,
) -> None:
    review = add_lane(client, "Review")
    backlog = lane_ids(client)["Backlog"]
    assert put_lane(client, "Review", move_rule(backlog)).status_code == 200
    made = card(client, "Item")
    as_person(client, made, status=review)
    assert lane_of(client, made) == "Review"
    assert [s["data"]["reason"] for s in activity(client, made, "rule_move_skipped")] == ["cycle"]


# ── the loop guard: five moves by rules within thirty seconds ─────────


def test_the_constants_of_the_time_window_are_five_moves_in_thirty_seconds() -> None:
    assert (rule_moves.LOOP_MOVES, rule_moves.LOOP_WINDOW_SECONDS) == (5, 30.0)


def test_five_moves_by_rules_without_a_person_switch_the_rules_off_and_raise_a_finding(
    client: TestClient,
) -> None:
    made = card(client, "Secret title of the card")
    ping_pong(client)
    for number in range(1, 5):
        as_script(client, made, title=f"change {number}")
    assert all(r["enabled"] for r in client.get("/api/lanes/Backlog/rules").json()["rules"])
    as_script(client, made, title="change 5")
    for lane in ("Backlog", "Review"):
        rules = client.get(f"/api/lanes/{lane}/rules").json()["rules"]
        assert [(r["enabled"], r["disabled_reason"]) for r in rules] == [(False, "loop")]
    where = lane_of(client, made)
    as_script(client, made, title="change 6")
    assert lane_of(client, made) == where, "the rules are off: nothing moves any more"
    assert len(activity(client, made, "lane")) == 5
    assert "loop" in [s["data"]["reason"] for s in activity(client, made, "rule_move_skipped")]

    findings = client.get("/api/startup-findings").json()
    loops = [f for f in findings if f["code"] == "rule_loop"]
    assert len(loops) == 1
    assert loops[0]["severity"] == "warning"
    message = loops[0]["message"]
    assert f"#{made['number']}" in message and "Backlog" in message and "Review" in message
    assert "rule 1 of lane Backlog" in message and "rule 1 of lane Review" in message
    assert "Secret title" not in message, "no content of the card"
    events = [
        e for e in client.get("/api/security-events").json() if e["action"] == "startup.finding"
    ]
    assert [e["detail"]["code"] for e in events if e["detail"]["code"] == "rule_loop"] == [
        "rule_loop"
    ]


def test_the_open_pages_hear_of_the_switched_off_rules_and_of_the_finding(
    client: TestClient,
) -> None:
    ping_pong(client)
    heard: list[str] = []
    bus = client.app.state.event_bus  # type: ignore[attr-defined]
    original = bus.publish

    def spy(name: str, data: Any) -> None:
        heard.append(name)
        original(name, data)

    bus.publish = spy
    made = card(client, "Item")
    for number in range(5):
        as_script(client, made, title=f"change {number}")
    assert "startup_findings.changed" in heard
    assert "cards.rules.changed" in heard, "the editor reads the rules again"


def test_a_person_in_between_starts_the_count_again(client: TestClient) -> None:
    made = card(client, "Item")
    ping_pong(client)
    for number in range(4):
        as_script(client, made, title=f"script {number}")
    as_person(
        client, made, title="the user looks at it"
    )  # a move by a rule follows this change, too
    for number in range(3):
        as_script(client, made, title=f"again {number}")
    assert all(r["enabled"] for r in client.get("/api/lanes/Backlog/rules").json()["rules"])
    assert not [f for f in client.get("/api/startup-findings").json() if f["code"] == "rule_loop"]
    assert len(activity(client, made, "lane")) >= 8


def test_moves_by_rules_in_days_apart_are_no_loop(client: TestClient, db: Path) -> None:
    """Monday to Friday: Review, In Progress, Review, In Progress, Review. Each move is its own trigger and a day apart."""
    made = card(client, "Item")
    ping_pong(client)
    for number in range(8):
        as_script(client, made, title=f"day {number}")
        with sqlite3.connect(db) as conn:
            conn.execute(
                "UPDATE task_activity SET created_at = datetime(created_at, '-1 day') WHERE task_id = ?",
                (made["id"],),
            )
    assert all(r["enabled"] for r in client.get("/api/lanes/Backlog/rules").json()["rules"])
    assert not [f for f in client.get("/api/startup-findings").json() if f["code"] == "rule_loop"]
    assert len(activity(client, made, "lane")) == 8


def test_a_rule_the_user_switched_on_by_hand_works_again(client: TestClient) -> None:
    made = card(client, "Item")
    ping_pong(client)
    for number in range(5):
        as_script(client, made, title=f"change {number}")
    rules = client.get("/api/lanes/Backlog/rules").json()["rules"]
    assert rules[0]["enabled"] is False
    rules[0]["enabled"] = True
    assert put_lane(client, "Backlog", *rules).status_code == 200
    again = client.get("/api/lanes/Backlog/rules").json()["rules"]
    assert again[0]["enabled"] is True and again[0]["disabled_reason"] is None


# ── the finding itself ────────────────────────────────────────────────


def test_the_finding_is_worded_without_the_content_of_the_card_and_has_a_stable_fingerprint() -> (
    None
):
    first = rule_loop(7, ["Backlog", "Review", "Backlog"], ["rule 1 of lane Backlog"], 5)
    again = rule_loop(7, ["Backlog", "Review", "Backlog"], ["rule 1 of lane Backlog"], 5)
    other = rule_loop(8, ["Backlog", "Review", "Backlog"], ["rule 1 of lane Backlog"], 5)
    assert first.fingerprint == again.fingerprint != other.fingerprint
    assert (first.code, first.severity, first.subject) == ("rule_loop", "warning", "#7")
    assert (
        "#7" in first.message
        and "Backlog" in first.message
        and "rule 1 of lane Backlog" in first.message
    )


def test_a_start_does_not_take_back_the_finding_of_a_loop(
    client: TestClient,
) -> None:
    from openartifact.startup_findings_service import RUNTIME_CODES

    assert "rule_loop" in RUNTIME_CODES
