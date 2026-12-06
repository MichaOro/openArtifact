"""A connection that runs under a card is pale there and out of reach: the card carries the information, the line only the free part of
its way. Hover, the bar and a click belong to the free part; over a card the card is what the pointer finds. The flow page draws the same."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.helpers import eventually
from tests.helpers import connect, node, post

pytestmark = pytest.mark.e2e

#: What is under a point of the page: the node it belongs to (or "" ) and the class of the thing found.
FOUND = """([x, y]) => {
  const el = document.elementFromPoint(x, y);
  return { node: el?.closest('.ge-node')?.dataset.nodeId ?? '', edge: el?.closest('.ge-edge')?.dataset.edgeId ?? '', cls: String(el?.getAttribute('class') ?? '') };
}"""

#: A point on the line of an edge (page coordinates) at a fraction of its length.
POINT_ON = """([id, fraction]) => {
  const path = document.querySelector(`.ge-edge[data-edge-id="${id}"] .ge-edge__line`);
  const at = path.getPointAtLength(path.getTotalLength() * fraction);
  const m = path.getScreenCTM();
  return [at.x * m.a + at.y * m.c + m.e, at.x * m.b + at.y * m.d + m.f];
}"""


def _scene(api: httpx.Client) -> tuple[dict[str, Any], str, dict[str, Any]]:
    """Two cards on one level joined by a line, and a third card in the way between them (the action's own trigger line is elsewhere)."""
    action = post(api, "/api/actions", name="Under cards")
    left = node(api, action, "set", name="Left", x=60, y=500)
    right = node(api, action, "set", name="Right", x=1000, y=500)
    between = node(api, action, "set", name="Between", x=520, y=500)
    connect(api, action, left, "pass", right, "in")
    edges = api.get(f"/api/actions/{action['id']}").json()["edges"]
    edge = next(e["id"] for e in edges if e["source_id"] == left["id"])
    return action, edge, between


def _open(page: Page, base_url: str, action: dict[str, Any]) -> None:
    page.set_viewport_size({"width": 1500, "height": 950})
    page.goto(f"{base_url}/actions/{action['slug']}")
    expect(page.locator(".ge-edge")).to_have_count(2)


def _centre(page: Page, node_id: str) -> tuple[float, float]:
    box = page.locator(f'.ge-node[data-node-id="{node_id}"]').bounding_box()
    assert box
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def test_the_pointer_finds_the_card_where_the_line_runs_under_it_and_the_line_where_it_is_free(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action, edge, between = _scene(api)
    _open(page, base_url, action)
    over_card = page.evaluate(FOUND, list(_centre(page, between["id"])))
    assert over_card["node"] == between["id"], f"the card is under the pointer: {over_card}"
    assert over_card["edge"] == "", f"the line is out of reach over a card: {over_card}"
    free = page.evaluate(FOUND, page.evaluate(POINT_ON, [edge, 0.08]))
    assert free["edge"] != "", f"the free part of the line is under the pointer: {free}"


def test_the_bar_of_a_connection_shows_on_the_free_part_only_and_never_over_a_card(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action, edge, between = _scene(api)
    _open(page, base_url, action)
    bar = page.locator(".ge-edge-bar")
    page.mouse.move(*_centre(page, between["id"]))
    expect(bar).to_be_hidden()
    page.mouse.move(*page.evaluate(POINT_ON, [edge, 0.08]))
    expect(bar).to_be_visible()
    bar_box = bar.bounding_box()
    card = page.locator(f'.ge-node[data-node-id="{between["id"]}"]').bounding_box()
    assert bar_box and card
    apart = (
        bar_box["x"] + bar_box["width"] <= card["x"] or bar_box["x"] >= card["x"] + card["width"]
    )
    assert apart, f"the bar sits on the free part of the line, not on the card: {bar_box} {card}"


def test_a_click_on_a_card_over_the_line_selects_the_card_and_a_click_on_the_free_part_the_line(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action, edge, between = _scene(api)
    _open(page, base_url, action)
    page.mouse.click(*_centre(page, between["id"]))
    expect(page.locator(".ge-edge.is-selected")).to_have_count(0)
    expect(page.locator(f'.ge-node[data-node-id="{between["id"]}"].is-selected')).to_have_count(1)
    page.mouse.click(*page.evaluate(POINT_ON, [edge, 0.08]))
    expect(page.locator(".ge-edge.is-selected")).to_have_count(1)


def test_the_line_is_pale_over_the_card_and_full_beside_it(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    """The full line is clipped to what no card covers, a copy of it to what the cards cover: the clips are the cards' rectangles."""
    action, edge, between = _scene(api)
    _open(page, base_url, action)
    expect(page.locator(".ge-edge__through")).to_have_count(2)
    found = page.evaluate(
        """(id) => {
          const group = document.querySelector(`.ge-edge[data-edge-id="${id}"]`);
          const through = group.querySelector('.ge-edge__through');
          const line = group.querySelector('.ge-edge__line');
          const idOf = (el) => /url\\(["']?#([^"')]+)/.exec(el.getAttribute('clip-path') ?? '')?.[1];
          const covered = document.getElementById(idOf(through));
          const free = document.getElementById(idOf(line));
          const rects = [...covered.querySelectorAll('rect')].map((r) => ['x', 'y', 'width', 'height'].map((k) => Number(r.getAttribute(k))));
          return {
            opacity: Number(getComputedStyle(through).opacity),
            lineOpacity: Number(getComputedStyle(line).opacity),
            sameWay: through.getAttribute('d') === line.getAttribute('d'),
            rects,
            holes: (free.querySelector('path')?.getAttribute('d') ?? '').split('M ').length - 2,
            hitClipped: !!group.querySelector('.ge-edge__hit')?.getAttribute('clip-path'),
            marker: through.hasAttribute('marker-end'),
          };
        }""",
        edge,
    )
    assert 0 < found["opacity"] < 0.5, found
    assert found["lineOpacity"] == 1, found
    assert found["sameWay"] and not found["marker"], found
    assert found["rects"], found
    card = next(
        n
        for n in api.get(f"/api/actions/{action['id']}").json()["nodes"]
        if n["id"] == between["id"]
    )
    assert any(r[0] == card["x"] and r[1] == card["y"] for r in found["rects"]), (found, card)
    assert found["holes"] == len(found["rects"]), found
    assert found["hitClipped"], "only the free part takes the pointer"


def test_the_flow_page_draws_the_same_pale_copy(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action, edge, _between = _scene(api)
    started = api.post(f"/api/graphs/{action['id']}/dry-run", json={})
    assert started.status_code == 201, started.text
    task_id = started.json()["task_id"]
    eventually(
        lambda: (
            api.get(f"/api/tasks/{task_id}/executions").json()["items"][0]["status"] != "running"
        ),
        True,
    )
    execution = api.get(f"/api/tasks/{task_id}/executions").json()["items"][0]
    number = api.get(f"/api/tasks/{task_id}").json()["number"]
    page.set_viewport_size({"width": 1500, "height": 950})
    page.goto(f"{base_url}/artifacts/{number}/executions/{execution['id']}")
    expect(page.locator(".ge-edge")).to_have_count(2)
    expect(page.locator(".ge-edge__through")).to_have_count(2)
    expect(page.locator(".ge-edge__line")).to_have_count(2)
    clip = page.locator(f'.ge-edge[data-edge-id="{edge}"] .ge-edge__through').get_attribute(
        "clip-path"
    )
    assert clip and clip.startswith("url("), "the copy is clipped to the cards"
    assert page.evaluate("document.querySelectorAll('.ge-edge__hit').length") == 0
