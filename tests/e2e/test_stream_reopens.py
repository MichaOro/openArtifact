"""A stream that the browser closed for good while the session is valid opens again (ADR-194 5.4).

After one refused reconnect (the server answers 500 or 503) the browser's EventSource is closed for good and never retries. The page
used to say "Live updates stopped" and miss every change another client made, although the session was fine. It now asks the session
once; on a 204 it opens the stream again after a pause (3 s, then doubling up to 60 s), and the notice shows only while the stream is
down."""

from __future__ import annotations

import httpx
import pytest
from playwright.sync_api import Page, Route, expect

OTHER = "Created by another client 4e2a"
STREAM = "**/api/events*"
# an open stream that ends at once: the browser reconnects after the 50 ms the stream asks for
OPEN_THEN_END = "retry: 50\n\n: open\n\n"


def _refuse_one_reconnect(page: Page) -> list[str]:
    """The first connection opens and ends, the reconnect is refused with a 503 (the browser closes the stream for good), every later
    connection goes to the real server. Returns the answers given, in order."""
    given: list[str] = []

    def handle(route: Route) -> None:
        if not given:
            given.append("open")
            route.fulfill(
                status=200, headers={"content-type": "text/event-stream"}, body=OPEN_THEN_END
            )
        elif given == ["open"]:
            given.append("503")
            route.fulfill(status=503, body="{}")
        else:
            given.append("real")
            route.continue_()

    page.route(STREAM, handle)
    return given


@pytest.mark.slow(reason="waits the 3 s pause before the stream opens again")
def test_a_refused_reconnect_with_a_good_session_opens_the_stream_again_and_the_board_catches_up(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    given = _refuse_one_reconnect(page)
    page.goto(base_url)
    expect(page.locator(".lane")).to_have_count(3)
    page.wait_for_function("() => document.querySelector('[data-alert]:not([hidden])') !== null")
    assert given[:2] == ["open", "503"]  # the stream is closed for good, the session is fine
    api.post("/api/tasks", json={"title": OTHER}).raise_for_status()  # another client
    expect(page.locator(".task-card", has_text=OTHER)).to_be_visible(timeout=15_000)
    assert "real" in given
    assert (
        page.locator("[data-alert]:not([hidden])").count() == 0
    )  # the notice shows only while the stream is down
