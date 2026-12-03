"""Collapsible lanes in the browser (card #213, ADR-115): a lane folds to a narrow strip of equal card icons with the numbers, the choice
is stored on the server with the lane, the size follows the highest number of the lane, from four digits the number has several lines, an icon opens its card,
and a card can be dropped onto a collapsed lane. Nothing of this changes a card."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

from playwright.sync_api import Locator, expect

from tests.e2e.helpers import Board, eventually

ICONS = "[data-lane-strip] .card-id-icon"
COLLAPSED = re.compile(r"lane--collapsed")


def _collapse(board: Board, status: str) -> Locator:
    lane = board.lane(status)
    lane.locator("[data-lane-collapse]").click()
    expect(lane).to_have_class(COLLAPSED)
    return lane


def _texts(locator: Locator) -> list[str]:
    """The text of each element as written (the rows are grid items: inner_text would put a line break between the # and the digits)."""
    return [str(text) for text in locator.evaluate_all("els => els.map((e) => e.textContent)")]


def _widths(lane: Locator) -> list[float]:
    return [
        round(box["width"], 1)
        for box in (i.bounding_box() for i in lane.locator(ICONS).all())
        if box
    ]


def _heights(lane: Locator) -> list[float]:
    return [
        round(box["height"], 1)
        for box in (i.bounding_box() for i in lane.locator(ICONS).all())
        if box
    ]


def _snapshot(board: Board) -> list[tuple[Any, ...]]:
    return sorted(
        (t["id"], t["title"], t["status"], t["position"], t["updated_at"])
        for t in board.api.get("/api/tasks").json()
    )


def test_a_lane_folds_to_equal_icons_with_the_numbers_and_unfolds_again(board: Board) -> None:
    numbers = [board.create(title, "backlog")["number"] for title in ("One", "Two", "Three")]
    board.create("Elsewhere", "in_progress")
    board.open()
    wide = board.lane("in_progress").bounding_box()
    assert wide is not None
    before = _snapshot(board)

    lane = _collapse(board, "backlog")
    expect(lane.locator(".lane__cards")).to_be_hidden()
    expect(lane.locator(ICONS)).to_have_count(3)
    assert _texts(lane.locator(ICONS)) == [f"#{n}" for n in reversed(numbers)], (
        "the order of the lane, newest on top"
    )
    assert len(set(_widths(lane))) == 1 and len(set(_heights(lane))) == 1, (
        "all icons of a lane are equally big"
    )
    strip = lane.bounding_box()
    assert strip is not None and strip["width"] < 100, "a narrow strip"
    now = board.lane("in_progress").bounding_box()
    assert now is not None and now["width"] > wide["width"], "the other lanes take the room"
    assert _snapshot(board) == before, "folding a lane changes no card"

    expect(lane.locator("[data-lane-collapse]")).to_have_attribute("aria-expanded", "false")
    lane.locator("[data-lane-collapse]").click()
    expect(lane.locator(ICONS)).to_have_count(0)
    expect(lane.locator(".task-card")).to_have_count(3)
    expect(lane.locator("[data-lane-collapse]")).to_have_attribute("aria-expanded", "true")


def test_a_collapsed_lane_shows_the_number_of_its_cards(board: Board) -> None:
    for title in ("One", "Two", "Three"):
        board.create(title, "backlog")
    board.open()
    lane = _collapse(board, "backlog")
    count = lane.locator(".lane__count")
    expect(count).to_be_visible()
    expect(count).to_have_text("3")
    assert lane.locator(ICONS).count() == 3
    box_count, box_icon = count.bounding_box(), lane.locator(ICONS).first.bounding_box()
    assert box_count and box_icon and box_count["y"] < box_icon["y"], (
        "the count stands above the card icons"
    )


def test_every_lane_folds_on_its_own_and_the_state_is_the_lanes_on_the_server(board: Board) -> None:
    board.create("A", "backlog")
    board.create("B", "done")
    board.open()
    _collapse(board, "done")
    expect(board.lane("backlog")).not_to_have_class(COLLAPSED)
    eventually(
        lambda: {lane["title"]: lane["collapsed"] for lane in board.api.get("/api/lanes").json()}[
            "Done"
        ],
        True,
    )

    board.page.reload()
    expect(board.lane("done")).to_have_class(COLLAPSED)
    expect(board.lane("done").locator(ICONS)).to_have_count(1)
    expect(board.lane("backlog").locator(".task-card")).to_have_count(1)

    # another device (here: the API) unfolds it, and the open board follows
    board.api.put("/api/lanes/done", json={"collapsed": False}).raise_for_status()
    expect(board.lane("done")).not_to_have_class(COLLAPSED)
    expect(board.lane("done").locator(".task-card")).to_have_count(1)


def test_a_collapsed_lane_is_as_wide_as_the_collapsed_navigation(board: Board) -> None:
    board.create("A", "backlog")
    board.open()
    lane = _collapse(board, "backlog")
    expected = board.page.evaluate(
        "() => { const e = document.createElement('i'); e.style.cssText = 'display:block;width:var(--sidebar-width-collapsed)'; document.body.append(e);"
        " const w = e.getBoundingClientRect().width; e.remove(); return w; }"
    )
    assert expected > 40, "the navigation's own width"
    box = lane.bounding_box()
    assert box is not None, "the lane is drawn"
    assert abs(box["width"] - expected) < 1, f"{box['width']} vs {expected}"


def test_the_icons_have_one_size_for_three_digits_whatever_the_numbers_are(
    board: Board, database: Path
) -> None:
    def counter(value: int) -> None:
        with sqlite3.connect(database, timeout=20) as conn:
            conn.execute("UPDATE task_number_seq SET last = ?", (value,))

    counter(0)  # the board is empty: the numbers start again
    board.create("Single", "backlog")  # #1: a lane that only has a single digit
    counter(49)
    board.create("Fifty", "in_progress")  # #50
    counter(499)
    board.create("Five hundred", "done")  # #500
    board.open()
    sizes = []
    for status in ("backlog", "in_progress", "done"):
        lane = _collapse(board, status)
        box = lane.locator(ICONS).first.bounding_box()
        assert box is not None
        sizes.append((round(box["width"], 1), round(box["height"], 1)))
    assert len(set(sizes)) == 1, f"the icons of #1, #50 and #500 are one size: {sizes}"

    board.create("Ten", "backlog")  # #501 joins a lane of #1: nothing jumps
    eventually(lambda: len(board.lane("backlog").locator(ICONS).all()), 2)
    assert _widths(board.lane("backlog")) == [sizes[0][0]] * 2
    assert _heights(board.lane("backlog")) == [sizes[0][1]] * 2


def test_from_four_digits_the_number_has_several_lines(board: Board, database: Path) -> None:
    with sqlite3.connect(
        database, timeout=20
    ) as conn:  # the board is empty: the numbers start again
        conn.execute("UPDATE task_number_seq SET last = 0")
    board.create("Small", "backlog")  # #1
    with sqlite3.connect(database, timeout=20) as conn:
        conn.execute("UPDATE task_number_seq SET last = 999")
    big = board.create("Big", "backlog")
    assert big["number"] == 1000
    board.open()
    lane = _collapse(board, "backlog")
    icons = lane.locator(ICONS)
    expect(icons).to_have_count(2)
    big_icon = icons.nth(0)
    small_icon = icons.nth(1)
    assert _texts(big_icon.locator(".card-id-icon__row")) == ["#1", "#000"]
    assert _texts(small_icon.locator(".card-id-icon__row")) == ["", "#1"], (
        "the same lines, the digits at the right edge"
    )
    assert _widths(lane)[0] == _widths(lane)[1] and _heights(lane)[0] == _heights(lane)[1], (
        "one size per lane"
    )
    assert _heights(lane)[0] > 30, "two lines make the icons of the lane taller"
    digits = big_icon.locator(".card-id-icon__digits").all()
    box_a = digits[0].bounding_box()
    box_b = digits[1].bounding_box()
    assert box_a and box_b
    assert round(box_a["x"] + box_a["width"]) == round(box_b["x"] + box_b["width"]), "right-aligned"


def test_a_search_does_not_change_the_lines_of_the_icons(board: Board, database: Path) -> None:
    with sqlite3.connect(database, timeout=20) as conn:
        conn.execute("UPDATE task_number_seq SET last = 0")
    board.create("Small one", "backlog")  # #1
    with sqlite3.connect(database, timeout=20) as conn:
        conn.execute("UPDATE task_number_seq SET last = 999")
    board.create("Big other", "backlog")  # #1000
    board.open()
    lane = _collapse(board, "backlog")
    expect(lane.locator(ICONS)).to_have_count(2)
    before = _heights(lane)
    assert before[0] > 30, "two lines while the lane holds a four-digit number"

    board.page.locator("[data-board-search]").fill("Small")
    expect(lane.locator(ICONS)).to_have_count(1)  # the four-digit card is hidden by the search
    rows = lane.locator(f"{ICONS} .card-id-icon__row")
    expect(rows).to_have_count(2)  # still two lines: the lane has not changed
    assert _heights(lane) == [before[1]], (
        "the icon keeps its size while the search hides the big card"
    )


def test_an_icon_opens_its_card_like_the_card_does(board: Board) -> None:
    board.create("Open me", "backlog")
    board.open()
    lane = _collapse(board, "backlog")
    lane.locator(ICONS).first.click()
    expect(board.page.locator("#create-task-modal")).to_be_visible()
    expect(board.page.locator("#create-task-modal")).to_contain_text("Open me")


def test_a_card_can_be_dropped_onto_a_collapsed_lane(board: Board) -> None:
    board.create("Mover", "backlog")
    board.create("Resident", "done")
    board.open()
    lane = _collapse(board, "done")
    board.drag(board.card("Mover"), lane.locator("[data-lane-strip]"))
    eventually(lambda: board.stored()["Mover"]["status"], board.lane_id("done"))
    expect(lane.locator(ICONS)).to_have_count(2)
