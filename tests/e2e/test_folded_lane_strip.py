"""The strip of a folded lane, drawn by the server with the first HTML (ADR-190), stays as drawn until the board has drawn the first list of cards.

The order is forced, not waited for: the page's scripts are let go while ``GET /api/tasks`` is held, so the board's script has run (the lane name is
an inline-name button only then) and no card is known. What is on the strip then is the server's; the list is released and the strip follows the cards.
"""

from __future__ import annotations

import re
from typing import Any

from playwright.sync_api import expect

from tests.e2e.helpers import Board, Opened


def _folded_board(board: Board, titles: list[str]) -> list[dict[str, Any]]:
    board.api.put(
        f"/api/lanes/{board.lane_id('done')}", json={"collapsed": True}
    ).raise_for_status()
    return [board.create(title, "done") for title in titles]


def test_a_folded_lane_keeps_the_strip_the_server_drew_until_the_cards_arrive_and_then_keeps_those_entries(
    board: Board,
) -> None:
    cards = _folded_board(board, ["First", "Second", "Third"])
    page = Opened(board, "done")
    before = page.strip()
    assert [len(before["ids"]), before["cols"], before["rows"]] == [3, "3", "1"], (
        "the server drew three icons and their size"
    )
    page.mark()
    page.scripts_ran()
    assert page.strip() == {**before, "marked": [True, True, True]}, (
        "the board's script has run and no card is known: the strip is as the server drew it"
    )
    page.release()
    after = page.strip()
    newest_first = [card["id"] for card in reversed(cards)]  # the board's order in a lane
    assert after["ids"] == before["ids"] == newest_first
    assert after["marked"] == [True, True, True], (
        "the entries of the cards that are there are the server's elements"
    )
    assert [after["cols"], after["rows"]] == ["3", "1"]
    titles = page.page.locator(f'[data-lane="{page.lane}"] [data-lane-strip] button').evaluate_all(
        "(buttons) => buttons.map((b) => b.title)"
    )
    created = [f"#{card['number']} {card['title']}" for card in reversed(cards)]
    assert titles == created, "and the strip then has the numbers and titles of the cards"


def test_a_card_the_server_drew_that_is_gone_when_the_list_arrives_loses_its_entry(
    board: Board,
) -> None:
    cards = _folded_board(board, ["Stays", "Goes"])
    page = Opened(board, "done")
    assert len(page.strip()["ids"]) == 2
    page.mark()
    board.api.delete(f"/api/tasks/{cards[1]['id']}").raise_for_status()
    page.scripts_ran()
    assert page.strip()["ids"] == [card["id"] for card in reversed(cards)], (
        "until the list is there both entries stay"
    )
    page.release()
    after = page.strip()
    assert after["ids"] == [cards[0]["id"]], "the entry of the card that is gone is gone"
    assert after["marked"] == [True], "the other is still the server's element"


def test_a_lane_the_person_unfolds_before_the_cards_arrive_loses_its_strip_as_always(
    board: Board,
) -> None:
    _folded_board(board, ["First", "Second"])
    page = Opened(board, "done")
    page.scripts_ran()
    lane = page.page.locator(f'[data-lane="{page.lane}"]')
    lane.locator("[data-lane-collapse]").click()
    expect(lane).not_to_have_class(re.compile("lane--collapsed"))
    assert page.strip()["ids"] == [], "an unfolded lane keeps no icons"
    page.release()
    assert page.strip()["ids"] == []


def test_a_lane_the_person_folds_before_the_cards_arrive_gets_its_strip_with_the_cards(
    board: Board,
) -> None:
    board.create("First", "backlog")
    board.create("Second", "backlog")
    page = Opened(board, "backlog")
    page.scripts_ran()
    lane = page.page.locator(f'[data-lane="{page.lane}"]')
    lane.locator("[data-lane-collapse]").click()
    expect(lane).to_have_class(re.compile("lane--collapsed"))
    assert page.strip()["ids"] == [], "no card is known yet"
    page.release()
    after = page.strip()
    assert len(after["ids"]) == 2 and (after["cols"], after["rows"]) == ("3", "1")
