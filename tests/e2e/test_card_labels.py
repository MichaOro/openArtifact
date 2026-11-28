"""The card labels in the browser (ADR-098): the Labels area of the board's settings, the rail's field with its picker that stays open, the chips of
a card, a rule *Label has ...*, the rule action that is now called a *mark*, and the question before a label that cards carry is deleted."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import Locator, Page, expect

from tests.e2e.helpers import Board, eventually


def _add(api: httpx.Client, name: str, tone: str = "neutral") -> dict[str, Any]:
    reply = api.post("/api/board/labels", json={"name": name, "tone": tone})
    reply.raise_for_status()
    return next(x for x in reply.json()["labels"] if x["name"] == name)


def _settings(page: Page) -> Locator:
    page.locator("[data-board-menu]").click()
    page.get_by_role("menuitem", name="Settings").click()
    dialog = page.locator("#card-rules-modal")
    expect(dialog).to_be_visible()
    return dialog


def _when(label_id: str, op: str = "has") -> dict[str, Any]:
    condition = {"type": "condition", "field": "label", "op": op, "value": [label_id]}
    return {"type": "group", "mode": "all", "items": [condition]}


def test_the_labels_area_adds_a_label_and_a_label_on_cards_asks_before_it_goes(
    board: Board,
) -> None:
    used = _add(board.api, "Used", "blue")
    board.create("Carrier", "backlog", labels=[used["id"]])
    board.open()
    dialog = _settings(board.page)
    assert dialog.get_by_role("tab").all_inner_texts() == ["Rules", "Status", "Labels"], (
        "a third area next to the rules and the status"
    )
    dialog.get_by_role("tab", name="Labels").click()
    expect(dialog.locator(".lb-row")).to_have_count(1)

    dialog.locator("[data-label-add]").fill("Idea")
    dialog.get_by_role("button", name="Add", exact=True).click()
    expect(dialog.locator(".lb-row")).to_have_count(2)
    eventually(
        lambda: [x["name"] for x in board.api.get("/api/board/labels").json()["labels"]],
        ["Used", "Idea"],
    )

    row = dialog.locator(".lb-row", has_text="Used")
    expect(row).to_contain_text("1 card")
    row.locator("[data-delete-label]").click()
    expect(row.locator("[data-label-confirm]")).to_contain_text("is on 1 card")
    # nothing has changed yet: the question comes first
    assert [x["name"] for x in board.api.get("/api/board/labels").json()["labels"]] == [
        "Used",
        "Idea",
    ]
    row.locator("[data-label-confirm-yes]").click()
    expect(dialog.locator(".lb-row")).to_have_count(1)
    eventually(lambda: board.stored()["Carrier"]["labels"], [])


def test_a_label_that_a_rule_asks_for_cannot_be_deleted_and_says_so(board: Board) -> None:
    asked = _add(board.api, "Asked")
    rule = {"action": "colour", "when": _when(asked["id"]), "params": {"tone": "green"}}
    board.api.put("/api/board/rules", json={"rules": [rule]}).raise_for_status()
    board.open()
    dialog = _settings(board.page)
    dialog.get_by_role("tab", name="Labels").click()
    bin_ = dialog.locator(".lb-row", has_text="Asked").locator("[data-delete-label]")
    expect(bin_).to_be_disabled()
    assert "1 rule" in (bin_.get_attribute("title") or "")


def test_the_dialog_sets_two_labels_in_a_picker_that_stays_open_and_the_card_shows_them(
    board: Board,
) -> None:
    _add(board.api, "Bug", "red")
    _add(board.api, "Review", "yellow")
    board.create("Chosen", "backlog")
    board.create("Plain", "backlog")
    board.open()
    expect(board.card("Chosen").locator(".task-card__tags")).to_be_hidden()

    dialog = board.open_card("Chosen")
    expect(dialog.rail("labels")).to_contain_text("None")
    dialog.rail("labels").click()
    picker = dialog.root.locator(".label-picker:not([hidden])")
    picker.get_by_role("option", name="Bug").click()
    picker.get_by_role("option", name="Review").click()
    expect(picker).to_be_visible()  # it stays open: a card carries any number of labels
    expect(picker.locator("[data-checked='true']")).to_have_count(2)
    expect(dialog.rail("labels")).to_contain_text("Bug, Review")
    chips = board.card("Chosen").locator(".task-card__tags .card-tag")
    expect(chips).to_have_text(["Bug", "Review"])  # the order of the label list
    expect(board.card("Plain").locator(".task-card__tags")).to_be_hidden()
    eventually(lambda: [x["name"] for x in board.stored()["Chosen"]["labels"]], ["Bug", "Review"])

    picker.get_by_role("option", name="Bug").click()  # switched off again
    expect(chips).to_have_text(["Review"])
    board.page.keyboard.press("Escape")
    expect(picker).to_be_hidden()
    expect(dialog.root).to_be_visible()  # Escape closed the picker only, not the card

    dialog.tab("history").click()
    expect(dialog.root.locator("[data-history]")).to_contain_text("put the label “Bug” on the card")
    expect(dialog.root.locator("[data-history]")).to_contain_text(
        "put the label “Review” on the card"
    )
    expect(dialog.root.locator("[data-history]")).to_contain_text("took the label “Bug” off")


def test_a_rule_label_has_colours_the_cards_and_the_old_label_action_is_a_mark(
    board: Board,
) -> None:
    bug = _add(board.api, "Bug", "red")
    board.create("In", "backlog", labels=[bug["id"]])
    board.create("Out", "backlog")
    rules = [
        {
            "action": "colour",
            "when": _when(bug["id"]),
            "params": {"tone": "green", "mode": "border"},
        },
        {
            "action": "label",
            "when": _when(bug["id"], "has_not"),
            "params": {"text": "no bug", "tone": "blue"},
        },
    ]
    board.api.put("/api/board/rules", json={"rules": rules}).raise_for_status()
    board.open()
    expect(board.card("In")).to_have_attribute("data-colour-tone", "green")
    expect(board.card("Out")).not_to_have_attribute("data-colour-tone", "green")
    expect(board.card("Out").locator(".task-card__labels .card-label")).to_have_text("no bug")
    expect(board.card("Out").locator(".task-card__tags")).to_be_hidden()

    dialog = _settings(board.page)
    summaries = dialog.locator(".rl-row__summary")
    expect(summaries.nth(0)).to_have_text("Colour cards where Label has Bug.")
    expect(summaries.nth(1)).to_have_text("Mark cards where Label does not have Bug.")
    board.api.put("/api/board/labels/Bug", json={"name": "Defect"}).raise_for_status()
    board.page.reload()
    dialog = _settings(board.page)
    expect(dialog.locator(".rl-row__summary").nth(0)).to_have_text(
        "Colour cards where Label has Defect."
    )
