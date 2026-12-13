"""A tab in the background does not hold the event stream: a browser keeps six connections per host across all tabs, and every open tab used to hold
one. A hidden tab closes its stream after a grace period and opens it again when it is shown, and what changed meanwhile is read again (the board
resyncs on every (re)connect). The other tab, which stays visible, keeps its stream and hears the change live.

Headless Chromium has no hidden tabs (every page reports ``visible``), so the page's visibility is set the way the browser reports it: the
``visibilityState`` of the document is overridden and ``visibilitychange`` is dispatched. The grace period of 15 seconds runs on the page's
fake clock (``page.clock``), so the test does not wait for it."""

from __future__ import annotations

from playwright.sync_api import Page, expect

from tests.e2e.helpers import Board, eventually

#: Keeps every EventSource of the page, and lets a test set the visibility the way the browser reports it.
SPY = """
(() => {
  const Native = window.EventSource;
  window.__sources = [];
  window.EventSource = class extends Native { constructor(...a) { super(...a); window.__sources.push(this); } };
  let state = 'visible';
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => state });
  Object.defineProperty(document, 'hidden', { configurable: true, get: () => state === 'hidden' });
  window.__show = (next) => { state = next; document.dispatchEvent(new Event('visibilitychange')); };
})();
"""

#: The ready states of the page's streams, oldest first (0 connecting, 1 open, 2 closed).
STATES = "window.__sources.map((source) => source.readyState)"


def test_a_hidden_tab_lets_go_of_its_stream_and_reads_the_changes_when_shown(board: Board) -> None:
    hidden = board.page
    other = hidden.context.new_page()
    for page in (hidden, other):
        page.add_init_script(SPY)
    hidden.clock.install()
    board.open()
    other.goto(board.base_url)
    expect(other.locator(".lane")).to_have_count(3)
    for page in (hidden, other):
        _states(page, [1])

    hidden.evaluate("window.__show('hidden')")
    hidden.clock.fast_forward(5_000)
    assert hidden.evaluate(STATES) == [1], "the stream stays open during the grace period"
    hidden.clock.fast_forward(11_000)
    _states(hidden, [2])
    assert other.evaluate(STATES) == [1], "the tab that stays visible keeps its stream"

    board.create("Made while hidden", "backlog")
    expect(other.locator(".task-card__title", has_text="Made while hidden")).to_be_visible()
    assert _count(hidden, "Made while hidden") == 0, "the paused tab was told nothing"

    hidden.evaluate("window.__show('visible')")
    _states(hidden, [2, 1])
    expect(board.card("Made while hidden")).to_be_visible()  # read again when the stream was back


def test_a_tab_that_is_shown_within_the_grace_period_keeps_its_stream(board: Board) -> None:
    board.page.add_init_script(SPY)
    board.page.clock.install()
    board.open()
    _states(board.page, [1])
    board.page.evaluate("window.__show('hidden')")
    board.page.clock.fast_forward(10_000)
    board.page.evaluate("window.__show('visible')")
    board.page.clock.fast_forward(20_000)
    assert board.page.evaluate(STATES) == [1]


def _states(page: Page, expected: list[int]) -> None:
    """The ready states of the page's streams become `expected` (the page's script cannot be waited for: its content security policy forbids it)."""
    eventually(lambda: page.evaluate(STATES), expected, page=page)


def _count(page: Page, title: str) -> int:
    return page.locator(".task-card__title", has_text=title).count()
