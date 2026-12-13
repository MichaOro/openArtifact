"""The icon row in the corner of a board card (ADR-149 addendum 1): watch, pin and the bin on one line, in the owner's order (at rest the pin is the
right-most, with the mouse over the card the bin comes at the right end and the others move one place to the left), the text beside the row does not
move when the bin appears, the watch icon of a watched card with its popover of the types and Stop watching, and the icon that follows the card
dialog's watch window at once."""

from __future__ import annotations

from playwright.sync_api import FloatRect, Locator, expect

from tests.e2e.helpers import Board, centre, eventually

WATCH = "[data-watch-task]"
PIN = "[data-pin-task]"
BIN = "[data-delete-task]"
POPOVER = "[data-watch-popover]"


def _watch(board: Board, task: dict, *types: str) -> None:  # type: ignore[type-arg]
    board.api.put(f"/api/tasks/{task['id']}/watch", json={"types": list(types)}).raise_for_status()


def _watching(board: Board, task: dict) -> dict:  # type: ignore[type-arg]
    return board.api.get(f"/api/tasks/{task['id']}/watch").json()  # type: ignore[no-any-return]


def _rest(board: Board) -> None:
    """The mouse away from every card: the cards are at rest."""
    board.page.mouse.move(1, 1)


def _box(locator: Locator) -> FloatRect:
    box = locator.bounding_box()
    assert box is not None
    return box


def test_watch_pin_and_bin_stand_on_one_line_and_the_bin_comes_only_with_the_mouse_at_the_right_end(
    board: Board,
) -> None:
    task = board.create("Queue", pinned=True)
    _watch(board, task, "lane")
    board.open()
    _rest(board)
    card = board.card("Queue")
    watch, pin, trash = card.locator(WATCH), card.locator(PIN), card.locator(BIN)
    expect(
        watch
    ).to_be_visible()  # the list of the board says the card is watched: no request per card
    expect(pin).to_be_visible()
    expect(trash).to_be_hidden()
    (wx, wy), (px, py) = centre(watch), centre(pin)
    assert abs(wy - py) < 1, (wy, py)
    assert wx < px, "watch left of the pin"
    pin_at_rest = _box(pin)
    title_at_rest = _box(card.locator(".task-card__title"))

    card.locator(".task-card__title").hover()
    expect(trash).to_be_visible()
    (wx2, wy2), (px2, py2), (bx, by) = centre(watch), centre(pin), centre(trash)
    assert max(wy2, py2, by) - min(wy2, py2, by) < 1, (
        wy2,
        py2,
        by,
    )  # the old pin sat higher than the bin
    assert wx2 < px2 < bx, "watch, pin, bin: the bin is the right-most"
    assert (
        abs((pin_at_rest["x"] + pin_at_rest["width"]) - (_box(trash)["x"] + _box(trash)["width"]))
        < 1
    ), "the row is anchored at the right: the bin takes the place the pin had at rest"
    assert px - px2 > 20, "the pin moved one place to the left"
    assert _box(card.locator(".task-card__title")) == title_at_rest, (
        "the text beside the row does not move when the bin appears"
    )
    for icon in (watch, pin, trash):  # one size, no border
        expect(icon).to_have_css("width", "32px")
        expect(icon).to_have_css("height", "32px")
        expect(icon).to_have_css("border-top-color", "rgba(0, 0, 0, 0)")


def test_a_plain_card_shows_only_the_bin_on_hover_and_a_card_that_is_only_pinned_its_pin_at_the_right_end(
    board: Board,
) -> None:
    board.create("Plain")
    board.create("Pinned", pinned=True)
    board.open()
    _rest(board)
    plain, pinned = board.card("Plain"), board.card("Pinned")
    for icon in (WATCH, PIN, BIN):
        expect(plain.locator(icon)).to_be_hidden()
    expect(pinned.locator(PIN)).to_be_visible()  # a pinned card shows its pin always
    expect(pinned.locator(WATCH)).to_be_hidden()
    plain.locator(".task-card__title").hover()
    expect(plain.locator(BIN)).to_be_visible()
    expect(plain.locator(PIN)).to_be_hidden()
    pin_at_rest = _box(pinned.locator(PIN))
    plain_bin = _box(plain.locator(BIN))
    assert (
        abs((pin_at_rest["x"] + pin_at_rest["width"]) - (plain_bin["x"] + plain_bin["width"])) < 1
    ), "the right-most icon of every card stands at the same anchor"


def test_the_watch_icon_opens_a_popover_of_the_types_not_the_card_and_stop_watching_takes_the_icon_away(
    board: Board,
) -> None:
    task = board.create("Report")
    _watch(board, task, "lane", "comment")
    board.open()
    card = board.card("Report")
    icon = card.locator(WATCH)
    expect(icon).to_have_attribute(
        "aria-label", "Watching Report: change what you are told about, or stop watching"
    )
    icon.click()
    popover = board.page.locator(POPOVER)
    expect(popover).to_be_visible()
    expect(
        board.page.locator("#create-task-modal")
    ).to_be_hidden()  # the click did not open the card
    expect(popover.locator(".popover__caption")).to_have_text(f"Watch card #{task['number']}")
    expect(popover.locator("[data-watch-type]")).to_have_count(
        12
    )  # the same types as the card dialog's window
    chosen = popover.locator("[data-watch-type] input").evaluate_all(
        "els => els.filter(e => e.checked).map(e => e.name)"
    )
    assert chosen == ["lane", "comment"]
    expect(icon).to_have_attribute("aria-expanded", "true")

    popover.locator('[data-watch-type="state"] input').check()
    popover.get_by_role("button", name="Save").click()
    expect(popover).to_be_hidden()
    assert _watching(board, task)["types"] == ["lane", "state", "comment"]
    expect(icon).to_be_visible()

    icon.click()
    expect(popover).to_be_visible()
    board.page.keyboard.press("Escape")  # Escape closes it and changes nothing
    expect(popover).to_be_hidden()
    expect(icon).to_be_focused()
    assert _watching(board, task)["watching"] is True

    icon.click()
    popover.get_by_role("button", name="Stop watching").click()
    expect(popover).to_be_hidden()
    expect(icon).to_be_hidden()  # at once, no reload
    assert _watching(board, task)["watching"] is False
    expect(board.page.locator("#create-task-modal")).to_be_hidden()


def test_the_popover_does_not_save_without_a_type(board: Board) -> None:
    task = board.create("Report")
    _watch(board, task, "run")
    board.open()
    board.card("Report").locator(WATCH).click()
    popover = board.page.locator(POPOVER)
    popover.locator('[data-watch-type="run"] input').uncheck()
    expect(popover.get_by_role("button", name="Save")).to_be_disabled()
    expect(popover.locator("[data-form-error]")).to_have_text("Choose at least one type.")
    board.page.mouse.click(1, 1)  # a click elsewhere closes it
    expect(popover).to_be_hidden()
    assert _watching(board, task)["types"] == ["run"]


def test_watching_in_the_card_dialog_shows_and_hides_the_icon_on_the_board_at_once(
    board: Board,
) -> None:
    task = board.create("Report")
    board.open()
    icon = board.card("Report").locator(WATCH)
    expect(icon).to_be_hidden()
    dialog = board.open_card("Report")
    dialog.root.locator('[data-card-action="watch"]').click()
    window = board.page.locator("#watch-modal")
    window.get_by_role("button", name="Watch", exact=True).click()
    expect(window).to_be_hidden()
    board.page.keyboard.press("Escape")
    expect(icon).to_be_visible()
    eventually(lambda: _watching(board, task)["watching"], True)

    dialog = board.open_card("Report")
    dialog.root.locator('[data-card-action="watch"]').click()
    window.get_by_role("button", name="Stop watching").click()
    expect(window).to_be_hidden()
    board.page.keyboard.press("Escape")
    expect(icon).to_be_hidden()


def test_a_change_of_the_card_keeps_its_watch_icon(board: Board) -> None:
    task = board.create("Report")
    _watch(board, task, "lane")
    board.open()
    icon = board.card("Report").locator(WATCH)
    expect(icon).to_be_visible()
    board.patch(
        task, title="Report two"
    )  # the event of the change carries no watch: what the list said stays
    expect(board.card("Report two")).to_be_visible()
    expect(board.card("Report two").locator(WATCH)).to_be_visible()
