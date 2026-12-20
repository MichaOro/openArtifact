"""The count of a lane, drawn by the server with the first HTML (ADR-190), stays as drawn until the board has drawn the first list of cards.

Same forced order as the strip test (``test_folded_lane_strip.py``): the page's scripts are let go while ``GET /api/tasks`` is held, so the board's
script has run, the lanes and the view are set, and no card is known. The expected numbers are read from the cards the test created.
"""

from __future__ import annotations

from typing import Any

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.helpers import Board, Opened

READ = """
(lane) => {
  const count = document.querySelector(`[data-lane="${lane}"] .lane__count`);
  return [count.textContent.trim(), count.getAttribute('aria-label'), count.getAttribute('title')];
}
"""


@pytest.fixture(autouse=True, params=[(1280, 800), (390, 844)], ids=["wide", "narrow"])
def viewport(page: Page, request: pytest.FixtureRequest) -> tuple[int, int]:
    """The lane header lays out differently on a phone (the count's width decides what the header offers): both are covered."""
    width, height = request.param
    page.set_viewport_size({"width": width, "height": height})
    return (width, height)


def _count(opened: Opened) -> list[Any]:
    count: list[Any] = opened.page.evaluate(READ, opened.lane)
    return count


@pytest.mark.parametrize("folded", [False, True], ids=["open", "folded"])
def test_a_lane_keeps_the_count_the_server_drew_until_the_cards_arrive_and_then_counts_the_cards(
    board: Board, folded: bool
) -> None:
    if folded:
        board.api.put(
            f"/api/lanes/{board.lane_id('done')}", json={"collapsed": True}
        ).raise_for_status()
    cards = [board.create(title, "done") for title in ["First", "Second", "Third"]]
    page = Opened(board, "done")
    drawn = _count(page)
    assert drawn[0] == str(len(cards)), "the server drew the number of the cards"
    board.api.delete(f"/api/tasks/{cards[2]['id']}").raise_for_status()
    renamed = f"Finished {cards[0]['number']}"  # the server sends the lanes: the board sets them, and the name shows that it has
    # Sent while the scripts are held, like the delete above: the page's own read of the lanes (GET /api/lanes, asked when its stream opens) then
    # happens after it. Sent after the scripts ran, it can overtake that read, whose older answer then sets the old name over the event's new one.
    board.api.put(f"/api/lanes/{page.lane}", json={"title": renamed}).raise_for_status()
    page.scripts_ran()
    expect(page.page.locator(f'[data-lane="{page.lane}"] [data-lane-name]')).to_have_text(renamed)
    assert _count(page) == drawn, (
        "the board's script has run, the lanes are set and no card is known: the count is as the server drew it"
    )
    page.release()
    assert _count(page)[0] == str(len(cards) - 1), "the count follows the cards that arrived"
    assert _count(page)[1] == "2 artifacts"
