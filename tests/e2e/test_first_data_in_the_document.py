"""The small answers a page asks first travel with its HTML (performance initiative; web/first_data.py, static/js/http.js): the page draws from them and
does not ask the network for them. What the board's stream could not hear between the HTML and its opening is read again after the start has shown it,
so nothing is lost: a lane renamed in that gap shows its new name."""

from __future__ import annotations

import re

import httpx
from playwright.sync_api import Page, Route, expect

from tests.e2e.helpers import Board

BOARD_FIRST = (
    "/api/settings/personal",
    "/api/board/states",
    "/api/board/labels",
    "/api/board/sort",
    "/api/lanes",
    "/api/board/lane-header",
    "/api/artifact-fields",
)


def _asked(page: Page) -> list[str]:
    """The GETs of the page to ``/api`` (path and query), in order."""
    asked: list[str] = []
    page.on(
        "request",
        lambda r: (
            asked.append(re.sub(r"^https?://[^/]+", "", r.url))
            if r.method == "GET" and "/api/" in r.url
            else None
        ),
    )
    return asked


def test_the_board_does_not_ask_for_its_first_answers_before_the_stream_has_opened(
    board: Board,
) -> None:
    page = board.page
    asked = _asked(page)
    held: list[Route] = []
    page.route("**/api/events*", lambda route: held.append(route))
    page.goto(board.base_url)
    expect(page.locator(".lane")).to_have_count(3)
    board.settled()
    page.wait_for_function("() => true")
    assert held, "the page asked for the stream"
    before = [url for url in asked if url in BOARD_FIRST]
    assert before == [], "the first HTML had them: no request for any of the seven"
    assert any(url.startswith("/api/tasks") for url in asked), "the cards are still a request"
    for route in held:
        route.continue_()
    page.wait_for_load_state("networkidle")
    after = [url for url in asked if url in BOARD_FIRST]
    assert sorted(after) == sorted(set(BOARD_FIRST) - {"/api/settings/personal"}), (
        "the stream's open reads again what the HTML could be older than; the personal settings are not read again"
    )


def test_a_lane_renamed_between_the_html_and_the_stream_shows_its_new_name(
    board: Board, api: httpx.Client
) -> None:
    page = board.page
    held: list[Route] = []
    page.route("**/api/events*", lambda route: held.append(route))
    board.open()  # the HTML names the lanes as they are; the stream is held, as on a slow link
    page.wait_for_function("() => true")
    assert held, "the page asked for the stream"
    lane = api.get("/api/lanes").json()[0]
    api.put(f"/api/lanes/{lane['id']}", json={"title": "Renamed in the gap"}).raise_for_status()
    expect(page.locator(f'[data-lane="{lane["id"]}"] [data-lane-name]')).not_to_have_text(
        "Renamed in the gap"
    )  # nobody told the page
    for route in held:
        route.continue_()
    expect(page.locator(f'[data-lane="{lane["id"]}"] [data-lane-name]')).to_have_text(
        "Renamed in the gap"
    )


def _load(page: Page, base_url: str, path: str) -> list[str]:
    """Every GET to ``/api`` the page makes while it loads ``path``, until the network is quiet."""
    asked = _asked(page)
    page.goto(f"{base_url}{path}")
    page.wait_for_load_state("networkidle")
    return asked


def test_the_management_pages_do_not_ask_for_their_tags(page: Page, base_url: str) -> None:
    assert "/api/tags/pipelines" not in _load(page, base_url, "/pipelines")
    assert "/api/tags/actions" not in _load(page, base_url, "/actions")


def test_the_guards_page_does_not_ask_for_its_schema_actions_lanes_and_tags(
    page: Page, base_url: str
) -> None:
    asked = _load(page, base_url, "/guards")
    for url in (
        "/api/tags/guards",
        "/api/rules/schemas/guard",
        "/api/actions?purpose=guard",
        "/api/lanes",
    ):
        assert url not in asked, url
    assert any(url.startswith("/api/guards") for url in asked), (
        "the guards themselves are a request"
    )


def test_the_general_tab_does_not_ask_for_its_form_and_asks_for_its_values_only_when_the_stream_opens(
    page: Page, base_url: str
) -> None:
    asked = _asked(page)
    held: list[Route] = []
    page.route("**/api/events*", lambda route: held.append(route))
    page.goto(f"{base_url}/settings/personal")
    expect(page.locator("[data-form='general']")).to_be_visible()
    expect(page.locator("[data-form='general'] .field").first).to_be_visible()
    page.wait_for_function("() => true")
    assert held, "the page asked for the stream"
    assert [u for u in asked if u in ("/api/settings/personal", "/api/forms/personal")] == [], (
        "the first HTML has the values and the form of the tab"
    )
    for route in held:
        route.continue_()
    page.wait_for_load_state("networkidle")
    assert [u for u in asked if u == "/api/settings/personal"] == ["/api/settings/personal"], (
        "the stream's open reads the values again (the HTML is older than the stream)"
    )
    assert "/api/forms/personal" not in asked
