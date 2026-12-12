"""In the browser: where the lines of the Mapping tab run, and how a line pointed at stands out (ADR-181, editor/mapping-routes-model.js, canvas.js ``#drawMapping`` and ``#paintActive``).

A line leaves the side of the card its data comes from and ends in an arrow at the card that uses it; it runs round the cards, never through them (in a free channel between the rows, or round the whole
graph), every line has a place of its own on a side and a lane of its own in a channel, the labels keep apart, and where no way round exists the line is drawn as it always was and marked
``is-fallback``. The checks here are geometric: every line is sampled in screen coordinates and compared with the rectangles of the cards, as ``test_edges_under_cards.py`` does for the connections of
the flow. Pointing at a line (the mouse over it, the keyboard on it, a tap) lets the other lines step back and frames the two cards it joins.
"""

from __future__ import annotations

import re
from typing import Any

import httpx
import pytest
from playwright.sync_api import Browser, Locator, Page, expect

from tests.e2e.helpers import centre
from tests.e2e.test_guard_inputs import _health
from tests.e2e.test_guard_inputs_mapping import _place
from tests.e2e.test_mapping_tab import LINE, _free_point
from tests.helpers import graph_url, kind_of, node, post

pytestmark = pytest.mark.e2e

#: The example graph of the concept: eight cards in two rows, a stage "Build" round the four in the middle, and ten lines: one against the flow, a pair between Compile and Test (one each way), a long one from
#: Plan to Ship (it would run through two cards), a line into the stage (it is the place of a guard on the stage) and the rest. (from, to, the paths of the references it makes.)
STAGE = {"x": 360, "y": 40, "width": 676, "height": 350}
OUTSIDE = {"Plan": (24, 96), "Draft": (24, 250), "Ship": (1100, 96), "Notify": (1100, 250)}
INSIDE = {"Compile": (416, 96), "Test": (730, 96), "Lint": (416, 250), "Package": (730, 250)}
LINES = [
    ("Plan", "Compile", ["output"]),
    ("Compile", "Test", ["output", "data.conditions"]),
    ("Test", "Compile", ["data.condition"]),
    ("Plan", "Ship", ["data.version"]),
    ("Draft", "Lint", ["data.notes"]),
    ("Lint", "Package", ["data.report"]),
    ("Test", "Package", ["data.result"]),
    ("Ship", "Draft", ["data.tag"]),
    ("Test", "Notify", ["data.status"]),
]
HEADER = 44  # the header of a stage (editor/node-types.js)
CHECK = "**/check?scope=references"  # the editor asks the server's check a moment after the tab is shown and draws the lines again when it has answered


def _show_mapping(page: Page, lines: int) -> None:
    """Open the Mapping tab and wait until the editor has drawn the lines for the last time: the answer of the check redraws them (every group is a new element), and a point taken from a line drawn
    before that is a point of a line that is gone. The tab asks the check only for a graph that is there: a click before the editor has drawn its cards asks for nothing (a test that opens the tab straight
    after ``goto`` waited 30 s for an answer that was never asked for), so the first card is waited for."""
    expect(page.locator(".ge-node").first).to_be_visible()
    with page.expect_response(CHECK) as answer:
        page.get_by_role("tab", name="Mapping").click()
    answer.value.finished()
    page.evaluate(
        "() => new Promise((resolve) => requestAnimationFrame(() => setTimeout(resolve, 50)))"
    )
    expect(page.locator(LINE)).to_have_count(lines)


#: Every line sampled in screen coordinates (every 2 units along it, and its last point) with its two ends in canvas units, the cards and the labels as rectangles on the screen.
GEOMETRY = """() => {
  const cards = [...document.querySelectorAll('.ge-node:not(.ge-node--stage)')].map((n) => {
    const r = n.getBoundingClientRect();
    return { id: n.dataset.nodeId, x: r.left, y: r.top, w: r.width, h: r.height };
  });
  const lines = [...document.querySelectorAll('.ge-mapline')].map((g) => {
    const path = g.querySelector('.ge-mapline__line');
    const m = path.getScreenCTM();
    const total = path.getTotalLength();
    const lengths = [];
    for (let at = 0; at < total; at += 2) lengths.push(at);
    lengths.push(total);
    const samples = lengths.map((at) => {
      const p = path.getPointAtLength(at);
      return { at, x: p.x * m.a + p.y * m.c + m.e, y: p.x * m.b + p.y * m.d + m.f, ux: p.x, uy: p.y };
    });
    const label = g.querySelector('.ge-mapline__label').getBoundingClientRect();
    const [start, end] = [samples[0], samples[samples.length - 1]];
    return {
      id: g.dataset.mappingId, label_text: g.dataset.mappingLabel, from: g.dataset.mappingFrom, to: g.dataset.mappingTo, route: g.dataset.mappingRoute, cls: g.getAttribute('class'), total, samples,
      start: { x: start.ux, y: start.uy }, end: { x: end.ux, y: end.uy }, label: { x: label.left, y: label.top, w: label.width, h: label.height },
    };
  });
  return { cards, lines, scale: document.querySelector('[data-edges]').getScreenCTM().a };
}"""


def _example(api: httpx.Client) -> tuple[dict[str, Any], dict[str, str]]:
    """A pipeline of eight If cards (the cards read the references in their conditions), four of them in the stage Build, with the lines of ``LINES`` and one more into the stage: the place of a guard on it
    reads the output of Draft. Returns the pipeline and the ids by name."""
    pipeline = post(api, "/api/pipelines", name="Dense")
    base = graph_url(pipeline)
    stage = node(api, pipeline, "stage", name="Build", x=STAGE["x"], y=STAGE["y"])
    api.patch(
        f"{base}/nodes/{stage['id']}", json={"width": STAGE["width"], "height": STAGE["height"]}
    ).raise_for_status()
    ids = {"Build": stage["id"]}
    for name, (x, y) in OUTSIDE.items():
        ids[name] = node(api, pipeline, "if", name=name, x=x, y=y)["id"]
    for name, (
        x,
        y,
    ) in INSIDE.items():  # inside a stage a position is relative to its body, under the header
        ids[name] = node(
            api,
            pipeline,
            "if",
            name=name,
            x=x - STAGE["x"],
            y=y - STAGE["y"] - HEADER,
            stage_id=stage["id"],
        )["id"]
    reads: dict[str, list[str]] = {}
    for source, reader, paths in LINES:
        reads.setdefault(reader, []).extend(f"${{node:{ids[source]}.{path}}}" for path in paths)
    for reader, references in reads.items():
        condition = {
            "type": "condition",
            "value_type": "string",
            "operator": "equals",
            "left": " ".join(references),
            "right": "",
        }
        config = {"conditions": {"type": "group", "mode": "all", "items": [condition]}}
        api.patch(f"{base}/nodes/{ids[reader]}", json={"config": config}).raise_for_status()
    for each in api.get(base).json()[
        "nodes"
    ]:  # the Trigger and the Complete are put out of the way, below the picture
        if each["kind"] in ("trigger", "complete"):
            patch = {"x": 500 if each["kind"] == "trigger" else 800, "y": 460}
            api.patch(f"{base}/nodes/{each['id']}", json=patch).raise_for_status()
    _place(
        api,
        _health(api),
        pipeline,
        "stage",
        ids["Build"],
        {"history": f"${{node:{ids['Draft']}.output}}"},
    )
    return pipeline, ids


def _open(page: Page, base_url: str, pipeline: dict[str, Any], width: int = 1500) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(f"{base_url}/pipelines/{pipeline['slug']}")
    expect(page.locator(".ge-node--stage").first).to_be_visible()
    page.click("[data-zoom-fit]")
    _show_mapping(page, len(LINES) + 1)


def _geometry(page: Page) -> dict[str, Any]:
    found: dict[str, Any] = page.evaluate(GEOMETRY)
    return found


def _problems(geometry: dict[str, Any]) -> list[str]:
    """What is wrong with the picture: a line through a card (the first and last two units of a line may be in its own two cards), two lines ending in one point, two labels one on the other, and
    two lines that run side by side (more than 24 units of one within 5 units of the other and in the same direction: a crossing is no shared stretch, and is accepted)."""
    problems: list[str] = []
    lines = [line for line in geometry["lines"] if "is-fallback" not in line["cls"]]
    for line in lines:
        for card in geometry["cards"]:
            own = card["id"] in (line["from"], line["to"])
            for sample in line["samples"]:
                if own and (sample["at"] <= 2 or sample["at"] >= line["total"] - 2):
                    continue
                if (
                    card["x"] + 1 < sample["x"] < card["x"] + card["w"] - 1
                    and card["y"] + 1 < sample["y"] < card["y"] + card["h"] - 1
                ):
                    problems.append(
                        f"{line['label_text']} runs through a card at {sample['at']:.0f}"
                    )
                    break
    ends = [
        (line["id"], point) for line in geometry["lines"] for point in (line["start"], line["end"])
    ]
    for i, (a, p) in enumerate(ends):
        for b, q in ends[i + 1 :]:
            if a != b and ((p["x"] - q["x"]) ** 2 + (p["y"] - q["y"]) ** 2) ** 0.5 < 10:
                problems.append(f"{a} and {b} end in one point")
    labels = [(line["id"], line["label"]) for line in geometry["lines"]]
    for i, (a, p) in enumerate(labels):
        for b, q in labels[i + 1 :]:
            if (
                p["x"] < q["x"] + q["w"]
                and q["x"] < p["x"] + p["w"]
                and p["y"] < q["y"] + q["h"]
                and q["y"] < p["y"] + p["h"]
            ):
                problems.append(f"the labels of {a} and {b} overlap")
    tangents = {
        line["id"]: [_tangent(line["samples"], i) for i in range(len(line["samples"]))]
        for line in geometry["lines"]
    }
    for i, a in enumerate(geometry["lines"]):
        for b in geometry["lines"][i + 1 :]:
            side_by_side = 0
            for index, p in enumerate(a["samples"]):
                for other, q in enumerate(b["samples"]):
                    close = ((p["ux"] - q["ux"]) ** 2 + (p["uy"] - q["uy"]) ** 2) ** 0.5 < 5
                    t, u = tangents[a["id"]][index], tangents[b["id"]][other]
                    if (
                        close and abs(t[0] * u[0] + t[1] * u[1]) > 0.94
                    ):  # within 20 degrees of one direction: not a crossing
                        side_by_side += 2
                        break
            if side_by_side > 24:
                problems.append(
                    f"{a['label_text']} and {b['label_text']} run side by side for {side_by_side} units"
                )
    return problems


def _tangent(samples: list[dict[str, float]], i: int) -> tuple[float, float]:
    """The direction of a line at a sample (a unit vector, in canvas units)."""
    before, after = samples[max(i - 1, 0)], samples[min(i + 1, len(samples) - 1)]
    dx, dy = after["ux"] - before["ux"], after["uy"] - before["uy"]
    length = (dx * dx + dy * dy) ** 0.5 or 1.0
    return dx / length, dy / length


def _drag(page: Page, card: Locator, dx: float, dy: float) -> None:
    box = card.bounding_box()
    assert box
    x, y = box["x"] + 30, box["y"] + 8
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx / 2, y + dy / 2, steps=4)
    page.mouse.move(x + dx, y + dy, steps=4)
    page.mouse.up()


def _card(page: Page, ids: dict[str, str], name: str) -> Locator:
    return page.locator(f'.ge-node[data-node-id="{ids[name]}"]')


def _line(page: Page, ids: dict[str, str], source: str, target: str) -> Locator:
    return page.locator(
        f'{LINE}[data-mapping-from="{ids[source]}"][data-mapping-to="{ids[target]}"]'
    )


def test_no_line_runs_through_a_card_no_two_end_in_one_point_no_two_labels_overlap_also_after_a_move_a_zoom_and_a_change_of_tab(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _example(api)
    _open(page, base_url, pipeline)
    geometry = _geometry(page)
    assert (
        len(geometry["lines"]) == 10 and len(geometry["cards"]) == 10
    )  # the eight and the Trigger and the Complete below them
    assert all(line["route"] != "fallback" for line in geometry["lines"]), (
        "a way round exists for every line of this graph"
    )
    assert _problems(geometry) == []

    # a card is moved (down and to the right, off the line of its row): the lines are routed again round the new place
    _drag(page, _card(page, ids, "Ship"), -60, 90)
    expect(page.locator(LINE)).to_have_count(10)
    geometry = _geometry(page)
    assert all(line["route"] != "fallback" for line in geometry["lines"]), [
        (line["id"], line["route"]) for line in geometry["lines"]
    ]
    assert _problems(geometry) == []

    # zoomed out to half: the world is a transformation, so the same holds (in screen coordinates)
    for _ in range(8):
        label = page.locator("[data-zoom-label]").text_content() or "100%"
        if int(label.strip("%")) <= 55:
            break
        page.locator("[data-zoom-out]").click()
    assert int((page.locator("[data-zoom-label]").text_content() or "100").strip("%")) <= 55
    zoomed = _geometry(page)
    assert zoomed["scale"] < 0.6
    assert _problems(zoomed) == []

    # Definition and back to Mapping, twice: the same picture each time (nothing is kept from the first drawing)
    before = {line["id"]: (line["route"], round(line["total"], 3)) for line in zoomed["lines"]}
    for _ in range(2):
        page.get_by_role("tab", name="Definition").click()
        expect(page.locator(LINE)).to_have_count(0)
        page.get_by_role("tab", name="Mapping").click()
        expect(page.locator(LINE)).to_have_count(10)
        again = _geometry(page)
        assert _problems(again) == []
        assert {
            line["id"]: (line["route"], round(line["total"], 3)) for line in again["lines"]
        } == before


def test_the_long_line_and_the_one_against_the_flow_go_round_in_the_channel_between_the_rows_and_the_others_keep_their_curve(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _example(api)
    _open(page, base_url, pipeline)
    modes = {line["id"]: line["route"] for line in _geometry(page)["lines"]}
    detours = {key for key, mode in modes.items() if mode == "detour"}
    assert detours == {f"{ids['Plan']}>{ids['Ship']}", f"{ids['Ship']}>{ids['Draft']}"}
    assert set(modes.values()) == {"free", "detour"}
    # the two detours run between the two rows: below the top row (it ends at y 180) and above the lower one (it starts at 250), each in a lane of its own
    runs = []
    for source, target in (("Plan", "Ship"), ("Ship", "Draft")):
        line = _line(page, ids, source, target).locator(".ge-mapline__line")
        runs.append(
            line.evaluate(
                """(e) => { const total = e.getTotalLength(); const ys = []; for (let at = 0; at < total; at += 2) ys.push(e.getPointAtLength(at).y);
                  return ys.sort((a, b) => a - b)[Math.floor(ys.length * 0.9)]; }"""
            )
        )
    assert all(180 < run < 250 for run in runs), runs
    assert abs(runs[0] - runs[1]) >= 11, runs  # a lane (12 units) apart
    # the tooltip, the accessible name and the selection are the line's, as before
    line = _line(page, ids, "Plan", "Ship")
    expect(line).to_have_attribute("data-mapping-label", "version")
    point = _free_point(page, line)
    page.mouse.click(point["x"], point["y"])
    expect(line).to_have_class(re.compile(r"\bis-selected\b"))


def test_a_graph_with_no_way_round_is_drawn_as_it_always_was_marked_as_a_fallback_and_the_line_stays_selectable(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """Three cards in a row and a card above and one below the column right of the first, touching it: a line from the first to the last would run through the one between them, and no detour can leave
    the first card (up and down are shut), so it is drawn as before (behind the cards) with the class ``is-fallback``."""
    action = post(api, "/api/actions", name="Packed")
    base = graph_url(action)
    spots = {
        "A": (0, 300),
        "B": (350, 300),
        "C": (700, 300),
        "Above": (150, 216),
        "Below": (150, 384),
    }
    made = {
        name: node(
            api, action, "http", name=name, x=x, y=y, config={"url": "http://example.test/a"}
        )
        for name, (x, y) in spots.items()
    }
    for each in api.get(base).json()["nodes"]:
        if each["kind"] in ("trigger", "output"):
            api.patch(f"{base}/nodes/{each['id']}", json={"x": 40, "y": 700}).raise_for_status()
    api.patch(
        f"{base}/nodes/{made['C']['id']}",
        json={
            "config": {
                "url": "http://example.test/a",
                "body": f"${{node:{made['A']['id']}.data.x}}",
            }
        },
    ).raise_for_status()
    page.set_viewport_size({"width": 1500, "height": 900})
    page.goto(f"{base_url}/actions/{action['slug']}")
    _show_mapping(page, 1)
    line = page.locator(
        f'{LINE}[data-mapping-from="{made["A"]["id"]}"][data-mapping-to="{made["C"]["id"]}"]'
    )
    expect(line).to_have_count(1)
    expect(line).to_have_class(re.compile(r"\bis-fallback\b"))  # the line of old: no way round
    expect(line).to_have_attribute("data-mapping-route", "fallback")
    # it is still the line of old: behind the cards, and it can be selected on the free part between them
    point = _free_point(page, line)
    page.mouse.click(point["x"], point["y"])
    expect(line).to_have_class(re.compile(r"\bis-selected\b"))
    # nothing of it is NaN
    d = line.locator(".ge-mapline__line").get_attribute("d") or ""
    assert d.startswith("M ") and "NaN" not in d
    # and the same graph with the card in the way moved out of it has a free line, which is no fallback
    page.keyboard.press("Escape")
    _drag(page, page.locator(f'.ge-node[data-node-id="{made["B"]["id"]}"]'), 0, 250)
    expect(line).not_to_have_class(re.compile(r"\bis-fallback\b"))
    expect(line).to_have_attribute("data-mapping-route", "free")


def _dimmed(page: Page, name: str) -> float:
    line = page.locator(f'{LINE}[data-mapping-label="{name}"]').first
    return float(line.evaluate("(e) => getComputedStyle(e).opacity"))


def test_pointing_at_a_line_lets_the_others_step_back_and_frames_the_two_cards_with_the_mouse_and_with_the_keyboard(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _example(api)
    _open(page, base_url, pipeline)
    layer = page.locator("[data-edges]")
    expect(layer).not_to_have_class(re.compile(r"has-active-line"))
    assert _dimmed(page, "tag") == 1.0
    line = _line(page, ids, "Ship", "Draft")
    pill = line.locator(".ge-mapline__label")
    x, y = centre(pill)
    page.mouse.move(x, y)  # the mouse over the label of the line (a part of it)
    expect(layer).to_have_class(re.compile(r"has-active-line"))
    expect(line).to_have_class(re.compile(r"\bis-active\b"))
    # the others are at the opacity of the token, the line itself is full; the two cards it joins have a frame and no other card has
    expect(page.locator(f"{LINE}:not(.is-active)").first).to_have_css("opacity", "0.3")
    expect(line).to_have_css("opacity", "1")
    expect(page.locator(".ge-node.is-line-end")).to_have_count(2)
    for name in ("Ship", "Draft"):
        expect(_card(page, ids, name)).to_have_class(re.compile(r"\bis-line-end\b"))
        expect(_card(page, ids, name)).to_have_css("outline-style", "solid")
        expect(_card(page, ids, name)).to_have_css("outline-width", "2px")
    # not by the dimming alone: the line pointed at is thicker, and its label has the heavier frame
    thick = line.locator(".ge-mapline__line").evaluate(
        "(e) => parseFloat(getComputedStyle(e).strokeWidth)"
    )
    other = (
        _line(page, ids, "Plan", "Ship")
        .locator(".ge-mapline__line")
        .evaluate("(e) => parseFloat(getComputedStyle(e).strokeWidth)")
    )
    assert thick > other
    # the mouse leaves: everything is as it was
    page.mouse.move(700, 800)
    expect(layer).not_to_have_class(re.compile(r"has-active-line"))
    expect(page.locator(".ge-node.is-line-end")).to_have_count(0)
    expect(page.locator(f"{LINE}.is-active")).to_have_count(0)
    # the keyboard on a line does the same (a line is a button in the order of the page)
    line.focus()
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Tab")
    expect(line).to_be_focused()
    expect(layer).to_have_class(re.compile(r"has-active-line"))
    expect(page.locator(".ge-node.is-line-end")).to_have_count(2)
    line.blur()
    expect(layer).not_to_have_class(re.compile(r"has-active-line"))
    # the line that is selected stays the one pointed at while nothing else is
    page.keyboard.press("Escape")
    point = _free_point(page, _line(page, ids, "Plan", "Compile"))
    page.mouse.click(point["x"], point["y"])
    page.mouse.move(700, 800)
    expect(_line(page, ids, "Plan", "Compile")).to_have_class(re.compile(r"\bis-active\b"))
    expect(page.locator(".ge-node.is-line-end")).to_have_count(2)


def test_a_broken_line_is_never_dimmed_below_a_half_and_the_frame_follows_the_theme(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action = post(api, "/api/actions", name="Unfit")
    base = graph_url(action)
    a = node(api, action, "http", name="A", x=60, y=100, config={"url": "http://example.test/a"})
    b = node(api, action, "http", name="B", x=500, y=100, config={"url": "http://example.test/a"})
    c = node(api, action, "http", name="C", x=500, y=300, config={"url": "http://example.test/a"})
    trigger = kind_of(api, action, "trigger")
    api.patch(
        f"{base}/nodes/{b['id']}",
        json={"config": {"url": "http://example.test/a", "body": f"${{node:{a['id']}.data.x}}"}},
    ).raise_for_status()
    api.patch(  # the Trigger leaves no result to read: the line does not fit
        f"{base}/nodes/{c['id']}",
        json={
            "config": {"url": "http://example.test/a", "body": f"${{node:{trigger['id']}.output}}"}
        },
    ).raise_for_status()
    page.set_viewport_size({"width": 1400, "height": 800})
    page.goto(f"{base_url}/actions/{action['slug']}")
    _show_mapping(page, 2)
    broken = page.locator(f"{LINE}.is-unfit")
    fine = page.locator(f'{LINE}[data-mapping-from="{a["id"]}"]')
    expect(broken).to_have_count(1)
    for theme in ("light", "dark"):
        page.evaluate(
            "(theme) => document.documentElement.setAttribute('data-theme', theme)", theme
        )
        accent = page.evaluate(
            """() => { const probe = document.createElement('span'); probe.style.color = 'var(--color-accent)'; document.body.append(probe);
              const color = getComputedStyle(probe).color; probe.remove(); return color; }"""
        )
        x, y = centre(fine.locator(".ge-mapline__label"))
        page.mouse.move(x, y)
        expect(fine).to_have_class(re.compile(r"\bis-active\b"))
        expect(broken).to_have_css(
            "opacity", "0.5"
        )  # the others would be at 0.3: "something is wrong" does not vanish
        card = page.locator(f'.ge-node[data-node-id="{a["id"]}"]')
        expect(card).to_have_class(re.compile(r"\bis-line-end\b"))
        expect(card).to_have_css("outline-color", accent)
        page.mouse.move(700, 700)
        expect(page.locator(f"{LINE}.is-active")).to_have_count(0)
    expect(broken).to_have_css(
        "opacity", "1"
    )  # nothing is pointed at any more: it is back at full (after the short fade)


def test_a_label_beside_its_line_takes_the_pointer_and_one_over_the_edge_of_a_card_leaves_it_to_the_card(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, _ids = _example(api)
    _open(page, base_url, pipeline)
    beside = page.locator(".ge-mapline__label.is-beside:not(.is-over-card)")
    assert beside.count() >= 1, "the example has a label beside its line, clear of the cards"
    over = page.locator(".ge-mapline__label.is-over-card")
    assert over.count() >= 1, "and a label that overhangs a card in the narrow gap"
    under = "([x, y]) => document.elementFromPoint(x, y)?.closest('.ge-mapline__label, .ge-node')?.className.baseVal ?? document.elementFromPoint(x, y)?.closest('.ge-node')?.className ?? ''"
    for index in range(beside.count()):
        x, y = centre(beside.nth(index))
        assert "ge-mapline__label" in page.evaluate(
            under, [x, y]
        )  # the label itself is under the pointer: it has no line under it to pass the pointer on
    # a press on it selects its line, though the hit stroke of the line does not reach it
    x, y = centre(beside.first)
    page.mouse.click(x, y)
    expect(page.locator(f"{LINE}.is-selected")).to_have_count(1)
    expect(
        beside.first.locator("xpath=ancestor::*[contains(@class, 'ge-mapline')][1]")
    ).to_have_class(re.compile(r"\bis-selected\b"))
    # a label over the edge of a card takes no pointer: what is under it is the card
    page.keyboard.press("Escape")
    for index in range(over.count()):
        box = over.nth(index).bounding_box()
        assert box
        found = page.evaluate(under, [box["x"] + 1, box["y"] + box["height"] / 2])
        assert "ge-mapline__label" not in found


def test_a_tap_on_a_line_points_at_it_on_a_touch_screen_and_a_tap_on_the_canvas_lets_go(
    browser: Browser, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _example(api)
    context = browser.new_context(viewport={"width": 1500, "height": 900}, has_touch=True)
    try:
        page = context.new_page()
        _open(page, base_url, pipeline)
        layer = page.locator("[data-edges]")
        line = _line(page, ids, "Plan", "Compile")
        point = _free_point(page, line)
        page.touchscreen.tap(
            point["x"], point["y"]
        )  # there is no "over" with a finger: the tap selects the line, and that points at it
        expect(line).to_have_class(re.compile(r"\bis-selected\b"))
        expect(layer).to_have_class(re.compile(r"has-active-line"))
        expect(page.locator(".ge-node.is-line-end")).to_have_count(2)
        expect(page.locator(f"{LINE}:not(.is-active)").first).to_have_css("opacity", "0.3")
        box = page.locator("[data-viewport]").bounding_box()
        assert box
        page.touchscreen.tap(
            box["x"] + box["width"] - 40, box["y"] + box["height"] - 40
        )  # the empty canvas
        expect(layer).not_to_have_class(re.compile(r"has-active-line"))
        expect(page.locator(".ge-node.is-line-end")).to_have_count(0)
    finally:
        context.close()


def test_every_line_starts_with_a_dot_at_its_first_card_and_a_line_into_the_place_of_a_guard_carries_the_shield_in_its_label(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, ids = _example(api)
    _open(page, base_url, pipeline)
    dots = page.evaluate(
        """() => [...document.querySelectorAll('.ge-mapline')].map((g) => {
          const line = g.querySelector('.ge-mapline__line'), dot = g.querySelector('.ge-mapline__start'), p = line.getPointAtLength(0);
          return { id: g.dataset.mappingId, near: Math.hypot(Number(dot.getAttribute('cx')) - p.x, Number(dot.getAttribute('cy')) - p.y), r: Number(dot.getAttribute('r')),
                   events: getComputedStyle(dot).pointerEvents, fill: getComputedStyle(dot).fill, stroke: getComputedStyle(line).stroke };
        })"""
    )
    assert len(dots) == 10
    assert all(dot["near"] < 0.5 and dot["r"] == 3.6 and dot["events"] == "none" for dot in dots)
    assert all(
        dot["fill"] == dot["stroke"] for dot in dots
    )  # the colour of its line: the token of the theme
    # the line into the stage is the place of a guard on it: the shield is in its label, which is wider by the room of the shield; no other line has one
    guarded = _line(page, ids, "Draft", "Build")
    expect(guarded.locator(".ge-mapline__label svg.ge-mapline__glyph")).to_have_count(1)
    expect(page.locator(f"{LINE} .ge-mapline__glyph")).to_have_count(1)
    expect(guarded.locator("title")).to_contain_text("guard")
    plain = _line(page, ids, "Draft", "Lint").locator(".ge-mapline__label rect")
    text = guarded.locator(".ge-mapline__label text").text_content() or ""
    assert text == "output"
    width = float(guarded.locator(".ge-mapline__label rect").get_attribute("width") or 0)
    assert width == pytest.approx(
        len(text) * 6.5 + 14 + 16
    )  # the pill of a text of this length and the room of the glyph
    assert float(plain.get_attribute("width") or 0) == pytest.approx(len("notes") * 6.5 + 14)
    # the line into the frame of the stage ends at the side of the frame, not at a card
    end = guarded.locator(".ge-mapline__line").evaluate(
        "(e) => { const p = e.getPointAtLength(e.getTotalLength()); return {x: p.x, y: p.y}; }"
    )
    assert end["x"] == pytest.approx(STAGE["x"])  # the left side of the stage, where it is
