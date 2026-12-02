"""Archived children in the Grouped board view (ADR-095 add.1): the last row of an accordion says "+N archived" and opens a list of those cards; a
row of the list shows the archive with that card open and "Back to board" beside its close button; archiving or restoring a card changes the
row at once; the setting *Accordions* decides what an accordion without a choice does, and a change of it forgets the choices made by hand."""

from __future__ import annotations

import re
from collections.abc import Iterator

import pytest
from playwright.sync_api import FloatRect, Locator, expect

from tests.e2e.helpers import Board, eventually

URL = "/api/settings/personal"


@pytest.fixture
def epic(board: Board) -> Iterator[Board]:
    """An epic with one live child and two archived ones (the older archived first), in the Grouped view. The settings are the default afterwards."""
    parent = board.create("Epic", "in_progress")
    board.create("Live", "backlog", parent_id=parent["id"])
    for title, lane in (("Old one", "backlog"), ("Old two", "done")):
        child = board.create(title, lane, parent_id=parent["id"])
        board.api.post(f"/api/tasks/{child['id']}/archive").raise_for_status()
    board.api.put(
        URL, json={"board_view": "grouped", "board_groups_open": "closed"}
    ).raise_for_status()
    yield board
    board.api.put(URL, json={"board_view": "classic", "board_groups_open": "closed"})


def _open_epic(board: Board) -> None:
    board.open()
    toggle = board.card("Epic").locator("[data-group-toggle]")
    expect(toggle).to_have_attribute("aria-expanded", "false")  # closed by default
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "true")


def test_the_last_row_counts_the_archived_children_and_leads_to_the_archived_card_and_back(
    epic: Board,
) -> None:
    _open_epic(epic)
    rows = epic.card("Epic").locator("[data-group-list] li")
    expect(rows).to_have_count(2)  # the live child, then the archive row
    expect(rows.nth(0).locator("[data-group-row]")).to_contain_text("Live")
    archived_row = rows.nth(1).locator("[data-archived-row]")
    expect(archived_row).to_have_text(
        "+2 archived"
    )  # the last row, with the number of archived children
    expect(epic.card("Epic").locator("[data-group-count]")).to_have_text(
        "1"
    )  # the header counts the visible children only

    archived_row.click()
    modal = epic.page.locator("#children-overlay-modal")
    expect(modal).to_be_visible()
    listed = modal.locator("[data-archived-id]")
    expect(listed).to_have_count(2)
    expect(listed.nth(0).locator(".mg-card__name")).to_contain_text(
        "Old two"
    )  # the newest archived first
    expect(listed.nth(0).locator(".long-row__lane")).to_have_text(
        "Done"
    )  # the lane it was archived from
    expect(listed.nth(1).locator(".long-row__lane")).to_have_text("Backlog")

    listed.nth(0).click()
    expect(modal).to_be_hidden()
    expect(
        epic.page.locator("[data-archive-view]")
    ).to_be_visible()  # the archive replaced the lanes
    expect(epic.page.locator(".board")).to_be_hidden()
    card = epic.page.locator("#create-task-modal")
    expect(card.locator("[data-view-title]")).to_have_text("Old two")  # that card is open at once
    back = card.locator("[data-modal-origin]")
    expect(back).to_have_text("Back to board")

    back.click()
    expect(card).to_be_hidden()
    expect(epic.page.locator(".board")).to_be_visible()
    expect(epic.page.locator("[data-archive-view]")).to_be_hidden()
    expect(modal).to_be_hidden()  # the list stays closed: back leads to the board

    epic.card("Epic").locator("[data-archived-row]").click()
    epic.page.locator("#children-overlay-modal [data-archived-id]").nth(1).click()
    expect(card.locator("[data-view-title]")).to_have_text("Old one")
    epic.page.keyboard.press(
        "Escape"
    )  # close: the user stays in the archive and may pick another card
    expect(card).to_be_hidden()
    expect(epic.page.locator("[data-archive-view]")).to_be_visible()

    epic.page.locator(
        "[data-board-menu]"
    ).click()  # back on the board by the menu; a card opened the normal way has no way back to offer
    epic.page.get_by_role("menuitem", name=re.compile("Hide archive")).click()
    expect(epic.page.locator(".board")).to_be_visible()
    epic.card("Epic").locator(".task-card__title").click()
    expect(card.locator("[data-view-title]")).to_have_text("Epic")
    expect(card.locator("[data-modal-origin]")).to_be_hidden()


def test_archiving_and_restoring_a_child_change_the_row_at_once(epic: Board) -> None:
    _open_epic(epic)
    row = epic.card("Epic").locator("[data-archived-row]")
    expect(row).to_have_text("+2 archived")
    live = epic.stored()["Live"]
    epic.api.post(f"/api/tasks/{live['id']}/archive").raise_for_status()  # live, from another place
    expect(row).to_have_text("+3 archived")
    expect(epic.card("Epic").locator("[data-group-count]")).to_have_text(
        "3"
    )  # no visible child left: the header says how many there are, not 0; the accordion stays with its row
    epic.api.post(f"/api/tasks/{live['id']}/unarchive").raise_for_status()
    expect(row).to_have_text("+2 archived")
    expect(epic.card("Epic").locator("[data-group-count]")).to_have_text("1")


def test_a_parent_whose_children_are_all_archived_still_has_an_accordion_with_the_archive_row_only(
    epic: Board,
) -> None:
    solo = epic.create("Solo", "backlog")
    child = epic.create("Gone", "backlog", parent_id=solo["id"])
    epic.api.post(f"/api/tasks/{child['id']}/archive").raise_for_status()
    epic.open()
    toggle = epic.card("Solo").locator("[data-group-toggle]")
    expect(toggle).to_be_visible()
    expect(epic.card("Solo").locator("[data-group-count]")).to_have_text("1")
    toggle.click()
    expect(epic.card("Solo").locator("[data-group-list] li")).to_have_count(1)
    expect(epic.card("Solo").locator("[data-archived-row]")).to_have_text("+1 archived")


def test_the_classic_view_names_the_archived_children_next_to_the_visible_ones_and_opens_the_same_list(
    epic: Board,
) -> None:
    epic.api.put(URL, json={"board_view": "classic"}).raise_for_status()
    epic.open()
    meta = epic.card("Epic").locator(".task-card__meta")
    expect(meta).to_have_text("1 sub-artifact · 2 archived")  # not counted in the 1
    epic.card("Epic").locator("[data-archived-link]").click()
    expect(epic.page.locator("#children-overlay-modal [data-archived-id]")).to_have_count(2)


def test_the_accordion_setting_is_greyed_in_the_classic_view_and_decides_the_default_and_a_change_forgets_the_hand_made_choices(
    epic: Board, base_url: str
) -> None:
    epic.api.put(URL, json={"board_view": "classic"}).raise_for_status()
    page = epic.page
    page.goto(f"{base_url}/settings/personal")
    accordions = page.get_by_label("Accordions")
    expect(accordions).to_be_disabled()
    expect(
        page.get_by_text("Only the Grouped board view has accordions.")
    ).to_be_visible()  # the reason stands under it
    page.get_by_label("Board view").select_option(label="Grouped")
    expect(accordions).to_be_enabled()
    expect(page.get_by_text("Only the Grouped board view has accordions.")).to_have_count(0)
    accordions.select_option(label="Open")
    eventually(lambda: epic.api.get(URL).json()["board_groups_open"], "open")

    epic.open()
    toggle = epic.card("Epic").locator("[data-group-toggle]")
    expect(toggle).to_have_attribute("aria-expanded", "true")  # open without a choice of the user
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "false")  # a choice by hand
    epic.page.reload()
    expect(epic.card("Epic").locator("[data-group-toggle]")).to_have_attribute(
        "aria-expanded", "false"
    )  # kept, though the default is open

    epic.api.put(URL, json={"board_groups_open": "closed"}).raise_for_status()
    expect(epic.card("Epic").locator("[data-group-toggle]")).to_have_attribute(
        "aria-expanded", "false"
    )
    epic.api.put(URL, json={"board_groups_open": "open"}).raise_for_status()
    # without the change having forgotten the choice, the card would stay closed under "open"
    expect(epic.card("Epic").locator("[data-group-toggle]")).to_have_attribute(
        "aria-expanded", "true"
    )


def _box(
    locator: Locator,
) -> FloatRect:  # the box of an element on the page, waiting until it is drawn and the opening animation of its window is over
    expect(locator).to_be_visible()
    locator.page.evaluate(
        "Promise.all(document.getAnimations().map((a) => a.finished.catch(() => {})))"
    )
    box = locator.bounding_box()
    assert box is not None
    return box


def test_the_header_of_the_archived_card_is_a_flexible_icon_list_number_then_back_then_close(
    epic: Board,
) -> None:
    _open_epic(epic)
    card = epic.page.locator("#create-task-modal")
    tools = card.locator(".modal__tools")
    epic.card("Epic").locator("[data-archived-row]").click()
    epic.page.locator("#children-overlay-modal [data-archived-id]").nth(0).click()
    expect(card.locator("[data-view-title]")).to_have_text("Old two")

    number = _box(tools.locator("[data-modal-number]"))
    back = _box(tools.locator("[data-modal-origin]"))
    close = _box(tools.locator("[data-modal-close]"))
    assert number["x"] + number["width"] <= back["x"], "the number stands left of the way back"
    assert back["x"] + back["width"] <= close["x"], "the way back stands left of the close button"
    gap_back_close = close["x"] - (back["x"] + back["width"])
    gap_number_back = back["x"] - (number["x"] + number["width"])
    assert gap_number_back == pytest.approx(gap_back_close, abs=1), (
        "the usual spacing, the same between all of them"
    )
    tools_right = tools.evaluate("(el) => el.getBoundingClientRect().right")
    header_inner_right = card.locator(".modal__header").evaluate(
        "(el) => el.getBoundingClientRect().right - parseFloat(getComputedStyle(el).paddingRight)"
    )
    assert tools_right == pytest.approx(header_inner_right, abs=1), (
        "anchored at the right edge of the header"
    )

    epic.page.keyboard.press("Escape")  # a card opened the normal way has no way back
    epic.page.locator("[data-board-menu]").click()
    epic.page.get_by_role("menuitem", name=re.compile("Hide archive")).click()
    epic.card("Epic").locator(".task-card__title").click()
    expect(card.locator("[data-view-title]")).to_have_text("Epic")
    expect(tools.locator("[data-modal-origin]")).to_be_hidden()
    number = _box(tools.locator("[data-modal-number]"))
    close = _box(tools.locator("[data-modal-close]"))
    gap = close["x"] - (number["x"] + number["width"])
    assert 0 <= gap <= gap_back_close + 1, (
        "no place is kept for the hidden way back: the number is directly beside the close button"
    )


def test_the_list_of_archived_children_draws_the_long_rows_and_a_row_menu_takes_a_card_out_of_the_archive(
    epic: Board,
) -> None:
    _open_epic(epic)
    epic.card("Epic").locator("[data-archived-row]").click()
    modal = epic.page.locator("#children-overlay-modal")
    # the long row of the archive page, in the block of the archived cards (the window has the card on the board in its first block since add.4)
    rows = modal.locator('[data-children-list="archived"] .long-row')
    expect(rows).to_have_count(2)
    first = rows.nth(0)
    expect(first.locator(".mg-card__name")).to_have_text("Old two")
    expect(first.locator(".mg-card__chips")).to_have_text(
        re.compile(r"^#\d+$")
    )  # the number, alone, at the right
    expect(first.locator(".long-row__lane")).to_have_text("Done")
    expect(first.locator(".mg-card__date")).not_to_be_empty()
    title_box = _box(first.locator(".mg-card__name"))
    number_box = _box(first.locator(".mg-card__chips"))
    assert number_box["x"] >= title_box["x"], "the number stands at the right of the title line"
    row_box = _box(first)
    assert number_box["x"] + number_box["width"] <= row_box["x"] + row_box["width"], (
        "nothing leaves the row"
    )

    first.locator(".long-row__menu").click()
    expect(epic.page.get_by_role("menuitem")).to_have_text(
        ["Open in the archive", "Remove from archive"]
    )
    epic.page.get_by_role("menuitem", name="Remove from archive").click()
    expect(rows).to_have_count(1)  # the row is gone ...
    expect(rows.nth(0).locator(".mg-card__name")).to_have_text("Old one")
    eventually(
        lambda: "Old two" in epic.stored(), True
    )  # ... because the card is out of the archive: the board's list has it again
    modal.locator("[data-modal-close]").first.click()
    expect(epic.card("Epic").locator("[data-archived-row]")).to_have_text("+1 archived")
    expect(epic.card("Epic").locator("[data-group-count]")).to_have_text(
        "2"
    )  # the restored card is a row of its parent again


def test_the_rows_of_an_accordion_are_long_rows_and_stay_inside_a_card_with_a_long_title(
    epic: Board,
) -> None:
    parent = epic.stored()["Epic"]
    long_title = (
        "A title that is far longer than the width of a card on the board can show in one line"
    )
    epic.create(long_title, "done", parent_id=parent["id"])
    _open_epic(epic)
    card = epic.card("Epic")
    rows = card.locator("[data-group-list] .long-row")
    expect(rows).to_have_count(3)  # two children and the archive row
    card_box = _box(card)
    for index in range(3):
        box = _box(rows.nth(index))
        assert box["x"] >= card_box["x"], f"row {index} starts inside the card"
        assert box["x"] + box["width"] <= card_box["x"] + card_box["width"], (
            f"row {index} ends inside the card"
        )
    name = card.locator("[data-group-row]").filter(has_text="far longer").locator(".mg-card__name")
    expect(name).to_have_attribute("title", long_title)
    lines = name.evaluate(
        "(el) => [el.clientHeight / parseFloat(getComputedStyle(el).lineHeight), el.scrollHeight > el.clientHeight]"
    )
    assert lines[0] < 1.5 and lines[1], (
        "the title is cut to one line (the rest is clipped), not wrapped"
    )
    expect(card.locator("[data-archived-row]").locator("xpath=ancestor::li[1]")).to_have_class(
        re.compile("long-row--muted")
    )


def _gaps(card: FloatRect, list_box: FloatRect, row_box: FloatRect | None) -> tuple[float, float]:
    """(the gap at the left, the gap at the right) between the card's edge and a box inside it."""
    return (
        list_box["x"] - card["x"],
        (card["x"] + card["width"]) - (list_box["x"] + list_box["width"]),
    )


def test_the_rows_of_an_accordion_and_of_the_list_window_have_a_quiet_outline_and_a_plain_long_row_has_none(
    epic: Board,
) -> None:
    _open_epic(epic)
    card = epic.card("Epic")
    style = (
        "(el) => { const s = getComputedStyle(el); return [s.borderTopStyle, s.borderTopColor]; }"
    )
    live = card.locator("[data-group-row]").locator("xpath=ancestor::li[1]").first
    style_live = live.evaluate(style)
    assert style_live[0] == "solid" and style_live[1] not in ("rgba(0, 0, 0, 0)", "transparent"), (
        f"a row of the accordion has an outline: {style_live}"
    )
    archived = card.locator("[data-archived-row]").locator("xpath=ancestor::li[1]")
    assert archived.evaluate(style)[0] == "dashed", "the archive row keeps its dashed outline"

    card.locator("[data-archived-row]").click()
    modal = epic.page.locator("#children-overlay-modal")
    in_list = modal.locator(".long-row").first.evaluate(style)
    assert in_list[0] == "solid" and in_list[1] not in ("rgba(0, 0, 0, 0)", "transparent"), (
        f"a row of the list window has an outline: {in_list}"
    )
    plain = epic.page.evaluate(
        """async () => {
            const { longRow } = await import("/static/js/components/long-row.js");
            const row = longRow({ title: "Plain" });
            document.body.append(row);
            const s = getComputedStyle(row);
            const out = [s.borderTopStyle, s.borderTopColor];
            row.remove();
            return out;
        }"""
    )
    assert plain[1] in ("rgba(0, 0, 0, 0)", "transparent"), (
        f"the long row of other lists stays without an outline: {plain}"
    )


def test_the_accordion_is_a_container_with_the_same_gap_on_both_sides_and_its_scrollbar_flush_at_its_right_edge(
    epic: Board,
) -> None:
    parent = epic.stored()["Epic"]
    _open_epic(epic)
    card = epic.card("Epic")
    list_ = card.locator("[data-group-list]")
    measure = "(el) => [el.offsetWidth - el.clientWidth, el.scrollHeight > el.clientHeight + 1]"

    card_box = _box(card)
    list_box = _box(list_)
    left, right = _gaps(card_box, list_box, None)
    assert left > 0 and abs(left - right) <= 1, (
        f"the gap to the card's edge is the same on both sides (left {left}, right {right})"
    )
    bar, scrolls = list_.evaluate(measure)
    assert not scrolls and bar == 0, "two rows need no scrollbar and reserve no room for one"
    for index in range(2):
        row = _box(card.locator("[data-group-list] .long-row").nth(index))
        assert abs(row["width"] - list_box["width"]) <= 1, (
            "without a scrollbar a row has the whole width of the container"
        )

    for number in range(6):
        epic.create(f"More {number}", "backlog", parent_id=parent["id"])
    expect(card.locator("[data-group-list] .long-row")).to_have_count(
        8
    )  # Live, six more and the archive row
    bar, scrolls = list_.evaluate(measure)
    assert scrolls, (
        "more rows than fit the height: the list scrolls"
    )  # `bar` is 0 where scrollbars are overlays (headless Chromium), the geometry below holds for both
    list_box = _box(list_)
    left, right = _gaps(_box(card), list_box, None)
    assert abs(left - right) <= 1, (
        f"the container keeps the same gap on both sides with a scrollbar (left {left}, right {right})"
    )
    row = _box(card.locator("[data-group-list] .long-row").first)
    assert row["x"] + row["width"] <= list_box["x"] + list_box["width"] - bar + 1, (
        "a row ends where the scrollbar begins: the scrollbar is at the right edge of the container, not in front of the rows"
    )
    assert row["width"] >= list_box["width"] - bar - 1, (
        "the rows use the whole width left by the scrollbar"
    )


def test_a_parent_whose_children_are_all_archived_counts_them_in_the_header_and_the_bar(
    board: Board,
) -> None:
    parent = board.create("Epic", "in_progress")
    for title in ("Old one", "Old two"):
        child = board.create(title, "done", parent_id=parent["id"])
        board.api.post(f"/api/tasks/{child['id']}/archive").raise_for_status()
    board.api.put(
        URL, json={"board_view": "grouped", "board_groups_open": "closed"}
    ).raise_for_status()
    try:
        board.open()
        card = board.card("Epic")
        expect(card.locator("[data-group-count]")).to_have_text("2")  # not 0
        expect(card.locator("[data-progress-text]")).to_have_text(
            re.compile(r"of 2$")
        )  # the bar knows both children (how many are done depends on the lanes' meaning)
    finally:
        board.api.put(URL, json={"board_view": "classic", "board_groups_open": "closed"})
