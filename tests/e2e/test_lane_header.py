"""What a lane header shows, in the browser (card #213, ADR-115): the board's default and a lane's own choice in the settings, the elements that are
hidden stay reachable, the context menu is always there, and a collapsed lane can always be unfolded."""

from __future__ import annotations

import re
from typing import Any

from playwright.sync_api import Locator, expect

from tests.e2e.helpers import Board, eventually

ALL = {"count": True, "sort": True, "add": True, "collapse": True}
PATH = "/api/board/lane-header"


def _set(board: Board, default: dict[str, bool] | None = None, **lanes: dict[str, Any]) -> None:
    """Save the set over the API, as another device would; the open board follows by the event."""
    body = {
        "default": {**ALL, **(default or {})},
        "lanes": [{"lane": board.lane_id(lane), **choices} for lane, choices in lanes.items()],
    }
    board.api.put(PATH, json=body).raise_for_status()


def _count(lane: Locator) -> Locator:
    return lane.locator(".lane__count")


def _add(lane: Locator) -> Locator:
    return lane.locator("[data-create-task]")


def _fold(lane: Locator) -> Locator:
    return lane.locator("[data-lane-collapse]")


def _menu(lane: Locator) -> Locator:
    return lane.locator("[data-lane-menu]")


def test_until_something_is_switched_off_every_header_shows_all_its_elements(board: Board) -> None:
    board.create("A", "backlog")
    board.open()
    for status in ("backlog", "in_progress", "done"):
        lane = board.lane(status)
        for element in (_count(lane), _add(lane), _fold(lane), _menu(lane)):
            expect(element).to_be_visible()


def test_the_owners_example_one_lane_without_a_count_one_without_the_plus(board: Board) -> None:
    board.create("A", "backlog")
    board.open()
    _set(board, backlog={"count": False}, in_progress={"add": False})
    backlog, next_ = board.lane("backlog"), board.lane("in_progress")
    expect(_count(backlog)).to_be_hidden()
    expect(_add(backlog)).to_be_visible()
    expect(_count(next_)).to_be_visible()
    expect(_add(next_)).to_be_hidden()
    expect(_menu(backlog)).to_be_visible()
    expect(_menu(next_)).to_be_visible()
    expect(
        _count(board.lane("done"))
    ).to_be_visible()  # a lane that decides nothing follows the default


def test_the_settings_hold_the_board_default_and_a_lane_overrides_it(board: Board) -> None:
    board.open()
    page = board.page
    page.locator("[data-board-menu]").click()
    page.get_by_role("menuitem", name="Settings").click()
    dialog = page.locator("#card-rules-modal")
    dialog.get_by_role("tab", name="Lane header").click()
    dialog.locator('select[data-header-element="count"]').select_option("false")
    for status in ("backlog", "in_progress", "done"):
        expect(_count(board.lane(status))).to_be_hidden()
    eventually(lambda: board.api.get(PATH).json()["default"]["count"], False)
    page.keyboard.press("Escape")

    board.lane("done").locator("[data-lane-menu]").click()
    page.get_by_role("menuitem", name="Settings").click()
    lane_dialog = page.locator("#card-rules-modal")
    lane_dialog.get_by_role("tab", name="Lane header").click()
    follows = lane_dialog.locator('select[data-header-element="count"]')
    expect(follows.locator("option:checked")).to_have_text("Board settings (hidden)")
    follows.select_option("true")
    expect(_count(board.lane("done"))).to_be_visible()
    expect(_count(board.lane("backlog"))).to_be_hidden()
    follows.select_option("")  # back to the default
    expect(_count(board.lane("done"))).to_be_hidden()
    eventually(lambda: board.api.get(PATH).json()["lanes"][2]["count"], None)


def test_a_hidden_action_stays_reachable_from_the_lanes_menu(board: Board) -> None:
    board.create("A", "backlog")
    board.open()
    _set(board, default={"add": False, "collapse": False, "count": False, "sort": False})
    lane = board.lane("backlog")
    expect(_add(lane)).to_be_hidden()
    expect(_fold(lane)).to_be_hidden()
    expect(_menu(lane)).to_be_visible()

    _menu(lane).click()
    board.page.get_by_role("menuitem", name="Add artifact").click()
    expect(board.page.locator("#create-task-modal")).to_be_visible()
    board.page.keyboard.press("Escape")

    _menu(lane).click()
    board.page.get_by_role("menuitem", name="Collapse the lane").click()
    expect(lane).to_have_class(re.compile(r"lane--collapsed"))


def test_no_collapse_element_means_no_collapse_control_in_the_header(board: Board) -> None:
    board.open()
    _set(board, done={"collapse": False})
    expect(_fold(board.lane("done"))).to_be_hidden()
    expect(_fold(board.lane("backlog"))).to_be_visible()


def test_a_collapsed_lane_whose_element_was_hidden_afterwards_can_still_be_unfolded(
    board: Board,
) -> None:
    board.create("A", "backlog")
    board.open()
    _fold(board.lane("backlog")).click()
    expect(board.lane("backlog").locator("[data-lane-strip]")).to_be_visible()
    _set(board, default={"collapse": False})
    lane = board.lane("backlog")
    expect(_fold(lane)).to_be_visible()  # the strip always offers the arrow
    expect(_fold(lane)).to_have_attribute("aria-expanded", "false")
    _fold(lane).click()
    expect(lane.locator(".task-card")).to_have_count(1)
    expect(_fold(lane)).to_be_hidden()  # unfolded: the element is off, as configured


def test_the_lane_pane_is_a_stack_of_compact_rows_one_per_element_of_the_model(
    board: Board,
) -> None:
    """Owner's test of the lane settings: one row per configurable element (read from the model the header uses), a small select with the three
    choices, the rows stacked with the labels in one column; choosing saves and the header follows."""
    board.open()
    page = board.page
    elements = page.evaluate(
        "async () => (await import('/static/js/tasks/lane-header-model.js')).ELEMENTS"
    )
    assert len(elements) >= 4
    board.lane("done").locator("[data-lane-menu]").click()
    page.get_by_role("menuitem", name="Settings").click()
    dialog = page.locator("#card-rules-modal")
    dialog.get_by_role("tab", name="Lane header").click()
    selects = dialog.locator("select[data-header-element]")
    expect(selects).to_have_count(len(elements))
    assert [
        selects.nth(i).get_attribute("data-header-element") for i in range(len(elements))
    ] == elements
    for i in range(len(elements)):
        options = selects.nth(i).locator("option")
        assert options.all_inner_texts() == ["Board settings (shown)", "Show", "Hide"]
    boxes = [selects.nth(i).bounding_box() for i in range(len(elements))]
    assert all(boxes)
    lefts = {round(b["x"]) for b in boxes if b}
    assert len(lefts) == 1, f"the selects stand in one column: {lefts}"
    tops = [b["y"] for b in boxes if b]
    assert tops == sorted(tops) and len(set(tops)) == len(tops), "the rows are stacked"
    names = dialog.locator(".lh-row .field__label")
    expect(names).to_have_count(len(elements))
    name_boxes = [names.nth(i).bounding_box() for i in range(len(elements))]
    assert all(name_boxes)
    assert len({round(b["x"]) for b in name_boxes if b}) == 1, "the labels stand in one column"
    # compact: smaller than a normal select of the same page (the language select of the settings, or any field select)
    normal = page.evaluate(
        "() => { const s = document.createElement('select'); s.className = 'field__control'; s.innerHTML = '<option>x</option>';"
        " document.body.append(s); const h = s.getBoundingClientRect().height; s.remove(); return h; }"
    )
    assert boxes[0] and boxes[0]["height"] < normal, f"{boxes[0]['height']} vs {normal}"  # type: ignore[index]

    count = board.lane("done").locator(".lane__count")
    selects.nth(elements.index("count")).select_option(label="Hide")
    expect(count).to_be_hidden()
    eventually(lambda: board.api.get(PATH).json()["lanes"][2]["count"], False)
    selects.nth(elements.index("count")).select_option(label="Show")
    expect(count).to_be_visible()
    selects.nth(elements.index("count")).select_option(label="Board settings (shown)")
    eventually(lambda: board.api.get(PATH).json()["lanes"][2]["count"], None)
    expect(count).to_be_visible()

    page.keyboard.press("Escape")
    page.locator("[data-board-menu]").click()
    page.get_by_role("menuitem", name="Settings").click()
    board_dialog = page.locator("#card-rules-modal")
    board_dialog.get_by_role("tab", name="Lane header").click()
    first = board_dialog.locator("select[data-header-element]").first
    assert first.locator("option").all_inner_texts() == ["Show", "Hide"]
