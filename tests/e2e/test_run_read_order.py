"""The page's reads of every run (the early one asked with the cards, and the one asked when the event stream opens) and what happens to a run
while an answer is on its way: an answer read before a run began, was stopped or was told by an event must not put what it read over it."""

from __future__ import annotations

import re

import httpx
from playwright.sync_api import APIResponse, Locator, Page, Route, expect

from tests.e2e.helpers import Board, eventually
from tests.helpers import slow_pipeline

LOCKED = re.compile(r"task-card--locked")
RUNS = "**/api/runs*"


class RunRead:
    """Holds the ``nth`` ``GET /api/runs`` of the page after the server has read the runs (``route.fetch``), and lets the answer go on request."""

    def __init__(self, page: Page, nth: int) -> None:
        self.page = page
        self.nth = nth
        self.seen = 0
        self.route: Route | None = None
        self.answer: APIResponse | None = None
        page.route(RUNS, self._handle)

    def _handle(self, route: Route) -> None:
        if route.request.method != "GET" or route.request.url.split("?")[0].endswith("/run"):
            route.continue_()
            return
        self.seen += 1
        if self.seen != self.nth:
            route.continue_()
            return
        self.answer = route.fetch()  # the server reads the runs now
        self.route = route  # and the answer is kept back

    def wait_held(self) -> None:
        eventually(lambda: self.route is not None, True, page=self.page)

    def release(self) -> None:
        assert self.route is not None and self.answer is not None, "the read was not held"
        self.route.fulfill(response=self.answer)
        # a request of the page that is asked after the held answer went out ends after it: what the page does with the answer is done by then
        self.page.evaluate("fetch('/api/runs?view=board').then((response) => response.json())")


class Stream:
    """Holds the opening of the event stream; ``open`` lets it open and stay silent."""

    def __init__(self, page: Page) -> None:
        self.page = page
        self.held: list[Route] = []
        page.route("**/api/events*", lambda route: self.held.append(route))

    def wait_held(self) -> None:
        eventually(lambda: len(self.held) >= 1, True, page=self.page)

    def open(self) -> None:
        for route in self.held:
            route.fulfill(
                status=200,
                headers={"content-type": "text/event-stream", "cache-control": "no-store"},
                body="retry: 600000\n\n",  # open, and silent: no frame, no reconnect for ten minutes
            )


def _line(board: Board) -> Locator:
    return board.card("Item").locator(".task-card__run")


def test_a_run_that_an_event_told_is_not_replaced_by_the_read_of_the_stream_opening_that_was_asked_before_it(
    board: Board, api: httpx.Client
) -> None:
    """The read at the stream's opening is held after the server answered it: no run yet. A run begins, its event reaches the board; then the
    old answer comes. It was read before the run began, so the board keeps the run."""
    pipeline = slow_pipeline(api, stage_name="Gap analysis")
    task = board.create("Item")
    read = RunRead(board.page, nth=2)  # the first one is the early read, with the cards
    board.page.goto(board.base_url)
    expect(board.card("Item")).to_be_visible()
    read.wait_held()

    api.post(
        f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]}
    ).raise_for_status()
    expect(_line(board)).to_have_text("Gap analysis · running")  # the event of the stream
    read.release()

    expect(_line(board)).to_have_text("Gap analysis · running")
    expect(board.card("Item")).to_have_class(LOCKED)


def test_a_start_on_the_card_is_not_replaced_by_the_early_read_that_was_asked_before_it(
    board: Board, api: httpx.Client
) -> None:
    """The stream is not open, so no event can tell the board about the start: the early read that was asked before it is the older
    answer, and the card keeps the run the page started."""
    slow_pipeline(api, stage_name="Gap analysis")
    board.create("Item")
    stream = Stream(board.page)
    read = RunRead(board.page, nth=1)
    board.page.goto(board.base_url)
    expect(board.card("Item")).to_be_visible()
    read.wait_held()
    stream.wait_held()

    dialog = board.open_card("Item")
    dialog.root.locator('[data-card-action="run"]').click()
    expect(_line(board)).to_have_text("Gap analysis · running")
    read.release()

    expect(_line(board)).to_have_text("Gap analysis · running")
    expect(board.card("Item")).to_have_class(LOCKED)
    stream.open()  # the read at the first opening sees the run as well
    expect(_line(board)).to_have_text("Gap analysis · running")


def test_a_stop_on_the_card_is_not_replaced_by_the_read_of_the_stream_opening_that_was_asked_before_it(
    board: Board, api: httpx.Client
) -> None:
    """The read at the stream's opening is held after the server answered it: the run still runs. The card is stopped, then the old answer
    comes. It was read before the stop, so the card stays stopped (and not locked)."""
    pipeline = slow_pipeline(api, stage_name="Gap analysis")
    task = board.create("Item")
    api.post(
        f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]}
    ).raise_for_status()
    read = RunRead(board.page, nth=2)
    board.page.goto(board.base_url)
    expect(_line(board)).to_have_text("Gap analysis · running")  # the early read
    read.wait_held()

    dialog = board.open_card("Item")
    run = dialog.root.locator('[data-card-action="run"]')
    expect(run).to_contain_text("Stop processing")
    run.click()
    expect(_line(board)).to_have_text("Gap analysis · stopped")
    read.release()

    expect(_line(board)).to_have_text("Gap analysis · stopped")
    expect(board.card("Item")).not_to_have_class(LOCKED)
