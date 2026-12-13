"""In the browser: where the lines of the Mapping tab run, and how a line pointed at stands out (ADR-181, editor/mapping-routes-model.js, canvas.js ``#drawMapping`` and ``#paintActive``).

A line leaves the side of the card its data comes from and ends in an arrow at the card that uses it; it runs round the cards, never through them (in a free channel between the rows, or round the whole
graph), every line has a place of its own on a side and a lane of its own in a channel, the labels keep apart, and where no way round exists the line is drawn as it always was and marked
``is-fallback``. The checks here are geometric: every line is sampled in screen coordinates and compared with the rectangles of the cards, as ``test_edges_under_cards.py`` does for the connections of
the flow. Pointing at a line (the mouse over it, the keyboard on it, a tap) lets the other lines step back and frames the two cards it joins.
"""

from __future__ import annotations

import itertools
import re
from typing import Any

import httpx
import pytest
from playwright.sync_api import Browser, Locator, Page, expect

from tests.e2e.helpers import centre
from tests.e2e.test_guard_inputs import _health
from tests.e2e.test_guard_inputs_mapping import _place
from tests.e2e.test_mapping_tab import LINE, _free_point
from tests.helpers import connect, graph_url, kind_of, node, post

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
    before that is a point of a line that is gone. The tab strip is in the page when it is loaded, but the editor binds its tabs when it is built (after the node kinds, the agent names and the parts have come):
    a click before that does nothing, Mapping never turns on and no check is asked for, so a test that waited for the answer waited 30 s. The first card is drawn after the build, so it is waited for."""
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
  const frames = [...document.querySelectorAll('.ge-node--stage')].map((n) => {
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
  return { cards, frames, lines, scale: document.querySelector('[data-edges]').getScreenCTM().a };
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


#: The distance rule (ADR-181, addendum 2): the first lane of a channel lies 24 units from the edge of the cards it passes, the others follow 12 units apart.
FIRST_LANE, LANE_STEP = 24, 12


def _lane_gaps(geometry: dict[str, Any]) -> list[tuple[str, float, tuple[str, float]]]:
    """For every detour: how far its run (the longest straight stretch along the cards) lies from the nearest edge of a card that stands beside the run, in canvas units, and which edge that is
    (``"below"``: the run lies under that card's bottom edge, ``"above"``: over its top edge, and where it is, in canvas units): the lanes that hug the same edge are one stack."""
    found: list[tuple[str, float, tuple[str, float]]] = []
    scale = geometry["scale"]
    for line in geometry["lines"]:
        if line["route"] != "detour":
            continue
        samples = line["samples"]
        best: tuple[int, float, float, float] = (
            0,
            0.0,
            0.0,
            0.0,
        )  # (samples, y, x from, x to) of the longest horizontal stretch
        i = 0
        while i < len(samples) - 1:
            j = i
            while j + 1 < len(samples) and abs(samples[j + 1]["uy"] - samples[i]["uy"]) < 0.01:
                j += 1
            if j - i > best[0]:
                best = (j - i, samples[i]["y"], samples[i]["x"], samples[j]["x"])
            i = j + 1 if j > i else i + 1
        count, y, x0, x1 = best
        assert count >= 8, f"{line['label_text']} has no straight run along the cards"
        low, high = min(x0, x1), max(x0, x1)
        edges = [
            (abs(y - edge), "below" if edge is card_bottom else "above", edge)
            for card in geometry["cards"]
            if card["x"] < high and card["x"] + card["w"] > low
            for card_bottom, edge in ((True, card["y"] + card["h"]), (False, card["y"]))
        ]
        assert edges, f"{line['label_text']} passes no card"
        gap, side, edge = min(edges, key=lambda e: e[0])
        found.append((line["label_text"], gap / scale, (side, round(edge / scale / 4))))
    return found


def _assert_hugs(geometry: dict[str, Any]) -> None:
    """No lane lies further from the edge of the cards it hugs than the clearance of the first lane, a lane for each other lane of its stack (the lanes that hug one edge), and a little: the detours hug
    what they go round, and a wide gap or the way round the whole graph is not where the lanes are."""
    gaps = _lane_gaps(geometry)
    assert gaps
    stacks: dict[tuple[str, float], set[int]] = {}
    for _, gap, stack in gaps:
        stacks.setdefault(stack, set()).add(round(gap / LANE_STEP))
    for label, gap, stack in gaps:
        limit = FIRST_LANE + (len(stacks[stack]) - 1) * LANE_STEP + 6
        assert gap <= limit, (label, round(gap), limit, gaps)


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
    _assert_hugs(geometry)

    # a card is moved (down and to the right, off the line of its row): the lines are routed again round the new place
    _drag(page, _card(page, ids, "Ship"), -60, 90)
    expect(page.locator(LINE)).to_have_count(10)
    geometry = _geometry(page)
    assert all(line["route"] != "fallback" for line in geometry["lines"]), [
        (line["id"], line["route"]) for line in geometry["lines"]
    ]
    assert _problems(geometry) == []
    _assert_hugs(geometry)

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
    _assert_hugs(zoomed)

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


def test_a_line_the_channels_have_no_room_for_is_routed_on_the_grid_round_the_card_in_its_way_and_stays_a_line_of_its_own(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """The nested case of stage 3 (ADR-181, addendum 3): a card stands 20 units from the side the line leaves and 10 from the card it arrives at, so there is no channel to run in (no column between the cards
    is wide enough, and the lines of stage 1 were the fallback here). The line is a detour on the grid: orthogonal with rounded corners, through no card, no ``is-fallback``, and it takes the pointer like
    any other line. With the card in the way moved aside it is a free curve again."""
    action = post(api, "/api/actions", name="Nested")
    base = graph_url(action)
    spots = {"A": (280, 310), "B": (1050, 200), "C": (550, 180), "D": (810, 60)}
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
        f"{base}/nodes/{made['D']['id']}",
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
        f'{LINE}[data-mapping-from="{made["A"]["id"]}"][data-mapping-to="{made["D"]["id"]}"]'
    )
    expect(line).to_have_count(1)
    expect(line).not_to_have_class(re.compile(r"\bis-fallback\b"))
    expect(line).to_have_attribute("data-mapping-route", "detour")
    geometry = _geometry(page)
    assert _problems(geometry) == []
    # it runs on the grid: along the axes with rounded corners (every stretch of two units is a step along one axis, or round a corner), and further than the straight line, round the card
    samples = next(
        each for each in geometry["lines"] if each["id"] == line.get_attribute("data-mapping-id")
    )["samples"]
    straight = [
        step
        for step in itertools.pairwise(samples)
        if abs(step[1]["ux"] - step[0]["ux"]) < 1e-6 or abs(step[1]["uy"] - step[0]["uy"]) < 1e-6
    ]
    assert len(straight) > 0.7 * (len(samples) - 1), "the stretches of the way run along the axes"
    # it is a line of its own: it takes the pointer on a free part of it, and selecting it frames the two cards it joins
    point = _free_point(page, line)
    page.mouse.click(point["x"], point["y"])
    expect(line).to_have_class(re.compile(r"\bis-selected\b"))
    page.locator(
        "[id^='ge-mapline-details-'] button"
    ).first.click()  # the details of the line lie over the card that is moved next
    # and the same graph with the card in the way moved out of it has a free line
    _drag(page, page.locator(f'.ge-node[data-node-id="{made["C"]["id"]}"]'), 0, 300)
    expect(line).to_have_attribute("data-mapping-route", "free")


def test_while_a_card_is_dragged_the_lines_have_no_grid_and_the_drop_draws_it(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """Every move of the pointer redraws the lines of the Mapping tab, and the grid is too much work for that (ADR-181, addendum 3): a drag is drawn with the channels of stage 1 alone, the line the channels
    have no room for is its fallback while the card is held, and the drawing at the drop has the grid. The graph is the nested one of the test before; the card that is dragged has no line."""
    action = post(api, "/api/actions", name="Held")
    base = graph_url(action)
    spots = {
        "A": (280, 310),
        "B": (1050, 200),
        "C": (550, 180),
        "D": (810, 60),
        "Free": (1050, 520),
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
        f"{base}/nodes/{made['D']['id']}",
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
        f'{LINE}[data-mapping-from="{made["A"]["id"]}"][data-mapping-to="{made["D"]["id"]}"]'
    )
    expect(line).to_have_attribute("data-mapping-route", "detour")  # at rest: on the grid
    box = page.locator(f'.ge-node[data-node-id="{made["Free"]["id"]}"]').bounding_box()
    assert box
    x, y = box["x"] + 30, box["y"] + 8
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 20, y + 20, steps=4)
    page.mouse.move(x + 60, y + 40, steps=4)
    # held: the picture of stage 1 (no way for the channels: the line of old)
    expect(line).to_have_class(re.compile(r"\bis-fallback\b"))
    page.mouse.up()
    # dropped: one drawing with the grid
    expect(line).not_to_have_class(re.compile(r"\bis-fallback\b"))
    expect(line).to_have_attribute("data-mapping-route", "detour")
    assert _problems(_geometry(page)) == []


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


def _reading(
    api: httpx.Client, graph: dict[str, Any], reader: dict[str, Any], references: list[str]
) -> None:
    """The reader's setting holds the references: an If card in its condition, an HTTP card in its body."""
    base = graph_url(graph)
    text = " ".join(references)
    config: dict[str, Any]
    if reader["kind"] == "if":
        condition = {
            "type": "condition",
            "value_type": "string",
            "operator": "equals",
            "left": text,
            "right": "",
        }
        config = {"conditions": {"type": "group", "mode": "all", "items": [condition]}}
    else:
        config = {"url": "http://example.test/a", "body": text}
    api.patch(f"{base}/nodes/{reader['id']}", json={"config": config}).raise_for_status()


def _two_stages(api: httpx.Client) -> tuple[dict[str, Any], dict[str, str]]:
    """The first picture the owner sent: two stages of different height with a card (a router) between them and one line from a card in the first to a card in the second, past the router. The line
    ``mode`` used to drop below both frames; a second line, ``classification``, goes into the router. Returns the pipeline and the ids by name."""
    pipeline = post(api, "/api/pipelines", name="Two stages")
    base = graph_url(pipeline)
    first = node(api, pipeline, "stage", name="Requirements Analysis", x=40, y=100)
    second = node(api, pipeline, "stage", name="Work package", x=870, y=54)
    for stage, (width, height) in ((first, (372, 244)), (second, (372, 392))):
        api.patch(
            f"{base}/nodes/{stage['id']}", json={"width": width, "height": height}
        ).raise_for_status()
    refine = node(api, pipeline, "if", name="Refine Requirements", x=22, y=20, stage_id=first["id"])
    gap = node(api, pipeline, "if", name="Gap Analysis", x=56, y=72, stage_id=second["id"])
    router = node(api, pipeline, "if", name="Stage router", x=510, y=156)
    ids = {
        "first": first["id"],
        "second": second["id"],
        "Refine": refine["id"],
        "Gap": gap["id"],
        "Router": router["id"],
    }
    _reading(api, pipeline, gap, [f"${{node:{refine['id']}.data.mode}}"])
    _reading(api, pipeline, router, [f"${{node:{refine['id']}.data.classification}}"])
    for each in api.get(base).json()[
        "nodes"
    ]:  # the Trigger and the Complete out of the way, below the picture
        if each["kind"] in ("trigger", "complete"):
            patch = {"x": 400 if each["kind"] == "trigger" else 800, "y": 620}
            api.patch(f"{base}/nodes/{each['id']}", json=patch).raise_for_status()
    return pipeline, ids


#: The second picture the owner sent, as far as it can be told from it: a long row of cards in an action, references that go forward and back over the cards between, two small cards (tools) below the
#: first ones that stand on no line. (reader, [(source, path)...])
ROW = [
    "Integrate",
    "Format",
    "Save",
    "Read",
    "Check",
    "Evaluate",
    "Verdict",
    "Archive",
    "Overwrite",
    "Report",
]
ROW_READS: list[tuple[str, list[tuple[str, str]]]] = [
    ("Check", [("Integrate", "output"), ("Read", "data.proposed")]),
    ("Evaluate", [("Integrate", "data.reason"), ("Check", "data.ok")]),
    ("Read", [("Integrate", "data.body")]),
    (
        "Archive",
        [("Integrate", "data.body"), ("Check", "data.backup_name"), ("Evaluate", "output")],
    ),
    ("Integrate", [("Check", "data.report"), ("Evaluate", "output")]),
    ("Verdict", [("Evaluate", "data.result")]),
    ("Overwrite", [("Integrate", "output"), ("Archive", "data.body")]),
    ("Report", [("Integrate", "data.reason"), ("Verdict", "data.reason")]),
]


def _long_row(api: httpx.Client) -> tuple[dict[str, Any], dict[str, str]]:
    """An action with ten HTTP cards in a row (385 apart) in the flow's order, the references of ``ROW_READS``, and two tool cards below the row that stand on no line (they used to push the lanes
    below the row far away, because the way round the whole graph was measured from them). Returns the action and the ids by name."""
    action = post(api, "/api/actions", name="Long row")
    base = graph_url(action)
    trigger, output = kind_of(api, action, "trigger"), kind_of(api, action, "output")
    for edge in api.get(base).json()["edges"]:
        api.delete(f"{base}/edges/{edge['id']}")
    made = {
        name: node(
            api,
            action,
            "http",
            name=name,
            x=40 + 385 * i,
            y=140,
            config={"url": "http://example.test/a"},
        )
        for i, name in enumerate(ROW)
    }
    for name, x in (("GitHub MCP", 40), ("OpenArtifact MCP", 300)):
        made[name] = node(
            api, action, "http", name=name, x=x, y=420, config={"url": "http://example.test/a"}
        )
    api.patch(f"{base}/nodes/{trigger['id']}", json={"x": -300, "y": 140}).raise_for_status()
    api.patch(
        f"{base}/nodes/{output['id']}", json={"x": 40 + 385 * len(ROW), "y": 140}
    ).raise_for_status()
    chain = [trigger, *(made[name] for name in ROW), output]
    for before, after in itertools.pairwise(chain):
        connect(
            api,
            action,
            before,
            "out" if before is trigger else "pass",
            after,
            "pass" if after is output else "in",
        )
    for reader, sources in ROW_READS:
        _reading(
            api,
            action,
            made[reader],
            [f"${{node:{made[source]['id']}.{path}}}" for source, path in sources],
        )
    return action, {name: made[name]["id"] for name in made}


def test_between_two_stages_of_different_height_the_line_hugs_the_card_in_its_way_and_does_not_go_round_the_frames(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    pipeline, _ = _two_stages(api)
    page.set_viewport_size({"width": 1500, "height": 900})
    page.goto(f"{base_url}/pipelines/{pipeline['slug']}")
    expect(page.locator(".ge-node--stage").first).to_be_visible()
    page.click("[data-zoom-fit]")
    _show_mapping(page, 2)
    geometry = _geometry(page)
    by_label = {line["label_text"]: line for line in geometry["lines"]}
    mode = by_label["mode"]
    assert mode["route"] == "detour", "the router is in the way of the curve"
    assert by_label["classification"]["route"] == "free"
    gaps = {label: gap for label, gap, _ in _lane_gaps(geometry)}
    assert gaps["mode"] <= FIRST_LANE + 6, (
        gaps
    )  # the first lane of its channel: the clearance from the router it passes
    # and it does not go round the frames: its run lies above the lower edge of both (it used to lie 20 units under the taller one)
    run = max(sample["y"] for sample in mode["samples"])
    assert run < min(frame["y"] + frame["h"] for frame in geometry["frames"]), (
        run,
        geometry["frames"],
    )
    assert _problems(geometry) == []


def test_in_a_long_row_of_cards_the_detours_hug_the_row_and_the_lanes_have_no_empty_band_between_them(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action, _ = _long_row(api)
    page.set_viewport_size({"width": 1500, "height": 900})
    page.goto(f"{base_url}/actions/{action['slug']}")
    expect(page.locator(".ge-node").first).to_be_visible()
    page.click("[data-zoom-fit]")
    _show_mapping(page, sum(len(sources) for _, sources in ROW_READS))
    geometry = _geometry(page)
    assert all(line["route"] != "fallback" for line in geometry["lines"])
    _assert_hugs(geometry)
    # the lanes of the picture lie in a compact stack on each side of the row: no run is further from the next one nearer the cards than a lane and a little
    scale = geometry["scale"]
    runs: dict[str, list[float]] = {"above": [], "below": []}
    row_top = min(card["y"] for card in geometry["cards"] if card["h"] > 0)
    for line in geometry["lines"]:
        if line["route"] != "detour":
            continue
        run = max(
            (sample["y"] for sample in line["samples"]),
            key=lambda y: sum(1 for sample in line["samples"] if abs(sample["y"] - y) < 0.5),
        )
        runs["above" if run < row_top else "below"].append(run)
    for side, ys in runs.items():
        ordered = sorted(set(round(y / scale) for y in ys))
        assert all(b - a <= 2 * LANE_STEP for a, b in itertools.pairwise(ordered)), (
            side,
            ordered,
        )
