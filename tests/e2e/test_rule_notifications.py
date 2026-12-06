"""The action *Notify* of the rules in the browser: a lane rule that moves a card and notifies shows one success box with the rule's name and a
click on it opens the card; the rule editor offers *Notify*, and a rule with nothing to tell about cannot be saved."""

from __future__ import annotations

from playwright.sync_api import Page, expect

from tests.e2e.helpers import Board

HOST = "[data-notifications]"
NOTICE = "[data-notice]"
SHIP = {
    "type": "group",
    "mode": "all",
    "items": [{"type": "condition", "field": "title", "op": "contains", "value": "ship"}],
}


def _lane_rules(board: Board, lane: str, *rules: dict) -> None:  # type: ignore[type-arg]
    board.api.put(f"/api/lanes/{lane}/rules", json={"rules": list(rules)}).raise_for_status()


def test_a_lane_rule_that_moves_a_card_shows_a_success_box_with_its_name_and_a_click_opens_the_card(
    board: Board,
) -> None:
    done = board.lane_id("done")
    _lane_rules(
        board,
        "backlog",
        {
            "name": "Ship it",
            "when": SHIP,
            "actions": [{"action": "move", "params": {"lane_id": done}}, {"action": "notify"}],
        },
    )
    board.open()
    expect(
        board.page.locator(f"{HOST}[data-open]")
    ).to_be_attached()  # the stream is open: a box sent before would reach nobody
    made = board.create("Ship the report", status="backlog")
    box = board.page.locator(NOTICE)
    expect(box).to_have_count(1)
    expect(box).to_have_attribute("data-type", "success")
    expect(box).to_contain_text('Rule "Ship it" was executed')
    assert "Ship the report" not in box.inner_text(), "nothing of the card is in the box"
    board.expect_field("Ship the report", "status", "done")
    box.locator("[data-notice-text]").click()  # the whole box is the link to the card
    expect(board.page).to_have_url(f"{board.base_url}/?artifact={made['number']}")
    expect(board.page.locator(".task-view__title")).to_contain_text("Ship the report")
    expect(board.page.locator(NOTICE)).to_have_count(0)  # a reload shows none: it is never stored


def test_a_card_that_does_not_match_or_a_rule_that_is_off_shows_no_box(board: Board) -> None:
    done = board.lane_id("done")
    moving = [{"action": "move", "params": {"lane_id": done}}, {"action": "notify"}]
    _lane_rules(board, "backlog", {"when": SHIP, "actions": moving, "enabled": False})
    board.open()
    expect(board.page.locator(f"{HOST}[data-open]")).to_be_attached()
    board.create("Ship the report", status="backlog")
    board.create("Something else", status="backlog")
    board.expect_titles("backlog", ["Something else", "Ship the report"])
    expect(board.page.locator(NOTICE)).to_have_count(0)


def test_the_rule_editor_offers_notify_and_will_not_save_it_alone(board: Board) -> None:
    board.open()
    board.lane("backlog").locator("[data-lane-menu]").click()
    board.page.get_by_role("menuitem", name="Settings").click()
    dialog = board.page.locator("#card-rules-modal")
    expect(dialog).to_be_visible()
    dialog.get_by_role("button", name="Add rule").click()
    first = dialog.get_by_label("Then, action 1")
    assert "Notify" in first.locator("option").all_inner_texts()
    first.select_option("notify")
    expect(first).to_have_attribute(
        "title",
        "Shows a short box that says this rule was executed, once for each card it is executed on. It does not say what the rule did.",
    )
    expect(dialog.get_by_role("button", name="Save")).to_be_disabled()
    expect(dialog.locator("[data-form-error]")).to_contain_text("Notify needs another action")
    dialog.get_by_role("button", name="Add another action").click()  # a second action
    dialog.get_by_label("Then, action 2").select_option("archive")
    expect(dialog.get_by_role("button", name="Save")).to_be_enabled()
    expect(dialog.locator("[data-form-error]")).not_to_contain_text("Notify needs")
    dialog.get_by_role("button", name="Done", exact=True).click()
    dialog.get_by_role("button", name="Save").click()
    expect(dialog).not_to_be_visible()
    saved = board.api.get(f"/api/lanes/{board.lane_id('backlog')}/rules").json()["rules"]
    assert [a["action"] for a in saved[0]["actions"]] == ["notify", "archive"]


def test_the_retention_dialog_offers_notify_only_together_with_the_action_that_deletes(
    page: Page, base_url: str
) -> None:
    page.goto(f"{base_url}/executions")
    page.get_by_role("button", name="Retention").click()
    dialog = page.locator("#retention-modal")
    expect(dialog).to_be_visible()
    dialog.get_by_role("button", name="Add rule").click()
    first = dialog.get_by_label("Then, action 1")
    assert first.locator("option").all_inner_texts() == ["Delete the execution", "Notify"]
    first.select_option("notify")
    expect(dialog.locator("[data-submit]")).to_be_disabled()
    expect(dialog.locator("[data-form-error]")).to_contain_text(
        "Notify needs the action that deletes"
    )
    dialog.get_by_role("button", name="Add another action").click()  # the one that is left: delete
    expect(dialog.get_by_label("Then, action 2")).to_have_value("delete")
    expect(dialog.locator("[data-submit]")).to_be_enabled()
    expect(
        dialog.get_by_role("button", name="Add another action")
    ).to_be_hidden()  # two actions at most
