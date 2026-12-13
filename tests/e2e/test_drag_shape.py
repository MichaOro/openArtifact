"""What hangs at the pointer while a card is dragged takes the shape of the lane under it (card #223, ADR-115 addendum): a full card over an expanded
lane, the small number icon over a collapsed one. One test per row of the card's table (drag, drop, the drawing afterwards, the stored order and lane),
the ghost's size on both sides of a lane border, and the rules of the drag (sort rule, pinned cards, a failed save) in a move that changes the shape."""

from __future__ import annotations

import re

from playwright.sync_api import Locator, expect

from tests.e2e.helpers import Board, eventually

ICONS = "[data-lane-strip] .card-id-icon"
COLLAPSED = re.compile(r"lane--collapsed")

# the size of the visible ghost, in page pixels (the ghost is the one `.task-card--ghost`; an outgoing one has another class)
GHOST_SIZE = """() => {
  const el = document.querySelector('.task-card--ghost');
  if (!el) return null;
  const r = el.getBoundingClientRect();
  return { w: r.width, h: r.height };
}"""


def _fill(board: Board) -> None:
    """Backlog shows C, B, A (the newest on top); in progress shows Elsewhere."""
    for title in ("A", "B", "C"):
        board.create(title, "backlog")
    board.create("Elsewhere", "in_progress")


def _collapse(board: Board, status: str) -> Locator:
    lane = board.lane(status)
    # the cards are drawn once the board has loaded: a fold before that can be overwritten by the load
    expect(lane.locator(".task-card").first).to_be_visible()
    lane.locator("[data-lane-collapse]").click()
    expect(lane).to_have_class(COLLAPSED)
    return lane


def _order(board: Board, status: str) -> list[str]:
    """The titles of the icons of a collapsed lane, top to bottom (the tooltip is `#12 Title`)."""
    titles = board.lane(status).locator(ICONS).evaluate_all("els => els.map((e) => e.title)")
    return [str(text).split(" ", 1)[1] for text in titles]


def _icon(board: Board, title: str) -> Locator:
    return board.page.locator(ICONS).and_(board.page.locator(f'[title$=" {title}"]'))


def _shown_cards(board: Board, status: str) -> int:
    """The cards of a lane that are drawn (the cards of a collapsed lane stay in the page, hidden)."""
    return board.lane(status).locator(".task-card:visible").count()


def _ghost_size(board: Board) -> dict[str, float]:
    size = board.page.evaluate(GHOST_SIZE)
    assert size is not None, "no ghost follows the pointer"
    return dict(size)


# ── the six rows of the table ───────────────────────────────────────────────────────────────────


def test_row_1_an_expanded_lane_to_itself_reorders_the_cards(board: Board) -> None:
    _fill(board)
    board.open()
    board.drag(board.card("A"), board.card("C"), edge="top")
    expect(board.lane("backlog").locator(".task-card__title")).to_have_text(["A", "C", "B"])
    board.expect_titles("backlog", ["A", "C", "B"])
    assert _shown_cards(board, "backlog") == 3


def test_row_2_an_expanded_lane_to_another_expanded_lane_moves_the_card(board: Board) -> None:
    _fill(board)
    board.open()
    board.drag(board.card("B"), board.card("Elsewhere"), edge="top")
    board.expect_titles("in_progress", ["B", "Elsewhere"])
    board.expect_titles("backlog", ["C", "A"])
    expect(board.lane("in_progress").locator(".task-card__title")).to_have_text(["B", "Elsewhere"])
    assert _shown_cards(board, "in_progress") == 2


def test_row_3_an_expanded_lane_to_a_collapsed_lane_becomes_an_icon_there(board: Board) -> None:
    _fill(board)
    board.open()
    _collapse(board, "in_progress")
    board.drag(board.card("B"), _icon(board, "Elsewhere"), edge="top")
    board.expect_titles("in_progress", ["B", "Elsewhere"])
    board.expect_titles("backlog", ["C", "A"])
    eventually(lambda: _order(board, "in_progress"), ["B", "Elsewhere"], page=board.page)
    assert _shown_cards(board, "in_progress") == 0, "the lane draws icons, not cards"
    expect(board.lane("in_progress")).to_have_class(COLLAPSED)
    assert board.titles("backlog") == ["C", "A"]
    board.page.reload()
    expect(board.page.locator(".lane")).to_have_count(3)
    eventually(lambda: _order(board, "in_progress"), ["B", "Elsewhere"], page=board.page)


def test_row_4_a_collapsed_lane_to_itself_reorders_the_icons(board: Board) -> None:
    _fill(board)
    board.open()
    _collapse(board, "backlog")
    board.drag(_icon(board, "A"), _icon(board, "C"), edge="top")
    eventually(lambda: _order(board, "backlog"), ["A", "C", "B"], page=board.page)
    board.expect_titles("backlog", ["A", "C", "B"])
    assert _shown_cards(board, "backlog") == 0


def test_row_5_a_collapsed_lane_to_another_collapsed_lane_stays_an_icon(board: Board) -> None:
    _fill(board)
    board.open()
    _collapse(board, "backlog")
    _collapse(board, "in_progress")
    board.drag(_icon(board, "B"), _icon(board, "Elsewhere"), edge="top")
    board.expect_titles("in_progress", ["B", "Elsewhere"])
    board.expect_titles("backlog", ["C", "A"])
    eventually(lambda: _order(board, "in_progress"), ["B", "Elsewhere"], page=board.page)
    eventually(lambda: _order(board, "backlog"), ["C", "A"], page=board.page)
    assert _shown_cards(board, "in_progress") == 0
    assert _shown_cards(board, "backlog") == 0


def test_row_6_a_collapsed_lane_to_an_expanded_lane_becomes_a_card_there(board: Board) -> None:
    _fill(board)
    board.open()
    _collapse(board, "backlog")
    board.drag(_icon(board, "B"), board.card("Elsewhere"), edge="top")
    board.expect_titles("in_progress", ["B", "Elsewhere"])
    board.expect_titles("backlog", ["C", "A"])
    expect(board.lane("in_progress").locator(".task-card:visible .task-card__title")).to_have_text(
        ["B", "Elsewhere"]
    )
    eventually(lambda: _order(board, "backlog"), ["C", "A"], page=board.page)
    assert board.page.locator(ICONS).count() == 2, "only the icons of the collapsed lane are left"


# ── the shape of the ghost and of the gap while dragging ────────────────────────────────────────


def test_the_ghost_changes_its_size_at_the_border_of_a_collapsed_lane_and_back(
    board: Board,
) -> None:
    _fill(board)
    board.open()
    _collapse(board, "in_progress")
    page, mouse = board.page, board.page.mouse
    card = board.card("B")
    card_box = card.bounding_box()
    icon_box = _icon(board, "Elsewhere").bounding_box()
    assert card_box is not None and icon_box is not None
    mouse.move(card_box["x"] + card_box["width"] / 2, card_box["y"] + card_box["height"] / 2)
    mouse.down()

    over_expanded = board.card("C").bounding_box()
    assert over_expanded is not None
    mouse.move(over_expanded["x"] + 40, over_expanded["y"] + 10, steps=6)
    page.wait_for_function("() => document.querySelector('.task-card--ghost')")
    first = _ghost_size(board)
    assert abs(first["w"] - card_box["width"]) < 2, "over its own, expanded lane it is a full card"

    mouse.move(
        icon_box["x"] + icon_box["width"] / 2, icon_box["y"] + icon_box["height"] / 2, steps=12
    )
    page.wait_for_function(
        "(w) => { const e = document.querySelector('.task-card--ghost'); return !!e && e.getBoundingClientRect().width < w / 2; }",
        arg=card_box["width"],
    )
    small = _ghost_size(board)
    # over a collapsed lane the ghost is the clone of the card's icon, the size of the strip's entry (ADR-115 addendum 2); the tilt of the ghost
    # (1.2 degrees) makes its bounding box a pixel or two larger. Not "half a card": a card is as high as its content, 46 px without a pin
    # (since the bin is drawn only under the pointer, ADR-149 addendum 1), 54 px with the bin's button at rest, so the icon's 25 px is no fixed share of it
    assert abs(small["w"] - icon_box["width"]) < 3 and abs(small["h"] - icon_box["height"]) < 3
    assert small["w"] < card_box["width"] and small["h"] < card_box["height"]
    # the gap in the collapsed lane has the lane's shape: the dragged card's icon, as faded as the placeholder of a card
    expect(
        board.lane("in_progress").locator("[data-lane-strip] .task-card--placeholder")
    ).to_have_count(1)
    assert _shown_cards(board, "in_progress") == 0

    mouse.move(
        over_expanded["x"] + 40, over_expanded["y"] + 10, steps=12
    )  # and back over an expanded lane
    page.wait_for_function(
        "(w) => { const e = document.querySelector('.task-card--ghost'); return !!e && Math.abs(e.getBoundingClientRect().width - w) < 2; }",
        arg=card_box["width"],
    )
    assert abs(_ghost_size(board)["h"] - first["h"]) < 2
    expect(board.lane("in_progress").locator(".task-card--placeholder")).to_have_count(0)
    expect(page.locator("[data-lane-strip] .task-card--placeholder")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(page.locator(".task-card--ghost")).to_have_count(0)
    board.expect_titles("backlog", ["C", "B", "A"])


def test_the_ghost_of_an_icon_becomes_a_card_over_an_expanded_lane_and_back(board: Board) -> None:
    _fill(board)
    board.open()
    _collapse(board, "backlog")
    page, mouse = board.page, board.page.mouse
    icon_box = _icon(board, "B").bounding_box()
    card_box = board.card("Elsewhere").bounding_box()
    assert icon_box is not None and card_box is not None
    mouse.move(icon_box["x"] + icon_box["width"] / 2, icon_box["y"] + icon_box["height"] / 2)
    mouse.down()
    mouse.move(icon_box["x"] + icon_box["width"] / 2, icon_box["y"] + 30, steps=4)
    page.wait_for_function("() => document.querySelector('.task-card--ghost')")
    start = _ghost_size(board)
    assert abs(start["w"] - icon_box["width"]) < 2, "over its own, collapsed lane it is an icon"

    mouse.move(card_box["x"] + card_box["width"] / 2, card_box["y"] + 10, steps=12)
    page.wait_for_function(
        "(w) => { const e = document.querySelector('.task-card--ghost'); return !!e && Math.abs(e.getBoundingClientRect().width - w) < 2; }",
        arg=card_box["width"],
    )
    assert _ghost_size(board)["h"] > start["h"] * 2
    # the gap in the expanded lane is a card, drawn at the place the drop would take
    expect(board.lane("in_progress").locator(".task-card--placeholder")).to_have_count(1)
    expect(board.lane("in_progress").locator(".task-card:visible")).to_have_count(2)

    mouse.move(icon_box["x"] + icon_box["width"] / 2, icon_box["y"] + 30, steps=12)
    page.wait_for_function(
        "(w) => { const e = document.querySelector('.task-card--ghost'); return !!e && Math.abs(e.getBoundingClientRect().width - w) < 2; }",
        arg=icon_box["width"],
    )
    page.keyboard.press("Escape")
    expect(page.locator(".task-card--ghost")).to_have_count(0)
    board.expect_titles("backlog", ["C", "B", "A"])


def _transition_seconds(board: Board) -> float:
    """The longest transition of the ghost's OPACITY (the cross-fade of the two shapes), in seconds; -1 when opacity does not change gradually."""
    return float(
        board.page.evaluate(
            """() => {
              const style = getComputedStyle(document.querySelector('.task-card--ghost'));
              const props = style.transitionProperty.split(',').map((s) => s.trim());
              const times = style.transitionDuration.split(',').map(parseFloat);
              const fades = times.filter((_, i) => props[i] === 'opacity' || props[i] === 'all');
              return fades.length ? Math.max(...fades) : -1;
            }"""
        )
    )


def test_the_change_of_shape_has_a_short_transition_and_none_for_reduced_motion(
    board: Board,
) -> None:
    _fill(board)
    board.open()
    page = board.page
    card_box = board.card("B").bounding_box()
    assert card_box is not None
    page.mouse.move(card_box["x"] + 30, card_box["y"] + 10)
    page.mouse.down()
    page.mouse.move(card_box["x"] + 30, card_box["y"] + 40, steps=4)
    page.wait_for_function("() => document.querySelector('.task-card--ghost')")
    assert 0 < _transition_seconds(board) <= 0.3, "a short transition, not a jump"
    page.mouse.up()
    board.expect_titles("backlog", ["C", "B", "A"])

    page.emulate_media(reduced_motion="reduce")
    page.mouse.move(card_box["x"] + 30, card_box["y"] + 10)
    page.mouse.down()
    page.mouse.move(card_box["x"] + 30, card_box["y"] + 40, steps=4)
    page.wait_for_function("() => document.querySelector('.task-card--ghost')")
    # the global rule for reduced motion shortens every transition to a hair (1e-05s): nothing is seen
    assert 0 <= _transition_seconds(board) < 0.001, "with reduced motion the shape only switches"
    page.mouse.up()


# ── the rules are the same in a move that changes the shape ─────────────────────────────────────


def _sort_by_title(board: Board) -> None:
    board.api.put(
        "/api/board/sort",
        json={
            "default": {"mode": "rule", "criteria": [{"key": "title", "direction": "asc"}]},
            "lanes": [],
        },
    ).raise_for_status()


def test_a_sort_rule_places_a_card_dropped_on_a_collapsed_lane(board: Board) -> None:
    board.create("C", "backlog")
    board.create("A", "backlog")
    board.create("B", "in_progress")
    _sort_by_title(board)
    board.open()
    _collapse(board, "backlog")
    eventually(lambda: _order(board, "backlog"), ["A", "C"], page=board.page)
    # the pointer says last, the rule says between (the rule orders what is drawn; it does not change the stored order)
    board.drag(board.card("B"), _icon(board, "C"), edge="bottom")
    board.expect_field("B", "status", "backlog")
    eventually(lambda: _order(board, "backlog"), ["A", "B", "C"], page=board.page)


def test_a_sort_rule_places_an_icon_dropped_on_an_expanded_lane(board: Board) -> None:
    board.create("C", "in_progress")
    board.create("A", "in_progress")
    board.create("B", "backlog")
    _sort_by_title(board)
    board.open()
    _collapse(board, "backlog")
    board.drag(_icon(board, "B"), board.card("C"), edge="bottom")
    board.expect_field("B", "status", "in_progress")
    expect(board.lane("in_progress").locator(".task-card__title")).to_have_text(["A", "B", "C"])


def test_a_card_that_is_not_pinned_lands_below_the_pins_of_a_collapsed_lane(board: Board) -> None:
    for title in ("D", "C", "B", "A"):
        board.create(title, "backlog")
    board.create("X", "in_progress")
    for title in ("A", "B"):
        board.patch(board.stored()[title], pinned=True)
    board.open()
    _collapse(board, "backlog")
    eventually(lambda: _order(board, "backlog"), ["A", "B", "C", "D"], page=board.page)
    board.drag(board.card("X"), _icon(board, "A"), edge="top")
    board.expect_titles("backlog", ["A", "B", "X", "C", "D"])
    eventually(lambda: _order(board, "backlog"), ["A", "B", "X", "C", "D"], page=board.page)


def test_a_pinned_icon_joins_the_pinned_cards_of_an_expanded_lane(board: Board) -> None:
    board.create("P", "backlog")
    board.create("U", "in_progress")
    board.create("Q", "in_progress")  # Q on top, then U
    board.patch(board.stored()["P"], pinned=True)
    board.patch(board.stored()["Q"], pinned=True)
    board.open()
    _collapse(board, "backlog")
    board.drag(_icon(board, "P"), board.card("U"), edge="top")
    board.expect_titles("in_progress", ["Q", "P", "U"])
    expect(board.lane("in_progress").locator(".task-card__title")).to_have_text(["Q", "P", "U"])


def _fail_moves(board: Board) -> None:
    board.page.route(
        "**/api/tasks/*",
        lambda route: (
            route.fulfill(status=500, body="{}")
            if route.request.method == "PATCH"
            else route.continue_()
        ),
    )


def test_a_failed_save_puts_a_card_back_when_it_was_dropped_on_a_collapsed_lane(
    board: Board,
) -> None:
    _fill(board)
    board.open()
    _collapse(board, "in_progress")
    _fail_moves(board)
    board.drag(board.card("B"), _icon(board, "Elsewhere"), edge="top")
    expect(board.page.locator("[data-alert]")).to_contain_text(
        'Could not move "B". Please try again.'
    )
    expect(board.lane("backlog").locator(".task-card__title")).to_have_text(["C", "B", "A"])
    eventually(lambda: _order(board, "in_progress"), ["Elsewhere"], page=board.page)
    assert board.stored_titles("backlog") == ["C", "B", "A"]


def test_a_failed_save_puts_an_icon_back_when_it_was_dropped_on_an_expanded_lane(
    board: Board,
) -> None:
    _fill(board)
    board.open()
    _collapse(board, "backlog")
    _fail_moves(board)
    board.drag(_icon(board, "B"), board.card("Elsewhere"), edge="top")
    expect(board.page.locator("[data-alert]")).to_contain_text(
        'Could not move "B". Please try again.'
    )
    eventually(lambda: _order(board, "backlog"), ["C", "B", "A"], page=board.page)
    expect(board.lane("in_progress").locator(".task-card:visible")).to_have_count(1)
    assert board.stored_titles("backlog") == ["C", "B", "A"]


def test_a_click_opens_the_card_and_a_drag_across_shapes_does_not(board: Board) -> None:
    _fill(board)
    board.open()
    _collapse(board, "in_progress")
    dialog = board.page.locator("#create-task-modal")
    board.drag(board.card("B"), _icon(board, "Elsewhere"), edge="top")
    board.expect_titles("in_progress", ["B", "Elsewhere"])
    board.page.wait_for_timeout(300)
    expect(dialog).to_be_hidden()
    _icon(board, "B").click()
    expect(dialog).to_be_visible()
    expect(dialog).to_contain_text("B")
