"""The height of a card dialog: the natural height of its rail is its minimum, a longer body grows it, and once it
exceeds the window the body scrolls, never the rail (the owner's rule for the artifact dialog's height)."""

from __future__ import annotations

from typing import Any

from playwright.sync_api import ViewportSize

from tests.e2e.helpers import Board, Dialog

#: What the rail's "Fields" entry adds: the artifact fields every card has (the owner's boards define some).
FIELDS = [
    {"name": "area", "label": "Area", "kind": "text"},
    {"name": "owner", "label": "Owner", "kind": "text"},
]

#: The panel's height and bottom, the window, and the scroll and client heights of the rail and of the body, as drawn.
MEASURE = """
(root) => {
  const panel = root.querySelector('.modal__panel').getBoundingClientRect();
  const rail = root.querySelector('[data-card-nav]');
  const body = root.querySelector('[data-task-view] .modal__body');
  return {
    panel: panel.height,
    bottom: panel.bottom,
    viewport: window.innerHeight,
    railScroll: rail.scrollHeight,
    railClient: rail.clientHeight,
    bodyScroll: body.scrollHeight,
    bodyClient: body.clientHeight,
  };
}
"""


#: A window the whole rail fits in. The rail is as high as its entries need: with the Workbench entry (card #241, ADR-123) and two fields it needs
#: 777 px, more than the 768 px (800 minus the dialog's margin) of the suite's usual window, and a rail higher than the window scrolls by design (the
#: limit in artifact-dialog.js, modal.css). These tests are about a rail that fits, so they ask for a window it fits in.
TALL_WINDOW = ViewportSize(width=1280, height=1000)


def _define(board: Board, fields: list[dict[str, str]]) -> None:
    board.api.put("/api/artifact-fields", json={"fields": fields}).raise_for_status()


def _measure(dialog: Dialog) -> dict[str, Any]:
    dialog.settle()
    return dialog.root.evaluate(MEASURE)  # type: ignore[no-any-return]


def test_a_short_body_gives_the_dialog_at_least_the_height_of_its_rail(board: Board) -> None:
    _define(board, FIELDS)
    board.page.set_viewport_size(TALL_WINDOW)
    board.create("Short", body="one line")
    board.open()
    sizes = _measure(board.open_card("Short"))
    assert sizes["railScroll"] <= sizes["railClient"], f"the rail scrolls: {sizes}"
    assert sizes["panel"] >= sizes["railScroll"], f"the dialog is lower than its rail: {sizes}"


def test_a_long_body_scrolls_inside_the_window_and_the_rail_does_not(board: Board) -> None:
    _define(board, FIELDS)
    board.page.set_viewport_size(TALL_WINDOW)
    board.create("Long", body="\n\n".join(f"paragraph {i} " + "words " * 30 for i in range(30)))
    board.open()
    sizes = _measure(board.open_card("Long"))
    assert sizes["bottom"] <= sizes["viewport"], f"the dialog leaves the window: {sizes}"
    assert sizes["bodyScroll"] > sizes["bodyClient"], f"the body does not scroll: {sizes}"
    assert sizes["railScroll"] <= sizes["railClient"], f"the rail scrolls: {sizes}"


def test_a_rail_with_fewer_icons_is_not_higher_than_one_with_more(board: Board) -> None:
    board.create("Short", body="one line")
    _define(board, FIELDS)
    board.page.set_viewport_size(TALL_WINDOW)
    board.open()
    many = _measure(board.open_card("Short"))
    board.page.keyboard.press("Escape")
    _define(board, [])  # no "Fields" entry in the rail: one icon fewer
    board.open()
    few = _measure(board.open_card("Short"))
    assert few["railScroll"] < many["railScroll"], f"the rail has no fewer icons: {few} {many}"
    assert few["panel"] <= many["panel"], f"fewer icons, a higher dialog: {few} {many}"
    assert few["railScroll"] <= few["railClient"], f"the rail scrolls: {few}"
    assert few["panel"] >= few["railScroll"], f"the dialog is lower than its rail: {few}"
