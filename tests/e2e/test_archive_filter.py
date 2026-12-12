"""The archive's filter, search, order and pages in the browser (card #586, ADR-180): the list bar of the management pages on the archive,
the owner's two wishes two clicks away (the cards that were in Done, the last 7 days), a label of a row that filters, the values in the
address (a reload, Back and Forward), the pages read from the server, the pipeline with its stage, a custom period, the empty list that
offers Reset, and the order the archive remembers."""

from __future__ import annotations

import os
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Locator, Page, expect

from tests.e2e.helpers import Board, eventually
from tests.helpers import build_pipeline

SHOTS = Path(os.environ.get("OA_SCREENSHOTS", "")) if os.environ.get("OA_SCREENSHOTS") else None


def _shot(page: Page, name: str) -> None:
    """A picture for the owner when ``OA_SCREENSHOTS`` names a folder (never in the repository)."""
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(SHOTS / name), animations="disabled")


def _archived(board: Board, title: str, lane: str = "backlog", **fields: Any) -> dict[str, Any]:
    task = board.create(title, lane, **fields)
    board.api.post(f"/api/tasks/{task['id']}/archive").raise_for_status()
    return task


def _archived_days_ago(database: Path, task: dict[str, Any], days: float) -> None:
    moment = (datetime.now(UTC) - timedelta(days=days)).replace(tzinfo=None)
    with sqlite3.connect(database, timeout=20) as conn:
        conn.execute(
            "UPDATE tasks SET archived_at = ? WHERE id = ?", (moment.isoformat(sep=" "), task["id"])
        )


def _show_archive(board: Board) -> Locator:
    board.page.locator("[data-board-menu]").click()
    board.page.get_by_role("menuitem", name="Show archive").click()
    archive = board.page.locator("[data-archive-view]")
    expect(archive).to_be_visible()
    return archive


def _names(archive: Locator) -> Locator:
    return archive.locator(".mg__list .mg-card__name")


def _bar(archive: Locator) -> Locator:
    return archive.locator("[data-list-filter]")


def _section(archive: Locator, key: str) -> Locator:
    return _bar(archive).locator(f'[data-filter-key="{key}"]')


def _query(page: Page) -> dict[str, list[str]]:
    from urllib.parse import parse_qs

    return parse_qs(page.evaluate("window.location.search").lstrip("?"))


def test_the_cards_that_were_in_done_and_the_last_7_days_are_each_two_clicks_away(
    board: Board, database: Path
) -> None:
    """The owner's note: "only the cards that were in Done before they were archived" and "last day / 7 days / 1 month"."""
    _archived(board, "Finished", "done")
    _archived(board, "Dropped", "backlog")
    old = _archived(board, "Finished long ago", "done")
    _archived_days_ago(database, old, 20)
    done = board.lane_id("done")
    board.open()
    archive = _show_archive(board)
    expect(_names(archive)).to_have_text(["Dropped", "Finished", "Finished long ago"])

    _bar(archive).locator("[data-filters-toggle]").click()  # 1
    _section(archive, "from_lane").get_by_role("button", name="Done", exact=True).click()  # 2
    expect(_names(archive)).to_have_text(["Finished", "Finished long ago"])
    expect(_bar(archive).locator("[data-filters-active]")).to_have_text("1")
    assert _query(board.page) == {"view": ["archive"], "archive.from_lane": [done]}

    board.page.goto(board.base_url)  # a fresh board: the archive without a filter
    archive = _show_archive(board)
    expect(_names(archive)).to_have_count(3)
    _bar(archive).locator("[data-filters-toggle]").click()  # 1
    _section(archive, "period").get_by_role("button", name="7 days").click()  # 2
    expect(_names(archive)).to_have_text(["Dropped", "Finished"])
    assert _query(board.page) == {"view": ["archive"], "archive.period": ["7d"]}


def test_a_label_of_a_row_filters_by_it_and_a_second_click_takes_it_off(board: Board) -> None:
    board.api.post("/api/board/labels", json={"name": "Bug"}).raise_for_status()
    _archived(board, "Crash", labels=["Bug"])
    _archived(board, "Typo")
    board.open()
    archive = _show_archive(board)
    expect(_names(archive)).to_have_count(2)
    row = archive.locator(".mg-card", has=board.page.locator(".mg-card__name", has_text="Crash"))
    row.locator(".tag-chips__tag").click()
    expect(_names(archive)).to_have_text(["Crash"])
    expect(row.locator(".tag-chips__tag")).to_have_attribute("aria-pressed", "true")
    assert _query(board.page)["archive.label"] == ["Bug"]
    row.locator(".tag-chips__tag").click()
    expect(_names(archive)).to_have_count(2)
    assert "archive.label" not in _query(board.page)


def test_the_address_keeps_the_archive_and_its_filter_through_a_reload_back_and_forward(
    board: Board,
) -> None:
    _archived(board, "Alpha", "done")
    _archived(board, "Beta", "backlog")
    board.open()
    archive = _show_archive(board)
    expect(_names(archive)).to_have_count(2)
    assert _query(board.page) == {"view": ["archive"]}
    _bar(archive).locator("[data-filters-toggle]").click()
    _section(archive, "from_lane").get_by_role("button", name="Done", exact=True).click()
    expect(_names(archive)).to_have_text(["Alpha"])
    board.page.keyboard.press("Escape")
    search = _bar(archive).locator(".mg-search input")
    search.fill("Alp")
    eventually(lambda: _query(board.page).get("archive.q"), ["Alp"], page=board.page)

    board.page.reload()
    archive = board.page.locator("[data-archive-view]")
    expect(archive).to_be_visible()  # the address shows the archive
    expect(board.page.locator(".board")).to_be_hidden()
    expect(_names(archive)).to_have_text(["Alpha"])
    expect(_bar(archive).locator(".mg-search input")).to_have_value("Alp")
    expect(_bar(archive).locator("[data-filters-active]")).to_have_text("1")

    board.page.go_back()  # the step before the lane was chosen
    expect(_names(archive)).to_have_count(2)
    assert _query(board.page) == {"view": ["archive"]}
    board.page.go_back()  # the board
    expect(archive).to_be_hidden()
    expect(board.page.locator(".board")).to_be_visible()
    board.page.go_forward()
    expect(archive).to_be_visible()
    expect(_names(archive)).to_have_count(2)


def test_the_pages_come_from_the_server_and_count_every_archived_card(board: Board) -> None:
    for i in range(30):
        _archived(board, f"Old {i:02d}")
    board.page.set_viewport_size({"width": 1000, "height": 500})  # the smallest page: 12
    board.open()
    archive = _show_archive(board)
    count = archive.locator(".mg__pager .mg__count")
    expect(count).to_have_text("1\u201312 of 30")  # read once the rows are there
    expect(_names(archive)).to_have_count(12)
    expect(_names(archive).first).to_have_text("Old 29")  # the newest archived first
    with board.page.expect_request(
        lambda r: "/api/tasks?" in r.url and "offset=12" in r.url and "limit=12" in r.url
    ):
        archive.get_by_role("button", name="Next page").click()
    expect(count).to_have_text("13\u201324 of 30")
    expect(_names(archive).first).to_have_text("Old 17")
    archive.get_by_role("button", name="Next page").click()
    expect(count).to_have_text("25\u201330 of 30")
    expect(_names(archive)).to_have_text([f"Old {i:02d}" for i in range(5, -1, -1)])


def test_a_pipeline_and_its_stage_a_custom_period_and_an_empty_list_that_offers_reset(
    board: Board, database: Path
) -> None:
    flow = build_pipeline(board.api, stages=2, name="Release flow")
    (first, first_action), (second, second_action) = flow["stages"]
    at = {"pipeline_id": flow["id"]}
    _archived(board, "At stage one", **at, stage_id=first["id"], action_id=first_action["id"])
    late = _archived(
        board, "At stage two", **at, stage_id=second["id"], action_id=second_action["id"]
    )
    _archived(board, "Without a pipeline")
    _archived_days_ago(database, late, 20)
    board.open()
    archive = _show_archive(board)
    expect(_names(archive)).to_have_count(3)
    _bar(archive).locator("[data-filters-toggle]").click()
    stage = _section(archive, "stage").locator("select")
    expect(stage).to_be_disabled()  # no pipeline chosen yet
    _section(archive, "pipeline").locator("select").select_option(label="Release flow")
    expect(_names(archive)).to_have_text(["At stage one", "At stage two"])
    expect(stage).to_be_enabled()
    stage.select_option(label="Stage 2")
    expect(_names(archive)).to_have_text(["At stage two"])
    _section(archive, "pipeline").locator("select").select_option(label="No pipeline")
    expect(_names(archive)).to_have_text(["Without a pipeline"])
    expect(stage).to_be_disabled()
    expect(stage).to_have_value("")  # another pipeline took the stage away
    _section(archive, "pipeline").locator("select").select_option(label="All")

    # a custom period: from 30 to 10 days ago holds only the card archived 20 days ago
    period = _section(archive, "period")
    period.get_by_role("button", name="Custom range").click()
    days = period.locator("input[type=date]")
    today = datetime.now().date()
    days.nth(0).fill((today - timedelta(days=30)).isoformat())
    days.nth(1).fill((today - timedelta(days=10)).isoformat())
    expect(_names(archive)).to_have_text(["At stage two"])
    days.nth(1).fill((today - timedelta(days=3)).isoformat())
    days.nth(0).fill((today - timedelta(days=5)).isoformat())  # nothing was archived then
    expect(_names(archive)).to_have_count(0)
    board.page.keyboard.press("Escape")
    empty = archive.locator(".mg__empty")
    expect(empty).to_contain_text("No archived card fits the filters.")
    empty.get_by_role("button", name="Reset filters").click()
    expect(_names(archive)).to_have_count(3)
    expect(_bar(archive).locator("[data-filters-active]")).to_be_hidden()


def test_the_new_orders_come_from_the_server_and_the_order_is_remembered(board: Board) -> None:
    for title in ("bravo", "Alpha", "charlie"):
        _archived(board, title)
    board.open()
    archive = _show_archive(board)
    expect(_names(archive)).to_have_text(["charlie", "Alpha", "bravo"])
    order = _bar(archive).get_by_label("Order")
    order.select_option("number_asc")
    expect(_names(archive)).to_have_text(["bravo", "Alpha", "charlie"])
    order.select_option("title")
    expect(_names(archive)).to_have_text(["Alpha", "bravo", "charlie"])
    board.page.locator("[data-board-menu]").click()
    board.page.get_by_role("menuitem", name="Hide archive").click()
    assert _query(board.page) == {}  # the board's address has none of the archive's names
    board.page.goto(board.base_url)
    archive = _show_archive(board)
    expect(order).to_have_value("title")  # remembered for the archive
    expect(_names(archive)).to_have_text(["Alpha", "bravo", "charlie"])
    assert _query(board.page) == {"view": ["archive"], "archive.sort": ["title"]}


def test_the_search_finds_a_card_by_its_number(board: Board) -> None:
    kept = _archived(board, "Something")
    _archived(board, f"Mentions {kept['number']}")
    board.open()
    archive = _show_archive(board)
    expect(_names(archive)).to_have_count(2)
    _bar(archive).locator(".mg-search input").fill(f"#{kept['number']}")
    expect(_names(archive)).to_have_text(["Something"])


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_filter_panel_of_the_archive_in_a_picture(
    board: Board, database: Path, language: str
) -> None:
    """The panel with a lane, a period and a label chosen, for the owner's pictures (en and de); its sections stand in two columns."""
    from openartifact.i18n import COOKIE

    board.page.context.add_cookies([{"name": COOKIE, "value": language, "url": board.base_url}])
    board.page.set_viewport_size({"width": 1280, "height": 800})
    board.api.post("/api/board/labels", json={"name": "Bug"}).raise_for_status()
    _archived(board, "Finished", "done", labels=["Bug"])
    _archived(board, "Dropped", "backlog")
    board.open()
    board.page.locator("[data-board-menu]").click()
    board.page.get_by_role("menuitem", name=re.compile("Show archive|Archiv anzeigen")).click()
    archive = board.page.locator("[data-archive-view]")
    expect(_names(archive)).to_have_count(2)
    _bar(archive).locator("[data-filters-toggle]").click()
    panel = _bar(archive).locator("[data-filters-panel]")
    expect(panel).to_be_visible()
    lanes = _section(archive, "from_lane").locator(".chip-button")
    expect(lanes).to_have_count(5)  # All, the three lanes, "Lane deleted"
    lanes.nth(3).click()
    _section(archive, "period").locator(".chip-button").nth(2).click()  # the last 7 days
    expect(_names(archive)).to_have_text(["Finished"])
    columns = panel.evaluate("(el) => getComputedStyle(el).gridTemplateColumns.split(' ').length")
    assert columns == 2, "more than three filters: two columns"
    box = panel.bounding_box()
    assert box and box["y"] + box["height"] <= 800, f"the panel runs out of the window: {box}"
    _shot(board.page, f"archive-filter-panel-{language}.png")
