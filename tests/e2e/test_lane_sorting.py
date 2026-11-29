"""The sort rules of the lanes in the browser (ADR-107): the Sorting area of the board's settings, the lane that orders its cards by the rule at once and
live, the mark with the rule in words, and what a drag may do in a sorted lane (inside it nothing, into it the rule decides)."""

from __future__ import annotations

from playwright.sync_api import Locator, Page, expect

from tests.e2e.helpers import Board, eventually


def _sorting(page: Page) -> Locator:
    page.locator("[data-board-menu]").click()
    page.get_by_role("menuitem", name="Settings").click()
    dialog = page.locator("#card-rules-modal")
    expect(dialog).to_be_visible()
    dialog.get_by_role("tab", name="Sorting").click()
    return dialog


def test_a_rule_orders_a_lane_live_and_a_drag_inside_it_is_refused(board: Board) -> None:
    for title in ("Charlie", "Alpha", "Bravo"):
        board.create(title, "backlog")
    board.create("Elsewhere", "in_progress")
    board.open()
    # manual: the newest on top (read once the board has drawn its cards; an immediate read could see the lane empty)
    expect(board.lane("backlog").locator(".task-card__title")).to_have_text(
        ["Bravo", "Alpha", "Charlie"]
    )

    dialog = _sorting(board.page)
    dialog.locator('[data-sort-item="board"]').click()
    dialog.locator("[data-sort-mode]").select_option("rule")  # starts with the title, ascending
    expect(dialog.locator(".so-row")).to_have_count(1)
    eventually(
        lambda: board.api.get("/api/board/sort").json()["default"],
        {"mode": "rule", "criteria": [{"key": "title", "direction": "asc"}]},
    )
    dialog.locator("[data-sort-direction]").click()  # descending
    board.page.keyboard.press("Escape")

    eventually(lambda: board.titles("backlog"), ["Charlie", "Bravo", "Alpha"])
    expect(board.lane("backlog").locator("[data-lane-sort]")).to_have_attribute(
        "title", "Sorted by: Title (descending) · Open sorting"
    )

    # live: a card made later takes its place by the rule, without a reload
    board.create("Delta", "backlog")
    eventually(lambda: board.titles("backlog"), ["Delta", "Charlie", "Bravo", "Alpha"])

    # a drag inside the sorted lane puts the card back and says why
    board.drag(board.card("Alpha"), board.card("Delta"), edge="top")
    eventually(lambda: board.titles("backlog"), ["Delta", "Charlie", "Bravo", "Alpha"])
    expect(board.page.get_by_text("This lane is sorted by a rule")).to_be_visible()

    # a drag into it: the rule decides where it stands, not the pointer
    board.drag(board.card("Elsewhere"), board.card("Alpha"), edge="bottom")
    eventually(lambda: board.titles("backlog"), ["Elsewhere", "Delta", "Charlie", "Bravo", "Alpha"])


def test_manual_order_gives_the_drag_back_and_a_lane_can_have_its_own_rule(board: Board) -> None:
    for title in ("One", "Two", "Three"):
        board.create(title, "backlog")
    board.api.put(
        "/api/board/sort",
        json={
            "default": {"mode": "rule", "criteria": [{"key": "number", "direction": "asc"}]},
            "lanes": [],
        },
    ).raise_for_status()
    board.open()
    # the board default applies (read once the board has drawn its cards)
    expect(board.lane("backlog").locator(".task-card__title")).to_have_text(["One", "Two", "Three"])

    dialog = _sorting(board.page)
    dialog.locator("[data-sort-item]").filter(has_text="Backlog").click()
    dialog.locator("[data-sort-mode]").select_option("manual")
    board.page.keyboard.press("Escape")
    expect(board.lane("backlog").locator("[data-lane-sort]")).to_be_hidden()
    eventually(lambda: board.titles("backlog"), ["Three", "Two", "One"])

    board.drag(board.card("One"), board.card("Three"), edge="top")
    eventually(lambda: board.titles("backlog"), ["One", "Three", "Two"])
    eventually(lambda: board.stored_titles("backlog"), ["One", "Three", "Two"])


def test_add_criterion_opens_its_menu_inside_the_settings_dialog_and_adds_the_row(
    board: Board,
) -> None:
    """The menu of "Add criterion" lives in the modal dialog; its entries have no icon, which once made the menu fail to open at all."""
    board.create("Only", "backlog")
    board.open()
    dialog = _sorting(board.page)
    for item in (
        dialog.locator('[data-sort-item="board"]'),
        dialog.locator("[data-sort-item]").filter(has_text="Backlog"),
    ):
        item.click()
        dialog.locator("[data-sort-mode]").select_option("rule")
        expect(dialog.locator(".so-row")).to_have_count(1)  # the title, started by the mode
        dialog.locator("[data-sort-add]").click()
        menu = dialog.locator(".menu:not([hidden])")
        expect(menu).to_be_visible()
        expect(menu.get_by_role("menuitem", name="Created")).to_be_visible()
        menu.get_by_role("menuitem", name="Created").click()
        expect(dialog.locator(".so-row")).to_have_count(2)
        expect(dialog.locator('.so-row[data-criterion="created"]')).to_be_visible()


def test_phase_is_a_criterion_with_a_custom_order_of_its_three_values(board: Board) -> None:
    """The criterion Phase (the owner's release of 2026-11-28, ADR-107 addendum 3) is offered like the status, and its order lists backlog, in
    progress and done to arrange."""
    board.create("Only", "backlog")
    board.open()
    dialog = _sorting(board.page)
    dialog.locator('[data-sort-item="board"]').click()
    dialog.locator("[data-sort-mode]").select_option("rule")
    dialog.locator("[data-sort-add]").click()
    dialog.locator(".menu:not([hidden])").get_by_role("menuitem", name="Phase").click()
    row = dialog.locator('.so-row[data-criterion="phase"]')
    expect(row).to_be_visible()
    row.get_by_role("button", name="Order").click()
    values = dialog.locator('[data-sort-order="phase"] [data-value-id]')
    expect(values).to_have_count(3)
    assert [v.get_attribute("data-value-id") for v in values.all()] == [
        "backlog",
        "in_progress",
        "done",
    ]
    stored = board.api.get("/api/board/sort").json()["default"]["criteria"]
    assert any(c["key"] == "phase" for c in stored)


def _sort_every_lane_by_title(board: Board) -> None:
    board.api.put(
        "/api/board/sort",
        json={
            "default": {"mode": "rule", "criteria": [{"key": "title", "direction": "asc"}]},
            "lanes": [],
        },
    ).raise_for_status()


def _is_on_the_sorting_of(dialog: Locator, lane: str) -> None:
    expect(dialog).to_be_visible()
    expect(dialog.locator("#card-rules-modal-title")).to_contain_text("Lane settings")
    expect(dialog.locator("[data-modal-chip]")).to_have_text(lane)  # the lane's name chip
    expect(dialog.get_by_role("tab", name="Sorting")).to_have_attribute("aria-selected", "true")
    expect(dialog.get_by_role("tab", name="Rules")).to_have_attribute("aria-selected", "false")
    expect(
        dialog.locator("[data-lane-sorting]")
    ).to_be_visible()  # that lane's editor, not the rules


def test_the_mark_of_a_sorted_lane_opens_that_lanes_sorting_directly(board: Board) -> None:
    board.create("Alpha", "backlog")
    board.create("Beta", "in_progress")
    _sort_every_lane_by_title(board)
    board.open()
    first = board.lane("backlog").locator("[data-lane-sort]")
    second = board.lane("in_progress").locator("[data-lane-sort]")
    expect(first).to_be_visible()
    expect(first).to_have_attribute("aria-label", "Sorted by: Title · Open sorting")

    first.click()
    dialog = board.page.locator("#card-rules-modal")
    _is_on_the_sorting_of(dialog, "Backlog")
    board.page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    expect(first).to_be_focused()  # the dialog gives the focus back to its opener

    second.click()  # the mark of the other lane opens the other lane, not the first one
    _is_on_the_sorting_of(dialog, "In Progress")
    board.page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()


def test_the_mark_opens_the_sorting_by_the_keyboard_and_does_not_open_the_lane_menu(
    board: Board,
) -> None:
    board.create("Alpha", "backlog")
    _sort_every_lane_by_title(board)
    board.open()
    mark = board.lane("backlog").locator("[data-lane-sort]")
    mark.focus()
    board.page.keyboard.press("Enter")
    dialog = board.page.locator("#card-rules-modal")
    _is_on_the_sorting_of(dialog, "Backlog")
    expect(board.page.locator(".menu:not([hidden])")).to_have_count(0)
    board.page.keyboard.press("Escape")
    expect(mark).to_be_focused()
    board.page.keyboard.press("Space")
    _is_on_the_sorting_of(dialog, "Backlog")


_LOOK = [
    "width", "height", "paddingTop", "paddingRight", "paddingBottom", "paddingLeft", "borderTopWidth",
    "borderTopColor", "borderRadius", "backgroundColor", "boxShadow", "color", "flexShrink",
    "outlineStyle", "outlineWidth", "outlineOffset", "outlineColor",
]  # fmt: skip
_READ = "(el, props) => { const s = getComputedStyle(el); return Object.fromEntries(props.map((p) => [p, s[p]])); }"


def _look_in(board: Board, button: Locator, state: str) -> dict[str, str]:
    """The computed look of a button while it is idle, hovered or focused by the keyboard."""
    board.page.mouse.move(0, 0)
    button.blur()
    if state == "hover":
        button.hover()
    if (
        state == "focus"
    ):  # Tab brings it in by the keyboard, so the focus ring of :focus-visible shows
        button.focus()
        board.page.keyboard.press("Shift+Tab")
        board.page.keyboard.press("Tab")
    return button.evaluate(_READ, _LOOK)  # type: ignore[no-any-return]


def test_the_mark_of_a_sorted_lane_is_the_same_button_as_the_add_button(board: Board) -> None:
    """The owner asked for one button: the mark that opens the sorting has the size, padding, radius, colours and focus ring of
    the '+' of the same header, idle, hovered and focused. (It was a bordered, filled icon button of 24 px against 32 px.)"""
    board.create("Alpha", "backlog")
    _sort_every_lane_by_title(board)
    board.open()
    board.page.add_style_tag(
        content="*, *::before, *::after { transition: none !important; }"
    )  # a measure, not a motion
    lane = board.lane("backlog")
    mark, add = lane.locator("[data-lane-sort]"), lane.locator("[data-create-task]")
    expect(mark).to_be_visible()
    for state in ("idle", "hover", "focus"):
        assert _look_in(board, mark, state) == _look_in(board, add, state), (
            f"{state}: the mark differs from the add button"
        )
