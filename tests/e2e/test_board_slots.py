"""The slots of the board in the browser (ADR-131, addendum 27): the parts of another distribution (a chip on the cards, an item in the board's
menu) run and draw; an installation whose layout file hides hidable parts gets a board without console errors and without those parts, with the
rest of it working."""

from __future__ import annotations

from collections.abc import Iterator

import httpx
import pytest
from playwright.sync_api import ConsoleMessage, Page, expect

from tests.e2e.conftest import BACKEND_DIR, _serve

EXAMPLE = BACKEND_DIR / "examples" / "notes-distribution"


@pytest.fixture
def with_example(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Iterator[str]:
    """A server that has the example distribution (its source path and a minimal entry-point record are on the server's path)."""
    info = tmp_path_factory.mktemp("site") / "openartifact_notes_example-0.1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: openartifact-notes-example\nVersion: 0.1.0\n"
    )
    (info / "entry_points.txt").write_text(
        "[openartifact.distributions]\nnotes = openartifact_notes_example:distribution\n"
    )
    monkeypatch.setenv("PYTHONPATH", f"{info.parent}:{EXAMPLE}")
    yield from _serve(tmp_path_factory.mktemp("data-board-example"))


@pytest.fixture
def trimmed(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """A server whose layout file hides the bin of the cards, the chips, two items of the board's menu, the lane's Rename and the fields window."""
    layout = tmp_path_factory.mktemp("layout") / "layout.yaml"
    layout.write_text(
        "hide:\n"
        "  openartifact.board.card-actions: [delete]\n"
        "  openartifact.board.card-parts: [chips]\n"
        "  openartifact.board.menu: [archive, fields]\n"
        "  openartifact.board.lane-tools: [rename]\n"
        "  openartifact.board.windows: [fields]\n"
        "  openartifact.board.toolbar: [add-lane]\n"
    )
    yield from _serve(tmp_path_factory.mktemp("data-board-trimmed"), layout=str(layout))


def watch(page: Page) -> list[str]:
    problems: list[str] = []
    page.on("pageerror", lambda error: problems.append(str(error)))

    def on_console(message: ConsoleMessage) -> None:
        if message.type == "error":
            problems.append(message.text)

    page.on("console", on_console)
    return problems


def make_cards(url: str, count: int) -> None:
    with httpx.Client(base_url=url, verify=False) as api:
        lane = api.get("/api/lanes").json()[0]["id"]
        for number in range(1, count + 1):
            api.post(
                "/api/tasks", json={"title": f"Card {number}", "status": lane}
            ).raise_for_status()


def test_a_chip_and_a_menu_item_of_another_distribution_are_drawn_and_work(
    page: Page, with_example: str
) -> None:
    make_cards(with_example, 5)
    problems = watch(page)
    page.goto(with_example)
    cards = page.locator(".board .task-card")
    expect(cards).to_have_count(5)
    # the example's chip is on the fifth card only (its function decides per card), after the card's own chips
    chips = page.locator('.task-card__tags [data-chip-kind="extra"]')
    expect(chips).to_have_count(1)
    expect(chips).to_have_text("Notes")
    expect(cards.filter(has=chips)).to_contain_text("Card 5")
    page.locator("[data-board-menu]").click()
    items = page.get_by_role("menuitem")
    expect(items).to_have_text(
        ["Artifact fields", "Reorganize lanes", "Show archive", "Notes", "Settings"]
    )
    items.filter(has_text="Notes").click()
    expect(page.locator("[data-live-region]")).to_have_text("The notes menu item was chosen.")
    # the built-in parts still work after a foreign one ran
    page.locator("[data-board-menu]").click()
    page.get_by_role("menuitem", name="Show archive").click()
    expect(page.locator("[data-archive-view]")).to_be_visible()
    assert problems == []


def test_hidden_parts_leave_a_working_board_without_console_errors(
    page: Page, trimmed: str
) -> None:
    make_cards(trimmed, 2)
    problems = watch(page)
    page.goto(trimmed)
    cards = page.locator(".board .task-card")
    expect(cards).to_have_count(2)
    expect(page.locator("[data-delete-task]")).to_have_count(0)  # no bin on a card
    expect(page.locator("[data-add-lane]")).to_have_count(0)
    expect(page.locator("#fields-modal")).to_have_count(0)
    expect(page.locator("#page-modules")).to_have_count(1)  # the page is told what is hidden
    page.locator("[data-board-menu]").click()
    expect(page.get_by_role("menuitem")).to_have_text(["Reorganize lanes", "Settings"])
    page.keyboard.press("Escape")
    # the Delete key goes with the bin: it does not open the question
    cards.first.focus()
    page.keyboard.press("Delete")
    expect(page.locator("#delete-task-modal")).not_to_be_visible()
    expect(cards).to_have_count(2)
    # the lane's menu has no Rename (the other items stay) and a card still opens
    page.locator("[data-lane-menu]").first.click()
    expect(page.get_by_role("menuitem")).to_have_text(["Settings", "Delete"])
    page.keyboard.press("Escape")
    cards.first.click()
    expect(page.locator("#create-task-modal")).to_be_visible()
    assert problems == []
