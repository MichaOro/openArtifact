"""For Each in the editor and on the flow page (card #238, stage B, ADR-121): the node in the add menu with its ports, the way back drawn below the nodes and saved
as an ordinary edge into the input "next", the suggestions of ``${loop.*}`` only in the branch, the check before publishing, the count on the way back on the flow
page and the items in the history."""

from __future__ import annotations

from typing import Any, cast

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.edit_fields_rows import rows
from tests.e2e.helpers import Board, drag, eventually, executions, pick_node, start, wait_executions
from tests.helpers import build_pipeline, connect, graph_url, kind_of, link, node, post

PATHS = "docs/a.md\ndocs/b.md\ndocs/c.md"

#: In the browser: the way back's line in page coordinates: where it starts, its lowest point, where it ends and the card boxes it must pass below.
BACK_LINE = """() => {
  const path = document.querySelector('.ge-edge--loop .ge-edge__line');
  const m = path.getScreenCTM();
  const L = path.getTotalLength();
  const at = (t) => { const p = path.getPointAtLength(L * t); return { x: p.x * m.a + p.y * m.c + m.e, y: p.x * m.b + p.y * m.d + m.f }; };
  let low = -Infinity, inside = 0;
  const rects = [...document.querySelectorAll('.ge-node[data-node-id]')].map((n) => n.getBoundingClientRect());
  for (let i = 0; i <= 200; i += 1) {
    const p = at(i / 200);
    low = Math.max(low, p.y);
    if (rects.some((r) => p.x > r.left + 2 && p.x < r.right - 2 && p.y > r.top + 2 && p.y < r.bottom - 2)) inside += 1;
  }
  return { start: at(0), end: at(1), near_end: at(0.99), low, inside, bottoms: rects.map((r) => r.bottom) };
}"""


def scene(api: httpx.Client, *, back: bool = True, outside: bool = False) -> dict[str, Any]:
    """An action definition: Trigger, For Each over three paths, an Edit Fields node in its branch that leads back to "Next item", then the Output."""
    action = post(api, "/api/actions", name="Each file")
    for edge in api.get(graph_url(action)).json()[
        "edges"
    ]:  # the Trigger to Output connection that a new definition has
        api.delete(f"{graph_url(action)}/edges/{edge['id']}")
    trigger, out = kind_of(api, action, "trigger"), kind_of(api, action, "output")
    for placed, x, y in (
        (trigger, 40, 170),
        (out, 1010, 170),
    ):  # the ends where a left to right line puts them
        moved = api.patch(f"{graph_url(action)}/nodes/{placed['id']}", json={"x": x, "y": y})
        assert moved.status_code == 200, moved.text
    each = node(api, action, "for_each", name="Each path", x=260, y=150, config={"list": PATHS})
    note = node(
        api, action, "set", name="Note path", x=640, y=60, config={"fields": "path = ${loop.item}"}
    )
    connect(api, action, trigger, "out", each, "in")
    connect(api, action, each, "each", note, "in")
    if back:
        connect(api, action, note, "pass", each, "next")
    connect(api, action, each, "done", out, "pass")
    if outside:
        node(
            api,
            action,
            "set",
            name="Outside",
            x=640,
            y=330,
            config={"fields": "bad = ${loop.item}"},
        )
    return action


def run_dry(api: httpx.Client, action: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Dry-run the action; returns the number of the artifact and the finished execution."""
    started = api.post(f"/api/graphs/{action['id']}/dry-run", json={})
    assert started.status_code == 201, started.text
    task_id = started.json()["task_id"]
    eventually(
        lambda: api.get(f"/api/tasks/{task_id}/executions").json()["items"][0]["status"],
        "done",
        timeout=15,
    )
    return api.get(f"/api/tasks/{task_id}").json()["number"], api.get(
        f"/api/tasks/{task_id}/executions"
    ).json()["items"][0]


def test_for_each_is_in_the_flow_cluster_of_the_add_menu_with_its_ports_in_words(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action = post(api, "/api/actions", name="Menu")
    page.goto(f"{base_url}/actions/{action['slug']}")
    # the editor has read its graph: only then does the menu answer a click
    expect(page.locator(".ge-node--output")).to_be_visible()
    page.click("[data-add-menu]")
    pick_node(page, "for_each")
    card = page.locator(".ge-node--for_each")
    expect(card).to_have_count(1)
    ports = {p.get_attribute("data-port"): p for p in card.locator(".ge-port").all()}
    visible = sorted(cast(str, name) for name, p in ports.items() if p.is_visible())
    assert visible == ["done", "each", "in", "next"], (
        visible
    )  # "fail" is there only with the error output
    labels = {name: ports[name].get_attribute("data-label") for name in visible}
    assert (
        labels["each"] == "Each item" and labels["done"] == "Done" and labels["next"] == "Next item"
    ), labels
    assert ports["next"].get_attribute("data-side") == "bottom"
    box, port = card.bounding_box(), ports["next"].bounding_box()
    assert box and port
    assert abs(port["y"] + port["height"] / 2 - (box["y"] + box["height"])) <= 2, (
        "the input Next item sits on the bottom edge"
    )
    assert abs(port["x"] + port["width"] / 2 - (box["x"] + box["width"] / 2)) <= 2, "in the middle"


def test_the_way_back_runs_below_the_nodes_into_the_bottom_port_and_is_named(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action = scene(api)
    page.set_viewport_size({"width": 1500, "height": 800})
    page.goto(f"{base_url}/actions/{action['slug']}")
    expect(page.locator(".ge-edge--loop")).to_have_count(1)
    expect(page.locator(".ge-edge--loop .ge-edge__label")).to_have_text("repeats")
    page.wait_for_timeout(300)
    line = page.evaluate(BACK_LINE)
    port = page.locator('.ge-node--for_each .ge-port[data-port="next"]').bounding_box()
    assert port
    assert line["inside"] == 0, f"the way back runs through a card: {line}"
    joined = [page.locator(f".ge-node--{kind}").bounding_box() for kind in ("for_each", "set")]
    assert all(joined)
    assert line["low"] > max(b["y"] + b["height"] for b in joined if b) + 10, (
        f"it runs below the two nodes it joins: {line}"
    )
    assert abs(line["end"]["x"] - (port["x"] + port["width"] / 2)) <= 3
    assert line["near_end"]["y"] > line["end"]["y"], (
        "the last stretch comes up into the port from below"
    )
    assert page.locator(".ge-edge--loop .ge-edge__line").evaluate(
        "e => e.getAttribute('marker-end')"
    ), "the arrow of a flow edge"


def test_a_way_back_dragged_from_the_branch_into_next_is_saved_as_an_ordinary_edge(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action = scene(api, back=False)
    page.set_viewport_size({"width": 1500, "height": 800})
    page.goto(f"{base_url}/actions/{action['slug']}")
    expect(page.locator(".ge-edge--loop")).to_have_count(0)
    drag(
        page,
        page.locator(".ge-node--set .ge-port--pass"),
        page.locator(".ge-node--for_each .ge-port--next"),
    )
    expect(page.locator(".ge-edge--loop")).to_have_count(1)

    def ends() -> list[tuple[str, str]]:
        return sorted(
            (e["source_port"], e["target_port"]) for e in api.get(graph_url(action)).json()["edges"]
        )

    eventually(ends, [("done", "pass"), ("each", "in"), ("out", "in"), ("pass", "next")])
    page.reload()
    expect(page.locator(".ge-edge--loop")).to_have_count(1)
    assert page.evaluate(BACK_LINE)["inside"] == 0


def test_only_the_branch_offers_the_references_of_the_loop(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action = scene(api, outside=True)
    page.set_viewport_size({"width": 1500, "height": 900})
    page.goto(f"{base_url}/actions/{action['slug']}")

    def suggestions(kind: str, name: str, typed: str = "${loop.") -> list[str]:
        page.locator(f".ge-node--{kind}", has_text=name).first.dblclick(position={"x": 30, "y": 5})
        window = page.locator("#node-window")  # an Edit Fields node opens the window with registers
        expect(window).to_be_visible()
        field = rows(window).first.locator(".sf__extra")
        field.fill(typed)
        page.wait_for_timeout(300)
        found = page.locator(".popover--reference [role=option]").all_inner_texts()
        field.press(
            "Escape"
        )  # closes the list, which lies over the footer in the row's narrower window
        expect(page.locator(".popover--reference")).to_have_count(0)
        # Escape would ask before it drops the typed text, Cancel does not
        window.get_by_role("button", name="Cancel").click()
        expect(window).to_be_hidden()
        return found

    inside = suggestions("set", "Note path")
    assert (
        any("loop.item" in text for text in inside)
        and any("loop.index" in text for text in inside)
        and any("loop.count" in text for text in inside)
    ), inside
    assert any("loop." in text for text in suggestions("set", "Note path", "${")), (
        "in the branch the loop is a group of the first list"
    )
    elsewhere = suggestions("set", "Outside", "${")
    assert elsewhere and not any("loop." in text for text in elsewhere), (
        f"outside the branch the loop is not offered, the other groups are: {elsewhere}"
    )


def test_publishing_names_the_loop_findings_of_the_server(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action = scene(api, back=False, outside=True)
    page.set_viewport_size({"width": 1500, "height": 900})
    page.goto(f"{base_url}/actions/{action['slug']}")
    page.locator("[data-publication-trigger]").click()
    page.locator("[data-publication-popover]").get_by_role("button", name="Publish").click()
    window = page.locator("#confirm-modal [data-confirm-items]")
    expect(window).to_be_visible()
    text = window.inner_text()
    assert "works only in the branch of a For Each" in text, text  # loop_outside
    assert "nothing leads back" in text, text  # loop_no_next


def test_the_flow_page_counts_the_way_back_and_the_item_the_loop_is_at(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    action = scene(api)
    number, execution = run_dry(api, action)
    page.set_viewport_size({"width": 1500, "height": 800})
    page.goto(f"{base_url}/artifacts/{number}/executions/{execution['id']}")
    expect(page.locator(".ge-edge--loop")).to_have_count(1)
    expect(page.locator(".ge-edge--loop .ef-edge__count text")).to_have_text("\u00d73")
    expect(page.locator(".ge-edge--loop .ge-edge__label")).to_have_count(
        0
    )  # the count takes the place of the name
    expect(page.locator(".ge-edge--loop .ef-edge__count title")).to_have_text("gone along 3 times")
    each = page.locator(".ge-node--for_each")
    expect(each.locator(".ef-badge")).to_contain_text("3 of 3")
    assert "3 of 3" in (each.get_attribute("aria-label") or "")


def run_in_pipeline(board: Board, action: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """A card of the board run through a pipeline whose one action is `action`; returns the card and its finished execution."""
    pipeline = build_pipeline(board.api, stages=1, name="Each flow")
    link(board.api, pipeline, pipeline["stages"][0][1], action)
    task = board.create("Item")
    start(board.api, task, pipeline)
    wait_executions(board.api, task, ["done"])
    return task, executions(board.api, task)[0]


def test_the_history_groups_the_steps_by_item(board: Board) -> None:
    task, execution = run_in_pipeline(board, scene(board.api))
    page = board.page
    steps = board.api.get(f"/api/tasks/{task['id']}/executions/{execution['id']}").json()["steps"]
    assert [s["item_index"] for s in steps if s["kind"] in ("for_each", "set")] == [
        1,
        1,
        2,
        2,
        3,
        3,
        None,
    ]
    board.open().open_card("Item").open_history()
    page.locator(".history-row__open").first.click()
    groups = page.locator(".history-group")
    expect(groups).to_have_count(3)
    expect(groups.nth(0).locator(".history-group__title")).to_have_text("Item 1 of 3: docs/a.md")
    expect(groups.nth(2).locator(".history-group__title")).to_have_text("Item 3 of 3: docs/c.md")
    expect(groups.nth(2)).to_have_attribute("data-item-index", "3")
    assert groups.nth(2).locator(":scope > details").get_attribute("open") is not None, (
        "the newest group is open"
    )
    assert groups.nth(0).locator(":scope > details").get_attribute("open") is None, (
        "an earlier one is folded"
    )
    groups.nth(0).locator(".history-group__summary").click()
    expect(groups.nth(0).locator(".history-step")).to_have_count(2)
    expect(groups.nth(0).locator("[data-step-item]").first).to_have_text("Item 1")
