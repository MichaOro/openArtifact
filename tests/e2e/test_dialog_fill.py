"""The text of a card fills the height its window leaves (ADR-059 add. 10).

The artifact dialog is sized once from the content of the saved card (``.modal__panel--fit``); in edit mode the field of the text is the
main content of that window, so it takes ALL the height between the title and the footer and grows and shrinks with the window. A field
declares that with ``fill`` (templates/components/form_modal.html) and ``.field--fill`` (css/modal.css). Every other field keeps its own
height: a comment box does not fill the window. The tests read numbers, with the reason in the message.
"""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from tests.e2e.helpers import Board, Dialog

LONG_BODY = "word " * 1200  # 6000 characters: more than any window shows at once
HEIGHTS = [700, 900, 1200]

#: the gap that may stand between the bottom of the Markdown bar under the filling field (the last thing of its block) and the top of the footer:
#: the padding of the window's body and of its footer rows, nothing else
MAX_GAP = 40

MEASURE = """
() => {
  const form = document.querySelector('#create-task-modal-form');
  const box = (el) => { const b = el.getBoundingClientRect(); return { top: b.top, bottom: b.bottom, height: b.height }; };
  const field = form.querySelector('.field--fill');
  return {
    field: box(field),
    bar: box(field.querySelector('.md-bar')),
    text: box(form.querySelector('textarea[name=body]')),
    footer: box(form.querySelector('.modal__footer')),
    panel: box(document.querySelector('#create-task-modal .modal__panel')),
    viewport: window.innerHeight,
  };
}
"""


def _edit(board: Board, height: int, body: str, *, width: int = 1312) -> Dialog:
    board.page.set_viewport_size({"width": width, "height": height})
    board.create("Plan", body=body)
    dialog = board.open().open_card("Plan")
    dialog.settle()
    dialog.edit()
    dialog.settle()
    return dialog


def _measure(board: Board) -> dict[str, dict[str, float] | float]:
    return board.page.evaluate(MEASURE)  # type: ignore[no-any-return]


@pytest.mark.parametrize("height", HEIGHTS)
def test_the_text_field_reaches_down_to_the_footer(board: Board, height: int) -> None:
    """The field's block ends at the footer, whatever the window's height: no blank area between them (the owner's screenshot had a 135 px field
    and an empty half of the window below it)."""
    _edit(board, height, LONG_BODY)
    m = _measure(board)
    gap = m["footer"]["top"] - m["bar"]["bottom"]  # type: ignore[index]
    assert -1 <= gap <= MAX_GAP, f"{gap:.0f}px between the field block and the footer at {height}px"
    assert m["panel"]["bottom"] <= height  # type: ignore[index]
    assert m["text"]["height"] >= 72, "the field keeps its minimum (4.5 rem)"  # type: ignore[index]


def test_the_text_field_grows_with_the_window(board: Board) -> None:
    """A taller window gives the field more height: at 1200 it is clearly taller than at 700."""
    sizes: dict[int, float] = {}
    for height in HEIGHTS:
        board.page.set_viewport_size({"width": 1312, "height": height})
        if not sizes:
            board.create("Plan", body=LONG_BODY)
            dialog = board.open().open_card("Plan")
            dialog.edit()
        else:
            board.page.reload()
            dialog = board.open_card("Plan")
            dialog.edit()
        dialog.settle()
        sizes[height] = _measure(board)["text"]["height"]  # type: ignore[index]
    assert sizes[700] < sizes[900] < sizes[1200], sizes
    assert sizes[1200] - sizes[700] >= 250, f"the window is 500 px taller, the field only {sizes}"


def test_a_short_text_fills_the_window_of_its_own_size(board: Board) -> None:
    """The window is as tall as its content needs (not as tall as the screen), and the field still ends at the footer: the fill follows the
    window's height, it does not make the window taller."""
    _edit(board, 1400, "Some text")
    m = _measure(board)
    gap = m["footer"]["top"] - m["bar"]["bottom"]  # type: ignore[index]
    assert -1 <= gap <= MAX_GAP, f"{gap:.0f}px between the field block and the footer"
    assert m["panel"]["height"] < 1400 * 0.7, "a short card does not take the whole window"  # type: ignore[index]


def test_the_field_scrolls_a_long_text_and_keeps_the_caret_in_view(board: Board) -> None:
    dialog = _edit(board, 800, LONG_BODY)
    field = dialog.body_input
    assert field.evaluate("el => el.scrollHeight > el.clientHeight"), (
        "a long text scrolls inside the field"
    )
    field.click()
    field.press("Control+End")
    field.type("end")
    assert field.evaluate("el => el.scrollTop > 0")
    # the browser scrolls until the caret's line is in view, not until the field's bottom padding is: that padding is the only thing left below
    assert field.evaluate(
        "el => el.scrollTop + el.clientHeight >= el.scrollHeight - parseFloat(getComputedStyle(el).paddingBottom) - 2"
    ), "the caret at the end of the text is in view"
    m = _measure(board)
    assert m["bar"]["bottom"] <= m["footer"]["top"] + 1  # type: ignore[index]


def test_the_preview_takes_the_same_height_and_scrolls_by_itself(board: Board) -> None:
    dialog = _edit(board, 900, LONG_BODY)
    editing = _measure(board)["text"]["height"]  # type: ignore[index]
    dialog.root.locator(
        "#create-task-modal-form .md-bar__preview .switch, #create-task-modal-form .md-bar__preview button"
    ).first.click()
    preview = dialog.root.locator("#create-task-modal-form .md-preview")
    expect(preview).to_be_visible()
    box = preview.bounding_box()
    assert box is not None
    assert abs(box["height"] - editing) <= 3, (
        f"preview {box['height']:.0f}px against the field's {editing:.0f}px"
    )
    assert preview.evaluate(
        "el => el.scrollHeight > el.clientHeight && getComputedStyle(el).overflowY === 'auto'"
    )
    m = _measure(board)
    assert -1 <= m["footer"]["top"] - m["bar"]["bottom"] <= MAX_GAP  # type: ignore[index]


@pytest.mark.parametrize("rail", ["collapsed", "expanded"])
def test_the_fill_holds_with_the_rail_open_or_closed(board: Board, rail: str) -> None:
    """The rail changes the window's width, never the height the field takes."""
    dialog = _edit(board, 900, LONG_BODY)
    if rail == "expanded":
        dialog.rail_toggle.click()
        dialog.settle()
    m = _measure(board)
    gap = m["footer"]["top"] - m["bar"]["bottom"]  # type: ignore[index]
    assert -1 <= gap <= MAX_GAP, (
        f"{gap:.0f}px between the field block and the footer with the rail {rail}"
    )


def test_the_comment_box_does_not_fill_the_window(board: Board) -> None:
    """Only a field that declares `fill` takes the height: the comment box stays small at any window height."""
    heights: dict[int, float] = {}
    for height in (700, 1200):
        board.page.set_viewport_size({"width": 1312, "height": height})
        if not heights:
            board.create("Plan", body=LONG_BODY)
            board.open()
        else:
            board.page.reload()
        dialog = board.open_card("Plan")
        dialog.tab("comments").click()
        field = dialog.root.locator("#comment-input")
        expect(field).to_be_visible()
        heights[height] = field.bounding_box()["height"]  # type: ignore[index]
    assert heights[700] == heights[1200], f"the comment box changed with the window: {heights}"
    assert heights[1200] < 200, f"a comment box of {heights[1200]:.0f}px fills the window"


def test_every_declared_fill_field_has_the_fill_class(board: Board) -> None:
    """The declaration (`fill` in the template) is what makes a field fill: the dialog's text field carries it, the title and the comment box do not."""
    board.page.set_viewport_size({"width": 1312, "height": 900})
    board.create("Plan", body="x")
    dialog = board.open().open_card("Plan")
    dialog.edit()
    filling = dialog.root.locator(".field--fill")
    assert filling.count() == 1
    expect(filling.locator("textarea[name=body]")).to_have_count(1)
    expect(
        dialog.root.locator("#comment-input").locator(
            "xpath=ancestor::*[contains(@class,'field--fill')]"
        )
    ).to_have_count(0)
