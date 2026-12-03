"""The card rule *Move card to lane* in the browser (card #369, ADR-071 addendum 9): the action is built in the rules dialog with a choice of lanes, a rule
that the loop guard switched off shows *Off* with its reason and is switched on by hand, and a label put on a card moves it."""

from __future__ import annotations

from typing import Any

from playwright.sync_api import expect

from tests.e2e.helpers import Board, eventually


def _has(label: str) -> dict[str, Any]:
    return {
        "type": "group",
        "mode": "all",
        "items": [{"type": "condition", "field": "label", "op": "has", "value": [label]}],
    }


def _label(board: Board, name: str) -> str:
    reply = board.api.post("/api/board/labels", json={"name": name, "tone": "blue"})
    reply.raise_for_status()
    found = next(
        x for x in board.api.get("/api/board/labels").json()["labels"] if x["name"] == name
    )
    return str(found["id"])


def _open_lane_settings(board: Board, handle: str):  # type: ignore[no-untyped-def]
    board.lane(handle).locator("[data-lane-menu]").click()
    board.page.get_by_role("menuitem", name="Settings").click()
    dialog = board.page.locator("#card-rules-modal")
    expect(dialog).to_be_visible()
    return dialog


def test_the_action_is_built_in_the_dialog_with_a_choice_of_lanes_but_not_the_rules_own_lane(
    board: Board,
) -> None:
    board.create("Marked", status="backlog")
    board.open()
    dialog = _open_lane_settings(board, "backlog")
    dialog.get_by_role("button", name="Add rule").click()
    assert "Move card to lane" in dialog.get_by_label("Then").locator("option").all_inner_texts()
    dialog.get_by_label("Then").select_option("move")
    lanes = dialog.get_by_label("Move to lane")
    assert lanes.locator("option").all_inner_texts() == ["In Progress", "Done"], (
        "the lane's own lane is not offered"
    )
    lanes.select_option(label="Done")
    dialog.get_by_role("button", name="Done", exact=True).click()
    expect(dialog.locator(".rl-row__summary").first).to_contain_text("Move card to lane: Done")
    dialog.get_by_role("button", name="Save").click()
    expect(dialog).not_to_be_visible()
    saved = board.api.get("/api/lanes/backlog/rules").json()["rules"]
    assert saved[0]["actions"] == [{"action": "move", "params": {"lane_id": board.lane_id("done")}}]
    assert board.stored()["Marked"]["status"] == board.lane_id("backlog"), "not retroactive"


def test_a_rule_the_loop_guard_switched_off_shows_off_and_its_reason_and_is_switched_on_by_hand(
    board: Board,
) -> None:
    board.api.put(
        "/api/lanes/backlog/rules",
        json={
            "rules": [
                {
                    "actions": [{"action": "move", "params": {"lane_id": board.lane_id("done")}}],
                    "enabled": False,
                    "disabled_reason": "loop",
                }
            ]
        },
    ).raise_for_status()
    board.open()
    dialog = _open_lane_settings(board, "backlog")
    row = dialog.locator(".rl-row").first
    expect(row).to_have_attribute("data-state", "off")
    expect(row.locator("[data-disabled-reason='loop']")).to_contain_text("Off: the loop guard")
    switch = row.get_by_role("switch")
    expect(switch).not_to_be_checked()
    switch.check()
    expect(row.locator("[data-disabled-reason]")).to_have_count(0)
    dialog.get_by_role("button", name="Save").click()
    expect(dialog).not_to_be_visible()
    saved = board.api.get("/api/lanes/backlog/rules").json()["rules"][0]
    assert saved["enabled"] is True and saved["disabled_reason"] is None


def test_a_label_put_on_a_card_in_the_dialog_moves_it_and_the_history_names_the_rule(
    board: Board,
) -> None:
    ready = _label(board, "Ready")
    board.api.put(
        "/api/lanes/backlog/rules",
        json={
            "rules": [
                {
                    "when": _has(ready),
                    "actions": [{"action": "move", "params": {"lane_id": board.lane_id("done")}}],
                }
            ]
        },
    ).raise_for_status()
    board.create("Chosen", "backlog")
    board.create("Staying", "backlog")
    board.open()
    dialog = board.open_card("Chosen")
    dialog.rail("labels").click()
    dialog.root.locator(".label-picker:not([hidden])").get_by_role("option", name="Ready").click()
    eventually(lambda: board.titles("done"), ["Chosen"])
    assert board.titles("backlog") == ["Staying"]
    assert board.stored()["Chosen"]["lane_name"] == "Done"
    dialog.open_history()
    expect(dialog.history).to_contain_text("Card rule")
    expect(dialog.history).to_contain_text("moved it from Backlog to Done")
