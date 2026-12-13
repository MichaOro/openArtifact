"""The pager of the management pages has no background (ADR-069 §14). The first answer (the glass of the header, the premise of the earlier version of
this test) was replaced by the owner's decision: any fill on the bar is a tint against the gradient of the page. So the bar is transparent, has no
backdrop filter, does not stick, and, as nothing may run under it, it does not cover the last card."""

from __future__ import annotations

import re
from collections.abc import Iterator

import pytest
from playwright.sync_api import expect

from tests.e2e.helpers import Board

_STYLE = "(sel) => { const s = getComputedStyle(document.querySelector(sel)); return [s.backgroundColor, s.backdropFilter, s.position]; }"
_BOXES = """() => {
  const cards = [...document.querySelectorAll('.mg__list > *')];
  const last = cards[cards.length - 1].getBoundingClientRect();
  const pager = document.querySelector('.mg__pager').getBoundingClientRect();
  return [last.bottom, pager.top];
}"""


@pytest.fixture(autouse=True)
def _empty_archive(board: Board) -> Iterator[None]:
    yield
    for task in board.api.get("/api/tasks?archived=only").json():
        board.api.post(f"/api/tasks/{task['id']}/unarchive").raise_for_status()


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_pager_has_no_background_and_covers_no_card(board: Board, theme: str) -> None:
    for i in range(14):  # more than one page of the smallest page size
        task = board.create(f"Old {i}")
        board.api.post(f"/api/tasks/{task['id']}/archive").raise_for_status()
    board.page.set_viewport_size({"width": 1000, "height": 500})
    board.open()
    board.page.evaluate(f"document.documentElement.setAttribute('data-theme', '{theme}')")
    board.page.locator("[data-board-menu]").click()
    board.page.get_by_role("menuitem", name="Show archive").click()
    expect(board.page.locator(".mg__pager")).to_be_visible()
    # the pager stands ("0-0 of 0") before the archive has loaded its rows: the boxes are read once the 14 are there
    expect(board.page.locator(".mg__pager .mg__count")).to_have_text(re.compile(r" of 14$"))
    background, backdrop, position = board.page.evaluate(_STYLE, ".mg__pager")
    assert background == "rgba(0, 0, 0, 0)", f"the pager has a fill: {background}"
    assert backdrop == "none", f"the pager blurs what is behind it: {backdrop}"
    assert position != "sticky", "a bar without a fill must not stick over the cards"
    board.page.locator(".mg__pager").scroll_into_view_if_needed()
    last_bottom, pager_top = board.page.evaluate(_BOXES)
    assert last_bottom <= pager_top + 0.5, "the last card runs under the pager"
