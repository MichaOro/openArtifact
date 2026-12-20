"""The lane header when the room is short (card #213, ADR-115): ALL configured elements move together into ONE popup behind one icon, only the context
menu stays outside, the popup's actions work, and the title keeps its first four characters and the ellipsis; it reacts to the real width."""

from __future__ import annotations

import re

from playwright.sync_api import Locator, Page, expect

from tests.e2e.helpers import Board

COUNT = ".lane__count"
RESERVED = """
(name) => {
  const s = getComputedStyle(name);
  const probe = document.createElement('span');
  probe.style.cssText = `position:absolute;visibility:hidden;white-space:nowrap;font:${s.font};letter-spacing:${s.letterSpacing};text-transform:${s.textTransform}`;
  probe.textContent = [...name.textContent.trim()].slice(0, 4).join('') + '\\u2026';
  document.body.append(probe);
  const wanted = probe.getBoundingClientRect().width;
  probe.remove();
  return [name.getBoundingClientRect().width, wanted];
}
"""


def _width(page: Page, rem: float) -> None:
    """Give the lanes this width (the board's own basis of a lane), as a narrow window does."""
    page.evaluate(
        "(v) => document.querySelector('.board').style.setProperty('--lane-basis', v)", f"{rem}rem"
    )


def _mode(lane: Locator) -> str:
    return str(lane.locator(".lane__header").get_attribute("data-lane-header"))


def _visible(lane: Locator, selector: str) -> bool:
    return lane.locator(selector).first.is_visible()


def _sorted_board(board: Board) -> Locator:
    """A lane with a long title and a sort rule (the most elements a header has), and the board open on it."""
    board.api.put("/api/lanes/backlog", json={"title": "Must have"}).raise_for_status()
    board.api.put(
        "/api/board/sort",
        json={
            "default": {"mode": "manual", "criteria": []},
            "lanes": [
                {
                    "lane": board.lane_id("backlog"),
                    "mode": "rule",
                    "criteria": [{"key": "title", "direction": "asc"}],
                }
            ],
        },
    ).raise_for_status()
    board.create("A", "backlog")
    board.open()
    return board.lane("backlog")


def test_when_the_room_is_short_all_elements_go_into_one_popup_and_only_the_menu_stays(
    board: Board,
) -> None:
    lane = _sorted_board(board)
    _width(board.page, 40)
    expect(lane.locator(".lane__header")).to_have_attribute("data-lane-header", "inline")
    for selector in (COUNT, "[data-lane-sort]", "[data-create-task]", "[data-lane-collapse]"):
        expect(lane.locator(selector)).to_be_visible()
    expect(lane.locator("[data-lane-fold]")).to_be_hidden()

    _width(board.page, 14)
    expect(lane.locator(".lane__header")).to_have_attribute("data-lane-header", "fold")
    for selector in (COUNT, "[data-lane-sort]", "[data-create-task]", "[data-lane-collapse]"):
        expect(lane.locator(selector)).to_be_hidden()  # not one by one: all of them
    expect(lane.locator("[data-lane-fold]")).to_be_visible()
    expect(lane.locator("[data-lane-menu]")).to_be_visible()

    _width(board.page, 40)  # the room is back: the elements are back
    expect(lane.locator(".lane__header")).to_have_attribute("data-lane-header", "inline")
    expect(lane.locator(COUNT)).to_be_visible()
    expect(lane.locator("[data-lane-fold]")).to_be_hidden()


def test_the_title_is_never_reduced_below_four_characters_and_the_ellipsis_to_show_icons(
    board: Board,
) -> None:
    lane = _sorted_board(board)
    name = lane.locator("[data-lane-name]")
    for rem in (40, 30, 24, 20, 18, 16, 14, 13, 12):
        _width(board.page, rem)
        # the observer of the header runs in the frame after the width changed: two frames are the real condition
        board.page.evaluate(
            "new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))"
        )
        mode = _mode(lane)
        shown, wanted = name.evaluate(RESERVED)
        assert shown >= wanted - 1, (
            f"{rem}rem ({mode}): the title is {shown}px, it keeps {wanted}px"
        )
        visible = [
            _visible(lane, s)
            for s in (COUNT, "[data-lane-sort]", "[data-create-task]", "[data-lane-collapse]")
        ]
        if mode == "inline":
            assert all(visible), f"{rem}rem: every element or none, not {visible}"
        else:
            assert not any(visible), f"{rem}rem ({mode}): every element or none, not {visible}"
        assert _visible(lane, "[data-lane-menu]"), f"{rem}rem: the context menu is always there"


def test_the_popup_actions_work(board: Board) -> None:
    lane = _sorted_board(board)
    _width(board.page, 14)
    expect(lane.locator(".lane__header")).to_have_attribute("data-lane-header", "fold")
    page = board.page

    lane.locator("[data-lane-fold]").click()
    expect(page.get_by_role("menuitem", name="1 artifact")).to_be_visible()
    page.get_by_role("menuitem", name="Add artifact").click()
    expect(page.locator("#create-task-modal")).to_be_visible()
    page.keyboard.press("Escape")

    lane.locator("[data-lane-fold]").click()
    page.get_by_role("menuitem", name=re.compile("Sorted by")).click()
    dialog = page.locator("#card-rules-modal")
    expect(dialog).to_be_visible()
    expect(dialog.get_by_role("tab", name="Sorting")).to_have_attribute("aria-selected", "true")
    page.keyboard.press("Escape")

    lane.locator("[data-lane-fold]").click()
    page.get_by_role("menuitem", name="Collapse the lane").click()
    expect(lane).to_have_class(re.compile(r"lane--collapsed"))
    expect(
        lane.locator("[data-lane-collapse]")
    ).to_be_visible()  # the strip's arrow, whatever the room
    lane.locator("[data-lane-collapse]").click()
    expect(lane).not_to_have_class(re.compile(r"lane--collapsed"))


def test_a_narrow_window_with_a_long_title_keeps_the_title_and_folds_the_elements(
    board: Board,
) -> None:
    """The case the owner saw: "Must have" cut on a smaller screen. A window narrower than a phone's lane of 22 rem makes the lane narrower still."""
    lane = _sorted_board(board)
    board.page.set_viewport_size({"width": 420, "height": 800})
    name = lane.locator("[data-lane-name]")
    expect(lane.locator(".lane__header")).to_have_attribute("data-lane-header", "fold")
    shown, wanted = name.evaluate(RESERVED)
    assert shown >= wanted - 1
    expect(lane.locator("[data-lane-fold]")).to_be_visible()
    expect(lane.locator("[data-lane-menu]")).to_be_visible()
    for selector in (COUNT, "[data-lane-sort]", "[data-create-task]", "[data-lane-collapse]"):
        expect(lane.locator(selector)).to_be_hidden()
