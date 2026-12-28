"""The shell's state is in the first HTML (performance initiative): the STOP banner, what was missed on watched cards and the unseen findings of the start
are known when the page arrives, so the three requests leave every page's load and nothing moves when they would have arrived.

Measured with the browser's own layout-shift entries (their sum is 0) and with the requests of the load (none for the three). STOP is a safety control:
its banner is also checked with the page's scripts held back, because it must be visible without script."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import Page, Route, expect

from tests.e2e.conftest import _serve
from tests.e2e.helpers import Board, settle
from tests.e2e.test_card_watch import MISSED, _miss

STOP = "/api/settings/stop"
BANNER = "[data-stop-banner]"
#: The scripts that run before the first paint (theme.js, nav-section.js, assistant/early.js) are the first paint's: they are not held.
BEFORE_PAINT = re.compile(r"/js/(theme|nav-section|assistant/early)\.js")
THE_THREE = re.compile(r"/api/(settings/stop|notifications/missed|startup-findings)(\?|$)")

#: The layout shifts of the page outside the board, counted by the browser from the start of the document (``buffered`` includes the ones before this
#: runs). The board draws its own cards and empty lanes after its script has run (about 0.01 in all, whatever the shell shows); that is the board's, not
#: the shell's, so a shift all of whose sources are inside ``.board`` is not counted. Anything else that moves, the shell, the header, the content
#: around, is.
SHIFT_OBSERVER = """
window.__shift = 0;
window.__shifted = [];
new PerformanceObserver((list) => {
  for (const entry of list.getEntries()) {
    if (entry.hadRecentInput) continue;
    const outside = entry.sources.filter((s) => !(s.node && s.node.nodeType === 1 ? s.node : s.node && s.node.parentElement)?.closest('.board'));
    if (!outside.length) continue;
    window.__shift += entry.value;
    window.__shifted.push([entry.value, outside.map((s) => s.node?.className || s.node?.nodeName || '?')]);
  }
}).observe({ type: 'layout-shift', buffered: true });
"""


def _asked_for_the_three(page: Page) -> list[str]:
    asked: list[str] = []
    page.on(
        "request",
        lambda request: (
            asked.append(f"{request.method} {request.url}")
            if request.method == "GET" and THE_THREE.search(request.url)
            else None
        ),
    )
    return asked


@pytest.fixture
def stopped(api: httpx.Client) -> Iterator[None]:
    api.put("/api/settings/personal", json={"show_stop_switch": True}).raise_for_status()
    api.put(STOP, json={"active": True}).raise_for_status()
    yield
    api.put(STOP, json={"active": False}).raise_for_status()
    api.put("/api/settings/personal", json={"show_stop_switch": False}).raise_for_status()


def test_the_stop_banner_is_there_without_script_and_neither_moves_nor_asks_when_the_page_has_run(
    board: Board, stopped: None
) -> None:
    page = board.page
    page.add_init_script(SHIFT_OBSERVER)
    asked = _asked_for_the_three(page)
    held: list[Route] = []
    holding = True

    def hold(route: Route) -> None:
        if holding and not BEFORE_PAINT.search(route.request.url):
            held.append(route)
        else:
            route.continue_()

    page.route(re.compile(r"/static/.*\.m?js(\?.*)?$"), hold)
    page.goto(board.base_url, wait_until="commit")
    page.wait_for_function(
        "() => document.readyState !== 'loading' && [...document.querySelectorAll('link[rel=stylesheet]')].every((l) => l.sheet)"
    )
    banner = page.locator(BANNER)
    expect(banner).to_be_visible()  # no script of the page has run
    expect(banner.locator("[data-stop-off]")).to_be_visible()
    first = banner.bounding_box()
    assert first and first["height"] > 0
    assert asked == []

    holding = False
    for route in held:
        route.continue_()
    page.unroute(re.compile(r"/static/.*\.m?js(\?.*)?$"))
    expect(page.locator(".lane")).to_have_count(3)
    board.settled()
    settle(page)
    expect(banner).to_be_visible()
    assert banner.bounding_box() == first, "the banner did not move or change its size"
    assert page.evaluate("window.__shift") == 0, page.evaluate("window.__shifted")
    assert asked == [], "the state was in the HTML, so no page asked for it"


def test_the_banner_still_follows_the_live_changes_and_a_page_opened_on_stop_off_has_none(
    board: Board, api: httpx.Client
) -> None:
    board.open()
    expect(board.page.locator(BANNER)).to_be_hidden()
    api.put("/api/settings/personal", json={"show_stop_switch": True}).raise_for_status()
    try:
        api.put(STOP, json={"active": True}).raise_for_status()
        expect(board.page.locator(BANNER)).to_be_visible()
        api.put(STOP, json={"active": False}).raise_for_status()
        expect(board.page.locator(BANNER)).to_be_hidden()
    finally:
        api.put(STOP, json={"active": False}).raise_for_status()
        api.put("/api/settings/personal", json={"show_stop_switch": False}).raise_for_status()


def test_the_missed_notifications_are_in_the_first_html_and_the_page_does_not_ask_for_them(
    board: Board,
) -> None:
    first, second = _miss(board)
    page = board.page
    page.add_init_script(SHIFT_OBSERVER)
    asked = _asked_for_the_three(page)
    board.open()
    box = page.locator(MISSED)
    expect(box).to_be_visible()
    expect(box.locator("[data-missed-card]")).to_have_count(2)
    expect(box.locator("[data-missed-card]").nth(0)).to_have_text(f"#{second['number']}")
    settle(page)
    assert page.evaluate("window.__shift") == 0, page.evaluate("window.__shifted")
    assert asked == [], "what was missed came with the page"
    # a reload asks the server again: what was missed stays until it is seen, and a close acknowledges it
    box.get_by_role("button", name="Close the missed notifications").click()
    expect(box).to_have_count(0)
    page.reload()
    expect(page.locator(".lane")).to_have_count(3)
    expect(page.locator(MISSED)).to_have_count(0)
    assert first["number"] != second["number"]


# ── the findings of the start ─────────────────────────────────────────


@pytest.fixture(scope="module")
def findings_data(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("shell-state-findings")


@pytest.fixture(scope="module")
def findings_url(findings_data: Path) -> Iterator[str]:
    # the two misspelled names are on purpose: each unknown OPENARTIFACT_* name is a startup finding
    yield from _serve(findings_data, log_levle="info", prot="2910")


@pytest.fixture
def unseen(findings_url: str, findings_data: Path) -> str:
    with sqlite3.connect(findings_data / "openartifact.db", timeout=20) as conn:
        conn.execute("UPDATE startup_findings SET acknowledged_at = NULL")
    return findings_url


@pytest.fixture
def seen_again(findings_data: Path) -> Callable[[], None]:
    def reset() -> None:
        with sqlite3.connect(findings_data / "openartifact.db", timeout=20) as conn:
            conn.execute("UPDATE startup_findings SET acknowledged_at = NULL")

    return reset


def test_the_findings_are_in_the_first_html_the_window_opens_without_asking_and_nothing_moves(
    page: Page, unseen: str
) -> None:
    page.add_init_script(SHIFT_OBSERVER)
    asked = _asked_for_the_three(page)
    response = page.goto(f"{unseen}/")
    assert response is not None
    assert 'id="shell-state"' in response.text() and "LOG_LEVLE" in response.text(), (
        "in the first HTML"
    )
    window = page.locator("#system-modal")
    expect(window).to_be_visible()
    expect(window.locator(".long-row")).to_have_count(2)
    expect(window.locator(".modal__title")).to_have_text("System findings (2)")
    settle(page)
    assert page.evaluate("window.__shift") == 0, page.evaluate("window.__shifted")
    assert asked == [], "the findings came with the page"
    # a finding acknowledged on purpose is stored and does not come back with the next page
    expect(window).to_have_attribute(
        "data-armed", "true"
    )  # a click before the window is armed is ignored on purpose
    window.get_by_role("button", name="Acknowledge all").click()
    expect(window).to_be_hidden()
    page.reload()
    expect(page.locator(".app-shell")).to_be_visible()
    expect(page.locator("#system-modal")).to_be_hidden()
    assert httpx.get(f"{unseen}/api/startup-findings").json() == []


def test_a_stop_switched_on_between_the_html_and_the_event_stream_still_shows_and_is_not_read_again(
    board: Board, api: httpx.Client
) -> None:
    page = board.page
    asked = _asked_for_the_three(page)
    held: list[Route] = []
    page.route("**/api/events*", lambda route: held.append(route))
    api.put("/api/settings/personal", json={"show_stop_switch": True}).raise_for_status()
    try:
        board.open()  # the HTML says STOP is off; the stream is held, as on a slow link
        expect(page.locator(BANNER)).to_be_hidden()
        page.wait_for_function("() => true")
        assert held, "the page asked for the stream"
        api.put(STOP, json={"active": True}).raise_for_status()  # nobody hears it
        for route in held:
            route.continue_()
        expect(page.locator(BANNER)).to_be_visible()  # the stream's first frame says it
        assert asked == [], "the stream told the page; it did not read the state"
    finally:
        api.put(STOP, json={"active": False}).raise_for_status()
        api.put("/api/settings/personal", json={"show_stop_switch": False}).raise_for_status()
