"""The card state in the browser (ADR-097): the Status area of the board's settings (values, the title of the field), the third field of the
dialog's rail, the chip of a card whose value has "Show on card" on, the grip that orders the values, a rule *State is ...* and the refusal to delete a
value that is in use."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.helpers import Board, eventually


def _add(api: httpx.Client, name: str, tone: str = "neutral", show: bool = False) -> dict[str, Any]:
    reply = api.post("/api/board/states", json={"name": name, "tone": tone, "show_on_card": show})
    reply.raise_for_status()
    return next(s for s in reply.json()["states"] if s["name"] == name)


def _settings(page: Page) -> Any:
    page.locator("[data-board-menu]").click()
    page.get_by_role("menuitem", name="Settings").click()
    dialog = page.locator("#card-rules-modal")
    expect(dialog).to_be_visible()
    return dialog


def test_the_status_area_adds_a_value_renames_the_field_and_says_why_one_cannot_go(
    board: Board,
) -> None:
    used = _add(board.api, "Used")
    board.create("Card", "backlog", state=used["id"])
    board.open()
    dialog = _settings(board.page)
    assert dialog.get_by_role("tab").all_inner_texts() == [
        "Rules",
        "Status",
        "Labels",
        "Sorting",
        "Lane header",  # ADR-115
    ], "a second and a third area next to the rules"
    dialog.get_by_role("tab", name="Status").click()
    expect(dialog.locator(".st-row")).to_have_count(2)  # Open (the preset) and Used

    dialog.locator("[data-state-add]").fill("MVP")
    dialog.get_by_role("button", name="Add", exact=True).click()
    expect(dialog.locator(".st-row")).to_have_count(3)
    eventually(
        lambda: [s["name"] for s in board.api.get("/api/board/states").json()["states"]],
        ["Open", "Used", "MVP"],
    )

    default_bin = dialog.locator(".st-row", has_text="Open").locator("[data-delete-state]")
    expect(default_bin).to_be_disabled()
    expect(default_bin).to_have_attribute(
        "title", "The default cannot be deleted: make another status the default first."
    )
    used_bin = dialog.locator(".st-row", has_text="Used").locator("[data-delete-state]")
    expect(used_bin).to_be_disabled()
    assert "1 card" in (used_bin.get_attribute("title") or "")
    expect(dialog.locator(".st-row", has_text="MVP").locator("[data-delete-state]")).to_be_enabled()

    dialog.locator(".st-title__name").click()
    box = dialog.locator(".st-title .inline-name--editing input, .st-title input")
    box.fill("Area")
    box.press("Enter")
    expect(dialog.get_by_role("tab", name="Area")).to_be_visible()
    eventually(lambda: board.api.get("/api/board/states").json()["title"], "Area")


def test_a_refused_name_stays_in_the_editor_with_the_servers_words(board: Board) -> None:
    board.open()
    dialog = _settings(board.page)
    dialog.get_by_role("tab", name="Status").click()
    dialog.locator("[data-state-add]").fill("open")
    dialog.get_by_role("button", name="Add", exact=True).click()
    expect(dialog.locator(".st-add ~ .form-error, .form-error:visible")).to_contain_text(
        "already called"
    )
    expect(dialog.locator(".st-row")).to_have_count(1)


def test_the_dialog_sets_the_state_and_only_a_value_with_show_on_card_is_a_chip(
    board: Board,
) -> None:
    _add(board.api, "MVP", "blue", show=True)
    board.create("Plain", "backlog")
    board.create("Chosen", "backlog")
    board.open()
    expect(
        board.card("Plain").locator(".task-card__tags .card-tag[data-chip-kind='state']")
    ).to_be_hidden()

    dialog = board.open_card("Chosen")
    expect(dialog.rail("state")).to_contain_text("Open")
    dialog.rail("state").click()
    dialog.option("MVP").click()
    expect(dialog.rail("state")).to_contain_text("MVP")
    expect(
        board.card("Chosen").locator(".task-card__tags .card-tag[data-chip-kind='state']")
    ).to_have_text("MVP")
    expect(
        board.card("Plain").locator(".task-card__tags .card-tag[data-chip-kind='state']")
    ).to_be_hidden()
    eventually(lambda: board.stored()["Chosen"]["state_name"], "MVP")

    dialog.tab("history").click()
    expect(dialog.root.locator("[data-history]")).to_contain_text(
        "changed the status from Open to MVP"
    )


def test_the_renamed_field_is_the_label_in_the_rail(board: Board) -> None:
    board.api.put("/api/board/states/title", json={"title": "Area"}).raise_for_status()
    board.create("Card", "backlog")
    board.open()
    dialog = board.open_card("Card")
    expect(dialog.rail("state").locator(".card-nav__key")).to_have_text("Area")


def test_a_rule_state_is_colours_the_cards_in_that_state(board: Board) -> None:
    mvp = _add(board.api, "MVP", "blue")
    board.create("In", "backlog", state=mvp["id"])
    board.create("Out", "backlog")
    condition = {"type": "condition", "field": "state", "op": "is", "value": [mvp["id"]]}
    rule = {
        "action": "colour",
        "when": {"type": "group", "mode": "all", "items": [condition]},
        "params": {"tone": "green", "mode": "border"},
    }
    board.api.put("/api/board/rules", json={"rules": [rule]}).raise_for_status()
    board.open()
    expect(board.card("In")).to_have_attribute("data-colour-tone", "green")
    expect(board.card("Out")).not_to_have_attribute("data-colour-tone", "green")

    dialog = _settings(
        board.page
    )  # the rule builder reads the field by its title and the value by its name, not by its id
    expect(dialog.locator(".rl-row__summary").first).to_have_text(
        "Colour cards where Status is MVP."
    )
    board.api.put("/api/board/states/MVP", json={"name": "Must have"}).raise_for_status()
    board.page.reload()
    dialog = _settings(board.page)
    expect(dialog.locator(".rl-row__summary").first).to_have_text(
        "Colour cards where Status is Must have."
    )
    expect(board.card("In")).to_have_attribute(
        "data-colour-tone", "green"
    )  # the rule follows the rename


def _names(dialog: Any) -> list[str]:
    names: list[str] = dialog.locator(".st-row .st-row__name").all_inner_texts()
    return names


def test_show_on_card_decides_which_values_get_a_chip_the_default_included(board: Board) -> None:
    mvp = _add(board.api, "MVP", "blue")  # made now: the box is off
    board.create("Plain", "backlog")
    board.create("Chosen", "backlog", state=mvp["id"])
    board.open()
    expect(
        board.card("Chosen").locator(".task-card__tags .card-tag[data-chip-kind='state']")
    ).to_be_hidden()
    expect(
        board.card("Plain").locator(".task-card__tags .card-tag[data-chip-kind='state']")
    ).to_be_hidden()

    dialog = _settings(board.page)
    dialog.get_by_role("tab", name="Status").click()
    box = dialog.locator(".st-row", has_text="MVP").locator(".st-row__show")
    expect(box.locator("input")).not_to_be_checked()
    box.click()
    eventually(lambda: board.api.get("/api/board/states").json()["states"][1]["show_on_card"], True)
    dialog.get_by_role("button", name="Close", exact=True).click()
    expect(
        board.card("Chosen").locator(".task-card__tags .card-tag[data-chip-kind='state']")
    ).to_have_text("MVP")
    expect(
        board.card("Plain").locator(".task-card__tags .card-tag[data-chip-kind='state']")
    ).to_be_hidden()

    # the default value may be shown too: the box belongs to the value, not to the default
    dialog = _settings(board.page)
    dialog.get_by_role("tab", name="Status").click()
    dialog.locator(".st-row", has_text="Open").locator(".st-row__show").click()
    dialog.get_by_role("button", name="Close", exact=True).click()
    expect(
        board.card("Plain").locator(".task-card__tags .card-tag[data-chip-kind='state']")
    ).to_have_text("Open")

    # switched off again: the chip goes, the dialog's rail still says the value
    dialog = _settings(board.page)
    dialog.get_by_role("tab", name="Status").click()
    dialog.locator(".st-row", has_text="MVP").locator(".st-row__show").click()
    dialog.get_by_role("button", name="Close", exact=True).click()
    expect(
        board.card("Chosen").locator(".task-card__tags .card-tag[data-chip-kind='state']")
    ).to_be_hidden()
    card = board.open_card("Chosen")
    expect(card.rail("state")).to_contain_text("MVP")


def test_the_grip_orders_the_values_by_keyboard_and_pointer_and_the_order_stays(
    board: Board,
) -> None:
    for name in ("A", "B", "C"):
        _add(board.api, name)
    board.open()
    dialog = _settings(board.page)
    dialog.get_by_role("tab", name="Status").click()
    grips = dialog.locator(".st-grip")
    expect(grips).to_have_count(4)
    assert _names(dialog) == ["Open", "A", "B", "C"]
    expect(dialog.locator(".st-row [aria-label^='Move']")).to_have_count(
        0
    )  # the arrows are gone from the row
    # the keyboard: the grip of "A" down one place; the focus stays on the moved row's grip
    grips.nth(1).focus()
    board.page.keyboard.press("ArrowDown")
    eventually(
        lambda: [s["name"] for s in board.api.get("/api/board/states").json()["states"]],
        ["Open", "B", "A", "C"],
    )
    expect(dialog.locator(".st-row .st-row__name").nth(2)).to_have_text("A")
    expect(grips.nth(2)).to_be_focused()
    # the pointer: "C" to the top
    grip = grips.nth(3).bounding_box()
    top = dialog.locator(".st-row").first.bounding_box()
    assert grip and top
    mouse = board.page.mouse
    mouse.move(grip["x"] + grip["width"] / 2, grip["y"] + grip["height"] / 2)
    mouse.down()
    mouse.move(grip["x"] + grip["width"] / 2, top["y"] + 2, steps=12)
    mouse.up()
    eventually(
        lambda: [s["name"] for s in board.api.get("/api/board/states").json()["states"]],
        ["C", "Open", "B", "A"],
    )
    # it stays after a reload
    board.page.reload()
    dialog = _settings(board.page)
    dialog.get_by_role("tab", name="Status").click()
    assert _names(dialog) == ["C", "Open", "B", "A"]
