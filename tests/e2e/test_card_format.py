"""The custom colour and the Format action of the card rules in the browser (ADR-071 addendum): Tone > Custom reveals the hex field and the preview
shows it, Format draws the title and the body of a card apart, a bad hex is refused with its reason, and *Set card as done* is not offered any more."""

from __future__ import annotations

import re

from playwright.sync_api import Locator, expect

from tests.e2e.helpers import Board, eventually


def _new_rule(board: Board) -> Locator:
    board.open()
    board.lane("done").locator("[data-lane-menu]").click()
    board.page.get_by_role("menuitem", name="Settings").click()
    dialog = board.page.locator("#card-rules-modal")
    expect(dialog).to_be_visible()
    dialog.get_by_role("button", name="Add rule").click()
    return dialog


def _style(locator: Locator, prop: str) -> str:
    return str(locator.evaluate("(e, p) => getComputedStyle(e).getPropertyValue(p)", prop)).strip()


def test_tone_custom_reveals_the_hex_field_and_the_preview_and_the_card_wear_it(
    board: Board,
) -> None:
    board.create("Marked", status="done")
    dialog = _new_rule(board)
    expect(dialog.get_by_label("Then")).to_have_value("format")  # the first action of a new rule
    assert "Set card as done" not in dialog.get_by_label("Then").locator("option").all_inner_texts()
    dialog.get_by_label("Then").select_option("colour")
    expect(dialog.get_by_label("Colour (hex)", exact=True)).to_be_hidden()
    dialog.get_by_label("Tone").select_option("custom")
    hex_field = dialog.get_by_label("Colour (hex)", exact=True)
    expect(hex_field).to_be_visible()
    hex_field.fill("#2e7d32")
    sample = dialog.locator("[data-rule-sample] .task-card")
    expect(sample).to_have_attribute("data-colour-tone", "custom")
    eventually(lambda: _style(sample, "--card-tone"), "#2E7D32")
    dialog.get_by_role("button", name="Done", exact=True).click()
    dialog.get_by_role("button", name="Save").click()
    expect(dialog).not_to_be_visible()
    saved = board.api.get("/api/lanes/done/rules").json()["rules"][0]
    assert saved["actions"][0]["params"] == {"tone": "custom", "hex": "#2E7D32", "mode": "fill"}
    card = board.card("Marked")
    expect(card).to_have_attribute("data-colour-tone", "custom")
    eventually(lambda: _style(card, "--card-tone"), "#2E7D32")


def test_format_draws_the_title_and_the_body_of_a_card_apart(board: Board) -> None:
    board.create("Marked", status="done", body="Some text")
    dialog = _new_rule(board)
    title = dialog.locator('[data-format-part="title"]')
    body = dialog.locator('[data-format-part="body"]')
    expect(
        title.locator('input[data-effect="bold"]')
    ).to_be_checked()  # what a new Format rule starts with
    title.locator('input[data-effect="strikethrough"]').check()
    body.get_by_label("Text colour").select_option("custom")
    body.get_by_label("Colour (hex)", exact=True).fill("#C0392B")
    sample = dialog.locator("[data-rule-sample] .task-card")
    expect(sample.locator(".task-card__title")).to_have_css("font-weight", "700")
    expect(sample.locator(".task-card__title")).to_have_css("text-decoration-line", "line-through")
    expect(sample.locator(".task-card__body")).to_have_css("color", "rgb(192, 57, 43)")
    dialog.get_by_role("button", name="Done", exact=True).click()
    dialog.get_by_role("button", name="Save").click()
    expect(dialog).not_to_be_visible()
    saved = board.api.get("/api/lanes/done/rules").json()["rules"][0]
    assert saved["actions"][0]["action"] == "format"
    assert saved["actions"][0]["params"] == {
        "title": {"bold": True, "strikethrough": True},
        "body": {"tone": "custom", "hex": "#C0392B"},
    }
    card = board.card("Marked")
    expect(card.locator(".task-card__title")).to_have_css("font-weight", "700")
    expect(card.locator(".task-card__title")).to_have_css("text-decoration-line", "line-through")
    expect(card.locator(".task-card__body")).to_have_css("color", "rgb(192, 57, 43)")


def test_a_bad_hex_says_how_a_colour_is_written_and_is_not_saved(board: Board) -> None:
    board.create("Marked", status="done")
    dialog = _new_rule(board)
    dialog.get_by_label("Then").select_option("colour")
    dialog.get_by_label("Tone").select_option("custom")
    hex_field = dialog.get_by_label("Colour (hex)", exact=True)
    hex_field.fill("#12")
    expect(hex_field).to_have_attribute("aria-invalid", "true")
    expect(dialog.get_by_text("That is not a colour")).to_be_visible()
    expect(dialog.locator("[data-form-error]")).to_contain_text("#RGB or #RRGGBB")
    expect(dialog.get_by_role("button", name="Save")).to_be_disabled()
    hex_field.fill("#12AB34")  # written right: the error goes and Save is back
    expect(dialog.locator("[data-form-error]")).to_be_hidden()
    expect(dialog.get_by_role("button", name="Save")).to_be_enabled()
    dialog.get_by_role("button", name="Done", exact=True).click()
    assert board.api.get("/api/lanes/done/rules").json()["rules"] == []


def test_a_rule_that_sets_cards_as_done_keeps_working(board: Board) -> None:
    board.create("Finished", status="done")
    board.api.put(
        "/api/lanes/done/rules",
        json={
            "rules": [{"action": "set_done", "when": {"type": "group", "mode": "all", "items": []}}]
        },
    ).raise_for_status()
    board.open()
    expect(board.card("Finished")).to_have_class(re.compile("task-card--done"))


def test_the_format_settings_are_built_from_the_rows_of_the_dialog(board: Board) -> None:
    """The owner's rule: one component per control. The colour of a part is the same choice row as the tone of the colouring action (the label above
    the select with the same gap, the same width), and the two parts stand one under the other."""
    board.create("Marked", status="done")
    dialog = _new_rule(board)
    title = dialog.locator('[data-format-part="title"]')
    body = dialog.locator('[data-format-part="body"]')

    def row(scope: Locator, caption: str) -> tuple[float, float]:
        label = scope.locator("label", has_text=caption).first.bounding_box()
        select = scope.get_by_label(caption).first.bounding_box()
        assert label and select
        return select["y"] - (label["y"] + label["height"]), select["width"]

    format_gap, format_width = row(body, "Text colour")
    title_box, body_box = title.bounding_box(), body.bounding_box()
    assert title_box and body_box
    assert (
        title_box["y"] + title_box["height"] <= body_box["y"] + 1
    )  # Title above Body, not side by side
    assert (
        abs(title_box["x"] - body_box["x"]) < 2 and abs(title_box["width"] - body_box["width"]) < 2
    )
    expect(body.locator("legend")).to_have_text("Body")
    dialog.get_by_label("Then").select_option("colour")
    tone_gap, tone_width = row(dialog, "Tone")
    assert abs(format_width - tone_width) < 1, (
        format_width,
        tone_width,
    )  # the same select, the same width
    assert format_gap >= tone_gap - 1 and format_gap > 2, (format_gap, tone_gap)
