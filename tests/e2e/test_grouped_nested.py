"""Several levels in the Grouped board view (ADR-095 add.6, card #291): a child of a child is a row of a nested accordion under its parent's row, every card is
drawn in one place only, a search finds a card deep in the tree and opens the way to it, a folded lane loses no card, and the progress of every card counts its
direct children. The example of the card: an epic with a work package in another lane, and four tasks under the package."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from playwright.sync_api import expect

from tests.e2e.helpers import Board

pytestmark = pytest.mark.e2e

URL = "/api/settings/personal"
SEARCH = "[data-board-search]"
STATUS = "[data-board-search-status]"
ICONS = "[data-lane-strip] .card-id-icon"
ROW = "[data-group-row]"
NO_CONDITION: dict[str, Any] = {"type": "group", "mode": "all", "items": []}


@pytest.fixture
def deep(board: Board) -> Iterator[dict[str, dict[str, Any]]]:
    """#252-like: Epic (in progress) -> Package (backlog) -> Task A (in progress), Task B (backlog), Task C (done), Task D (done). Grouped view."""
    epic = board.create("Epic", "in_progress")
    package = board.create("Package", "backlog", parent_id=epic["id"])
    for title, lane in (
        ("Task A", "in_progress"),
        ("Task B", "backlog"),
        ("Task C", "done"),
        ("Task D", "done"),
    ):
        board.create(title, lane, parent_id=package["id"])
    board.api.put(
        URL, json={"board_view": "grouped", "board_groups_open": "closed"}
    ).raise_for_status()
    yield board.stored()
    board.api.put(URL, json={"board_view": "classic", "board_groups_open": "closed"})


def _open_to_the_tasks(board: Board) -> None:
    board.open()
    board.card("Epic").locator("[data-group-toggle]").click()
    board.card("Epic").locator("[data-nest-toggle]").click()


def test_a_grandchild_is_a_row_in_the_nested_accordion_of_its_parent_and_nowhere_else(
    board: Board, deep: dict[str, dict[str, Any]]
) -> None:
    _open_to_the_tasks(board)
    epic = board.card("Epic")
    rows = epic.locator(ROW)
    expect(rows).to_have_count(
        5
    )  # the package and its four tasks, all in the accordion of the epic
    expect(epic.locator("[data-group-list] > li.group-nest")).to_have_count(
        1
    )  # the tasks are in the nested accordion
    nest = epic.locator("li.group-nest")
    expect(nest.locator(ROW)).to_have_count(4)
    expect(nest.locator("[data-nest-count]")).to_have_text(
        "4"
    )  # the count of the package: its direct children
    expect(epic.locator("[data-group-count]")).to_have_text(
        "1"
    )  # the count of the epic: its direct child, not the grandchildren
    for title in ("Package", "Task A", "Task B", "Task C", "Task D"):
        expect(board.card(title)).to_be_hidden()  # one place: not in their lanes
    expect(board.page.locator(".board .task-card:visible")).to_have_count(1)
    expect(board.lane("backlog").locator(".lane__count")).to_have_attribute(
        "title", "2 more in the accordions of their parents, not counted here"
    )
    expect(board.lane("done").locator(".lane__count")).to_have_text("0")
    nest.locator("[data-nest-toggle]").click()  # closed again: only the head stays
    expect(nest.locator(ROW)).to_have_count(0)
    nest.locator("[data-nest-toggle]").click()
    expect(nest.locator(ROW)).to_have_count(4)
    board.page.reload()  # what the user opened is kept in the browser
    expect(board.card("Epic").locator("li.group-nest [data-group-row]")).to_have_count(4)


def test_a_search_for_a_deep_card_shows_the_card_with_the_way_to_it_and_counts_it(
    board: Board, deep: dict[str, dict[str, Any]]
) -> None:
    board.open()
    number = deep["Task C"]["number"]
    board.page.locator(SEARCH).fill(f"#{number}")
    expect(board.page.locator(STATUS)).to_have_text(
        "1 card matches"
    )  # the card itself is counted, not its ancestors
    epic = board.card("Epic")
    expect(epic).to_be_visible()  # the root stands in its lane
    nest = epic.locator("li.group-nest")
    expect(nest.locator(ROW)).to_have_count(
        1
    )  # opened by itself down to the card; the other tasks do not match
    expect(nest.locator(ROW).locator(".mg-card__name")).to_have_text("Task C")
    expect(nest.locator("li[data-search-hit]")).to_have_count(
        1
    )  # the hit is marked, the package that leads to it is not
    expect(epic.locator("li[data-search-hit]")).to_have_count(1)
    expect(nest.locator("[data-nest-count]")).to_have_text("1/4")
    board.page.locator(SEARCH).fill(
        "task"
    )  # a word of the title: all four, the package is only the way
    expect(board.page.locator(STATUS)).to_have_text("4 cards match")
    expect(epic.locator("li.group-nest li[data-search-hit]")).to_have_count(4)
    board.page.locator(SEARCH).fill("")
    expect(epic.locator("li[data-search-hit]")).to_have_count(0)


def test_a_folded_lane_loses_no_card_the_root_keeps_its_icon_and_the_lane_of_a_row_says_how_many_it_holds(
    board: Board, deep: dict[str, dict[str, Any]]
) -> None:
    board.open()
    board.lane("backlog").locator(
        "[data-lane-collapse]"
    ).click()  # holds the package and Task B, both rows of the epic
    board.lane("in_progress").locator("[data-lane-collapse]").click()  # holds the epic and Task A
    expect(board.lane("backlog").locator(ICONS)).to_have_count(
        0
    )  # no card of its own is drawn there ...
    expect(board.lane("backlog").locator(".lane__count")).to_have_attribute(
        "title", "2 more in the accordions of their parents, not counted here"
    )
    expect(board.lane("in_progress").locator(ICONS)).to_have_count(
        1
    )  # ... and the root is the one icon of its lane
    number = deep["Task C"]["number"]
    board.page.locator(SEARCH).fill(f"#{number}")
    expect(board.lane("in_progress").locator(ICONS)).to_have_count(
        1
    )  # the search keeps the root, which holds the hit
    board.page.locator(SEARCH).fill(f"#{deep['Task B']['number']}")
    expect(board.lane("in_progress").locator(ICONS)).to_have_count(
        1
    )  # the card in the folded lane of the row is found through its root
    expect(board.lane("backlog").locator(ICONS)).to_have_count(0)


def test_the_progress_of_every_card_counts_its_own_direct_children_and_nothing_twice(
    board: Board, deep: dict[str, dict[str, Any]]
) -> None:
    done_lane = board.lane_id("done")
    done_rule = [
        {"action": "phase", "when": NO_CONDITION, "params": {"phase": "done"}}
    ]  # the lane that says its cards are finished (ADR-109)
    board.api.put(f"/api/lanes/{done_lane}/rules", json={"rules": done_rule}).raise_for_status()
    try:
        _progress(board, deep)
    finally:
        board.api.put(f"/api/lanes/{done_lane}/rules", json={"rules": []})


def _progress(board: Board, deep: dict[str, dict[str, Any]]) -> None:
    board.open()
    epic = board.card("Epic")
    expect(epic.locator("[data-progress-text]")).to_have_text(
        "0 of 1"
    )  # one direct child, the package; the grandchildren are not added
    board.card("Epic").locator("[data-group-toggle]").click()
    nest = epic.locator("li.group-nest")
    expect(nest.locator(".group-nest__progress")).to_have_text(
        "2 of 4"
    )  # the package says its own: two of its tasks are in Done
    stored = board.api.get(f"/api/tasks/{deep['Epic']['id']}").json()
    assert (stored["children_total"], stored["children_done"]) == (1, 0)
    package = board.api.get(f"/api/tasks/{deep['Package']['id']}").json()
    assert (package["children_total"], package["children_done"]) == (4, 2)


def test_the_expand_control_of_a_nested_accordion_opens_the_window_with_the_children_of_that_row(
    board: Board, deep: dict[str, dict[str, Any]]
) -> None:
    board.open()
    board.card("Epic").locator("[data-group-toggle]").click()
    board.card("Epic").locator("[data-nest-expand]").click()
    modal = board.page.locator("#children-overlay-modal")
    expect(modal).to_be_visible()
    expect(modal).to_contain_text("Package")  # the title names the card whose children are listed
    expect(modal.locator(".long-row")).to_have_count(4)


def test_nesting_stops_at_the_depth_limit_and_a_card_below_it_is_drawn_in_its_lane(
    board: Board,
) -> None:
    """Seven levels: five of them are rows, the sixth card below the root is a card of its lane again (so it cannot vanish), with the one below as its row."""
    parent: dict[str, Any] | None = None
    for level in range(8):
        parent = board.create(
            f"Level {level}", "backlog", **({"parent_id": parent["id"]} if parent else {})
        )
    board.api.put(
        URL, json={"board_view": "grouped", "board_groups_open": "open"}
    ).raise_for_status()
    try:
        board.open()
        expect(board.card("Level 0")).to_be_visible()
        expect(board.card("Level 6")).to_be_visible()  # below the limit of five: a card of its lane
        for level in range(1, 6):
            expect(board.card(f"Level {level}")).to_be_hidden()
        expect(board.card("Level 7")).to_be_hidden()  # a row of Level 6
        expect(board.card("Level 6").locator(ROW)).to_have_count(1)
        expect(board.card("Level 0").locator(ROW)).to_have_count(5)
    finally:
        board.api.put(URL, json={"board_view": "classic", "board_groups_open": "closed"})
