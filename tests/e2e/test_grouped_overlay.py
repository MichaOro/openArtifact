"""The expand control of an accordion and the window with all the children of a card (ADR-095 add.4): the control shows only while the accordion is open
and its list scrolls (from the fourth row on, the list being as high as three rows); it opens one window with two blocks, the children on the board by
number and, after a gap, the archived ones in the quiet style, which the "+N archived" row opens too."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import pytest
from playwright.sync_api import Locator, expect

from tests.e2e.helpers import Board

URL = "/api/settings/personal"
MODAL = "#children-overlay-modal"


@pytest.fixture
def grouped(board: Board) -> Iterator[Board]:
    """The Grouped view with accordions closed by default; the settings are the default afterwards."""
    board.api.put(
        URL, json={"board_view": "grouped", "board_groups_open": "closed"}
    ).raise_for_status()
    yield board
    board.api.put(URL, json={"board_view": "classic", "board_groups_open": "closed"})


def _epic(board: Board, live: int, archived: int = 0) -> dict[str, Any]:
    """A parent with `live` children on the board (numbered 1..) and `archived` archived ones."""
    parent = board.create("Epic", "in_progress")
    for i in range(live):
        board.create(f"Child {i + 1}", "backlog", parent_id=parent["id"])
    for i in range(archived):
        child = board.create(f"Old {i + 1}", "done", parent_id=parent["id"])
        board.api.post(f"/api/tasks/{child['id']}/archive").raise_for_status()
    return parent


def _open_accordion(board: Board) -> Locator:
    board.open()
    card = board.card("Epic")
    card.locator("[data-group-toggle]").click()
    expect(card.locator("[data-group-list]")).to_be_visible()
    return card


def test_the_expand_control_shows_from_the_fourth_row_on_and_only_while_the_accordion_is_open(
    grouped: Board,
) -> None:
    _epic(grouped, live=3)
    card = _open_accordion(grouped)
    expand = card.locator("[data-group-expand]")
    expect(card.locator("[data-group-list] li")).to_have_count(3)
    expect(expand).to_be_hidden()  # three rows fit: nothing to expand

    grouped.create("Child 4", "backlog", parent_id=grouped.stored()["Epic"]["id"])
    expect(card.locator("[data-group-list] li")).to_have_count(4)  # the live update adds the row
    expect(expand).to_be_visible()  # the fourth row makes the list scroll

    card.locator("[data-group-toggle]").click()  # closed: the accordion itself is the way in
    expect(expand).to_be_hidden()
    card.locator("[data-group-toggle]").click()
    expect(expand).to_be_visible()


def test_the_list_is_as_high_as_three_rows_and_the_archive_row_counts_as_a_row(
    grouped: Board,
) -> None:
    _epic(grouped, live=3, archived=1)  # three children and the "+1 archived" row: four rows
    card = _open_accordion(grouped)
    expect(card.locator("[data-group-expand]")).to_be_visible()
    metrics = card.locator("[data-group-list]").evaluate(
        """(list) => {
            const rows = [...list.children];
            const gap = parseFloat(getComputedStyle(list).rowGap) || 0;
            const row = rows[0].getBoundingClientRect().height;
            return { height: list.clientHeight, three: row * 3 + gap * 2, rows: rows.length,
                     scrolls: list.scrollHeight > list.clientHeight + 2 };
        }"""
    )
    assert metrics["rows"] == 4
    assert abs(metrics["height"] - metrics["three"]) <= 2, metrics  # three rows and the two gaps
    assert metrics["scrolls"] is True


def test_the_window_has_two_blocks_the_children_by_number_and_the_archived_ones_in_the_quiet_style(
    grouped: Board,
) -> None:
    parent = _epic(grouped, live=4, archived=2)
    card = _open_accordion(grouped)
    card.locator("[data-group-expand]").click()

    modal = grouped.page.locator(MODAL)
    expect(modal).to_be_visible()
    expect(modal.locator(".modal__title")).to_contain_text(
        f"Sub-artifacts of #{parent['number']} Epic"
    )
    active = modal.locator('[data-children-list="active"] .long-row')
    expect(active).to_have_count(4)
    expect(active.locator(".mg-card__name")).to_have_text(
        ["Child 1", "Child 2", "Child 3", "Child 4"]
    )
    archived = modal.locator('[data-children-list="archived"] .long-row')
    expect(archived).to_have_count(2)
    expect(archived.nth(0).locator(".mg-card__name")).to_have_text(
        "Old 2"
    )  # the newest archived first
    for i in range(2):
        expect(archived.nth(i)).to_have_class(
            _has("long-row--muted")
        )  # the quiet style of "+N archived"
    expect(active.nth(0)).not_to_have_class(_has("long-row--muted"))
    expect(modal.locator('[data-children-count="active"]')).to_have_text("4")
    expect(modal.locator('[data-children-count="archived"]')).to_have_text("2")
    expect(modal.locator("[data-archived-row]")).to_have_count(
        0
    )  # no "+N archived" row in the window

    gap = modal.locator('[data-children-block="archived"]').evaluate(
        "(el) => el.getBoundingClientRect().top - el.previousElementSibling.getBoundingClientRect().bottom"
    )
    assert gap > 4, "a gap tells the two blocks apart"


def test_a_row_of_a_card_on_the_board_opens_the_card_and_escape_gives_the_focus_back(
    grouped: Board,
) -> None:
    _epic(grouped, live=4)
    card = _open_accordion(grouped)
    expand = card.locator("[data-group-expand]")
    expand.click()
    modal = grouped.page.locator(MODAL)
    expect(modal).to_be_visible()
    expect(
        modal.locator('[data-children-block="archived"]')
    ).to_be_hidden()  # nothing archived: no block

    grouped.page.keyboard.press("Escape")
    expect(modal).to_be_hidden()
    expect(expand).to_be_focused()  # back where the user was

    expand.click()
    modal.locator('[data-children-list="active"] .long-row__open').nth(2).click()
    expect(modal).to_be_hidden()
    expect(grouped.page.locator("#create-task-modal")).to_be_visible()
    expect(grouped.page.locator("#create-task-modal")).to_contain_text("Child 3")


def test_the_archive_row_and_the_classic_link_open_the_same_window_at_the_archived_block(
    grouped: Board,
) -> None:
    _epic(grouped, live=1, archived=2)
    card = _open_accordion(grouped)
    card.locator("[data-archived-row]").click()
    modal = grouped.page.locator(MODAL)
    expect(modal).to_be_visible()
    expect(modal.locator('[data-children-list="active"] .long-row')).to_have_count(
        1
    )  # the same window: both blocks
    first_archived = modal.locator('[data-children-list="archived"] .long-row__open').first
    expect(first_archived).to_be_focused()  # the focus is on the archived block
    grouped.page.keyboard.press("Escape")

    grouped.api.put(URL, json={"board_view": "classic"}).raise_for_status()
    grouped.page.reload()
    link = grouped.card("Epic").locator("[data-archived-link]")
    expect(link).to_be_visible()
    link.click()
    expect(modal).to_be_visible()
    expect(modal.locator('[data-children-list="archived"] .long-row')).to_have_count(2)


def test_taking_a_card_out_of_the_archive_moves_its_row_to_the_first_block_at_once(
    grouped: Board,
) -> None:
    _epic(grouped, live=1, archived=2)
    card = _open_accordion(grouped)
    card.locator("[data-archived-row]").click()
    modal = grouped.page.locator(MODAL)
    archived = modal.locator('[data-children-list="archived"] .long-row')
    active = modal.locator('[data-children-list="active"] .long-row')
    expect(archived).to_have_count(2)
    expect(active).to_have_count(1)

    archived.first.locator(".long-row__menu").click()
    grouped.page.get_by_role("menuitem", name="Remove from archive").click()
    expect(archived).to_have_count(1)
    expect(active).to_have_count(2)  # the card is a child on the board again
    expect(modal.locator('[data-children-count="active"]')).to_have_text("2")
    expect(modal.locator('[data-children-count="archived"]')).to_have_text("1")


def _epic_with_a_package(board: Board, tasks: int, archived: int = 0) -> dict[str, Any]:
    """An epic with three plain children and a package, and `tasks` tasks (`archived` more archived ones) under the package."""
    epic = board.create("Epic", "in_progress")
    for i in range(3):
        board.create(f"Plain {i + 1}", "backlog", parent_id=epic["id"])
    package = board.create("Package", "backlog", parent_id=epic["id"])
    for i in range(tasks):
        board.create(f"Task {i + 1}", "backlog", parent_id=package["id"])
    for i in range(archived):
        old = board.create(f"Old {i + 1}", "backlog", parent_id=package["id"])
        board.api.post(f"/api/tasks/{old['id']}/archive").raise_for_status()
    return package


def test_a_child_with_children_of_its_own_has_its_counter_and_its_accordion_in_the_window(
    grouped: Board,
) -> None:
    _epic_with_a_package(grouped, tasks=2)
    card = _open_accordion(grouped)
    on_the_card = card.locator("li.group-nest")
    expect(on_the_card.locator(".group-nest__progress")).to_have_text("0 of 2")
    card.locator(
        "[data-group-expand]"
    ).click()  # the window of the epic: its direct children, the package among them
    modal = grouped.page.locator(MODAL)
    expect(modal).to_be_visible()
    expect(modal.locator('[data-children-count="active"]')).to_have_text(
        "4"
    )  # the epic's direct children: the grandchildren are not added
    nest = modal.locator("li.group-nest")
    expect(nest).to_have_count(1)  # the plain children have none
    expect(nest.locator(".group-nest__progress")).to_have_text("0 of 2")
    expect(nest.locator("[data-nest-count]")).to_have_text(
        "2"
    )  # the same numbers as the accordion on the card
    expect(nest.locator(".long-row")).to_have_count(0)  # closed: only the head
    expect(modal.locator('[data-children-list="active"] > li.long-row')).to_have_count(
        4
    )  # the three plain children and the package are rows of the window

    nest.locator("[data-nest-toggle]").click()
    expect(nest.locator(".long-row .mg-card__name")).to_have_text(["Task 1", "Task 2"])
    nest.locator("[data-nest-toggle]").click()
    expect(nest.locator(".long-row")).to_have_count(0)
    nest.locator("[data-nest-toggle]").click()
    nest.locator(".long-row__open").first.click()  # a grandchild opens its card like any row
    expect(modal).to_be_hidden()
    expect(grouped.page.locator("#create-task-modal")).to_contain_text("Task 1")


def test_an_archived_child_of_a_child_is_the_last_row_of_its_accordion_in_the_window(
    grouped: Board,
) -> None:
    package = _epic_with_a_package(grouped, tasks=1, archived=2)
    card = _open_accordion(grouped)
    card.locator("[data-group-expand]").click()
    modal = grouped.page.locator(MODAL)
    expect(modal).to_be_visible()
    nest = modal.locator("li.group-nest")
    expect(nest.locator("[data-nest-count]")).to_have_text("1")
    nest.locator("[data-nest-toggle]").click()
    expect(nest.locator(".long-row")).to_have_count(2)  # the task and the "+2 archived" row
    nest.locator("[data-archived-row]").click()
    expect(modal.locator(".modal__title")).to_contain_text(
        f"Sub-artifacts of #{package['number']} Package"
    )  # the window now lists the package's children, at its archived block
    archived = modal.locator('[data-children-list="archived"] .long-row')
    expect(archived).to_have_count(2)
    expect(archived.first.locator(".long-row__open")).to_be_focused()


def test_the_window_the_accordion_on_the_card_and_the_classic_view_say_the_same_counts(
    grouped: Board,
) -> None:
    _epic_with_a_package(grouped, tasks=2)
    card = _open_accordion(grouped)
    on_the_card = card.locator("li.group-nest .group-nest__progress").inner_text()
    card.locator("[data-group-expand]").click()
    modal = grouped.page.locator(MODAL)
    in_the_window = modal.locator("li.group-nest .group-nest__progress").inner_text()
    grouped.page.keyboard.press("Escape")
    grouped.api.put(URL, json={"board_view": "classic"}).raise_for_status()
    grouped.page.reload()
    classic = grouped.card("Package").locator("[data-progress-text]")
    expect(classic).to_have_text("0 of 2")  # the direct children of the package
    assert on_the_card == in_the_window == "0 of 2"
    expect(grouped.card("Epic").locator("[data-progress-text]")).to_have_text(
        "0 of 4"
    )  # the epic counts its four direct children, not the two tasks below the package


def _has(name: str) -> re.Pattern[str]:
    return re.compile(rf"(^|\s){re.escape(name)}(\s|$)")
