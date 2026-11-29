"""A status value and a label with a colour of the owner's own in the browser (ADR-097 / ADR-098 addenda): the tone select of the settings offers
*Custom colour*, the shared colour field appears and saves, and the chip on the card wears the colour with a text colour that reads on it."""

from __future__ import annotations

from typing import Any

from playwright.sync_api import Locator, Page, expect

from tests.e2e.helpers import Board, eventually


def _settings(page: Page, tab: str) -> Locator:
    page.locator("[data-board-menu]").click()
    page.get_by_role("menuitem", name="Settings").click()
    dialog = page.locator("#card-rules-modal")
    expect(dialog).to_be_visible()
    dialog.get_by_role("tab", name=tab).click()
    return dialog


def _css(locator: Locator, prop: str) -> str:
    return str(locator.evaluate("(e, p) => getComputedStyle(e).getPropertyValue(p)", prop)).strip()


def _pick_custom(row: Locator, name: str) -> None:
    row.get_by_label(f"Colour of {name}", exact=True).select_option("custom")
    field = row.get_by_label(f"Hex colour of {name}", exact=True)
    expect(field).to_be_visible()
    expect(field).to_have_value("#2E7D32")  # Custom starts with a colour to change
    field.fill("#c0392b")
    field.press("Tab")  # the colour is saved when the field is left


def test_a_label_can_have_a_custom_colour_and_its_chip_wears_it(board: Board) -> None:
    made = board.api.post(
        "/api/board/labels", json={"name": "Mine", "tone": "blue", "show_on_card": True}
    )
    made.raise_for_status()
    label: dict[str, Any] = made.json()["labels"][0]
    board.create("Carrier", "backlog", labels=[label["id"]])
    board.open()
    dialog = _settings(board.page, "Labels")
    row = dialog.locator(".lb-row", has_text="Mine")
    expect(row.get_by_label("Hex colour of Mine", exact=True)).to_have_count(0)
    _pick_custom(row, "Mine")
    eventually(
        lambda: [
            (x["tone"], x["hex"]) for x in board.api.get("/api/board/labels").json()["labels"]
        ],
        [("custom", "#C0392B")],
    )
    # the row keeps its width: the colour field is part of the row, not wider than the dialog. The list is drawn again when the save is answered:
    # the boxes are read once the row and the window are on the page again (a box of an element not drawn yet is None)
    expect(row).to_be_visible()
    expect(dialog).to_be_visible()

    def fits() -> bool | None:
        """Whether the row ends inside the window; None while either is being drawn again (its box is None then)."""
        box, panel = row.bounding_box(), dialog.bounding_box()
        if not box or not panel:
            return None
        return box["x"] + box["width"] <= panel["x"] + panel["width"]

    # the list may be drawn again between two reads (the CI saw a None box after both were visible): read until the row is
    # there and fits; a row that stays wider than the window fails here with "got False"
    eventually(fits, True, page=board.page)
    board.page.keyboard.press("Escape")
    expect(dialog).not_to_be_visible()
    chip = board.card("Carrier").locator(".task-card__tags .card-tag")
    expect(chip).to_have_text("Mine")
    eventually(lambda: _css(chip, "--card-tone"), "#C0392B")
    # the text colour is black or white, whichever reads on the soft fill
    assert _css(chip, "--card-tone-ink") in ("#000000", "#FFFFFF")


def test_a_status_value_can_have_a_custom_colour_and_its_chip_wears_it(board: Board) -> None:
    made = board.api.post(
        "/api/board/states", json={"name": "MVP", "tone": "green", "show_on_card": True}
    )
    made.raise_for_status()
    state = next(s for s in made.json()["states"] if s["name"] == "MVP")
    board.create("Chosen", "backlog", state=state["id"])
    board.open()
    dialog = _settings(board.page, "Status")
    row = dialog.locator(".st-row", has_text="MVP")
    _pick_custom(row, "MVP")
    eventually(
        lambda: next(
            (s["tone"], s["hex"])
            for s in board.api.get("/api/board/states").json()["states"]
            if s["name"] == "MVP"
        ),
        ("custom", "#C0392B"),
    )
    # back to a predefined tone: the colour field goes and the tone comes back
    row.get_by_label("Colour of MVP", exact=True).select_option("blue")
    expect(row.get_by_label("Hex colour of MVP", exact=True)).to_have_count(0)
    eventually(
        lambda: next(
            (s["tone"], s["hex"])
            for s in board.api.get("/api/board/states").json()["states"]
            if s["name"] == "MVP"
        ),
        ("blue", None),
    )
    _pick_custom(dialog.locator(".st-row", has_text="MVP"), "MVP")
    board.page.keyboard.press("Escape")
    chip = board.card("Chosen").locator(".task-card__tags .card-tag[data-chip-kind='state']")
    eventually(lambda: _css(chip, "--card-tone"), "#C0392B")
