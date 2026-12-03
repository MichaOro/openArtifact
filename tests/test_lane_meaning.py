"""What a lane means and what it gives a card that comes in (ADR-109): the lane rules *Lane meaning*, *Set the state* and *Labels*, the
card's ``phase`` derived from them, the stored change when a card enters the lane from every path (a move, the MCP tool, creation, the archive) and the
progress of a parent (an archived child counts as it did when archived; a child that leaves the done lane lowers the count)."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from tests.test_integration import HEADERS, TOKEN, _content, _tool


@pytest.fixture
def client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(
        update={"api_token": TOKEN, "secret_key": "k" * 40, "card_sweep_interval_seconds": 0}
    )
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


def card(client: TestClient, title: str, lane: str = "backlog", **extra: Any) -> dict[str, Any]:
    reply = client.post("/api/tasks", json={"title": title, "status": lane, **extra})
    assert reply.status_code == 201, reply.text
    return cast(dict[str, Any], reply.json())


def read(client: TestClient, made: dict[str, Any]) -> dict[str, Any]:
    return cast(dict[str, Any], client.get(f"/api/tasks/{made['id']}").json())


def put_rules(client: TestClient, lane: str, *rules: dict[str, Any]) -> Any:
    return client.put(f"/api/lanes/{lane}/rules", json={"rules": list(rules)})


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


def meaning(phase: str) -> dict[str, Any]:
    return {"action": "phase", "params": {"phase": phase}}


def activity(client: TestClient, made: dict[str, Any]) -> list[dict[str, Any]]:
    return cast(
        list[dict[str, Any]], client.get(f"/api/tasks/{made['id']}/activity").json()["items"]
    )


# ── the rules are checked when they are saved ─────────────────────────


@pytest.mark.parametrize(
    ("rule", "reason"),
    [
        ({"action": "phase", "params": {"phase": "finished"}}, "the lane means one of"),
        ({"action": "phase", "params": {}}, "the lane means one of"),
        ({"action": "set_state", "params": {}}, "name the state"),
        ({"action": "add_labels", "params": {"labels": "x"}}, "name the labels as a list of ids"),
        ({"action": "add_labels", "params": {"labels": [""]}}, "name the labels as a list of ids"),
        ({"action": "labels", "params": {"labels": "x"}}, "map of label id to add or remove"),
        ({"action": "labels", "params": {"labels": {"": "add"}}}, "named by its id"),
        ({"action": "labels", "params": {"labels": {"a": "toggle"}}}, "put on (add) or taken off"),
        (
            {"action": "labels", "params": {"labels": {f"l{i}": "add" for i in range(51)}}},
            "name at most 50 labels",
        ),
        (
            {"action": "labels", "params": {"labels": {"a": "add"}, "others": "some"}},
            "others is keep or remove",
        ),
        (
            {"action": "labels", "params": {"labels": {"a": "add"}, "colour": "red"}},
            "unknown parameter",
        ),
        ({"action": "phase", "params": {"phase": "done", "colour": "red"}}, "unknown parameter"),
    ],
)
def test_a_rule_with_wrong_settings_is_refused_with_its_reason(
    client: TestClient, rule: dict[str, Any], reason: str
) -> None:
    reply = put_rules(client, "done", rule)
    assert reply.status_code == 422, reply.text
    assert reason in str(reply.json()["detail"])


def test_a_rule_that_names_a_state_or_a_label_that_does_not_exist_is_refused(
    client: TestClient,
) -> None:
    unknown_state = put_rules(
        client, "done", {"action": "set_state", "params": {"state": "no-such"}}
    )
    assert unknown_state.status_code == 422
    assert unknown_state.json()["detail"] == "A rule sets a state that does not exist."
    unknown_label = put_rules(
        client, "done", {"action": "labels", "params": {"labels": {"no-such": "add"}}}
    )
    assert unknown_label.status_code == 422
    assert unknown_label.json()["detail"] == "A rule asks for a label that does not exist."


def test_the_phase_of_the_lane_is_a_field_of_the_conditions_with_the_three_phases_as_choices(
    client: TestClient,
) -> None:
    """Owner's release of 2026-11-28 (verification of card #185): the lane's phase can be tested by the rules of a lane and of the board."""
    for purpose in ("lane", "board"):
        schema = next(s for s in client.get("/api/rules/schemas").json() if s["purpose"] == purpose)
        field = next(f for f in schema["fields"] if f["key"] == "phase")
        assert (field["kind"], field["options"], field["operators"]) == (
            "choice",
            ["backlog", "in_progress", "done"],
            ["is", "is_not"],
        )


def test_a_rule_on_the_phase_of_the_lane_marks_the_cards_of_a_lane_that_means_it(
    client: TestClient,
) -> None:
    assert put_rules(client, "done", meaning("done")).status_code == 200
    condition = {
        "type": "group",
        "mode": "all",
        "items": [{"type": "condition", "field": "phase", "op": "is", "value": ["done"]}],
    }
    reply = client.put(
        "/api/board/rules",
        json={
            "rules": [
                {
                    "action": "label",
                    "when": condition,
                    "params": {"text": "Shipped out", "tone": "green"},
                }
            ]
        },
    )
    assert reply.status_code == 200, reply.text
    inside, outside = card(client, "inside", "done"), card(client, "outside", "backlog")
    marks_inside = read(client, inside)["marks"]
    assert [x["text"] for x in marks_inside["labels"]] == ["Shipped out"]
    assert not (read(client, outside)["marks"] or {}).get("labels"), (
        "a lane that means nothing has no phase"
    )


def test_the_board_does_not_offer_what_only_a_lane_can_say(client: TestClient) -> None:
    for action, params in (
        ("phase", {"phase": "done"}),
        ("set_state", {"state": state_id(client, "Closed")}),
        ("labels", {"labels": {label_id(client, "Shipped"): "add"}}),
    ):
        reply = client.put(
            "/api/board/rules", json={"rules": [{"action": action, "params": params}]}
        )
        assert reply.status_code == 422, action
        assert "board rules offer" in str(reply.json()["detail"])


def test_a_state_or_a_label_that_a_lane_rule_names_cannot_be_deleted(client: TestClient) -> None:
    closed, shipped = state_id(client, "Closed"), label_id(client, "Shipped")
    assert (
        put_rules(
            client,
            "done",
            {"action": "set_state", "params": {"state": closed}},
            {"action": "labels", "params": {"labels": {shipped: "add"}}},
        ).status_code
        == 200
    )
    state = client.delete(f"/api/board/states/{closed}")
    assert state.status_code == 409, (
        "a rule gives this state: deleting it would leave the rule without one"
    )
    label = client.delete(f"/api/board/labels/{shipped}")
    assert label.status_code == 409
    listed = next(s for s in client.get("/api/board/states").json()["states"] if s["id"] == closed)
    assert listed["rule_count"] == 1 and listed["deletable"] is False


# ── what a lane means ─────────────────────────────────────────────────


def test_a_lane_without_a_condition_means_what_its_rule_says_and_its_cards_have_that_phase(
    client: TestClient,
) -> None:
    before = {lane["title"]: lane["meaning"] for lane in client.get("/api/lanes").json()}
    assert set(before.values()) == {None}
    assert put_rules(client, "done", meaning("done")).status_code == 200
    lanes = {lane["title"]: lane["meaning"] for lane in client.get("/api/lanes").json()}
    assert lanes["Done"] == "done" and lanes["Backlog"] is None
    in_done, elsewhere = card(client, "in done", "done"), card(client, "elsewhere")
    assert read(client, in_done)["phase"] == "done"
    assert read(client, in_done)["marks"]["phase"] == "done"
    assert read(client, elsewhere)["phase"] is None


def test_the_phase_is_not_the_mark_that_draws_a_card_struck_through(client: TestClient) -> None:
    """``marks.done`` (the old rule *Set card as done*) only draws; the new phase is another field and does not change it."""
    assert put_rules(client, "done", meaning("done")).status_code == 200
    finished = card(client, "x", "done")
    assert read(client, finished)["marks"]["done"] is False
    assert read(client, finished)["phase"] == "done"


def test_a_rule_with_a_condition_names_the_phase_of_some_cards_but_does_not_make_the_lane_a_done_lane(
    client: TestClient,
) -> None:
    only_marked = {
        "action": "phase",
        "params": {"phase": "done"},
        "when": {
            "type": "group",
            "mode": "all",
            "items": [{"type": "condition", "field": "title", "op": "contains", "value": "ship"}],
        },
    }
    assert put_rules(client, "In Progress", only_marked).status_code == 200
    assert {lane["title"]: lane["meaning"] for lane in client.get("/api/lanes").json()}[
        "In Progress"
    ] is None
    shipped, other = card(client, "ship it", "In Progress"), card(client, "other", "In Progress")
    assert read(client, shipped)["phase"] == "done" and read(client, other)["phase"] is None


def test_several_lanes_may_mean_done_and_a_switched_off_rule_means_nothing(
    client: TestClient,
) -> None:
    assert put_rules(client, "done", meaning("done")).status_code == 200
    assert put_rules(client, "In Progress", meaning("done")).status_code == 200
    meanings = {lane["title"]: lane["meaning"] for lane in client.get("/api/lanes").json()}
    assert meanings["Done"] == meanings["In Progress"] == "done"
    off = {**meaning("done"), "enabled": False}
    assert put_rules(client, "In Progress", off).status_code == 200
    assert {lane["title"]: lane["meaning"] for lane in client.get("/api/lanes").json()}[
        "In Progress"
    ] is None


# ── what a lane gives a card that comes in ────────────────────────────


def set_up_done_lane(client: TestClient) -> tuple[str, str]:
    closed, shipped = state_id(client, "Closed"), label_id(client, "Shipped")
    reply = put_rules(
        client,
        "done",
        meaning("done"),
        {"action": "set_state", "params": {"state": closed}},
        {"action": "labels", "params": {"labels": {shipped: "add"}}},
    )
    assert reply.status_code == 200, reply.text
    return closed, shipped


def given(client: TestClient, made: dict[str, Any]) -> dict[str, Any]:
    """The state, the labels and the history entries a card has now."""
    now = read(client, made)
    entries = [(e["kind"], e["actor_name"], e["data"]) for e in activity(client, made)]
    return {
        "state": now["state_name"],
        "labels": [x["name"] for x in now["labels"]],
        "entries": entries,
    }


def test_a_card_moved_into_the_lane_gets_its_state_and_labels_and_the_history_says_who(
    client: TestClient,
) -> None:
    set_up_done_lane(client)
    mine = card(client, "mine")
    assert client.patch(f"/api/tasks/{mine['id']}", json={"status": "done"}).status_code == 200
    now = given(client, mine)
    assert now["state"] == "Closed" and now["labels"] == ["Shipped"]
    assert ("state", "lane rule", {"from": "Open", "to": "Closed"}) in now["entries"]
    assert ("labels", "lane rule", {"added": ["Shipped"], "removed": []}) in now["entries"]


def test_the_mcp_tool_that_moves_cards_gets_the_same_result(client: TestClient) -> None:
    set_up_done_lane(client)
    mine = card(client, "mine")
    moved = _tool(client, "move_artifacts", artifacts=[str(mine["number"])], lane="Done")
    assert not moved.get("isError"), moved
    now = given(client, mine)
    assert now["state"] == "Closed" and now["labels"] == ["Shipped"]


def test_the_mcp_tool_that_updates_a_card_gets_the_same_result_when_it_changes_the_lane(
    client: TestClient,
) -> None:
    set_up_done_lane(client)
    mine = card(client, "mine")
    updated = _tool(client, "update_artifact", artifact=str(mine["number"]), lane="Done")
    assert not updated.get("isError"), updated
    now = given(client, mine)
    assert now["state"] == "Closed" and now["labels"] == ["Shipped"]
    assert ("state", "lane rule", {"from": "Open", "to": "Closed"}) in now["entries"]


def test_a_card_moved_by_the_artifact_node_gets_the_state_and_labels_of_the_lane(
    client: TestClient,
) -> None:
    """A pipeline moves its card with the Artifact node (ADR-111, an *Update artifact* with a lane change): the node goes through the same service as the
    drag and the API, so the lane rules *Set state* and *Add labels* are applied and the history names the lane rule as the actor of those two changes
    (the verification of card #185 found no test that said so)."""
    from tests.test_artifact_node_writes import _one

    set_up_done_lane(client)
    mine = card(client, "mine")
    step = _one(
        client,
        mine,
        operation="Update artifact",
        changes=[{"change": "lane", "value": "done"}],
    )
    assert step["outcome"] == "pass", step
    now = given(client, mine)
    assert now["state"] == "Closed" and now["labels"] == ["Shipped"]
    assert ("state", "lane rule", {"from": "Open", "to": "Closed"}) in now["entries"]
    assert ("labels", "lane rule", {"added": ["Shipped"], "removed": []}) in now["entries"]
    assert any(kind == "lane" and actor == step["node_name"] for kind, actor, _ in now["entries"])


def test_a_card_created_in_the_lane_gets_them_too(client: TestClient) -> None:
    set_up_done_lane(client)
    made = card(client, "born done", "done")
    now = given(client, made)
    assert now["state"] == "Closed" and now["labels"] == ["Shipped"]
    assert any(kind == "state" and actor == "lane rule" for kind, actor, _ in now["entries"])


def test_a_card_taken_out_of_the_archive_into_the_lane_gets_them_too(client: TestClient) -> None:
    mine = card(client, "mine", "done")
    assert client.post(f"/api/tasks/{mine['id']}/archive").status_code == 200
    set_up_done_lane(client)
    assert (
        given(client, mine)["state"] == "Open"
    )  # the rules came later: a card that stays is not touched
    assert client.post(f"/api/tasks/{mine['id']}/unarchive").status_code == 200
    now = given(client, mine)
    assert now["state"] == "Closed" and now["labels"] == ["Shipped"]


def test_a_move_that_stays_in_the_lane_and_a_card_that_already_has_them_change_nothing(
    client: TestClient,
) -> None:
    set_up_done_lane(client)
    mine = card(client, "mine", "done")
    entries_after_creation = len(given(client, mine)["entries"])
    assert client.patch(f"/api/tasks/{mine['id']}", json={"title": "renamed"}).status_code == 200
    reordered = client.patch(f"/api/tasks/{mine['id']}", json={"status": "done"})
    assert reordered.status_code == 200
    kinds = [kind for kind, _, _ in given(client, mine)["entries"]]
    assert kinds.count("state") == 1 and kinds.count("labels") == 1, kinds
    assert len(kinds) == entries_after_creation + 1  # only the rename


def test_labels_are_added_never_taken_off_and_a_label_the_card_has_is_not_added_twice(
    client: TestClient,
) -> None:
    set_up_done_lane(client)
    own = label_id(client, "Mine")
    mine = card(client, "mine", labels=["Mine", "Shipped"])
    assert client.patch(f"/api/tasks/{mine['id']}", json={"status": "done"}).status_code == 200
    now = given(client, mine)
    assert sorted(now["labels"]) == ["Mine", "Shipped"] and own
    by_rule = [d for kind, actor, d in now["entries"] if kind == "labels" and actor == "lane rule"]
    assert by_rule == [], (
        "the card had both labels: the lane added nothing, so no entry of the lane rule says so"
    )


def test_a_state_the_request_sets_itself_wins_over_the_state_of_the_lane(
    client: TestClient,
) -> None:
    set_up_done_lane(client)
    review = state_id(client, "Review")
    mine = card(client, "mine")
    moved = client.patch(f"/api/tasks/{mine['id']}", json={"status": "done", "state": "Review"})
    assert moved.status_code == 200
    now = given(client, mine)
    assert now["state"] == "Review", "the user asked for both: the explicit one wins"
    assert now["labels"] == ["Shipped"], "the labels are only added, whatever the request set"
    assert review


def test_the_first_rule_that_sets_a_state_wins_and_a_condition_limits_the_rule(
    client: TestClient,
) -> None:
    closed, review = state_id(client, "Closed"), state_id(client, "Review")
    urgent = {
        "type": "group",
        "mode": "all",
        "items": [{"type": "condition", "field": "title", "op": "contains", "value": "urgent"}],
    }
    reply = put_rules(
        client,
        "done",
        {"action": "set_state", "params": {"state": review}, "when": urgent},
        {"action": "set_state", "params": {"state": closed}},
    )
    assert reply.status_code == 200, reply.text
    urgent_card, plain = card(client, "urgent one"), card(client, "plain")
    for made in (urgent_card, plain):
        assert client.patch(f"/api/tasks/{made['id']}", json={"status": "done"}).status_code == 200
    assert given(client, urgent_card)["state"] == "Review"
    assert given(client, plain)["state"] == "Closed"


def test_a_switched_off_entry_rule_does_nothing(client: TestClient) -> None:
    closed = state_id(client, "Closed")
    off = {"action": "set_state", "params": {"state": closed}, "enabled": False}
    assert put_rules(client, "done", off).status_code == 200
    mine = card(client, "mine")
    assert client.patch(f"/api/tasks/{mine['id']}", json={"status": "done"}).status_code == 200
    assert given(client, mine)["state"] == "Open"


def test_a_move_published_for_other_windows_carries_the_state_the_rule_gave(
    client: TestClient,
) -> None:
    set_up_done_lane(client)
    mine = card(client, "mine")
    answer = client.patch(f"/api/tasks/{mine['id']}", json={"status": "done"}).json()
    assert answer["state_name"] == "Closed" and [x["name"] for x in answer["labels"]] == ["Shipped"]
    assert answer["phase"] == "done"


# ── the progress of a parent ──────────────────────────────────────────


def test_a_parent_counts_its_children_that_stand_in_a_done_lane(client: TestClient) -> None:
    assert put_rules(client, "done", meaning("done")).status_code == 200
    parent = card(client, "parent")
    first = card(client, "a", "done", parent_id=parent["id"])
    card(client, "b", "done", parent_id=parent["id"])
    card(client, "c", "backlog", parent_id=parent["id"])
    now = read(client, parent)
    assert (now["children_done"], now["children_total"], now["all_children_done"]) == (2, 3, False)
    assert client.patch(f"/api/tasks/{first['id']}", json={"status": "backlog"}).status_code == 200
    now = read(client, parent)
    assert (now["children_done"], now["children_total"]) == (1, 3), (
        "a child that leaves the done lane is not done any more; the parent stays where it is"
    )
    assert now["lane_name"] == "Backlog"


def test_a_parent_with_all_children_done_says_so_and_a_card_without_children_never_does(
    client: TestClient,
) -> None:
    assert put_rules(client, "done", meaning("done")).status_code == 200
    parent, loner = card(client, "parent"), card(client, "loner", "done")
    card(client, "a", "done", parent_id=parent["id"])
    card(client, "b", "done", parent_id=parent["id"])
    now = read(client, parent)
    assert (now["children_done"], now["children_total"], now["all_children_done"]) == (2, 2, True)
    alone = read(client, loner)
    assert (alone["children_done"], alone["children_total"], alone["all_children_done"]) == (
        0,
        0,
        False,
    )


def test_an_archived_child_from_a_done_lane_stays_done_so_seven_of_seven(
    client: TestClient,
) -> None:
    """The owner's rule of 2026-12-01 (live card #232 read "4 of 7" with all seven done): an archived child counts as it did when archived."""
    assert put_rules(client, "done", meaning("done")).status_code == 200
    parent = card(client, "parent")
    for n in range(4):
        card(client, f"active {n}", "done", parent_id=parent["id"])
    for n in range(3):
        gone = card(client, f"archived {n}", "done", parent_id=parent["id"])
        assert client.post(f"/api/tasks/{gone['id']}/archive").status_code == 200
    now = read(client, parent)
    assert (now["children_done"], now["children_total"], now["all_children_done"]) == (7, 7, True)
    listed = next(t for t in client.get("/api/tasks").json() if t["id"] == parent["id"])
    assert (listed["children_done"], listed["children_total"]) == (7, 7)


def test_archived_children_from_a_lane_that_is_not_done_do_not_count(client: TestClient) -> None:
    assert put_rules(client, "done", meaning("done")).status_code == 200
    parent = card(client, "parent")
    card(client, "a", "done", parent_id=parent["id"])
    card(client, "b", "done", parent_id=parent["id"])
    for lane in ("backlog", "In Progress"):
        gone = card(client, f"gone {lane}", lane, parent_id=parent["id"])
        assert client.post(f"/api/tasks/{gone['id']}/archive").status_code == 200
    now = read(client, parent)
    assert (now["children_done"], now["children_total"], now["all_children_done"]) == (2, 4, False)


def test_a_child_archived_from_done_and_restored_elsewhere_counts_by_its_current_lane(
    client: TestClient,
) -> None:
    assert put_rules(client, "done", meaning("done")).status_code == 200
    parent = card(client, "parent")
    mine = card(client, "mine", "done", parent_id=parent["id"])
    assert client.post(f"/api/tasks/{mine['id']}/archive").status_code == 200
    assert read(client, parent)["children_done"] == 1
    assert client.post(f"/api/tasks/{mine['id']}/unarchive").status_code == 200
    assert client.patch(f"/api/tasks/{mine['id']}", json={"status": "backlog"}).status_code == 200
    now = read(client, parent)
    assert (now["children_done"], now["children_total"], now["all_children_done"]) == (0, 1, False)


def test_a_parent_says_where_its_children_stand_in_the_order_of_the_lanes_with_the_archived_last(
    client: TestClient,
) -> None:
    """ADR-109 addendum 2 (the owner's release of 2026-11-28): ``children_by_lane`` lists only the lanes that hold children, in the order of the
    lanes, and the archived children as an entry of their own; a card without children has none."""
    parent = card(client, "epic")
    card(client, "later", "done", parent_id=parent["id"])
    card(client, "first", "backlog", parent_id=parent["id"])
    card(client, "also later", "done", parent_id=parent["id"])
    gone = card(client, "gone", "In Progress", parent_id=parent["id"])
    assert client.post(f"/api/tasks/{gone['id']}/archive").status_code == 200
    stands = read(client, parent)["children_by_lane"]
    assert [(e["lane"], e["count"], e["archived"]) for e in stands] == [
        ("Backlog", 1, False),
        ("Done", 2, False),
        ("Archived", 1, True),
    ]
    assert all(e["lane_id"] for e in stands[:2]) and stands[2]["lane_id"] is None
    assert read(client, card(client, "single"))["children_by_lane"] == []
    listed = next(t for t in client.get("/api/tasks").json() if t["id"] == parent["id"])
    assert listed["children_by_lane"] == stands, "the list says the same as the single card"


def test_the_progress_is_in_the_list_and_in_the_short_records_of_the_mcp_tools(
    client: TestClient,
) -> None:
    assert put_rules(client, "done", meaning("done")).status_code == 200
    parent = card(client, "parent")
    card(client, "a", "done", parent_id=parent["id"])
    listed = next(t for t in client.get("/api/tasks").json() if t["id"] == parent["id"])
    assert (listed["children_done"], listed["children_total"]) == (1, 1)
    brief = _content(_tool(client, "list_artifacts", brief=True))
    record = next(r for r in brief if r["number"] == parent["number"])
    assert (record["children_done"], record["children_total"], record["all_children_done"]) == (
        1,
        1,
        True,
    )
    assert {r["number"]: r["phase"] for r in brief}[parent["number"] + 1] == "done"
    lanes = _content(_tool(client, "list_lanes"))
    assert {lane["name"]: lane["meaning"] for lane in lanes}["Done"] == "done"
