"""The progress of a parent follows its children in the browser (ADR-109): a child that is done counts, and when it leaves the done lane, goes to another
parent or loses its parent, the parent it had until then shows the new count without a reload (card #569). The page learns of the change by an event of
the other window or the API, which names only the parent the card has now."""

from __future__ import annotations

import re
from typing import Any

from playwright.sync_api import Locator, expect

from tests.e2e.helpers import Board

NO_CONDITION = {"type": "group", "mode": "all", "items": []}


def _done_lane(board: Board) -> None:
    """The Done lane says its cards are finished (ADR-109): a new board has no lane that means done, so nothing counts as done until a lane says so."""
    rule = [{"action": "phase", "when": NO_CONDITION, "params": {"phase": "done"}}]
    board.api.put(
        f"/api/lanes/{board.lane_id('done')}/rules", json={"rules": rule}
    ).raise_for_status()


def _progress(board: Board, title: str) -> Locator:
    return board.card(title).locator("[data-progress-text]")


def _parent_of(board: Board, child: dict[str, Any], parent_id: str | None) -> None:
    board.api.patch(f"/api/tasks/{child['id']}", json={"parent_id": parent_id}).raise_for_status()


def test_the_parent_a_child_leaves_shows_its_progress_at_once_whether_the_child_was_done_or_not(
    board: Board,
) -> None:
    _done_lane(board)
    epic = board.create("Epic", "in_progress")
    other = board.create("Other", "in_progress")
    finished = board.create("Finished", "done", parent_id=epic["id"])
    waiting = board.create("Waiting", "backlog", parent_id=epic["id"])
    board.open()
    expect(_progress(board, "Epic")).to_have_text(re.compile(r"1\D+2"))  # one of two is done

    _parent_of(
        board, finished, other["id"]
    )  # a done child goes to another parent: the old one counts 0 of 1, the new one 1 of 1
    expect(_progress(board, "Epic")).to_have_text(re.compile(r"0\D+1$"))
    expect(_progress(board, "Other")).to_have_text(re.compile(r"1\D+1$"))

    _parent_of(
        board, waiting, None
    )  # the last child leaves: no progress is drawn on the old parent at all
    expect(board.card("Epic").locator("[data-progress]:visible")).to_have_count(0)


def test_a_child_that_enters_or_leaves_a_done_lane_changes_the_count_of_its_parent(
    board: Board,
) -> None:
    _done_lane(board)
    epic = board.create("Epic", "in_progress")
    child = board.create("Child", "backlog", parent_id=epic["id"])
    board.open()
    expect(_progress(board, "Epic")).to_have_text(re.compile(r"0\D+1$"))

    board.api.patch(f"/api/tasks/{child['id']}", json={"status": "done"}).raise_for_status()
    expect(_progress(board, "Epic")).to_have_text(re.compile(r"1\D+1$"))  # counted as done

    board.api.patch(f"/api/tasks/{child['id']}", json={"status": "backlog"}).raise_for_status()
    expect(_progress(board, "Epic")).to_have_text(re.compile(r"0\D+1$"))  # no longer
