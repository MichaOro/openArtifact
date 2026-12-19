"""A resume of the board and the references (#n) of its cards (ADR-190 5.7): the key that decides whether a card is drawn again covers what the
render reads, including the titles of the cards it refers to.

What a card shows about a referenced card: the board's preview is drawn as plain lines, and ``Board`` has no ``findByNumber``, so "#12" stays plain
text on a card: no link, no title attribute, no tooltip (the dialog resolves the number, the card does not). The test therefore asserts that the
card still shows "#n" as text and never a title, old or new, after the referenced card was renamed while the tab was hidden. The second test counts
the real re-renders of the board's render path with a MutationObserver: only the card that changed is drawn again.

Headless Chromium has no hidden tabs, so the visibility is set the way the browser reports it (see ``test_hidden_tab_stream``)."""

from __future__ import annotations

from playwright.sync_api import expect

from tests.e2e.helpers import Board, eventually

#: Lets a test set the page's visibility the way the browser reports it.
VISIBILITY = """
(() => {
  let state = 'visible';
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => state });
  Object.defineProperty(document, 'hidden', { configurable: true, get: () => state === 'hidden' });
  window.__show = (next) => { state = next; document.dispatchEvent(new Event('visibilitychange')); };
  window.__sources = [];
  const Native = window.EventSource;
  window.EventSource = class extends Native { constructor(...a) { super(...a); window.__sources.push(this); } };
})();
"""
LAST = "window.__sources.at(-1)?.readyState"  # 0 connecting, 1 open, 2 closed: the page's newest stream

#: Counts how often the body of each card is replaced (the board draws a card with `replaceChildren` on its body), by the card's title.
OBSERVE = """() => {
  window.__drawn = {};
  const watch = new MutationObserver((records) => {
    for (const record of records) {
      const title = record.target.closest('.task-card').querySelector('.task-card__title').textContent;
      window.__drawn[title] = (window.__drawn[title] ?? 0) + 1;
    }
  });
  document.querySelectorAll('.task-card__body').forEach((body) => watch.observe(body, { childList: true }));
}"""


def _hide(board: Board) -> None:
    """The tab hides, its stream is closed after the grace period (on the page's fake clock), so nothing reaches it until it is shown again."""
    board.page.evaluate("window.__show('hidden')")
    board.page.clock.fast_forward(16_000)
    expect_stream(board, 2)


def expect_stream(board: Board, state: int) -> None:
    eventually(lambda: board.page.evaluate(LAST), state, page=board.page)


def _shown_again(board: Board) -> None:
    board.page.evaluate("window.__show('visible')")
    expect_stream(board, 1)  # the stream is back: the list was read again


def test_a_card_that_mentions_a_renamed_card_shows_no_stale_title_after_the_resume(
    board: Board,
) -> None:
    board.page.add_init_script(VISIBILITY)
    board.page.clock.install()
    referenced = board.create("Old name")
    number = referenced["number"]
    board.create("Mentions it", body=f"see #{number} for details")
    board.open()
    expect(board.card("Mentions it")).to_be_visible()

    def shown() -> tuple[str, list[str], int]:
        card = board.card("Mentions it")
        titles = card.evaluate(
            "(card) => [...card.querySelectorAll('[title]')].map((e) => e.getAttribute('title'))"
        )
        return card.locator(".task-card__body").inner_text(), titles, card.locator("a.ref").count()

    text, titles, links = shown()
    assert text == f"see #{number} for details"
    assert links == 0, "a card draws the number as text, not as a link"
    assert not any("Old name" in title for title in titles), "no tooltip names the referenced card"

    _hide(board)
    board.patch(referenced, title="New name")
    _shown_again(board)
    expect(board.card("New name")).to_be_visible()

    text, titles, links = shown()
    assert text == f"see #{number} for details"
    assert links == 0
    assert not any("Old name" in title for title in titles), "no stale title on the card"
    assert not any("New name" in title for title in titles), "and the card shows no title at all"


def test_a_resume_draws_exactly_the_cards_whose_render_inputs_changed(board: Board) -> None:
    board.page.add_init_script(VISIBILITY)
    board.page.clock.install()
    referenced = board.create("Referenced", body="a body, so a redraw replaces something")
    board.create("Mentions it", body=f"see #{referenced['number']}")
    unrelated = board.create("Unrelated", body="before")
    board.create("Untouched", body="the same")
    board.open()
    expect(board.page.locator(".task-card")).to_have_count(4)
    board.page.evaluate(OBSERVE)

    _hide(board)
    board.patch(unrelated, body="after")
    _shown_again(board)
    expect(board.card("Unrelated").locator(".task-card__body")).to_have_text("after")
    assert board.page.evaluate("window.__drawn") == {"Unrelated": 1}, (
        "the resume read the whole list and drew only the card that changed"
    )

    board.page.evaluate("window.__drawn = {}")
    _hide(board)
    board.patch(referenced, title="Renamed")
    _shown_again(board)
    expect(board.card("Renamed")).to_be_visible()
    drawn = board.page.evaluate("window.__drawn")
    assert drawn == {"Renamed": 1, "Mentions it": 1}, (
        "the renamed card, and the card that refers to it (its key covers the title), nothing else"
    )
