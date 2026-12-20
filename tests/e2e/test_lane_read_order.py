"""The page's read of the lanes (asked when the event stream opens) and the lane changes that reach the page by the stream or by its own request:
a read that answers late must not put the lanes it read over a lane change that the page applied after it asked."""

from __future__ import annotations

import re

from playwright.sync_api import APIResponse, Page, Route, expect

from tests.e2e.helpers import Board, eventually

COLLAPSED = re.compile(r"lane--collapsed")
RENAMED = "Backlog renamed"
PAGE_SCRIPT = "**/js/tasks/main.js"  # the board page's own script: what asks for the lanes


#: Keeps every EventSource of the page, and lets a test set the visibility the way the browser reports it (the grace period runs on the page's fake clock).
SPY = """
(() => {
  const Native = window.EventSource;
  window.__sources = [];
  window.EventSource = class extends Native { constructor(...a) { super(...a); window.__sources.push(this); this.addEventListener('board.lanes', () => { window.__laneEvents += 1; }); } };
  window.__laneEvents = 0; // the board.lanes events the stream delivered (this listener runs first, the page's own follows in the same dispatch)
  let state = 'visible';
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => state });
  Object.defineProperty(document, 'hidden', { configurable: true, get: () => state === 'hidden' });
  window.__show = (next) => { state = next; document.dispatchEvent(new Event('visibilitychange')); };
})();
"""
STATES = "window.__sources.map((source) => source.readyState)"
LANE_EVENTS = "window.__laneEvents"


class LaneRead:
    """Holds the page's first ``GET /api/lanes`` after the server has read the lanes (``route.fetch``), and lets the answer go on request."""

    def __init__(self, page: Page) -> None:
        self.page = page
        self.route: Route | None = None
        self.answer: APIResponse | None = None
        page.route("**/api/lanes", self._handle)

    def _handle(self, route: Route) -> None:
        if route.request.method != "GET" or self.route is not None:
            route.continue_()
            return
        self.answer = route.fetch()  # the server reads the lanes now
        self.route = route  # and the answer is kept back

    def held(self) -> bool:
        return self.route is not None

    def wait_held(self) -> None:
        eventually(self.held, True, page=self.page)

    def release(self) -> None:
        assert self.route is not None and self.answer is not None, "the lane read was not held"
        self.route.fulfill(response=self.answer)
        self.flush()

    def flush(self) -> None:
        """A request of the page that is asked after the held answer went out ends after it: what the page does with the answer is done by then."""
        self.page.evaluate("fetch('/api/lanes').then((response) => response.json())")


def _lane_events(page: Page, count: int) -> None:
    """The stream delivered `count` board.lanes events (the page's own listener ran in the same dispatch, before this evaluates)."""
    eventually(lambda: page.evaluate(LANE_EVENTS), count, page=page)


def test_a_lane_renamed_while_the_lane_read_is_held_keeps_its_new_name(board: Board) -> None:
    lane_id = board.lane_id("backlog")
    read = LaneRead(board.page)
    board.page.goto(board.base_url)
    read.wait_held()

    board.api.put(f"/api/lanes/{lane_id}", json={"title": RENAMED}).raise_for_status()
    expect(board.lane("backlog").locator(".lane__title")).to_have_text(RENAMED)
    read.release()

    expect(board.lane("backlog").locator(".lane__title")).to_have_text(RENAMED)


def test_a_fold_click_while_the_lane_read_is_held_keeps_the_lane_folded(board: Board) -> None:
    board.page.add_init_script(SPY)
    read = LaneRead(board.page)
    board.page.goto(board.base_url)
    board.settled()
    read.wait_held()
    lane = board.lane("backlog")

    with board.page.expect_response(lambda r: r.request.method == "PUT" and "/api/lanes/" in r.url):
        lane.locator("[data-lane-collapse]").click()
    expect(lane).to_have_class(COLLAPSED)
    read.flush()  # the answer of the page's own change is applied
    _lane_events(
        board.page, 1
    )  # and the board.lanes event of the change was received: only it is newer than the read
    read.release()

    expect(lane).to_have_class(COLLAPSED)


def test_an_unfold_click_while_the_lane_read_is_held_keeps_the_lane_unfolded(board: Board) -> None:
    board.api.put(
        f"/api/lanes/{board.lane_id('backlog')}", json={"collapsed": True}
    ).raise_for_status()
    board.page.add_init_script(SPY)
    read = LaneRead(board.page)
    board.page.goto(board.base_url)
    board.settled()
    read.wait_held()
    lane = board.lane("backlog")
    expect(lane).to_have_class(COLLAPSED)

    with board.page.expect_response(lambda r: r.request.method == "PUT" and "/api/lanes/" in r.url):
        lane.locator("[data-lane-collapse]").click()
    expect(lane).not_to_have_class(COLLAPSED)
    read.flush()  # the answer of the page's own change is applied
    _lane_events(
        board.page, 1
    )  # and the board.lanes event of the change was received: only it is newer than the read
    read.release()

    expect(lane).not_to_have_class(COLLAPSED)


def test_the_lane_read_shows_a_rename_made_before_the_stream_opened(board: Board) -> None:
    """No event reaches the page for a change made before its stream opens: the read is what shows it."""
    lane_id = board.lane_id("backlog")
    scripts: list[Route] = []

    released: list[bool] = []

    def hold(route: Route) -> None:
        if released:
            route.continue_()
        else:
            scripts.append(route)

    board.page.route(PAGE_SCRIPT, hold)
    board.page.goto(board.base_url, wait_until="commit")
    eventually(lambda: len(scripts) > 0, True, page=board.page)
    expect(board.lane("backlog").locator(".lane__title")).to_have_text("Backlog")

    board.api.put(f"/api/lanes/{lane_id}", json={"title": RENAMED}).raise_for_status()
    released.append(True)
    for route in scripts:
        route.continue_()

    expect(board.lane("backlog").locator(".lane__title")).to_have_text(RENAMED)


def test_an_older_lane_read_that_answers_after_a_newer_one_does_not_undo_it(board: Board) -> None:
    """The stream closes (hidden tab), a lane is renamed while it is down, and the stream opens again: the page asks again. The first read holds the
    old lanes, the second the rename. The first answers last-but-one: it must not stand in the way of the second."""
    lane_id = board.lane_id("backlog")
    page = board.page
    held: list[tuple[Route, APIResponse]] = []

    def hold(route: Route) -> None:
        if route.request.method != "GET" or len(held) >= 2:
            route.continue_()
            return
        held.append((route, route.fetch()))  # the server reads the lanes now

    page.add_init_script(SPY)
    page.clock.install()
    page.route("**/api/lanes", hold)
    page.goto(board.base_url)
    board.settled()
    eventually(lambda: len(held), 1, page=page)
    eventually(lambda: page.evaluate(STATES), [1], page=page)

    page.evaluate("window.__show('hidden')")
    page.clock.fast_forward(16_000)
    eventually(lambda: page.evaluate(STATES), [2], page=page)
    board.api.put(f"/api/lanes/{lane_id}", json={"title": RENAMED}).raise_for_status()
    page.evaluate("window.__show('visible')")
    eventually(lambda: len(held), 2, page=page)

    for route, answer in held:  # the older read answers first
        route.fulfill(response=answer)
    page.evaluate(
        "fetch('/api/lanes').then((response) => response.json())"
    )  # ends after both answers went out

    expect(board.lane("backlog").locator(".lane__title")).to_have_text(RENAMED)


def test_an_older_lane_read_that_answers_after_the_newer_one_is_dropped(board: Board) -> None:
    """The stream closes (hidden tab), a lane is renamed while it is down, and the stream opens again: the page asks again. The first read holds the
    old lanes, the second the rename. The second answers first: the first, answering after it, is dropped."""
    lane_id = board.lane_id("backlog")
    page = board.page
    held: list[tuple[Route, APIResponse]] = []

    def hold(route: Route) -> None:
        if route.request.method != "GET" or len(held) >= 2:
            route.continue_()
            return
        held.append((route, route.fetch()))  # the server reads the lanes now

    page.add_init_script(SPY)
    page.clock.install()
    page.route("**/api/lanes", hold)
    page.goto(board.base_url)
    board.settled()
    eventually(lambda: len(held), 1, page=page)
    eventually(lambda: page.evaluate(STATES), [1], page=page)

    page.evaluate("window.__show('hidden')")
    page.clock.fast_forward(16_000)
    eventually(lambda: page.evaluate(STATES), [2], page=page)
    board.api.put(f"/api/lanes/{lane_id}", json={"title": RENAMED}).raise_for_status()
    page.evaluate("window.__show('visible')")
    eventually(lambda: len(held), 2, page=page)

    for route, answer in reversed(held):  # the newer read answers first, the older one after it
        route.fulfill(response=answer)
    page.evaluate(
        "fetch('/api/lanes').then((response) => response.json())"
    )  # ends after both answers went out

    expect(board.lane("backlog").locator(".lane__title")).to_have_text(RENAMED)


def test_the_older_lane_read_stays_when_the_newer_one_fails(board: Board) -> None:
    """After a reconnect two reads are in flight. The older one answers first and the newer one fails: nothing newer is known, so the older answer
    stays (as without any guard), and the board does not keep the lanes from before it."""
    early = "Backlog early"
    lane_id = board.lane_id("backlog")
    page = board.page
    held: list[tuple[Route, APIResponse]] = []
    asked: list[Route] = []

    def hold(route: Route) -> None:
        if route.request.method != "GET" or len(asked) >= 2:
            route.continue_()
            return
        asked.append(route)
        if len(asked) == 1:
            held.append((route, route.fetch()))  # read A: the server reads the lanes now

    page.add_init_script(SPY)
    page.clock.install()
    page.route("**/api/lanes", hold)
    page.goto(board.base_url)
    board.settled()
    eventually(lambda: len(held), 1, page=page)
    eventually(lambda: page.evaluate(STATES), [1], page=page)

    page.evaluate("window.__show('hidden')")
    page.clock.fast_forward(16_000)
    eventually(lambda: page.evaluate(STATES), [2], page=page)
    board.api.put(f"/api/lanes/{lane_id}", json={"title": RENAMED}).raise_for_status()
    page.evaluate("window.__show('visible')")
    eventually(lambda: len(asked), 2, page=page)  # read B is asked

    # What the server read when A was asked, with a name of its own for the lane: the page the server drew has another.
    lanes = held[0][1].json()
    for lane in lanes:
        if lane["id"] == lane_id:
            lane["title"] = early
    held[0][0].fulfill(json=lanes)  # A answers first
    asked[1].abort()  # B fails
    page.evaluate("fetch('/api/lanes').then((response) => response.json())")

    expect(board.lane("backlog").locator(".lane__title")).to_have_text(early)


def test_the_answer_of_an_own_lane_change_released_before_the_lane_read_does_not_drop_the_read(
    board: Board,
) -> None:
    """A fold click whose answer is held after the server committed it (X); another lane is renamed over the API while the stream is down (Z, no event for
    this page); the stream opens again and the read holding X and Z is held. The own answer goes first, then the read: no event came after the read was
    asked, so it is applied and the other lane has its new title."""
    other = "Done renamed"
    page = board.page
    answers: list[tuple[Route, APIResponse]] = []
    reads: list[tuple[Route, APIResponse]] = []

    def hold(route: Route) -> None:
        request = route.request
        if request.method == "PUT" and "/api/lanes/" in request.url and not answers:
            answers.append(
                (route, route.fetch())
            )  # the server commits the fold now, the answer is kept back
        elif (
            request.method == "GET" and request.url.endswith("/api/lanes") and answers and not reads
        ):
            reads.append((route, route.fetch()))  # the server reads the lanes now: X and Z
        else:
            route.continue_()

    page.add_init_script(SPY)
    page.clock.install()
    page.route("**/api/lanes**", hold)
    board.open()
    eventually(lambda: page.evaluate(STATES), [1], page=page)
    lane = board.lane("backlog")

    lane.locator("[data-lane-collapse]").click()
    eventually(lambda: len(answers), 1, page=page)
    _lane_events(page, 1)  # the stream delivered the fold (X)

    page.evaluate("window.__show('hidden')")
    page.clock.fast_forward(16_000)
    eventually(lambda: page.evaluate(STATES), [2], page=page)
    board.api.put(
        f"/api/lanes/{board.lane_id('done')}", json={"title": other}
    ).raise_for_status()  # Z
    page.evaluate("window.__show('visible')")
    eventually(lambda: len(reads), 1, page=page)

    answers[0][0].fulfill(response=answers[0][1])  # the own answer goes first: Z with its old title
    page.evaluate(
        "fetch('/api/lanes').then((response) => response.json())"
    )  # ends after the answer went out
    reads[0][0].fulfill(response=reads[0][1])
    page.evaluate(
        "fetch('/api/lanes').then((response) => response.json())"
    )  # ends after the read went out

    expect(board.lane("done").locator(".lane__title")).to_have_text(other)
    expect(lane).to_have_class(COLLAPSED)
