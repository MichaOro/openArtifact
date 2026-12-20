"""The board draws again only what changed (ADR-190 5.7, 5.8): a read of the whole list draws no card whose render inputs are the same, and an
event draws only its own card."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from playwright.sync_api import expect

from tests.e2e.helpers import Board

PERSONAL = "/api/settings/personal"
PROBE = """() => document.querySelectorAll(".task-card .task-card__title").forEach((title) => {
  const probe = document.createElement("i");
  probe.dataset.probe = "";
  title.append(probe);
})"""


@pytest.fixture
def personal_off(board: Board) -> Iterator[Board]:
    board.api.put(PERSONAL, json={"mark_resolved_references": False}).raise_for_status()
    yield board
    board.api.put(PERSONAL, json={"mark_resolved_references": False})


def probed(board: Board, title: str) -> bool:
    """Whether the probe put into the card's title is still there (drawing the card again replaces the title's content)."""
    return board.card(title).locator("[data-probe]").count() == 1


def test_a_resume_draws_no_card_that_is_the_same_and_an_event_draws_only_its_card(
    personal_off: Board,
) -> None:
    board = personal_off
    cards = [board.create(title) for title in ("First", "Second", "Third")]
    board.open()
    expect(board.page.locator(".task-card")).to_have_count(3)
    board.page.evaluate(PROBE)

    # A personal setting reads the whole list again; no card of it changed.
    with board.page.expect_response(
        lambda r: r.request.method == "GET" and r.url.split("?")[0].endswith("/api/tasks")
    ):
        board.api.put(PERSONAL, json={"mark_resolved_references": True}).raise_for_status()
    board.page.evaluate(
        "() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))"
    )
    assert [probed(board, title) for title in ("First", "Second", "Third")] == [True, True, True]

    # An event of one card draws that card alone.
    board.patch(cards[1], title="Second renamed")
    expect(board.card("Second renamed")).to_be_visible()
    assert [probed(board, "First"), probed(board, "Third")] == [True, True]
    assert board.card("Second renamed").locator("[data-probe]").count() == 0
