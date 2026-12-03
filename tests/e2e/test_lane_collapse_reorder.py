"""Reordering the cards of a collapsed lane by dragging their number icons (card #222, ADR-115 addendum): the icons are the real order of the cards, the same
drag code moves them (same storage, same rules for sorted lanes and pinned cards, same failure handling), a click still opens the card and a drag does not."""

from __future__ import annotations

import re

from playwright.sync_api import Locator, expect

from tests.e2e.helpers import Board, eventually

ICONS = "[data-lane-strip] .card-id-icon"
COLLAPSED = re.compile(r"lane--collapsed")


def _abc(board: Board, status: str = "backlog") -> None:
    """The lane shows C, B, A (the newest on top)."""
    for title in ("A", "B", "C"):
        board.create(title, status)


def _collapse(board: Board, status: str = "backlog") -> Locator:
    lane = board.lane(status)
    lane.locator("[data-lane-collapse]").click()
    expect(lane).to_have_class(COLLAPSED)
    return lane


def _expand(board: Board, status: str = "backlog") -> Locator:
    lane = board.lane(status)
    lane.locator("[data-lane-collapse]").click()
    expect(lane).not_to_have_class(COLLAPSED)
    return lane


def _order(board: Board, status: str = "backlog") -> list[str]:
    """The titles of the icons of a lane, top to bottom (the tooltip is `#12 Title`)."""
    titles = board.lane(status).locator(ICONS).evaluate_all("els => els.map((e) => e.title)")
    return [str(text).split(" ", 1)[1] for text in titles]


def _icon_in(board: Board, title: str) -> Locator:
    return board.page.locator(ICONS).and_(board.page.locator(f'[title$=" {title}"]'))


def test_an_icon_dragged_inside_a_collapsed_lane_changes_the_order_at_once_and_on_the_server(
    board: Board,
) -> None:
    _abc(board)
    board.open()
    _collapse(board)
    assert _order(board) == ["C", "B", "A"]
    board.drag(_icon_in(board, "A"), _icon_in(board, "C"), edge="top")
    eventually(lambda: _order(board), ["A", "C", "B"])
    board.expect_titles("backlog", ["A", "C", "B"])
    board.page.reload()
    expect(board.page.locator(".lane")).to_have_count(3)
    expect(board.lane("backlog")).to_have_class(COLLAPSED)
    # the order is kept after a reload; the icons are drawn once the board has loaded its cards (an immediate read can see
    # the strip still empty: a timing flake seen in the combined run)
    eventually(lambda: _order(board), ["A", "C", "B"], page=board.page)


def test_the_icons_and_the_cards_are_one_order_in_both_directions(board: Board) -> None:
    _abc(board)
    board.open()
    _collapse(board)
    board.drag(_icon_in(board, "C"), _icon_in(board, "A"), edge="bottom")  # the icons: B, A, C
    eventually(lambda: _order(board), ["B", "A", "C"])
    _expand(board)
    expect(board.lane("backlog").locator(".task-card__title")).to_have_text(["B", "A", "C"])

    board.drag(board.card("B"), board.card("C"), edge="bottom")  # the cards: A, C, B
    expect(board.lane("backlog").locator(".task-card__title")).to_have_text(["A", "C", "B"])
    board.expect_titles("backlog", ["A", "C", "B"])
    _collapse(board)
    assert _order(board) == ["A", "C", "B"]


def test_a_sorted_lane_refuses_the_icon_drag_like_the_expanded_lane(board: Board) -> None:
    _abc(board)
    board.api.put(
        "/api/board/sort",
        json={
            "default": {"mode": "rule", "criteria": [{"key": "title", "direction": "asc"}]},
            "lanes": [],
        },
    ).raise_for_status()
    board.open()
    _collapse(board)
    assert _order(board) == ["A", "B", "C"], "the rule orders the icons"
    board.drag(_icon_in(board, "C"), _icon_in(board, "A"), edge="top")
    expect(board.page.get_by_text("This lane is sorted by a rule")).to_be_visible()
    assert _order(board) == ["A", "B", "C"], "the icon went back"
    assert board.stored_titles("backlog") == ["C", "B", "A"], "nothing was stored"


def test_pinned_cards_stay_on_top_for_the_icons_too(board: Board) -> None:
    for title in ("D", "C", "B", "A"):
        board.create(title, "backlog")
    for title in ("A", "B"):
        board.patch(board.stored()[title], pinned=True)
    board.open()
    _collapse(board)
    assert _order(board) == ["A", "B", "C", "D"]

    # an unpinned icon dropped over the pinned ones lands below the last pin
    board.drag(_icon_in(board, "D"), _icon_in(board, "A"), edge="top")
    eventually(lambda: _order(board), ["A", "B", "D", "C"])
    board.expect_titles("backlog", ["A", "B", "D", "C"])
    # a pinned icon is ordered among the pins
    board.drag(_icon_in(board, "B"), _icon_in(board, "A"), edge="top")
    eventually(lambda: _order(board), ["B", "A", "D", "C"])
    board.expect_titles("backlog", ["B", "A", "D", "C"])
    # but not among the others: it goes back and the user is told why
    board.drag(_icon_in(board, "B"), _icon_in(board, "C"), edge="bottom")
    expect(board.page.get_by_text("A pinned card stays among the pinned cards")).to_be_visible()
    assert _order(board) == ["B", "A", "D", "C"]
    assert board.stored_titles("backlog") == ["B", "A", "D", "C"]


def test_a_failed_save_puts_the_icon_back_with_the_message_of_the_cards(board: Board) -> None:
    _abc(board)
    board.open()
    _collapse(board)
    board.page.route(
        "**/api/tasks/*",
        lambda route: (
            route.fulfill(status=500, body="{}")
            if route.request.method == "PATCH"
            else route.continue_()
        ),
    )
    board.drag(_icon_in(board, "A"), _icon_in(board, "C"), edge="top")
    expect(board.page.locator("[data-alert]")).to_contain_text(
        'Could not move "A". Please try again.'
    )
    eventually(lambda: _order(board), ["C", "B", "A"])
    assert board.stored_titles("backlog") == ["C", "B", "A"]


def test_a_click_opens_the_card_and_a_drag_does_not(board: Board) -> None:
    _abc(board)
    board.open()
    _collapse(board)
    dialog = board.page.locator("#create-task-modal")
    board.drag(_icon_in(board, "A"), _icon_in(board, "C"), edge="top")
    eventually(lambda: _order(board), ["A", "C", "B"])
    board.page.wait_for_timeout(300)
    expect(dialog).to_be_hidden()
    _icon_in(board, "C").click()
    expect(dialog).to_be_visible()
    expect(dialog).to_contain_text("C")


def test_alt_arrows_move_a_focused_icon_like_a_focused_card(board: Board) -> None:
    _abc(board)
    board.create("Elsewhere", "in_progress")
    board.open()
    _collapse(board)
    _icon_in(board, "C").focus()
    board.page.keyboard.press("Alt+ArrowDown")
    eventually(lambda: _order(board), ["B", "C", "A"])
    board.expect_titles("backlog", ["B", "C", "A"])
    expect(_icon_in(board, "C")).to_be_focused()
    board.page.keyboard.press("Alt+ArrowUp")
    eventually(lambda: _order(board), ["C", "B", "A"])
    expect(_icon_in(board, "C")).to_be_focused()  # the focus comes back once the move is saved
    board.page.keyboard.press("Enter")  # Enter is the button's own click: it opens the card
    expect(board.page.locator("#create-task-modal")).to_be_visible()


def test_an_icon_dragged_onto_another_lane_moves_the_card_there(board: Board) -> None:
    """Not part of the card, but the same drag code carries it: the card goes where a dragged card would go."""
    _abc(board)
    board.create("Elsewhere", "in_progress")
    board.open()
    _collapse(board)
    board.drag(_icon_in(board, "B"), board.card("Elsewhere"), edge="top")
    eventually(lambda: board.stored()["B"]["status"], board.lane_id("in_progress"))
    eventually(lambda: _order(board), ["C", "A"])
    assert board.titles("in_progress") == ["B", "Elsewhere"]
