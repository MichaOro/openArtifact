"""The executions page asks for its first page of rows at once and does not wait for its own parts (performance initiative, ADR-190): the parts of
another distribution (here the example's column, filter and tile modules) load beside the request, and the table is drawn once, when both are
there. A parameter in the address that only a part knows (an extra filter) is the exception: its filter must be known before the first request."""
# ruff: noqa: F811

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
from playwright.sync_api import Page, Request, Route, expect

from tests.e2e.test_executions_slots import (  # noqa: F401  (the fixtures of the example distribution; a test names them as parameters, hence F811 below)
    one_run,
    with_example,
)

COLUMN = "**/static/**/notes/executions-column.js"
FILTER = "**/static/**/notes/executions-filter.js"


def _is_list(request: Request) -> bool:
    """The page's first page of rows (50), not the shell's count of unseen executions, which asks the same route for 200."""
    return _is_list_url(request.url)


def _is_list_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.path == "/api/executions" and parse_qs(parsed.query).get("limit") == ["50"]


class Held:
    """Holds the requests of a module until `release`; one that arrives after the release goes through at once."""

    def __init__(self, page: Page, pattern: str) -> None:
        self.page = page
        self.routes: list[Route] = []
        self.open = False
        page.route(pattern, self._handle)

    def _handle(self, route: Route) -> None:
        if self.open:
            route.continue_()
        else:
            self.routes.append(route)

    def held(self) -> int:
        """How many requests are held now (the browser's events are taken in first)."""
        self.page.evaluate("0")
        return len(self.routes)

    def release(self) -> None:
        self.open = True
        for route in self.routes:
            route.continue_()
        self.routes.clear()


def _watch(page: Page) -> list[Request]:
    lists: list[Request] = []
    page.on("request", lambda r: lists.append(r) if _is_list(r) else None)
    return lists


def test_the_rows_are_asked_for_while_a_part_is_still_loading(
    page: Page, with_example: str, one_run: dict[str, Any]
) -> None:
    held = Held(page, COLUMN)
    lists = _watch(page)
    with page.expect_request(_is_list), page.expect_request(COLUMN):
        page.goto(f"{with_example}/executions", wait_until="commit")
    # the request has left; the column module has not been let through, so nothing is drawn yet
    assert held.held() == 1
    expect(page.locator(".ex-row")).to_have_count(0)
    held.release()
    row = page.locator(".ex-row")
    expect(row).to_have_count(1)
    expect(row.locator("[data-column=notes]")).to_have_text("No notes on #1")
    assert len(lists) == 1  # the first page is asked for once: the table is not drawn a second time


def test_the_filters_of_the_address_are_in_the_first_request(
    page: Page, with_example: str, one_run: dict[str, Any]
) -> None:
    held = Held(page, COLUMN)
    with page.expect_request(_is_list) as first:
        page.goto(f"{with_example}/executions?status=done&range=24h", wait_until="commit")
    query = parse_qs(urlparse(first.value.url).query)
    assert query["status"] == ["done"]
    assert "since" in query  # the range of the address is worked out for the first request
    assert query["limit"] == ["50"]
    held.release()
    expect(page.locator(".ex-row")).to_have_count(1)


def test_a_parameter_that_only_a_part_knows_waits_for_the_parts(
    page: Page, with_example: str, one_run: dict[str, Any]
) -> None:
    held = Held(page, FILTER)
    lists = _watch(page)
    with page.expect_request(FILTER):
        page.goto(f"{with_example}/executions?notes=with", wait_until="commit")
    page.wait_for_load_state("domcontentloaded")
    assert lists == []  # without the filter module the page cannot tell what `notes` means
    with page.expect_request(_is_list):
        held.release()
    expect(page.locator(".ex-row")).to_have_count(1)
    assert len(lists) == 1
    assert parse_qs(urlparse(lists[0].url).query)["notes"] == ["with"]


def test_a_part_that_fails_does_not_stop_the_rows(
    page: Page, with_example: str, one_run: dict[str, Any]
) -> None:
    page.route(COLUMN, lambda route: route.fulfill(status=404, body=""))
    lists = _watch(page)
    page.goto(f"{with_example}/executions")
    row = page.locator(".ex-row")
    expect(row).to_have_count(1)
    expect(row.locator("[data-open]")).to_have_text("#1")
    assert len(lists) == 1


def test_a_failing_first_request_shows_the_alert_and_retry_asks_again(
    page: Page, with_example: str, one_run: dict[str, Any]
) -> None:
    answers: list[int] = []

    def fail_once(route: Route) -> None:
        answers.append(1)
        if len(answers) == 1:
            route.fulfill(status=500, content_type="application/json", body='{"detail":"down"}')
        else:
            route.continue_()

    page.route(_is_list_url, fail_once)
    page.goto(f"{with_example}/executions")
    alert = page.locator("[data-alert]")
    expect(alert).to_be_visible()
    alert.get_by_role("button", name="Retry").click()
    expect(page.locator(".ex-row")).to_have_count(1)
    assert len(answers) == 2


def test_without_a_distribution_the_rows_are_asked_for_once(page: Page, base_url: str) -> None:
    with httpx.Client(base_url=base_url) as client:
        client.get("/api/executions")
    lists = _watch(page)
    page.goto(f"{base_url}/executions")
    expect(page.locator("[data-count]")).not_to_have_text("")
    assert len(lists) == 1
