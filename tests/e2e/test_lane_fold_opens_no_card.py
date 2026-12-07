"""Folding and unfolding a lane never opens a card: the click on the arrow of a lane header changes the lane and nothing else, in the classic and in the
Grouped view, with cards that have a pipeline, are pinned, have a parent or children, or a text so long that the board holds only its first words. Nor
does anything that is not a card get into the board: the events of other kinds are not drawn as cards."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.helpers import Board, echo_pipeline

URL = "/api/settings/personal"
DIALOG = "#create-task-modal"
ARROW = "[data-lane-collapse]"
ICONS = "[data-lane-strip] .card-id-icon"

#: Makes the page's event streams reachable, so a test can deliver an event the way the server does.
SOURCES = """
(() => {
  const Native = window.EventSource;
  window.__sources = [];
  window.EventSource = class extends Native { constructor(...a) { super(...a); window.__sources.push(this); } };
})();
"""


@pytest.fixture(params=["classic", "grouped"])
def view(request: pytest.FixtureRequest, board: Board) -> Iterator[str]:
    board.api.put(
        URL, json={"board_view": request.param, "board_groups_open": "closed"}
    ).raise_for_status()
    yield str(request.param)
    board.api.put(URL, json={"board_view": "classic", "board_groups_open": "closed"})


def _fill(board: Board) -> None:
    """Cards in every lane: a parent with children in two lanes, a pinned card, cards with a pipeline, one with a long text and a reference."""
    pipeline = echo_pipeline(board.api)
    epic = board.create("Epic", "backlog", body="long text " * 2000)
    board.create("Child one", "backlog", parent_id=epic["id"])
    board.create("Child two", "in_progress", parent_id=epic["id"])
    board.patch(board.create("Pinned", "backlog"), pinned=True)
    board.patch(board.create("Piped", "in_progress"), pipeline_id=pipeline["id"])
    board.create("Referring", "done", body="see ${card.title}")


def _snapshot(board: Board) -> list[tuple[Any, ...]]:
    return sorted(
        (t["id"], t["title"], t["status"], t["position"], t["updated_at"])
        for t in board.api.get("/api/tasks").json()
    )


def _no_card_open(page: Page, what: str) -> None:
    page.wait_for_timeout(
        250
    )  # an opening would come with the click, not later: a short wait lets the redraw and the saved lane arrive
    assert not page.locator(DIALOG).evaluate("dialog => dialog.open"), f"{what} opened a card"


def test_folding_and_unfolding_a_lane_opens_no_card_and_changes_none(
    board: Board, view: str
) -> None:
    _fill(board)
    board.open()
    page = board.page
    before = _snapshot(board)
    for status in ("backlog", "in_progress", "done"):
        for how in ("mouse", "keyboard"):
            arrow = board.lane(status).locator(ARROW)
            for step in ("fold", "unfold"):
                if how == "mouse":
                    arrow.click()
                else:
                    arrow.focus()
                    page.keyboard.press("Enter")
                _no_card_open(page, f"{view}, {status}, {how}, {step}")
    assert _snapshot(board) == before, "folding a lane changes no card"


def test_a_click_on_a_card_icon_of_a_folded_lane_opens_that_card(board: Board, view: str) -> None:
    _fill(board)
    board.open()
    page = board.page
    board.lane("backlog").locator(ARROW).click()
    icons = board.lane("backlog").locator(ICONS)
    expect(icons.first).to_be_visible()
    icons.first.click()
    dialog = page.locator(DIALOG)
    expect(dialog).to_be_visible()
    titles = [t["title"] for t in board.stored().values() if t["title"] != "Referring"]
    assert any(title in dialog.inner_text() for title in titles), "the card's own title is shown"
    expect(dialog.locator("[data-view-title]")).not_to_have_text("Artifact")
    assert "undefined" not in dialog.inner_text()


def test_the_event_of_another_kind_is_not_drawn_as_a_card(board: Board, view: str) -> None:
    board.create("Real", "backlog")
    board.page.add_init_script(SOURCES)
    board.open()
    page = board.page
    page.evaluate(
        """() => {
          const data = JSON.stringify({ id: "not-a-card", title: "Ghost", name: "x", action: "created" });
          for (const source of window.__sources) source.dispatchEvent(new MessageEvent("credentials.changed", { data }));
        }"""
    )
    page.locator("[data-board-search]").fill("Ghost")
    expect(page.locator("[data-board-search-status]")).to_have_text("0 cards match")
