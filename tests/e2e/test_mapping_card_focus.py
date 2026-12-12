"""In the browser: what selecting a card does in the Mapping tab (ADR-181 addendum 1; editor/mapping-focus-model.js, mapping-counts.js, mapping-details.js, canvas.js ``#paintActive``).

A card carries how many lines come to it and leave it ("← 2", "3 →", a flexible icon list in its lower right corner, only in Mapping). Selecting a card (a click, a tap, Space) keeps its lines
full while the others step back (in a graph of more than eight lines they are reduced to their two ends), frames the cards at the other ends of its lines, says its counts in words and shows
its details: the lines that come to it and those that leave it, a row for each, that points at its line and selects it when it is pressed. Escape and a press on the empty canvas let go. The
lines are reached with the keyboard in the order of where they are. The geometry of ``test_mapping_line_routes.py`` holds all the time (the routes are not touched by any of this).
"""

from __future__ import annotations

import re

import httpx
import pytest
from playwright.sync_api import Browser, Locator, Page, expect

from tests.e2e.helpers import centre, eventually
from tests.e2e.test_guard_inputs import _health
from tests.e2e.test_guard_inputs_mapping import _place
from tests.e2e.test_mapping_line_routes import (
    _card,
    _drag,
    _example,
    _geometry,
    _line,
    _open,
    _problems,
    _show_mapping,
)
from tests.e2e.test_mapping_tab import LINE
from tests.e2e.test_pipeline_mapping_tab import _pipeline
from tests.helpers import graph_url, kind_of, node, post

pytestmark = pytest.mark.e2e

LAYER = "[data-edges]"
PANEL = ".ge-mapline-details"
ROW = f"{PANEL} [data-point-line]"
COUNT = ".ge-count"
STATUS = "[data-view-status]"
#: What each card of the example graph (``_example``: eight cards, a stage, ten lines) gets and gives: (gets, gives), counted as lines (one for each other card and direction).
COUNTS = {
    "Plan": (0, 2),
    "Compile": (2, 1),
    "Test": (1, 3),
    "Ship": (1, 1),
    "Draft": (1, 2),
    "Lint": (1, 1),
    "Package": (2, 0),
    "Notify": (1, 0),
    "Build": (1, 0),  # the stage: the place of a guard on it reads the output of Draft
}


def _pick(page: Page, card: Locator) -> None:
    """A click on the name of a card: it is selected, and nothing else is pressed."""
    card.locator(".ge-node__name").click()
    expect(card).to_have_class(re.compile(r"\bis-selected\b"))


def _ids(ids: dict[str, str], pairs: list[tuple[str, str]]) -> set[str]:
    return {f"{ids[a]}>{ids[b]}" for a, b in pairs}


def _active(page: Page) -> set[str]:
    found: list[str] = page.evaluate(
        "() => [...document.querySelectorAll('.ge-mapline.is-active')].map((g) => g.dataset.mappingId)"
    )
    return set(found)


def _framed(page: Page) -> set[str]:
    found: list[str] = page.evaluate(
        "() => [...document.querySelectorAll('.ge-node.is-line-end')].map((n) => n.dataset.nodeId)"
    )
    return set(found)


def _assert_active(page: Page, expected: set[str]) -> None:
    """The lines that are active are these (a class changes in the page a moment after the event that makes it: the check waits for it)."""
    eventually(lambda: _active(page), expected, page=page)


def _assert_framed(page: Page, expected: set[str]) -> None:
    eventually(lambda: _framed(page), expected, page=page)


def _counts(card: Locator) -> list[str]:
    return [
        t.strip() for t in card.locator(f":scope > .ge-node__counts {COUNT}").all_text_contents()
    ]  # a stage holds cards of its own


def _stands_over(page: Page, ids: dict[str, str], names: tuple[str, ...]) -> list[str]:
    """The names of the cards the details of the selected card stand over."""
    panel_box = page.locator(PANEL).bounding_box()
    assert panel_box
    found = []
    for name in names:
        other = _card(page, ids, name).bounding_box()
        assert other
        if (
            panel_box["x"] < other["x"] + other["width"]
            and other["x"] < panel_box["x"] + panel_box["width"]
            and panel_box["y"] < other["y"] + other["height"]
            and other["y"] < panel_box["y"] + panel_box["height"]
        ):
            found.append(name)
    return found


def _let_go(page: Page) -> None:
    """A press on the empty canvas: nothing is selected."""
    box = page.locator("[data-viewport]").bounding_box()
    assert box
    page.mouse.click(box["x"] + box["width"] - 30, box["y"] + box["height"] - 30)
    _rest(page)


def _rest(page: Page) -> None:
    """Nothing is emphasised, framed or reduced, and no details are shown."""
    layer = page.locator(LAYER)
    for name in ("has-active-line", "has-card-focus", "has-stubs"):
        expect(layer).not_to_have_class(re.compile(rf"\b{name}\b"))
    expect(page.locator(f"{LINE}.is-active, {LINE}.is-stub")).to_have_count(0)
    expect(page.locator(".ge-node.is-line-end")).to_have_count(0)
    expect(page.locator(PANEL)).to_be_hidden()


def _settled(page: Page, probe: str, variables: dict[str, str]) -> dict[str, str]:
    """The colours of the theme once they stand still (the tokens fade for a moment when the theme is switched)."""
    last: dict[str, str] = {}
    for _ in range(40):
        now: dict[str, str] = page.evaluate(probe, variables)
        if now == last:
            return now
        last = now
        page.wait_for_timeout(100)
    raise AssertionError(f"the colours of the theme did not settle: {last}")


def _stroke(line: Locator) -> float:
    width: float = line.locator(".ge-mapline__line").evaluate(
        "(e) => parseFloat(getComputedStyle(e).strokeWidth)"
    )
    return width


def _stub_point(page: Page, line: Locator, along: float = 14) -> dict[str, float]:
    """A point on the stub at the start of a line, in page coordinates."""
    point: dict[str, float] = line.locator(".ge-mapline__stub").evaluate(
        """(e, at) => { const m = e.getScreenCTM(); const p = e.getPointAtLength(at); return { x: p.x * m.a + p.y * m.c + m.e, y: p.x * m.b + p.y * m.d + m.f }; }""",
        along,
    )
    return point


def test_every_card_carries_how_many_lines_come_to_it_and_leave_it_only_in_mapping_and_a_card_with_none_has_no_counter(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _example(api)
    page.set_viewport_size({"width": 1500, "height": 900})
    page.goto(f"{base_url}/pipelines/{pipeline['slug']}")
    expect(page.locator(".ge-node--stage").first).to_be_visible()
    expect(page.locator(COUNT)).to_have_count(0)  # Definition has none
    _open(page, base_url, pipeline)
    for name, (gets, gives) in COUNTS.items():
        shown = [
            *([f"← {gets}"] if gets else []),
            *([f"{gives} →"] if gives else []),
        ]  # only what is active, "gets" left of "gives"
        assert _counts(_card(page, ids, name)) == shown, name
    for none in ("Trigger", "Complete"):  # no line: no counter, and no list at all
        card = page.locator(f'.ge-node[aria-label$=": {none}"]')
        expect(card).to_have_count(1)
        expect(card.locator(COUNT)).to_have_count(0)
        expect(card.locator(".ge-node__counts")).to_have_count(0)
    # a counter has its words as its name, in the plural forms of the language
    test = _card(page, ids, "Test")
    expect(test.locator(".ge-count--gets")).to_have_accessible_name("Gets values from 1 node")
    expect(test.locator(".ge-count--gives")).to_have_accessible_name("Gives values to 3 nodes")
    expect(_card(page, ids, "Compile").locator(".ge-count--gets")).to_have_accessible_name(
        "Gets values from 2 nodes"
    )
    expect(_card(page, ids, "Plan").locator(".ge-count--gives")).to_have_accessible_name(
        "Gives values to 2 nodes"
    )
    expect(_card(page, ids, "Ship").locator(".ge-count--gives")).to_have_accessible_name(
        "Gives values to 1 node"
    )
    # one list with no gap: a card that gets nothing has only its "gives" at the right edge (where "gives" is when the card has both)
    for name, only in (("Plan", ".ge-count--gives"), ("Package", ".ge-count--gets")):
        card = _card(page, ids, name)
        only_box, card_box = card.locator(only).bounding_box(), card.bounding_box()
        assert only_box and card_box
        assert 0 < card_box["x"] + card_box["width"] - (only_box["x"] + only_box["width"]) < 12
    both = _card(page, ids, "Compile")
    gets_box, gives_box = (
        both.locator(".ge-count--gets").bounding_box(),
        both.locator(".ge-count--gives").bounding_box(),
    )
    assert gets_box and gives_box and gets_box["x"] + gets_box["width"] < gives_box["x"]
    assert gives_box["x"] - (gets_box["x"] + gets_box["width"]) < 8  # side by side, no gap
    # the stage has them too (the place of a guard on it is a line to its frame), clear of its resize grip
    stage = page.locator(".ge-node--stage")
    assert _counts(stage) == ["← 1"]
    # a click on a counter is a click on the card
    test.locator(COUNT).first.click()
    expect(test).to_have_class(re.compile(r"\bis-selected\b"))
    # Definition again: they are gone
    page.get_by_role("tab", name="Definition").click()
    expect(page.locator(COUNT)).to_have_count(0)
    expect(page.locator(".ge-node__counts")).to_have_count(0)


def test_the_counters_of_an_action_and_of_a_pipeline_of_actions_and_a_change_of_the_graph_changes_them(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action = post(api, "/api/actions", name="Counted")
    base = graph_url(action)
    a = node(api, action, "http", name="A", x=60, y=100, config={"url": "http://example.test/a"})
    b = node(api, action, "http", name="B", x=500, y=100, config={"url": "http://example.test/a"})
    c = node(api, action, "http", name="C", x=500, y=300, config={"url": "http://example.test/a"})
    for each in api.get(base).json()["nodes"]:
        if each["kind"] in ("trigger", "output"):
            api.patch(f"{base}/nodes/{each['id']}", json={"x": 60, "y": 600}).raise_for_status()
    api.patch(
        f"{base}/nodes/{b['id']}",
        json={
            "config": {
                "url": "http://example.test/a",
                "body": f"${{node:{a['id']}.data.x}} ${{node:{a['id']}.data.y}}",
            }
        },
    ).raise_for_status()
    api.patch(
        f"{base}/nodes/{c['id']}",
        json={
            "config": {
                "url": f"http://example.test/${{node:{b['id']}.output}}",
                "body": f"${{node:{a['id']}.output}}",
            }
        },
    ).raise_for_status()
    page.set_viewport_size({"width": 1400, "height": 800})
    page.goto(f"{base_url}/actions/{action['slug']}")
    _show_mapping(page, 3)
    by = {
        name: page.locator(f'.ge-node[data-node-id="{each["id"]}"]')
        for name, each in (("A", a), ("B", b), ("C", c))
    }
    assert [_counts(by[name]) for name in "ABC"] == [
        ["2 →"],
        ["← 1", "1 →"],
        ["← 2"],
    ]  # two references of A to B are one line
    # the same line gone with its last reference: the counters follow (the editor reads the graph again)
    api.patch(
        f"{base}/nodes/{c['id']}", json={"config": {"url": "http://example.test/a", "body": ""}}
    ).raise_for_status()
    page.reload()
    page.get_by_role("tab", name="Mapping").click()
    expect(page.locator(LINE)).to_have_count(1)
    assert [_counts(by[name]) for name in "ABC"] == [["1 →"], ["← 1"], []]


def test_the_counters_of_a_pipeline_of_actions_are_on_the_action_cards_and_the_complete_and_keep_clear_of_the_name(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _pipeline(api)
    page.set_viewport_size({"width": 1500, "height": 900})
    page.goto(f"{base_url}/pipelines/{pipeline['slug']}")
    expect(page.locator(".ge-node--stage").first).to_be_visible()
    page.click("[data-zoom-fit]")
    _show_mapping(page, 4)
    cards = {
        name: page.locator(f'.ge-node[data-node-id="{ids[name]}"]')
        for name in ("Write", "Read", "Answer", "Complete")
    }
    assert {name: _counts(card) for name, card in cards.items()} == {
        "Write": ["2 →"],
        "Read": ["← 1", "1 →"],
        "Answer": ["← 2", "1 →"],
        "Complete": ["← 1"],
    }
    # the counters do not cover the name or what is written under it
    for name, card in cards.items():
        covered = card.evaluate(
            """(card) => {
              const counts = card.querySelector('.ge-node__counts')?.getBoundingClientRect();
              if (!counts) return [];
              const found = [];
              for (const el of card.querySelectorAll('.ge-node__name, .ge-node__kind')) {
                const range = document.createRange(); range.selectNodeContents(el);
                const box = el.getBoundingClientRect(); const text = range.getBoundingClientRect();
                const visible = { left: text.left, right: Math.min(text.right, box.right), top: text.top, bottom: text.bottom };
                if (el.textContent && visible.left < counts.right && counts.left < visible.right && visible.top < counts.bottom && counts.top < visible.bottom) found.push(el.className);
              }
              return found;
            }"""
        )
        assert covered == [], f"the counters of {name} cover {covered}"


def test_a_counter_keeps_clear_of_the_badge_the_anchor_and_the_icons_of_its_card(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """The card B has everything a card can carry in the Mapping tab at once: the badge of a broken reference (top left), the anchor (the diamond on the top edge), the shield of a guard attached to it
    (the icon list in the top right corner), a port with its label, and the two counters."""
    action = post(api, "/api/actions", name="Marks")
    base = graph_url(action)
    a = node(api, action, "http", name="A", x=60, y=120, config={"url": "http://example.test/a"})
    b = node(api, action, "http", name="B", x=480, y=120, config={"url": "http://example.test/a"})
    c = node(api, action, "http", name="C", x=900, y=120, config={"url": "http://example.test/a"})
    gone = node(
        api, action, "http", name="Gone", x=480, y=360, config={"url": "http://example.test/a"}
    )
    for each in api.get(base).json()["nodes"]:
        if each["kind"] in ("trigger", "output"):
            api.patch(f"{base}/nodes/{each['id']}", json={"x": 60, "y": 600}).raise_for_status()
    api.patch(
        f"{base}/nodes/{b['id']}",
        json={
            "config": {
                "url": "http://example.test/a",
                "body": f"${{node:{a['id']}.data.x}} ${{node:{gone['id']}.output}}",
            }
        },
    ).raise_for_status()
    api.patch(
        f"{base}/nodes/{c['id']}",
        json={
            "config": {
                "url": f"http://example.test/${{node:{b['id']}.output}}",
                "body": f"${{node:{a['id']}.output}}",
            }
        },
    ).raise_for_status()
    api.delete(
        f"{base}/nodes/{gone['id']}"
    ).raise_for_status()  # B now holds a reference to a node that is gone
    _place(api, _health(api), action, "node", b["id"])  # the shield of a guard on B
    page.set_viewport_size({"width": 1400, "height": 800})
    page.goto(f"{base_url}/actions/{action['slug']}")
    _show_mapping(page, 3)
    card = page.locator(f'.ge-node[data-node-id="{b["id"]}"]')
    expect(card.locator(".ge-broken")).to_have_count(1)
    expect(card.locator(".ge-anchor")).to_have_count(1)
    expect(card.locator(".ge-node__icons > *")).not_to_have_count(0)  # the shield
    expect(card.locator(COUNT)).to_have_count(2)
    rects: dict[str, dict[str, float]] = card.evaluate(
        """(card) => {
          const r = (el) => { const b = el.getBoundingClientRect(); return { left: b.left, right: b.right, top: b.top, bottom: b.bottom }; };
          const out = { card: r(card), gets: r(card.querySelector('.ge-count--gets')), gives: r(card.querySelector('.ge-count--gives')) };
          out.badge = r(card.querySelector('.ge-broken'));
          out.anchor = r(card.querySelector('.ge-anchor'));
          [...card.querySelectorAll('.ge-node__icons > *')].forEach((el, i) => { out['icon' + i] = r(el); });
          for (const port of card.querySelectorAll(':scope > .ge-port:not([hidden])')) out['port ' + port.dataset.port + port.dataset.slot] = r(port);
          for (const [i, el] of [...card.querySelectorAll('.ge-node__name, .ge-node__kind')].entries()) {
            const range = document.createRange(); range.selectNodeContents(el);
            const text = range.getBoundingClientRect(); const box = el.getBoundingClientRect();
            out['text' + i] = { left: text.left, right: Math.min(text.right, box.right), top: text.top, bottom: text.bottom };
          }
          return out;
        }"""
    )
    counters = {k: v for k, v in rects.items() if k in ("gets", "gives")}
    others = {k: v for k, v in rects.items() if k not in ("card", "gets", "gives")}
    assert any(k.startswith("icon") for k in others) and any(k.startswith("port") for k in others)
    for name, mine in counters.items():
        assert rects["card"]["left"] <= mine["left"] and mine["right"] <= rects["card"]["right"]
        assert rects["card"]["top"] <= mine["top"] and mine["bottom"] <= rects["card"]["bottom"]
        for other, there in others.items():
            apart = (
                mine["right"] <= there["left"]
                or there["right"] <= mine["left"]
                or mine["bottom"] <= there["top"]
                or there["bottom"] <= mine["top"]
            )
            assert apart, f"the counter {name} lies on {other}"
    assert counters["gets"]["right"] <= counters["gives"]["left"]


def test_selecting_a_card_keeps_its_lines_full_and_reduces_the_others_to_stubs_in_a_graph_of_more_than_eight_lines_and_frames_the_cards_at_the_other_ends(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _example(api)
    _open(page, base_url, pipeline)
    _rest(page)
    rest = _geometry(page)
    before = {line["id"]: line["total"] for line in rest["lines"]}
    assert len(before) == 10  # more than eight
    # (the router breaks ties by the ids of the lines, which are new in every run: whether the picture of rest has a stretch of two lines side by side differs from run to run, stage 1 asserts it
    # for the ten lines of this graph and it is sometimes 26 units: what is asserted here is that a selected card does not change it)
    rest_problems = _problems(rest)
    test = _card(page, ids, "Test")
    _pick(page, test)
    layer = page.locator(LAYER)
    expect(layer).to_have_class(re.compile(r"\bhas-card-focus\b"))
    expect(layer).to_have_class(re.compile(r"\bhas-active-line\b"))
    expect(layer).to_have_class(re.compile(r"\bhas-stubs\b"))
    own = _ids(
        ids,
        [("Compile", "Test"), ("Test", "Compile"), ("Test", "Package"), ("Test", "Notify")],
    )
    _assert_active(page, own)  # exactly the lines that start or end at it
    # the cards at the other ends are framed (as for one line), the selected card itself is selected and not framed
    _assert_framed(page, {ids["Compile"], ids["Package"], ids["Notify"]})
    expect(test).not_to_have_class(re.compile(r"\bis-line-end\b"))
    for name in ("Compile", "Package", "Notify"):
        expect(_card(page, ids, name)).to_have_css("outline-style", "solid")
        expect(_card(page, ids, name)).to_have_css("outline-width", "2px")
    # its lines are full and whole, thicker; the others are reduced: their line and label are not shown, their two ends are, and they step back to the opacity of the token
    for source, target in (("Compile", "Test"), ("Test", "Package")):
        line = _line(page, ids, source, target)
        expect(line).to_have_css("opacity", "1")
        expect(line.locator(".ge-mapline__line")).to_have_css("visibility", "visible")
        expect(line).not_to_have_class(re.compile(r"\bis-stub\b"))
        expect(line.locator(".ge-mapline__label")).to_have_css("visibility", "visible")
    other = _line(page, ids, "Plan", "Ship")
    expect(other).to_have_class(re.compile(r"\bis-stub\b"))
    expect(other).to_have_css("opacity", "0.3")
    expect(other.locator(".ge-mapline__line")).to_have_css("visibility", "hidden")
    expect(other.locator(".ge-mapline__label")).to_have_css("visibility", "hidden")
    expect(other.locator(".ge-mapline__stub")).to_have_css("display", "inline")
    stub = other.locator(".ge-mapline__stub").get_attribute("d") or ""
    assert stub.count("M") == 2 and "NaN" not in stub  # the two ends and nothing between them
    # every line that is not the card's is reduced, but one that is too short to have anything left out (80 units: the two stubs would nearly meet) is only dimmed
    groups = page.evaluate(
        """() => [...document.querySelectorAll('.ge-mapline')].map((g) => ({ id: g.dataset.mappingId, stub: g.classList.contains('is-stub'), made: g.querySelector('.ge-mapline__stub') !== null,
          total: g.querySelector('.ge-mapline__line').getTotalLength() }))"""
    )
    assert {g["id"] for g in groups if g["stub"]} == {g["id"] for g in groups if g["made"]} - own
    assert {g["id"] for g in groups if not g["made"]} == {
        g["id"] for g in groups if g["total"] <= 80
    }
    assert sum(g["stub"] for g in groups) >= 4 and any(not g["made"] for g in groups)
    # the geometry of the picture is the one of the rest state: nothing was routed again, and every guarantee of stage 1 holds
    during = _geometry(page)
    assert {line["id"]: line["total"] for line in during["lines"]} == before
    assert _problems(during) == rest_problems
    # the thick line, not the dimming only, tells which lines are the card's
    assert _stroke(_line(page, ids, "Test", "Package")) > _stroke(_line(page, ids, "Draft", "Lint"))
    # a line of no concern is not reached by the middle of its hit area any more: a point on the middle of it passes through to what is under it
    middle = other.locator(".ge-mapline__hit")
    expect(middle).to_have_css("pointer-events", "none")
    expect(other.locator(".ge-mapline__stub-hit")).to_have_css("pointer-events", "stroke")


def test_in_a_graph_of_eight_lines_or_fewer_the_others_only_step_back_and_a_broken_line_is_never_dimmed_below_a_half(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action = post(api, "/api/actions", name="Eight")
    base = graph_url(action)
    spots = {"A": (60, 100), "B": (500, 100), "C": (500, 300), "D": (940, 100)}
    made = {
        name: node(
            api, action, "http", name=name, x=x, y=y, config={"url": "http://example.test/a"}
        )
        for name, (x, y) in spots.items()
    }
    trigger = kind_of(api, action, "trigger")
    for each in api.get(base).json()["nodes"]:
        if each["kind"] in ("trigger", "output"):
            api.patch(f"{base}/nodes/{each['id']}", json={"x": 60, "y": 600}).raise_for_status()

    def ref(name: str, path: str) -> str:
        return f"${{node:{made[name]['id']}.{path}}}"

    configs = {
        "B": {"url": "http://example.test/a", "body": ref("A", "data.x")},
        "C": {
            "url": "http://example.test/a",
            "body": f"${{node:{trigger['id']}.output}}",
        },  # the Trigger leaves no result: does not fit
        "D": {"url": "http://example.test/a", "body": f"{ref('B', 'output')} {ref('A', 'data.y')}"},
    }
    for name, config in configs.items():
        api.patch(f"{base}/nodes/{made[name]['id']}", json={"config": config}).raise_for_status()
    page.set_viewport_size({"width": 1400, "height": 800})
    page.goto(f"{base_url}/actions/{action['slug']}")
    _show_mapping(page, 4)
    ids = {name: each["id"] for name, each in made.items()}
    _pick(page, _card(page, ids, "B"))
    _assert_active(page, _ids(ids, [("A", "B"), ("B", "D")]))
    layer = page.locator(LAYER)
    expect(layer).not_to_have_class(re.compile(r"\bhas-stubs\b"))
    expect(page.locator(".ge-mapline__stub")).to_have_count(0)  # four lines: no stubs are made
    expect(_line(page, ids, "A", "D")).to_have_css("opacity", "0.3")  # only dimmed, whole
    expect(_line(page, ids, "A", "D").locator(".ge-mapline__line")).to_have_css(
        "visibility", "visible"
    )
    # the line that does not fit, which is none of B's: not dimmed below a half
    unfit = page.locator(f"{LINE}.is-unfit")
    expect(unfit).to_have_count(1)
    expect(unfit).to_have_css("opacity", "0.5")
    _assert_framed(page, {ids["A"], ids["D"]})


def test_pointing_at_a_line_while_a_card_is_selected_wins_for_that_moment_and_the_card_is_back_when_the_pointer_leaves(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _example(api)
    _open(page, base_url, pipeline)
    test = _card(page, ids, "Test")
    _pick(page, test)
    own = _ids(
        ids,
        [("Compile", "Test"), ("Test", "Compile"), ("Test", "Package"), ("Test", "Notify")],
    )
    _assert_active(page, own)
    # the mouse over the stub of a line that is none of the card's: that line alone is whole and active
    far = _line(page, ids, "Plan", "Ship")
    point = _stub_point(page, far)
    page.mouse.move(point["x"], point["y"])
    expect(far).to_have_class(re.compile(r"\bis-active\b"))
    _assert_active(page, {f"{ids['Plan']}>{ids['Ship']}"})
    _assert_framed(page, {ids["Plan"], ids["Ship"]})
    expect(far.locator(".ge-mapline__line")).to_have_css("visibility", "visible")
    expect(far.locator(".ge-mapline__label")).to_have_css("visibility", "visible")
    expect(page.locator(LAYER)).not_to_have_class(re.compile(r"\bhas-card-focus\b"))
    expect(page.locator(LAYER)).to_have_class(
        re.compile(r"\bhas-stubs\b")
    )  # the picture keeps its shape: the others are still stubs
    expect(_line(page, ids, "Test", "Package")).not_to_have_class(re.compile(r"\bis-active\b"))
    expect(_line(page, ids, "Test", "Package")).not_to_have_class(re.compile(r"\bis-stub\b"))
    expect(test).to_have_class(re.compile(r"\bis-selected\b"))  # the card is still the one selected
    # the pointer leaves: the card's lines are the active ones again
    page.mouse.move(700, 820)
    expect(page.locator(LAYER)).to_have_class(re.compile(r"\bhas-card-focus\b"))
    _assert_active(page, own)
    _assert_framed(page, {ids["Compile"], ids["Package"], ids["Notify"]})
    expect(far).to_have_class(re.compile(r"\bis-stub\b"))
    # the keyboard on a line does the same, and wins as the mouse does
    far.focus()
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Tab")
    expect(far).to_be_focused()
    _assert_active(page, {f"{ids['Plan']}>{ids['Ship']}"})
    far.blur()
    _assert_active(page, own)


def test_escape_and_a_press_on_the_empty_canvas_let_go_of_the_card_and_the_picture_is_the_one_of_rest(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _example(api)
    _open(page, base_url, pipeline)
    rest = {
        line["id"]: (line["route"], round(line["total"], 3)) for line in _geometry(page)["lines"]
    }
    test = _card(page, ids, "Test")
    _pick(page, test)
    expect(page.locator(PANEL)).to_be_visible()
    page.keyboard.press("Escape")  # the focus is on the card that was clicked
    expect(test).not_to_have_class(re.compile(r"\bis-selected\b"))
    _rest(page)
    # a press on the empty canvas
    _pick(page, test)
    box = page.locator("[data-viewport]").bounding_box()
    assert box
    page.mouse.click(box["x"] + box["width"] - 60, box["y"] + box["height"] - 60)
    expect(test).not_to_have_class(re.compile(r"\bis-selected\b"))
    _rest(page)
    # the lines are what they were
    again = {
        line["id"]: (line["route"], round(line["total"], 3)) for line in _geometry(page)["lines"]
    }
    assert again == rest
    # a card that is on no line changes nothing: nothing steps back, no details are shown
    trigger = page.locator('.ge-node[aria-label$=": Trigger"]')
    trigger.locator(".ge-node__name").click()
    expect(trigger).to_have_class(re.compile(r"\bis-selected\b"))
    _rest(page)
    # a frame of two cards selected together is not "a card": no card focus
    _pick(page, test)
    _card(page, ids, "Lint").locator(".ge-node__name").click(modifiers=["Shift"])
    expect(_card(page, ids, "Lint")).to_have_class(re.compile(r"\bis-selected\b"))
    expect(test).to_have_class(re.compile(r"\bis-selected\b"))
    expect(page.locator(".ge-node.is-selected")).to_have_count(2)
    _rest(page)


def test_a_tap_selects_a_card_on_a_touch_screen_and_a_tap_on_the_empty_canvas_lets_go(
    browser: Browser, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _example(api)
    context = browser.new_context(viewport={"width": 1500, "height": 900}, has_touch=True)
    try:
        page = context.new_page()
        _open(page, base_url, pipeline)
        x, y = centre(_card(page, ids, "Test").locator(".ge-node__name"))
        page.touchscreen.tap(x, y)
        expect(_card(page, ids, "Test")).to_have_class(re.compile(r"\bis-selected\b"))
        _assert_active(
            page,
            _ids(
                ids,
                [("Compile", "Test"), ("Test", "Compile"), ("Test", "Package"), ("Test", "Notify")],
            ),
        )
        expect(page.locator(PANEL)).to_be_visible()
        # a tap on a row of its list selects that line, as pressing a line does
        row = page.locator(ROW).first
        x, y = centre(row)
        page.touchscreen.tap(x, y)
        expect(page.locator(f"{LINE}.is-selected")).to_have_count(1)
        # a tap on the empty canvas lets go
        box = page.locator("[data-viewport]").bounding_box()
        assert box
        page.touchscreen.tap(box["x"] + box["width"] - 40, box["y"] + box["height"] - 40)
        _rest(page)
    finally:
        context.close()


def test_the_details_of_a_card_are_two_lists_the_lines_that_come_to_it_and_those_that_leave_it_with_the_other_card_the_value_and_where_it_sits(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _example(api)
    _open(page, base_url, pipeline)
    _pick(page, _card(page, ids, "Test"))
    panel = page.locator(PANEL)
    expect(panel).to_be_visible()
    expect(panel.locator(".ge-mapline-details__title")).to_have_text(
        "Test"
    )  # the name of the card is the title
    expect(panel.locator(".ge-mapline-details__group")).to_have_text(
        ["Gets values from 1 node", "Gives values to 3 nodes"]
    )
    lists = panel.locator("ul.ge-mapline-details__lines")
    expect(lists).to_have_count(2)
    expect(lists.nth(0)).to_have_accessible_name("Gets values from 1 node")
    expect(lists.nth(1)).to_have_accessible_name("Gives values to 3 nodes")
    expect(lists.nth(0).locator("li")).to_have_count(1)
    expect(lists.nth(1).locator("li")).to_have_count(3)
    # one row for each line: the other card, what is on the line, where it sits (the setting of the card that reads it); in the order of the names
    assert [
        (r.locator(".ge-mapline-details__other").text_content() or "").strip()
        for r in lists.nth(1).locator("li").all()
    ] == ["→Compile", "→Notify", "→Package"]
    expect(lists.nth(0).locator(".ge-mapline-details__other")).to_have_text("←Compile")
    expect(lists.nth(0).locator(".ge-mapline-details__ref")).to_have_text("output, conditions")
    expect(lists.nth(0).locator(".ge-mapline-details__where")).to_have_text("in Conditions")
    expect(lists.nth(1).locator(".ge-mapline-details__ref")).to_have_text(
        ["condition", "status", "result"]
    )
    # a row is a button that names its line as the line itself is named
    first = lists.nth(0).locator("[data-point-line]")
    expect(first).to_have_attribute("data-point-line", f"{ids['Compile']}>{ids['Test']}")
    expect(first).to_have_accessible_name(
        "Mapping from Compile to Test: output, conditions, 2 references. Press Enter to show where they sit."
    )
    # a card whose list has one direction only has one group; the place of a guard has its shield in the row
    page.keyboard.press("Escape")
    _pick(page, _card(page, ids, "Draft"))
    expect(panel.locator(".ge-mapline-details__group")).to_have_text(
        ["Gets values from 1 node", "Gives values to 2 nodes"]
    )
    guarded = panel.locator("li", has=page.locator(".ge-mapline-details__glyph"))
    expect(guarded).to_have_count(1)
    expect(guarded.locator(".ge-mapline-details__other")).to_have_text("→Build")
    expect(guarded.locator(".ge-mapline-details__where")).to_contain_text(
        "guard “Health”, input history"
    )
    page.keyboard.press("Escape")
    _pick(page, _card(page, ids, "Package"))
    expect(panel.locator(".ge-mapline-details__group")).to_have_text(["Gets values from 2 nodes"])
    expect(panel.locator("ul.ge-mapline-details__lines")).to_have_count(1)
    # the stage: a selected frame is a card for this (it has a line); its details are its one list
    page.keyboard.press("Escape")
    page.locator(".ge-node--stage .ge-stage__header .ge-node__name").click()
    expect(page.locator(PANEL + " .ge-mapline-details__title")).to_have_text("Build")
    expect(panel.locator(".ge-mapline-details__group")).to_have_text(["Gets values from 1 node"])
    _assert_active(page, _ids(ids, [("Draft", "Build")]))
    _assert_framed(page, {ids["Draft"]})


def test_a_line_that_does_not_fit_says_so_on_its_row_and_a_broken_reference_still_has_its_badge_with_a_card_selected(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action = post(api, "/api/actions", name="Unfit rows")
    base = graph_url(action)
    a = node(api, action, "http", name="A", x=60, y=100, config={"url": "http://example.test/a"})
    b = node(api, action, "http", name="B", x=520, y=100, config={"url": "http://example.test/a"})
    gone = node(
        api, action, "http", name="Gone", x=520, y=320, config={"url": "http://example.test/a"}
    )
    trigger = kind_of(api, action, "trigger")
    for each in api.get(base).json()["nodes"]:
        if each["kind"] in ("trigger", "output"):
            api.patch(f"{base}/nodes/{each['id']}", json={"x": 60, "y": 600}).raise_for_status()
    api.patch(
        f"{base}/nodes/{b['id']}",
        json={
            "config": {
                "url": f"http://example.test/${{node:{a['id']}.data.x}}",
                "body": f"${{node:{trigger['id']}.output}} ${{node:{gone['id']}.output}}",
            }
        },
    ).raise_for_status()
    api.delete(f"{base}/nodes/{gone['id']}").raise_for_status()
    page.set_viewport_size({"width": 1400, "height": 800})
    page.goto(f"{base_url}/actions/{action['slug']}")
    _show_mapping(page, 2)
    card = page.locator(f'.ge-node[data-node-id="{b["id"]}"]')
    _pick(page, card)
    rows = page.locator(ROW)
    expect(rows).to_have_count(2)
    fine = page.locator(f'{ROW}[data-point-line="{a["id"]}>{b["id"]}"]')
    broken = page.locator(f'{ROW}[data-point-line="{trigger["id"]}>{b["id"]}"]')
    expect(fine).not_to_have_class(re.compile(r"is-unfit"))
    expect(broken).to_have_class(re.compile(r"\bis-unfit\b"))
    expect(broken.locator(".ge-mapline-details__state")).to_contain_text("Does not fit")
    expect(broken.locator(".ge-mapline-details__state svg")).to_have_count(
        1
    )  # a sign, not only a colour
    expect(broken).to_have_accessible_name(re.compile(r"1 reference does not fit\.$"))
    expect(fine.locator(".ge-mapline-details__state")).to_have_count(0)
    # the broken reference (to a node that is gone) has no line, but its badge: pressed, its references are shown in place of the lists, and the lists come back when it is closed
    expect(card.locator(".ge-broken")).to_have_count(1)
    card.locator(".ge-broken").click()
    expect(page.locator(PANEL + " .ge-mapline-details__title")).to_contain_text("broken reference")
    expect(page.locator(ROW)).to_have_count(0)
    page.keyboard.press("Escape")  # in the panel: closes the broken references
    expect(page.locator(ROW)).to_have_count(2)
    expect(card).to_have_class(re.compile(r"\bis-selected\b"))


def test_pointing_at_a_row_gives_its_line_the_emphasis_and_pressing_it_selects_the_line_as_pressing_the_line_does(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _example(api)
    _open(page, base_url, pipeline)
    test = _card(page, ids, "Test")
    _pick(page, test)
    own = _ids(
        ids,
        [("Compile", "Test"), ("Test", "Compile"), ("Test", "Package"), ("Test", "Notify")],
    )
    rows = page.locator(ROW)
    package = page.locator(f'{ROW}[data-point-line="{ids["Test"]}>{ids["Package"]}"]')
    expect(rows).to_have_count(4)
    x, y = centre(package)
    page.mouse.move(x, y)
    _assert_active(
        page, {f"{ids['Test']}>{ids['Package']}"}
    )  # its line has the emphasis of a line that is pointed at
    _assert_framed(page, {ids["Test"], ids["Package"]})
    expect(_line(page, ids, "Test", "Package").locator(".ge-mapline__label")).to_have_css(
        "visibility", "visible"
    )
    expect(_line(page, ids, "Test", "Notify")).to_have_css(
        "opacity", "0.3"
    )  # the card's other lines step back for the moment
    # from one row to the next: the emphasis follows, with no moment of the card between (the mouse never left the panel)
    notify = page.locator(f'{ROW}[data-point-line="{ids["Test"]}>{ids["Notify"]}"]')
    x, y = centre(notify)
    page.mouse.move(x, y)
    _assert_active(page, {f"{ids['Test']}>{ids['Notify']}"})
    # the mouse leaves the panel for the canvas: the card's lines are the active ones again
    page.mouse.move(700, 820)
    _assert_active(page, own)
    # pressing a row selects its line: the details are the line's own, the card lets go
    x, y = centre(package)
    page.mouse.click(x, y)
    line = _line(page, ids, "Test", "Package")
    expect(line).to_have_class(re.compile(r"\bis-selected\b"))
    expect(line).to_be_focused()  # as when Enter is pressed on the line
    expect(page.locator(PANEL + " .ge-mapline-details__title")).to_have_text("Test → Package")
    expect(page.locator(ROW)).to_have_count(0)
    expect(test).not_to_have_class(re.compile(r"\bis-selected\b"))
    _assert_active(page, {f"{ids['Test']}>{ids['Package']}"})
    # and it is the selection of that line: Escape lets go of it (the keys stay on the line, which they point at as the mouse would)
    page.keyboard.press("Escape")
    expect(page.locator(f"{LINE}.is-selected")).to_have_count(0)
    page.evaluate("() => document.activeElement?.blur()")
    _rest(page)


def test_the_keyboard_selects_a_card_with_space_reaches_its_list_and_lets_go_with_escape_and_the_screen_reader_hears_the_counts(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _example(api)
    _open(page, base_url, pipeline)
    test = _card(page, ids, "Test")
    compile_ = _card(page, ids, "Compile")
    status = page.locator(STATUS)
    described = test.get_attribute("aria-description") or ""
    assert re.fullmatch(
        r"mapped with: (Compile|Package|Notify)(, (Compile|Package|Notify)){2}", described
    ), described  # as it always was
    assert sorted(described.removeprefix("mapped with: ").split(", ")) == [
        "Compile",
        "Notify",
        "Package",
    ]
    compiled = compile_.get_attribute("aria-description")
    test.focus()
    page.keyboard.press("Space")
    expect(test).to_have_class(re.compile(r"\bis-selected\b"))
    first = page.locator(ROW).first
    expect(first).to_be_focused()  # the next thing the keys reach is the list
    # the focus on a row points at its line
    focused_line = first.get_attribute("data-point-line") or ""
    _assert_active(page, {focused_line})
    page.keyboard.press("Tab")
    second = page.locator(ROW).nth(1)
    expect(second).to_be_focused()
    _assert_active(page, {second.get_attribute("data-point-line") or ""})
    # Enter on a row selects its line; the keys are on the line
    second_line = second.get_attribute("data-point-line")
    page.keyboard.press("Enter")
    line = page.locator(f'{LINE}[data-mapping-id="{second_line}"]')
    expect(line).to_have_class(re.compile(r"\bis-selected\b"))
    expect(line).to_be_focused()
    page.keyboard.press("Escape")
    line.blur()  # the keys on a line point at it, as the mouse does; with them gone nothing is emphasised
    _rest(page)
    # the counts in words: in the description of the selected card (the others keep theirs) and said once, politely
    test.focus()
    page.keyboard.press("Space")
    expect(test).to_have_attribute(
        "aria-description", f"{described}. Gets values from 1 node. Gives values to 3 nodes"
    )
    expect(compile_).to_have_attribute("aria-description", compiled or "")  # the others keep theirs
    expect(status).to_have_text("Test selected. Gets values from 1 node. Gives values to 3 nodes.")
    # Escape in the list lets go of the card and the keys are on the card again
    expect(page.locator(ROW).first).to_be_focused()
    page.keyboard.press("Escape")
    _rest(page)
    expect(test).to_be_focused()
    expect(test).to_have_attribute("aria-description", described)
    # Enter still opens the settings of the card, as it did
    test.focus()
    page.keyboard.press("Enter")
    expect(page.locator("dialog[open]")).to_be_visible()


def test_stage_1_geometry_holds_while_a_card_is_selected_and_the_details_follow_the_card_that_is_moved(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _example(api)
    _open(page, base_url, pipeline)
    ship = _card(page, ids, "Ship")
    rest_problems = _problems(
        _geometry(page)
    )  # (see the test of the stubs: the ids make the picture differ a little from run to run)
    _pick(page, ship)
    assert _problems(_geometry(page)) == rest_problems
    panel = page.locator(PANEL)
    expect(panel).to_be_visible()

    def over() -> list[str]:
        """The details are about the lines of Ship, so they must not hide Ship or the cards at the other ends of its lines."""
        return _stands_over(page, ids, ("Ship", "Plan", "Draft"))

    assert over() == []
    # the card is moved: the lines are routed again and the picture holds; the details are placed again; it is still the selected one
    _drag(page, ship, -60, 90)
    expect(page.locator(LINE)).to_have_count(10)
    geometry = _geometry(page)
    assert all(line["route"] != "fallback" for line in geometry["lines"])
    expect(ship).to_have_class(re.compile(r"\bis-selected\b"))
    # what stage 1 makes of the moved layout is what it makes with the card selected: the selection changes classes, no line
    selected = _problems(geometry)
    shape = {line["id"]: (line["route"], round(line["total"], 3)) for line in geometry["lines"]}
    _let_go(page)
    rest = _geometry(page)
    assert _problems(rest) == selected
    assert {line["id"]: (line["route"], round(line["total"], 3)) for line in rest["lines"]} == shape
    _pick(page, ship)
    expect(panel).to_be_visible()
    assert over() == []
    _assert_active(page, _ids(ids, [("Plan", "Ship"), ("Ship", "Draft")]))
    # zoomed out: the same
    for _ in range(8):
        label = page.locator("[data-zoom-label]").text_content() or "100%"
        if int(label.strip("%")) <= 55:
            break
        page.locator("[data-zoom-out]").click()
    zoomed = _geometry(page)
    assert zoomed["scale"] < 0.6
    zoomed_problems = _problems(zoomed)
    _let_go(page)
    assert _problems(_geometry(page)) == zoomed_problems
    _pick(page, ship)
    expect(panel).to_be_visible()
    assert over() == []
    # the details never leave the viewport
    viewport, box = page.locator("[data-viewport]").bounding_box(), panel.bounding_box()
    assert viewport and box
    assert (
        viewport["x"] <= box["x"] and box["x"] + box["width"] <= viewport["x"] + viewport["width"]
    )
    assert (
        viewport["y"] <= box["y"] and box["y"] + box["height"] <= viewport["y"] + viewport["height"]
    )


def test_the_details_stand_clear_of_the_card_the_cards_at_the_other_ends_of_its_lines_and_the_bar_under_it(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _example(api)
    _open(page, base_url, pipeline)
    test = _card(page, ids, "Test")
    _pick(page, test)
    expect(page.locator(PANEL)).to_be_visible()
    assert _stands_over(page, ids, ("Test", "Compile", "Package", "Notify")) == []
    # the bar under the card (Edit, Delete, the menu) is not covered: it can be pressed with the details shown
    bar = test.locator(".ge-node-bar__inner").bounding_box()
    panel = page.locator(PANEL).bounding_box()
    assert bar and panel
    assert (
        panel["x"] >= bar["x"] + bar["width"]
        or bar["x"] >= panel["x"] + panel["width"]
        or panel["y"] >= bar["y"] + bar["height"]
        or bar["y"] >= panel["y"] + panel["height"]
    )
    test.locator("[data-node-action=more]").click()
    expect(page.get_by_role("menu")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.get_by_role("menu")).to_be_hidden()


def test_the_texts_are_german_with_the_german_locale_and_plural_forms_follow_the_number(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    page.context.add_cookies([{"name": "oa_lang", "value": "de", "url": base_url}])
    pipeline, ids = _example(api)
    _open(page, base_url, pipeline)
    expect(_card(page, ids, "Test").locator(".ge-count--gets")).to_have_accessible_name(
        "Bekommt Werte von 1 Node"
    )
    expect(_card(page, ids, "Test").locator(".ge-count--gives")).to_have_accessible_name(
        "Gibt Werte an 3 Nodes"
    )
    expect(_card(page, ids, "Compile").locator(".ge-count--gets")).to_have_accessible_name(
        "Bekommt Werte von 2 Nodes"
    )
    expect(_card(page, ids, "Ship").locator(".ge-count--gives")).to_have_accessible_name(
        "Gibt Werte an 1 Node"
    )
    _pick(page, _card(page, ids, "Test"))
    expect(page.locator(PANEL + " .ge-mapline-details__group")).to_have_text(
        ["Bekommt Werte von 1 Node", "Gibt Werte an 3 Nodes"]
    )
    expect(page.locator(ROW).first.locator(".ge-mapline-details__where")).to_have_text(
        re.compile(r"^in \S")
    )
    expect(page.locator(STATUS)).to_have_text(
        "Test gewählt. Bekommt Werte von 1 Node. Gibt Werte an 3 Nodes."
    )
    expect(_card(page, ids, "Test")).to_have_attribute(
        "aria-description",
        re.compile(r"Bekommt Werte von 1 Node\. Gibt Werte an 3 Nodes$"),
    )
    expect(page.locator(ROW).first).to_have_accessible_name(
        re.compile(r"^Mapping von Compile nach Test: output, conditions, 2 Referenzen\.")
    )


def test_the_counters_use_the_colours_of_the_theme_in_both_themes_and_the_frame_and_the_dimming_follow_it(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _example(api)
    _open(page, base_url, pipeline)
    probe = """(vars) => { const out = {}; for (const [k, v] of Object.entries(vars)) { const el = document.createElement('span'); el.style.color = `var(${v})`; document.body.append(el); out[k] = getComputedStyle(el).color; el.remove(); } return out; }"""
    seen = set()
    for theme in ("light", "dark"):
        page.evaluate(
            "(theme) => document.documentElement.setAttribute('data-theme', theme)", theme
        )
        colours = _settled(
            page,
            probe,
            {
                "accent": "--color-accent",
                "surface": "--color-surface",
                "text": "--color-text-primary",
            },
        )
        count = _card(page, ids, "Test").locator(".ge-count--gives")
        expect(count).to_have_css("border-top-color", colours["accent"])
        expect(count).to_have_css("background-color", colours["surface"])
        expect(count).to_have_css("color", colours["text"])
        seen.add(colours["surface"])
        _pick(page, _card(page, ids, "Test"))
        expect(_card(page, ids, "Compile")).to_have_css("outline-color", colours["accent"])
        expect(_line(page, ids, "Plan", "Ship")).to_have_css("opacity", "0.3")
        page.keyboard.press("Escape")
        _rest(page)
    assert len(seen) == 2  # the two themes are not the same colours


def test_the_lines_are_reached_with_the_keyboard_in_the_order_of_where_they_are(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """The order the settings are read in makes the lines in the order Plan, Test, Compile, Plan, Ship, ...: not the order they are read by eye. The groups are in the order of the page, which the
    Tab key follows: card by card, left to right in a row, the rows from the top, a card's lines together."""
    pipeline, ids = _example(api)
    _open(page, base_url, pipeline)
    names = {value: key for key, value in ids.items()}
    sources: list[str] = [
        names[source]
        for source in page.evaluate(
            "() => [...document.querySelectorAll('.ge-mapline')].map((g) => g.dataset.mappingFrom)"
        )
    ]
    assert len(sources) == 10
    # the top row from the left (Plan, Compile, Test, Ship), then the lower one (Draft, Lint); the lines of a card are together
    order: list[str] = []
    for source in sources:
        if not order or order[-1] != source:
            order.append(source)
    assert order == ["Plan", "Compile", "Test", "Ship", "Draft", "Lint"], sources
    assert [sources.count(name) for name in order] == [2, 1, 3, 1, 2, 1]
    # the Tab key goes through them in that order
    groups = page.locator(LINE)
    groups.first.focus()
    walked = [groups.first.get_attribute("data-mapping-id")]
    for _ in range(9):
        page.keyboard.press("Tab")
        walked.append(page.evaluate("() => document.activeElement?.dataset?.mappingId ?? null"))
    assert walked == page.evaluate(
        "() => [...document.querySelectorAll('.ge-mapline')].map((g) => g.dataset.mappingId)"
    )
    # moving a card to the other side of the row puts its lines where it is now: the order follows what is seen
    _drag(page, _card(page, ids, "Plan"), 330, 330)
    expect(page.locator(LINE)).to_have_count(10)
    moved = [
        names[source]
        for source in page.evaluate(
            "() => [...document.querySelectorAll('.ge-mapline')].map((g) => g.dataset.mappingFrom)"
        )
    ]
    assert moved == [
        "Compile",
        "Test",
        "Test",
        "Test",
        "Ship",
        "Draft",
        "Draft",
        "Lint",
        "Plan",
        "Plan",
    ]  # Plan is below the lower row now
