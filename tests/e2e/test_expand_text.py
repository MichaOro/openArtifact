"""The expand control next to the copy button (components/copy-button.js, components/reader.js, ADR-096): while a text has a scrollbar in its room it can be opened whole
in the reader window, which has the shape of the artifact dialog and scrolls inside; the reader itself has the copy button but no expand control."""

from __future__ import annotations

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.helpers import Board
from tests.e2e.test_copy_button import LONG, _output_block


def test_a_long_output_can_be_expanded_and_the_reader_has_no_expand_control(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    block = _output_block(page, base_url, api, LONG)
    expand = block.get_by_role("button", name="Expand")
    expect(block.get_by_role("button", name="Copy")).to_be_visible()
    expect(expand).to_be_visible()  # the output scrolls in its block
    expand.click()
    reader = page.locator("#reader-modal")
    expect(reader).to_be_visible()
    expect(reader.locator(".reader__content")).to_contain_text(
        "word599"
    )  # the whole text, not what the block showed
    expect(
        reader.get_by_role("button", name="Copy")
    ).to_be_visible()  # the whole text can be copied from there too
    expect(reader.get_by_role("button", name="Expand")).to_have_count(
        0
    )  # no expanding of an expanded text
    # the reader keeps the artifact dialog's shape, as high as the window allows
    panel = reader.locator(".modal__panel")
    panel.evaluate(
        "(el) => Promise.all(el.getAnimations().map((a) => a.finished))"
    )  # the panel scales in: measure it at rest
    box = panel.bounding_box()
    viewport = page.viewport_size
    assert box and viewport
    margin = reader.evaluate(
        "(el) => parseFloat(getComputedStyle(el).paddingTop)"
    )  # what the window keeps free around its panel
    assert abs(box["height"] - (viewport["height"] - 2 * margin)) <= 2, (box, viewport, margin)
    assert (
        500 <= box["width"] <= 800 + 1
        and box["x"] >= 0
        and box["x"] + box["width"] <= viewport["width"]
    ), box
    page.keyboard.press("Escape")
    expect(reader).not_to_be_visible()
    expect(expand).to_be_focused()  # the focus is back at the control that opened it


def test_a_text_that_fits_has_no_expand_control(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    block = _output_block(page, base_url, api, "first line\nsecond line")
    expect(
        block.get_by_role("button", name="Copy")
    ).to_be_visible()  # several lines: there is a copy button
    expect(block.locator(".copy-expand")).to_have_count(
        1
    )  # the control exists (a hidden button has no role to ask for)
    expect(block.locator(".copy-expand")).to_be_hidden()  # but nothing scrolls


def test_the_expand_control_follows_the_size_and_the_content_of_the_block(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    block = _output_block(page, base_url, api, "first line\nsecond line")
    pre = block.locator("pre")
    expand = block.locator(".copy-expand")
    expect(expand).to_be_hidden()  # two lines fit
    pre.evaluate(
        "(el) => { el.style.maxHeight = '1.5rem'; }"
    )  # less room than the text needs: the block scrolls, nothing else changed
    expect(expand).to_be_visible()
    pre.evaluate("(el) => { el.style.maxHeight = ''; }")  # the room is back
    expect(expand).to_be_hidden()
    pre.evaluate(
        "(el) => { el.textContent = Array.from({length: 120}, (_, n) => 'line ' + n).join('\\n'); }"
    )  # the content grows past the room
    expect(expand).to_be_visible()
    pre.evaluate("(el) => { el.textContent = 'a short line\\nof two'; }")  # and shrinks again
    expect(expand).to_be_hidden()


def test_the_body_of_a_card_that_scrolls_expands_rendered_and_the_card_stays_open(
    board: Board, page: Page
) -> None:
    title = "A card with a long body"
    board.create(title, body=f"# Heading of the body\n\n{LONG}")
    board.open()
    dialog = board.open_card(title)
    host = dialog.root.locator("[data-view-body]").locator("xpath=..")
    expand = host.get_by_role("button", name="Expand")
    expect(expand).to_be_visible()  # the card's body scrolls in the dialog
    expand.click()
    reader = page.locator("#reader-modal")
    expect(reader).to_be_visible()
    expect(
        reader.get_by_role("heading", name="Heading of the body")
    ).to_be_visible()  # the same rendered content, not the Markdown source
    expect(reader.get_by_role("button", name="Expand")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(reader).not_to_be_visible()
    expect(dialog.root).to_be_visible()  # Escape closed only the reader, not the card under it
    expect(expand).to_be_focused()


def test_a_short_card_body_has_no_expand_control(board: Board) -> None:
    board.create("Short card", body="a short body\n\nof two paragraphs")
    board.open()
    dialog = board.open_card("Short card")
    host = dialog.root.locator("[data-view-body]").locator("xpath=..")
    expect(host.get_by_role("button", name="Expand")).to_be_hidden()
