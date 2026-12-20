"""What the server knows is on the page at its first paint and does not change when the page's script has run (performance initiative: the server renders
what it knows). Measured without a clock: the page's modules are held back, so what is on screen is the server's HTML with the stylesheets, and that
is recorded; then they are let go, the page is waited for until it is ready (the board is no longer busy, the settings forms are drawn), and
what is recorded again must be the same: the main navigation, the tabs of the personal settings, the collapsed lanes with their widths and the
layout of the lane headers.

The settings page must also not ask for the runtimes before their tab is opened."""

from __future__ import annotations

import re
from typing import Any

import httpx
import pytest
from playwright.sync_api import Page, Route, expect

from tests.e2e.helpers import Board, settle

#: The classic scripts that run before the first paint on every page (theme.js, nav-section.js, assistant/early.js): they are the first paint's, not held.
BEFORE_PAINT = re.compile(r"/js/(theme|nav-section|assistant/early)\.js")

#: Everything of the structure the server knows, read from the page: the navigation, the personal settings' tab list and the lanes.
STRUCTURE = """
() => {
  const root = document.documentElement;
  const visible = (el) => Boolean(el) && !el.hidden && getComputedStyle(el).display !== 'none';
  const sidebar = document.querySelector('.sidebar');
  const toggle = document.querySelector('[data-sidebar-toggle]');
  const tabs = [...document.querySelectorAll('[data-st-tabs] [role=tab]')];
  const lanes = [...document.querySelectorAll('.board > .lane')];
  const box = (el) => { const r = el.getBoundingClientRect(); return [Math.round(r.x), Math.round(r.width)]; };
  return {
    navigation: sidebar && {
      state: root.dataset.sidebar,
      width: Math.round(sidebar.getBoundingClientRect().width),
      toggle: toggle && [toggle.getAttribute('aria-expanded'), toggle.getAttribute('aria-label')],
    },
    tabs: tabs.map((tab) => [tab.dataset.tab, visible(tab)]),
    lanes: lanes.map((lane) => ({
      id: lane.dataset.lane,
      collapsed: lane.classList.contains('lane--collapsed'),
      sorted: lane.classList.contains('lane--sorted'),
      box: box(lane),
      collapse: [lane.querySelector('[data-lane-collapse]').getAttribute('aria-expanded'), visible(lane.querySelector('[data-lane-collapse]'))],
      strip: visible(lane.querySelector('[data-lane-strip]')),
      icons: [...lane.querySelectorAll('[data-lane-strip] [data-task-id]')].map((entry) => [entry.dataset.taskId, entry.querySelector('[data-shape]').dataset.shape]),
      count: lane.querySelector('.lane__count').textContent.trim(),
      header: {
        mode: lane.querySelector('.lane__header').dataset.laneHeader,
        shown: ['.lane__count', '[data-lane-sort]', '[data-create-task]', '[data-lane-collapse]', '[data-lane-fold]', '[data-lane-menu]']
          .map((selector) => visible(lane.querySelector(selector))),
        name: box(lane.querySelector('[data-lane-name]')),
        tools: box(lane.querySelector('[data-lane-tools]')),
      },
    })),
  };
}
"""


class Held:
    """The scripts of the page, held on their way until :meth:`release`: the page then is what the server sent, drawn with its stylesheets."""

    def __init__(self, page: Page) -> None:
        self.page = page
        self.routes: list[Route] = []
        self.holding = True
        page.route(re.compile(r"/static/.*\.m?js(\?.*)?$"), self._handle)

    def _handle(self, route: Route) -> None:
        if self.holding and not BEFORE_PAINT.search(route.request.url):
            self.routes.append(route)
        else:
            route.continue_()

    def release(self) -> None:
        self.holding = False
        for route in self.routes:
            route.continue_()
        self.routes.clear()


def _first_paint(page: Page, url: str) -> tuple[Held, dict[str, Any]]:
    """Open ``url`` with the page's scripts held, once the HTML is parsed and the stylesheets are in, and read the structure."""
    held = Held(page)
    page.goto(url, wait_until="commit")
    page.wait_for_function(
        "() => document.readyState !== 'loading' && [...document.querySelectorAll('link[rel=stylesheet]')].every((l) => l.sheet)"
    )
    return held, page.evaluate(STRUCTURE)


#: Below this width a lane is too narrow for its tools: the script measures it and folds them into the menu (``lane-header.js``), which only the browser can know.
NARROW = 600


def _without_measured_header(structure: dict[str, Any]) -> dict[str, Any]:
    """The structure without what the script measures in a narrow lane (its header's mode, shown elements and boxes)."""
    return {
        **structure,
        "lanes": [{**lane, "header": None, "collapse": None} for lane in structure["lanes"]],
    }


def _unchanged(
    page: Page, held: Held, first: dict[str, Any], ready: Any, viewport: tuple[int, int]
) -> None:
    held.release()
    ready()
    settle(page)
    after = page.evaluate(STRUCTURE)
    if viewport[0] < NARROW:
        # what the server knows still holds (the navigation, the tabs, every lane's place, size and collapsed state); only the fold of a lane's tools is measured
        assert _without_measured_header(after) == _without_measured_header(first)
        assert all(lane["header"]["mode"] == "inline" for lane in first["lanes"]), (
            "drawn whole, then measured"
        )
    else:
        assert after == first


@pytest.fixture(autouse=True, params=[(1280, 800), (390, 844)], ids=["wide", "narrow"])
def viewport(page: Page, request: pytest.FixtureRequest) -> tuple[int, int]:
    """Every test here runs at the desktop width and at a phone's (390 px), where the navigation and the lane headers lay out differently."""
    width, height = request.param
    page.set_viewport_size({"width": width, "height": height})
    return (width, height)


@pytest.fixture
def collapsed_navigation(page: Page) -> None:
    page.add_init_script("localStorage.setItem('openartifact-sidebar', 'collapsed')")


def _configure_board(board: Board) -> None:
    """A board with every kind of lane header: one collapsed, one with a sort rule, one without the count and the plus."""
    api: httpx.Client = board.api
    lanes = {title: board.lane_id(title) for title in ("backlog", "in_progress", "done")}
    api.put(f"/api/lanes/{lanes['done']}", json={"collapsed": True}).raise_for_status()
    api.put(
        "/api/board/lane-header",
        json={
            "default": {},
            "lanes": [{"lane": lanes["in_progress"], "count": False, "add": False}],
        },
    ).raise_for_status()
    api.put(
        "/api/board/sort",
        json={
            "default": {"mode": "manual", "criteria": []},
            "lanes": [
                {
                    "lane": lanes["backlog"],
                    "mode": "rule",
                    "criteria": [{"key": "title", "direction": "asc"}],
                }
            ],
        },
    ).raise_for_status()
    board.create("A", "backlog")
    board.create("B", "done")


def test_the_board_is_drawn_once_with_its_collapsed_lanes_their_widths_and_their_headers(
    board: Board, collapsed_navigation: None, viewport: tuple[int, int]
) -> None:
    _configure_board(board)
    page = board.page
    held, first = _first_paint(page, board.base_url)
    assert [lane["collapsed"] for lane in first["lanes"]] == [False, False, True], (
        "the server draws the collapsed state"
    )
    folded = first["lanes"][2]
    assert folded["strip"] and folded["collapse"][0] == "false", "and the strip and the arrow of it"
    assert [len(lane["icons"]) for lane in first["lanes"]] == [0, 0, 1], (
        "and the strip's icons (task id and shape) of the folded lane only"
    )
    assert [lane["count"] for lane in first["lanes"]] == ["1", "0", "1"], "and every lane's count"
    assert (
        first["navigation"]["state"] == "collapsed" and first["navigation"]["toggle"][0] == "false"
    )
    assert [lane["header"]["shown"][:4] for lane in first["lanes"]] == [
        [True, True, True, True],
        [False, False, False, True],
        [True, False, False, True],
    ], "and what each header shows"
    assert folded["box"][1] == first["navigation"]["width"], (
        "the folded lane is as wide as the folded navigation, from CSS alone"
    )
    _unchanged(page, held, first, board.settled, viewport)


def test_a_lane_header_keeps_what_the_server_drew_until_the_lanes_are_read(
    board: Board, collapsed_navigation: None, viewport: tuple[int, int]
) -> None:
    """The settings of the headers (``/api/board/lane-header``) and the lanes (``/api/lanes``) are two reads, and either may answer first. A lane is named
    by its id in the settings; the id of a lane of the server's page is known to the board from its markup, so an answer of the settings that comes
    before the lanes must not draw the headers with the default (every element shown) and then take it back."""
    _configure_board(board)
    page = board.page
    held: list[Route] = []
    holding = True

    def hold_lanes(route: Route) -> None:
        if holding and route.request.method == "GET":
            held.append(route)
        else:
            route.continue_()

    page.route(re.compile(r"/api/lanes(\?.*)?$"), hold_lanes)
    with page.expect_response(
        lambda r: r.url.endswith("/api/board/lane-header") and r.request.method == "GET"
    ):
        page.goto(board.base_url)
    board.settled()
    # the answer of the settings is applied in the next frame at the latest
    page.evaluate(
        "() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))"
    )
    assert held, "the lanes are held on their way: the settings were read first"
    lane = page.locator(f"[data-lane='{board.lane_id('in_progress')}'] .lane__header")
    drawn = [
        lane.locator(selector).is_visible()
        for selector in (
            ".lane__count",
            "[data-lane-sort]",
            "[data-create-task]",
            "[data-lane-collapse]",
        )
    ]
    assert drawn == [False, False, False, True], (
        "the header shows what its lane chose, not the default"
    )
    holding = False
    for route in held:
        route.continue_()
    board.settled()
    settle(page)
    assert page.evaluate(STRUCTURE)["lanes"][1]["header"]["shown"][:4] == drawn


def test_the_personal_settings_show_their_tabs_at_once_and_ask_for_the_runtimes_only_when_that_tab_opens(
    page: Page, base_url: str, viewport: tuple[int, int]
) -> None:
    asked: list[str] = []
    page.on(
        "request",
        lambda request: (
            asked.append(request.url) if "/api/settings/runtimes" in request.url else None
        ),
    )
    held, first = _first_paint(page, f"{base_url}/settings/personal")
    assert first["tabs"] == [
        ["general", True],
        ["storage", True],
        ["execution", True],
        ["runtimes", True],
        ["assistant", True],
    ], "the operator's tab list is the server's"
    _unchanged(
        page,
        held,
        first,
        lambda: expect(page.get_by_label("Mark resolved references")).to_be_visible(),
        viewport,
    )
    assert asked == [], "the runtimes are not read at page open"
    page.get_by_role("tab", name="Runtimes").click()
    expect(page.locator("[data-runtimes-panel] [data-runtime]")).to_have_count(2)
    assert len(asked) == 1, "they are read once, when the tab opens"


def test_the_expanded_navigation_is_drawn_as_the_width_decides(
    page: Page, base_url: str, viewport: tuple[int, int]
) -> None:
    held, first = _first_paint(page, f"{base_url}/settings/personal")
    expanded = viewport[0] >= NARROW  # a phone starts with the navigation folded
    assert first["navigation"]["state"] == ("expanded" if expanded else "collapsed")
    assert first["navigation"]["toggle"][0] == ("true" if expanded else "false")
    _unchanged(
        page,
        held,
        first,
        lambda: expect(page.get_by_label("Mark resolved references")).to_be_visible(),
        viewport,
    )
