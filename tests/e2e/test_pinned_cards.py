"""Pinned cards in the browser (ADR-108): pinned from the artifact dialog and unpinned from the card's own pin, always on top (under a sorting rule and in a
manual lane), what a drag may do around the pinned block (no gap inside it, below the last pin, a pinned card stays in the block or follows to another lane),
and the sorting of one lane edited in the lane's own settings, in step with the board's settings."""

from __future__ import annotations

from playwright.sync_api import Locator, Page, expect

from tests.e2e.helpers import Board, eventually


def _titles(board: Board, lane: str = "backlog") -> list[str]:
    return board.titles(lane)


def _pin(board: Board, title: str) -> None:
    """Pin from the artifact dialog's rail, as the user does."""
    dialog = board.open_card(title)
    dialog.root.locator('[data-card-action="pin"]').click()
    expect(dialog.root.locator('[data-card-action="pin"] .nav-link__label')).to_have_text(
        "Unpin card"
    )
    board.page.keyboard.press("Escape")
    expect(dialog.root).to_be_hidden()


def _placeholder_index(board: Board, lane: str = "backlog") -> int:
    """The place of the dragged card (the faded placeholder) among the cards of the lane."""
    cards = board.lane(lane).locator(".task-card")
    return int(
        cards.evaluate_all(
            "els => els.findIndex((e) => e.classList.contains('task-card--placeholder'))"
        )
    )


def test_a_card_is_pinned_from_its_dialog_and_unpinned_from_its_pin(board: Board) -> None:
    for title in ("Three", "Two", "One"):
        board.create(title, "backlog")
    board.open()
    assert _titles(board) == ["One", "Two", "Three"]

    dialog = board.open_card("Three")
    expect(dialog.root.locator('[data-card-action="pin"] .nav-link__label')).to_have_text(
        "Pin card"
    )
    # the entry stands in the rail's actions, before Archive
    labels = dialog.root.locator("[data-card-action] .nav-link__label").all_inner_texts()
    assert labels.index("Pin card") < labels.index("Archive")
    dialog.root.locator('[data-card-action="pin"]').click()
    expect(dialog.root.locator('[data-card-action="pin"] .nav-link__label')).to_have_text(
        "Unpin card"
    )
    board.page.keyboard.press("Escape")
    eventually(lambda: _titles(board), ["Three", "One", "Two"])
    eventually(lambda: board.stored()["Three"]["pinned"], True)
    pin = board.card("Three").locator("[data-pin-task]")
    expect(pin).to_be_visible()
    expect(pin).to_have_attribute("title", "Unpin")
    expect(board.card("One").locator("[data-pin-task]")).to_be_hidden()

    pin.click()  # the pin on the card unpins it, without opening the card
    expect(board.card("Three").locator("[data-pin-task]")).to_be_hidden()
    eventually(lambda: board.stored()["Three"]["pinned"], False)
    eventually(lambda: _titles(board), ["Three", "One", "Two"])  # the top of the unpinned part
    expect(board.page.locator("#create-task-modal")).to_be_hidden()


def test_the_dialog_shows_that_a_card_is_pinned_on_the_rail_and_in_the_header_and_changes_at_once(
    board: Board,
) -> None:
    """Card #209, defect 4: the pin entry looked the same pinned or not, and the header said nothing."""
    board.create("Only", "backlog")
    board.open()
    dialog = board.open_card("Only")
    pin = dialog.root.locator('[data-card-action="pin"]')
    mark = dialog.root.locator("[data-modal-pin]")
    number = dialog.root.locator("[data-modal-number]")
    close = dialog.root.locator("[data-modal-tools] [data-modal-close]")
    other = dialog.root.locator('[data-card-field="lane"]')

    def frame(locator: Locator) -> str:
        return str(locator.evaluate("el => getComputedStyle(el).boxShadow"))

    def look(locator: Locator) -> tuple[str, str]:
        """The computed background of the entry and the colour of its icon."""
        return (
            str(locator.evaluate("el => getComputedStyle(el).backgroundColor")),
            str(locator.locator(".icon").first.evaluate("el => getComputedStyle(el).color")),
        )

    expect(pin).to_have_attribute("aria-pressed", "false")
    expect(mark).to_be_hidden()
    unpinned_frame = frame(pin)
    unpinned_look = look(pin)
    assert look(other) == unpinned_look, "an entry that is off looks like any other entry"
    assert (
        frame(other) == unpinned_frame == "none"
    )  # an entry that is off looks like any other entry
    pin.click()  # no reload: the same open dialog changes
    expect(pin).to_have_attribute("aria-pressed", "true")
    expect(pin.locator(".nav-link__label")).to_have_text("Unpin card")
    assert frame(pin) != "none", "a pinned card's entry is framed"
    board.page.mouse.move(0, 0)  # not hovered: the hover look is no part of the comparison
    # the colours move over a short transition: wait until each one has left its unpinned value, then compare
    eventually(lambda: look(pin)[0] != unpinned_look[0], True)
    eventually(lambda: look(pin)[1] != unpinned_look[1], True)
    pinned_look = look(pin)
    assert pinned_look[0] != unpinned_look[0], "a pinned card's entry has another background"
    assert pinned_look[1] != unpinned_look[1], "a pinned card's entry has another icon colour"
    expect(mark).to_be_visible()
    boxes = [b.bounding_box() for b in (number, mark, close)]
    assert all(boxes)
    number_box, mark_box, close_box = boxes
    assert number_box and mark_box and close_box
    assert number_box["x"] + number_box["width"] <= mark_box["x"] + 1, (
        "the pin is right of the number"
    )
    assert mark_box["x"] + mark_box["width"] <= close_box["x"] + 1, "and left of the close button"
    pin.click()
    expect(pin).to_have_attribute("aria-pressed", "false")
    expect(mark).to_be_hidden()
    assert frame(pin) == unpinned_frame
    board.page.mouse.move(0, 0)
    # back to the look of an entry that is off (after the transition)
    eventually(lambda: look(pin), unpinned_look)


def test_a_pinned_card_stays_on_top_under_a_rule_and_in_a_manual_lane(board: Board) -> None:
    for title in ("Charlie", "Alpha", "Bravo"):
        board.create(title, "backlog")
    board.open()
    _pin(board, "Charlie")
    eventually(
        lambda: _titles(board), ["Charlie", "Bravo", "Alpha"], 5
    )  # manual: the pin, then the positions

    board.api.put(
        "/api/board/sort",
        json={
            "default": {"mode": "rule", "criteria": [{"key": "title", "direction": "asc"}]},
            "lanes": [],
        },
    ).raise_for_status()
    eventually(
        lambda: _titles(board), ["Charlie", "Alpha", "Bravo"]
    )  # the rule orders the rest, never the pin
    board.api.put(
        "/api/board/sort",
        json={
            "default": {"mode": "rule", "criteria": [{"key": "title", "direction": "desc"}]},
            "lanes": [],
        },
    ).raise_for_status()
    eventually(lambda: _titles(board), ["Charlie", "Bravo", "Alpha"])
    board.page.reload()
    expect(board.lane("backlog").locator(".task-card")).to_have_count(3)
    assert _titles(board) == ["Charlie", "Bravo", "Alpha"], "the same after a reload"


def test_an_unpinned_card_over_the_pinned_block_opens_no_gap_in_it_and_lands_below_the_last_pin(
    board: Board,
) -> None:
    for title in ("D", "C", "B", "A"):  # the lane reads A, B, C, D
        board.create(title, "backlog")
    for title in ("A", "B"):
        board.patch(board.stored()[title], pinned=True)
    board.open()
    eventually(lambda: _titles(board), ["A", "B", "C", "D"])
    cards = board.lane("backlog").locator(".task-card")

    # drag D over the first pin: the place that opens is the first unpinned one (below the pins), never inside the block
    board.drag(board.card("D"), board.card("A"), edge="top", release=False)
    assert _placeholder_index(board) == 2, "no gap among the pinned cards"
    assert cards.nth(0).locator(".task-card__title").inner_text() == "A"
    assert cards.nth(1).locator(".task-card__title").inner_text() == "B"
    board.page.mouse.move(*_centre(board.card("B")), steps=4)  # over the second pin
    assert _placeholder_index(board) == 2
    board.page.mouse.up()
    eventually(lambda: board.stored_titles("backlog"), ["A", "B", "D", "C"])
    eventually(lambda: _titles(board), ["A", "B", "D", "C"])
    assert board.stored()["D"]["pinned"] is False


def test_a_pinned_card_is_ordered_among_the_pins_and_cannot_be_dropped_among_the_others(
    board: Board,
) -> None:
    for title in ("D", "C", "B", "A"):
        board.create(title, "backlog")
    for title in ("A", "B"):
        board.patch(board.stored()[title], pinned=True)
    board.open()
    eventually(lambda: _titles(board), ["A", "B", "C", "D"])

    board.drag(board.card("B"), board.card("A"), edge="top")  # inside the pinned block: allowed
    eventually(lambda: board.stored_titles("backlog"), ["B", "A", "C", "D"])
    eventually(lambda: _titles(board), ["B", "A", "C", "D"])

    board.drag(
        board.card("B"), board.card("D"), edge="bottom"
    )  # among the unpinned ones: refused, the card goes back
    eventually(lambda: _titles(board), ["B", "A", "C", "D"])
    expect(board.page.get_by_text("A pinned card stays among the pinned cards")).to_be_visible()
    assert board.stored_titles("backlog") == ["B", "A", "C", "D"]
    assert board.stored()["B"]["pinned"] is True


def test_a_pinned_card_dragged_into_another_lane_stays_pinned_at_the_end_of_its_pins(
    board: Board,
) -> None:
    board.create("Pinned here", "in_progress")
    board.create("Free there", "in_progress")
    board.create("Traveller", "backlog")
    board.patch(board.stored()["Pinned here"], pinned=True)
    board.patch(board.stored()["Traveller"], pinned=True)
    board.open()
    eventually(lambda: board.titles("in_progress"), ["Pinned here", "Free there"])

    board.drag(
        board.card("Traveller"), board.card("Free there"), edge="bottom"
    )  # dropped below the unpinned card
    eventually(
        lambda: board.stored_titles("in_progress"), ["Pinned here", "Traveller", "Free there"]
    )
    eventually(lambda: board.titles("in_progress"), ["Pinned here", "Traveller", "Free there"])
    assert board.stored()["Traveller"]["pinned"] is True
    expect(board.card("Traveller").locator("[data-pin-task]")).to_be_visible()


def test_the_new_sorting_criteria_are_offered(board: Board) -> None:
    board.create("Any", "backlog")
    board.open()
    board.page.locator("[data-board-menu]").click()
    board.page.get_by_role("menuitem", name="Settings").click()
    dialog = board.page.locator("#card-rules-modal")
    dialog.get_by_role("tab", name="Sorting").click()
    dialog.locator('[data-sort-item="board"]').click()
    dialog.locator("[data-sort-mode]").select_option("rule")
    dialog.locator("[data-sort-add]").click()
    menu = dialog.locator(".menu:not([hidden])")
    for name in ("Waiting for you", "Running now", "Last activity"):
        expect(menu.get_by_role("menuitem", name=name)).to_be_visible()
    board.page.keyboard.press("Escape")
    board.page.keyboard.press("Escape")


def _centre(locator: Locator) -> tuple[float, float]:
    box = locator.bounding_box()
    assert box is not None
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


# ── the sorting of one lane, in the lane's own settings ───────────────────────


def _lane_sorting(page: Page, board: Board, lane: str) -> Locator:
    board.lane(lane).locator("[data-lane-menu]").click()
    page.get_by_role("menuitem", name="Settings").click()
    dialog = page.locator("#card-rules-modal")
    expect(dialog).to_be_visible()
    dialog.get_by_role("tab", name="Sorting").click()
    return dialog


def test_the_order_of_a_lane_is_edited_in_its_own_settings_and_in_the_boards_in_step(
    board: Board,
) -> None:
    for title in ("Charlie", "Alpha", "Bravo"):
        board.create(title, "backlog")
    board.open()

    dialog = _lane_sorting(board.page, board, "backlog")
    expect(dialog.get_by_role("tab", name="Rules")).to_be_visible()
    expect(dialog.get_by_role("tab", name="Labels")).to_be_hidden()  # only the lane's own areas
    expect(dialog.locator("[data-lane-sorting] .field__help").last).to_contain_text(
        "takes the board's default: Manual order"
    )
    dialog.locator("[data-lane-sorting] [data-sort-mode]").select_option("rule")
    expect(dialog.locator("[data-lane-sorting] .so-row")).to_have_count(1)
    dialog.locator("[data-lane-sorting] [data-sort-add]").click()
    dialog.locator(".menu:not([hidden])").get_by_role("menuitem", name="Created").click()
    expect(dialog.locator("[data-lane-sorting] .so-row")).to_have_count(2)
    eventually(lambda: board.api.get("/api/board/sort").json()["lanes"][0]["mode"], "rule")
    board.page.keyboard.press("Escape")
    eventually(
        lambda: _titles(board), ["Alpha", "Bravo", "Charlie"]
    )  # the lane orders by title at once

    # the board's settings show what the lane's settings saved ...
    board.page.locator("[data-board-menu]").click()
    board.page.get_by_role("menuitem", name="Settings").click()
    settings = board.page.locator("#card-rules-modal")
    settings.get_by_role("tab", name="Sorting").click()
    settings.locator("[data-sort-item]").filter(has_text="Backlog").click()
    expect(settings.locator("[data-sort-mode]")).to_have_value("rule")
    expect(settings.locator('.so-row[data-criterion="title"]')).to_be_visible()
    expect(settings.locator('.so-row[data-criterion="created"]')).to_be_visible()
    # ... and a change there shows in the lane's settings
    settings.locator("[data-sort-mode]").select_option("manual")
    eventually(lambda: board.api.get("/api/board/sort").json()["lanes"][0]["mode"], "manual")
    board.page.keyboard.press("Escape")
    expect(board.lane("backlog").locator("[data-lane-sort]")).to_be_hidden()
    dialog = _lane_sorting(board.page, board, "backlog")
    expect(dialog.locator("[data-lane-sorting] [data-sort-mode]")).to_have_value("manual")
