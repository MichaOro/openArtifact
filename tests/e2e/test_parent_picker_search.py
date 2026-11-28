"""The search row of the parent picker (ADR-091 addendum): the board search's matching in the list of possible parents."""

from __future__ import annotations

from typing import Any

from playwright.sync_api import Locator, expect

from tests.e2e.helpers import Board

SHOWN = ".popover:not([hidden]) [role=option]:not([hidden])"


def _open_picker(board: Board, title: str) -> tuple[Any, Locator]:
    dialog = board.open().open_card(title)
    dialog.rail("parent").click()
    search = dialog.root.locator(".popover:not([hidden]) .popover__search")
    expect(search).to_be_visible()
    return dialog, search


def test_the_search_is_focused_and_a_number_keeps_only_that_card_and_enter_takes_it(
    board: Board,
) -> None:
    board.create("Child")
    parent = board.create("Planning")
    for index in range(6):
        board.create(f"Filler {index}")
    dialog, search = _open_picker(board, "Child")
    expect(search).to_be_focused()
    assert len(dialog.root.locator(SHOWN).all()) == 8  # No parent and the seven others
    search.fill(f"#{parent['number']}")
    expect(dialog.root.locator(SHOWN)).to_have_text(["No parent", "Planning"])
    search.press("Enter")
    expect(dialog.view).to_be_visible()  # the dialog stays open, the picker is closed
    expect(dialog.root.locator(".popover:not([hidden])")).to_have_count(0)
    board.expect_field("Child", "parent_id", parent["id"])
    expect(board.card("Child").locator(".task-card__meta")).to_contain_text(
        f"Parent: #{parent['number']} Planning"
    )
    expect(dialog.rail("parent")).to_contain_text("Planning")


def test_the_number_without_a_hash_and_a_part_of_the_title_find_the_card(board: Board) -> None:
    board.create("Child")
    target = board.create("Warten auf den Menschen")
    board.create("Other card")
    dialog, search = _open_picker(board, "Child")
    search.fill(str(target["number"]))
    expect(dialog.root.locator(SHOWN)).to_have_text(["No parent", "Warten auf den Menschen"])
    search.fill("MENSCHEN warten")
    expect(dialog.root.locator(SHOWN)).to_have_text(["No parent", "Warten auf den Menschen"])


def test_a_query_without_a_match_shows_the_hint_and_keeps_no_parent(board: Board) -> None:
    board.create("Child")
    board.create("Planning")
    dialog, search = _open_picker(board, "Child")
    hint = dialog.root.locator(".popover:not([hidden]) .popover__empty")
    expect(hint).to_be_hidden()
    search.fill("zzz nothing")
    expect(hint).to_have_text("No cards found")
    expect(dialog.root.locator(SHOWN)).to_have_text(["No parent"])
    search.press("Enter")  # no single match: nothing is taken
    expect(dialog.root.locator(".popover:not([hidden])")).to_have_count(1)
    search.fill("")
    expect(hint).to_be_hidden()
    expect(dialog.root.locator(SHOWN)).to_have_text(["No parent", "Planning"])


def test_escape_clears_the_text_first_then_closes_the_picker_and_never_the_dialog(
    board: Board,
) -> None:
    board.create("Child")
    board.create("Planning")
    dialog, search = _open_picker(board, "Child")
    search.fill("plan")
    search.press("Escape")
    expect(search).to_have_value("")
    expect(dialog.root.locator(SHOWN)).to_have_count(
        2
    )  # the picker is still open and everything is back
    search.press("Escape")
    expect(dialog.root.locator(".popover:not([hidden])")).to_have_count(0)
    expect(dialog.view).to_be_visible()  # the dialog is still there


def test_arrow_down_moves_from_the_search_into_the_list_and_arrow_up_back(board: Board) -> None:
    board.create("Child")
    board.create("Planning")
    dialog, search = _open_picker(board, "Child")
    search.press("ArrowDown")
    expect(dialog.root.locator(".popover:not([hidden]) [role=option]").first).to_be_focused()
    dialog.page.keyboard.press("ArrowUp")
    expect(search).to_be_focused()


def test_the_descendants_and_the_card_itself_are_not_found(board: Board) -> None:
    root = board.create("Trunk")
    child = board.create("Branch A", parent_id=root["id"])
    board.create("Branch B", parent_id=child["id"])
    board.create("Branch office")
    dialog, search = _open_picker(board, "Trunk")
    search.fill("branch")
    expect(dialog.root.locator(SHOWN)).to_have_text(["No parent", "Branch office"])
    search.fill("trunk")
    expect(dialog.root.locator(SHOWN)).to_have_text(["No parent"])  # the card itself is not offered
