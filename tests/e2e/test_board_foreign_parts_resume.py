"""A card that another distribution adds a chip or a button to is drawn again when what the part answers changed (ADR-190 5.7). The parts of
``tests/e2e/probe_distribution`` answer from ``window.__probe``, a value outside the card; a resume of the board reads the list again, and every
card of it is the same as the one on the page."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import _serve
from tests.e2e.helpers import Board

PROBE = Path(__file__).parent / "probe_distribution"
PERSONAL = "/api/settings/personal"
CHIPS = '.task-card__tags [data-chip-kind="extra"]'
ACTION = ".task-card__actions button"


@pytest.fixture
def probe_url(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Iterator[str]:
    """A server that has the probe distribution (its source path and a minimal entry-point record are on the server's path)."""
    info = tmp_path_factory.mktemp("site") / "openartifact_probe-0.1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: openartifact-probe\nVersion: 0.1.0\n"
    )
    (info / "entry_points.txt").write_text(
        "[openartifact.distributions]\nprobe = openartifact_probe:distribution\n"
    )
    monkeypatch.setenv("PYTHONPATH", f"{info.parent}:{PROBE}")
    yield from _serve(tmp_path_factory.mktemp("data-board-probe"))


@pytest.fixture
def board(page: Page, probe_url: str) -> Iterator[Board]:
    with httpx.Client(base_url=probe_url, verify=False) as api:
        yield Board(page, probe_url, api)


def resume(board: Board, setting: bool) -> None:
    """The page reads the whole list again (a personal setting changes), and the answer is drawn."""
    with board.page.expect_response(
        lambda r: r.request.method == "GET" and r.url.split("?")[0].endswith("/api/tasks")
    ):
        board.api.put(PERSONAL, json={"mark_resolved_references": setting}).raise_for_status()
    board.page.evaluate(
        "() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))"
    )


def test_a_chip_of_a_foreign_part_follows_its_answer_when_the_board_resumes(board: Board) -> None:
    board.create("First")
    board.create("Second")
    board.page.add_init_script("window.__probe = { chip: 'old answer' }")
    board.open()
    expect(board.page.locator(CHIPS)).to_have_text(["old answer", "old answer"])

    board.page.evaluate("window.__probe.chip = 'new answer'")
    resume(board, True)
    expect(board.page.locator(CHIPS)).to_have_text(["new answer", "new answer"])

    board.page.evaluate("window.__probe.chip = null")
    resume(board, False)
    expect(board.page.locator(CHIPS)).to_have_count(0)


def test_a_button_of_a_foreign_part_follows_its_label_when_the_board_resumes(board: Board) -> None:
    board.create("First")
    board.page.add_init_script("window.__probe = { label: 'Old label' }")
    board.open()
    button = board.page.locator(ACTION)
    expect(button).to_have_attribute("aria-label", "Old label")

    board.page.evaluate("window.__probe.label = 'New label'")
    resume(board, True)
    expect(button).to_have_attribute("aria-label", "New label")
    expect(button).to_have_attribute("title", "New label")


def test_a_card_whose_foreign_answer_is_the_same_is_not_drawn_again(board: Board) -> None:
    board.create("First")
    board.create("Second")
    board.page.add_init_script("window.__probe = { chip: 'same answer' }")
    board.open()
    expect(board.page.locator(CHIPS)).to_have_count(2)
    board.page.evaluate(
        """() => document.querySelectorAll(".task-card .task-card__title").forEach((title) => {
  const probe = document.createElement("i");
  probe.dataset.probe = "";
  title.append(probe);
})"""
    )
    resume(board, True)
    assert board.page.locator("[data-probe]").count() == 2
