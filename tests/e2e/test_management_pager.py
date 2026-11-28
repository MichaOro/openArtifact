"""The pager of the management pages is a glass bar like the header, never a tint of the flat page colour (ADR-069 §14): the page is a
gradient, so the flat colour showed as a dark strip at the lower edge."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from playwright.sync_api import expect

from tests.e2e.helpers import Board

_STYLE = "(sel) => { const s = getComputedStyle(document.querySelector(sel)); return [s.backgroundColor, s.borderTopWidth]; }"


@pytest.fixture(autouse=True)
def _empty_archive(board: Board) -> Iterator[None]:
    yield
    for task in board.api.get("/api/tasks?archived=only").json():
        board.api.post(f"/api/tasks/{task['id']}/unarchive").raise_for_status()


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_pager_has_the_glass_of_the_header_not_the_page_colour(
    board: Board, theme: str
) -> None:
    for i in range(14):  # more than one page of the smallest page size
        task = board.create(f"Old {i}")
        board.api.post(f"/api/tasks/{task['id']}/archive").raise_for_status()
    board.page.set_viewport_size({"width": 1000, "height": 500})
    board.open()
    board.page.evaluate(f"document.documentElement.setAttribute('data-theme', '{theme}')")
    board.page.locator("[data-board-menu]").click()
    board.page.get_by_role("menuitem", name="Show archive").click()
    expect(board.page.locator(".mg__pager")).to_be_visible()
    pager, border = board.page.evaluate(_STYLE, ".mg__pager")
    header, _ = board.page.evaluate(_STYLE, ".app-header")
    assert pager == header, f"the pager fill {pager} is not the glass of the header {header}"
    assert border == "1px", "the bar has its hairline edge"
