"""In the browser: the Mapping tab of the action editor (static/js/editor/view-tabs.js, canvas.js, mapping-lines-model.js, ADR-152).

The header of an action's editor has two tabs, Definition and Mapping. In Mapping the references in the settings of the nodes are drawn as dotted lines from the node
whose data is addressed to the node that uses it, with the last segment of the reference on them; a node with no mapping is greyed in the look of a card that has not run
(ADR-148) and stays fully usable. The tab is not stored: the editor opens on Definition. A pipeline's editor has the same two tabs (tests/e2e/test_pipeline_mapping_tab.py).
"""

from __future__ import annotations

import re
from typing import Any

import httpx
from playwright.sync_api import Locator, Page, expect

from tests.e2e.helpers import centre
from tests.e2e.test_agent_node_mapping import _action
from tests.e2e.test_agents import agents_url, api, llm, signed_in
from tests.helpers import graph_url, kind_of

__all__ = [
    "agents_url",
    "api",
    "llm",
    "signed_in",
]  # the fixtures of the agent browser tests, used by name

TABS = "[data-view-tabs]"
LINE = ".ge-mapline"


def _editor(
    page: Page,
    agents_url: str,
    api: httpx.Client,
    spacing: int = 300,
    trigger_inputs: bool = True,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Trigger -> "Get comments" -> "Fetch" -> "Ask" -> Output, laid out in a row, where Fetch uses ``data.items`` of Get comments and Ask uses the ``output`` and the
    ``status`` of Fetch (two references of one pair). The Trigger and the Output have no mapping. ``spacing`` is the distance between the left sides of two cards in a row.
    The Trigger declares the input ``who`` (`_action`); with ``trigger_inputs=False`` it declares none, and then it leaves no value to map (a Trigger that declares
    inputs has an anchor for them, ADR-160 addendum 1). Returns the action and the ids by name."""
    action = _action(api, "http")
    if not trigger_inputs:
        api.patch(
            f"{graph_url(action)}/nodes/{kind_of(api, action, 'trigger')['id']}",
            json={"config": {"inputs": []}},
        ).raise_for_status()
    nodes = api.get(graph_url(action)).json()["nodes"]
    ids = {n["name"]: n["id"] for n in nodes}
    for index, each in enumerate(nodes):
        api.patch(
            f"{graph_url(action)}/nodes/{each['id']}",
            json={"x": 40 + (index % 5) * spacing, "y": 120},
        ).raise_for_status()
    api.patch(
        f"{graph_url(action)}/nodes/{ids['Fetch']}",
        json={"config": {"url": f"http://example.test/${{node:{ids['Get comments']}.data.items}}"}},
    ).raise_for_status()
    api.patch(
        f"{graph_url(action)}/nodes/{ids['Ask']}",
        json={
            "config": {
                "url": f"http://example.test/${{node:{ids['Fetch']}.output}}",
                "body": f"${{card.title}} ${{node:{ids['Fetch']}.data.status}} ${{node:{ids['Ask']}.output}}",
            }
        },
    ).raise_for_status()
    page.goto(f"{agents_url}/actions/{action['slug']}")
    expect(page.locator(".ge-node").first).to_be_visible()
    return action, ids


#: What a test that reads or presses a connection or a line waits for. The editor draws the connections (and, in Mapping, the lines) again after the first drawing: once when the guards are loaded
#: (a moment after the nodes are drawn) and once when the check of the references has answered (about 300 ms after the Mapping tab is shown). Every group is a new element then: an element that
#: was found just before is gone, and what is read from it or sent to it is lost. This script goes into the page before it is opened (`_watch`) and marks the groups that are on the page when the
#: guards are asked for and when the question to the check is sent: a group with no mark has been drawn after the answer.
_WATCH = """() => {
  if (window.__watch) return;
  const watch = (window.__watch = { early: document.readyState === 'loading', guards: false, check: false });
  const real = window.fetch;
  const mark = (name) => document.querySelectorAll('.ge-edge, .ge-mapline').forEach((group) => group.setAttribute(name, ''));
  window.fetch = function (input, ...rest) {
    const url = String((input && input.url) || input);
    if (url.endsWith('/api/guards')) {
      watch.guards = true;
      mark('data-before-guards');
    } else if (url.includes('/check?scope=references')) {
      watch.check = true;
      mark('data-before-answer');
    }
    return real.call(this, input, ...rest);
  };
}"""
_GUARDS_DRAWN = "() => !window.__watch.early || (window.__watch.guards && !document.querySelector('[data-before-guards]'))"
_ANSWER_DRAWN = "() => window.__watch.check && !document.querySelector('[data-before-answer]')"


def _watch(page: Page) -> None:
    """Before the page is opened: see to it that `_settled` and `_show_mapping` can tell when the editor has drawn the connections and lines for the last time."""
    page.add_init_script(script=f"({_WATCH})()")


def _settled(page: Page) -> None:
    """The nodes are shown (`_editor`): wait until the guards are loaded and the connections drawn after that."""
    page.evaluate(_WATCH)
    page.wait_for_function(_GUARDS_DRAWN)


def _show_mapping(page: Page) -> None:
    """Show the Mapping tab and wait until the lines are drawn for the last time: after the guards (if `_watch` was called) and after the answer of the check of the references."""
    page.evaluate(_WATCH)
    page.get_by_role("tab", name="Mapping").click()
    page.wait_for_function(_GUARDS_DRAWN)
    page.wait_for_function(_ANSWER_DRAWN)


def _card(page: Page, name: str) -> Locator:
    return page.locator(f'.ge-node[aria-label$=": {name}"]')


def _line(page: Page, source: str, target: str, ids: dict[str, str]) -> Locator:
    return page.locator(
        f'{LINE}[data-mapping-from="{ids[source]}"][data-mapping-to="{ids[target]}"]'
    )


def _storage(page: Page) -> dict[str, Any]:
    found: dict[str, Any] = page.evaluate(
        "() => ({local: {...localStorage}, session: {...sessionStorage}, cookie: document.cookie})"
    )
    return found


def test_the_header_has_two_tabs_that_switch_with_the_keyboard_and_the_editor_opens_on_definition(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _editor(page, agents_url, api)
    tabs = page.locator(TABS)
    expect(tabs).to_have_attribute("role", "tablist")
    expect(tabs.get_by_role("tab")).to_have_text(["Definition", "Mapping"])
    definition, mapping = (
        tabs.get_by_role("tab", name="Definition"),
        tabs.get_by_role("tab", name="Mapping"),
    )
    expect(definition).to_have_attribute("aria-selected", "true")
    expect(mapping).to_have_attribute("aria-selected", "false")
    expect(page.get_by_role("tabpanel")).to_be_visible()  # the canvas is the panel of both tabs
    definition.focus()
    page.keyboard.press("ArrowRight")
    expect(mapping).to_have_attribute("aria-selected", "true")
    expect(mapping).to_be_focused()
    expect(page.get_by_role("tabpanel")).to_have_accessible_name("Mapping")
    expect(page.get_by_role("tabpanel")).to_be_visible()
    page.keyboard.press("Home")
    expect(definition).to_have_attribute("aria-selected", "true")
    page.keyboard.press("End")
    expect(mapping).to_have_attribute("aria-selected", "true")
    # the tab is not stored: a reload opens on Definition, with no lines and nothing grey
    page.reload()
    expect(page.locator(".ge-node").first).to_be_visible()
    expect(page.locator(TABS).get_by_role("tab", name="Definition")).to_have_attribute(
        "aria-selected", "true"
    )
    expect(page.locator(LINE)).to_have_count(0)
    expect(page.locator(".ge-node.is-unmapped")).to_have_count(0)


def test_in_mapping_the_card_with_no_mapping_is_grey_the_others_keep_their_colour_and_definition_shows_none_of_it(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _watch(page)
    _editor(page, agents_url, api)
    _show_mapping(page)
    # the Trigger and the Output have no mapping; "Ask" refers to itself and to the card: that is no mapping either way (it is mapped with Fetch)
    grey = page.locator(".ge-node.is-unmapped")
    expect(grey).to_have_count(2)
    for name in ("Trigger", "Output"):
        expect(page.locator(f'.ge-node.is-unmapped[aria-label$="{name}"]')).to_have_count(1)
    for name in ("Get comments", "Fetch", "Ask"):
        expect(_card(page, name)).not_to_have_class(re.compile(r"is-unmapped"))
    # the look is the one of a card that has not run: faded and grey (the tokens of ADR-148); the connected cards keep their colour
    trigger = page.locator('.ge-node.is-unmapped[aria-label$="Trigger"]')
    expect(trigger).to_have_css("filter", "grayscale(1)")
    expect(trigger).to_have_css("opacity", "0.42")  # (the fade takes a moment)
    assert _card(page, "Fetch").evaluate("e => getComputedStyle(e).filter") == "none"
    assert float(_card(page, "Fetch").evaluate("e => getComputedStyle(e).opacity")) == 1.0
    # the connections of the flow stay, muted
    flow = page.locator(".ge-edge")
    expect(flow).to_have_count(4)
    assert float(flow.first.evaluate("e => getComputedStyle(e).opacity")) < 1.0
    # back in Definition nothing of it is left
    page.get_by_role("tab", name="Definition").click()
    expect(page.locator(".ge-node.is-unmapped")).to_have_count(0)
    expect(page.locator(LINE)).to_have_count(0)
    assert float(page.locator(".ge-edge").first.evaluate("e => getComputedStyle(e).opacity")) == 1.0
    assert _card(page, "Trigger").evaluate("e => getComputedStyle(e).filter") == "none"


def test_a_line_runs_from_the_node_that_is_addressed_to_the_node_that_uses_it_with_the_last_segment_on_it(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _, ids = _editor(page, agents_url, api)
    page.get_by_role("tab", name="Mapping").click()
    # two pairs, so two lines: "Get comments" -> "Fetch" (data.items) and "Fetch" -> "Ask" (output and data.status, one line, both segments)
    expect(page.locator(LINE)).to_have_count(2)
    first = _line(page, "Get comments", "Fetch", ids)
    second = _line(page, "Fetch", "Ask", ids)
    expect(first).to_have_attribute("data-mapping-label", "items")
    expect(first.locator(".ge-mapline__label text")).to_have_text("items")
    expect(second.locator(".ge-mapline__label text")).to_have_text("output, status")
    # no line for the card, for Ask's reference to itself, or the other way round
    expect(_line(page, "Fetch", "Get comments", ids)).to_have_count(0)
    expect(_line(page, "Ask", "Ask", ids)).to_have_count(0)
    # it goes the way the data goes: it starts at the side of the addressed card and ends, with the arrow, at the side of the card that uses it
    ends = first.locator(".ge-mapline__line").evaluate(
        """e => {
            const box = (name) => { const n = document.querySelector(`.ge-node[aria-label$=": ${name}"]`); return {x: n.offsetLeft, y: n.offsetTop, w: n.offsetWidth, h: n.offsetHeight}; };
            const at = (p) => ({x: p.x, y: p.y}); const from = at(e.getPointAtLength(0)), to = at(e.getPointAtLength(e.getTotalLength()));
            return {from, to, a: box("Get comments"), b: box("Fetch"), marker: e.getAttribute("marker-end")};
        }"""
    )
    assert (
        abs(ends["from"]["x"] - (ends["a"]["x"] + ends["a"]["w"])) < 1.5
    )  # leaves the right side of the addressed card
    assert (
        abs(ends["to"]["x"] - ends["b"]["x"]) < 1.5
    )  # arrives at the left side of the card that uses it
    assert ends["marker"] == "url(#ge-arrow-mapping)"
    # it is told from a flow connection by more than its colour: it is dotted
    assert (
        first.locator(".ge-mapline__line").evaluate("e => getComputedStyle(e).strokeDasharray")
        != "none"
    )
    # the tooltip lists the complete references, with the names the editor shows
    title = second.locator("title").text_content() or ""
    assert "Fetch → Ask" in title
    assert "${node:Fetch.output}" in title
    assert "${node:Fetch.data.status}" in title


def test_the_description_of_a_card_says_what_it_is_mapped_with_and_a_change_of_tab_is_announced(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _editor(page, agents_url, api)
    status = page.locator("[data-view-status]")
    page.get_by_role("tab", name="Mapping").click()
    expect(status).to_have_text(
        "Mapping view: 2 lines show which node uses the values of which. Nodes without a mapping are greyed."
    )
    expect(_card(page, "Fetch")).to_have_attribute(
        "aria-description", "mapped with: Get comments, Ask"
    )
    expect(_card(page, "Get comments")).to_have_attribute("aria-description", "mapped with: Fetch")
    expect(_card(page, "Trigger")).to_have_attribute(
        "aria-description", "not mapped with another node"
    )
    expect(_card(page, "Fetch")).to_have_accessible_description("mapped with: Get comments, Ask")
    page.get_by_role("tab", name="Definition").click()
    expect(status).to_have_text("Definition view: the nodes and their connections.")
    expect(_card(page, "Fetch")).not_to_have_attribute(
        "aria-description", "mapped with: Get comments, Ask"
    )
    expect(_card(page, "Fetch")).to_have_accessible_name("HTTP request: Fetch")


def test_the_lines_follow_the_settings_when_a_reference_is_removed_in_the_editor(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """The lines are read again when a node changes (the editor's own save), not only when the page is loaded."""
    page = signed_in
    _editor(page, agents_url, api)
    page.get_by_role("tab", name="Mapping").click()
    expect(page.locator(LINE)).to_have_count(2)
    _card(page, "Fetch").dblclick(position={"x": 30, "y": 5})
    dialog = page.locator("#node-modal")
    expect(dialog).to_be_visible()
    url = dialog.get_by_label("URL", exact=True)
    expect(url).to_have_value("http://example.test/${node:Get comments.data.items}")
    url.fill("http://example.test/plain")
    url.blur()
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    expect(page.get_by_role("tab", name="Mapping")).to_have_attribute("aria-selected", "true")
    expect(page.locator(LINE)).to_have_count(1)  # only Fetch -> Ask is left
    expect(page.locator('.ge-node.is-unmapped[aria-label$="Get comments"]')).to_have_count(1)


def test_a_grey_card_can_still_be_selected_and_moved_and_the_lines_follow_a_moved_card_and_nothing_is_stored(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _, ids = _editor(page, agents_url, api)
    before = _storage(page)
    page.get_by_role("tab", name="Mapping").click()
    assert _storage(page) == before  # nothing of the view is kept in the browser
    # a grey card is selected by a click and moved by dragging
    trigger = page.locator('.ge-node.is-unmapped[aria-label$="Trigger"]')
    start = trigger.evaluate("e => [e.offsetLeft, e.offsetTop]")
    x, y = centre(trigger)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 40, y + 80, steps=6)
    page.mouse.up()
    expect(trigger).to_have_class(re.compile(r"is-selected"))
    after = trigger.evaluate("e => [e.offsetLeft, e.offsetTop]")
    assert after[0] > start[0] and after[1] > start[1]
    # a card that is on a line is moved and its line goes with it
    line = _line(page, "Get comments", "Fetch", ids).locator(".ge-mapline__line")
    d = line.get_attribute("d")
    fetch = _card(page, "Fetch")
    x, y = centre(fetch)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 20, y + 140, steps=6)
    page.mouse.up()
    expect(line).not_to_have_attribute("d", d or "")
    # a double click on a node opens its window in Mapping too, and Escape closes it again with the tab as it was
    _card(page, "Ask").dblclick(position={"x": 30, "y": 5})
    expect(page.locator("#node-modal")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#node-modal")).to_be_hidden()
    expect(page.get_by_role("tab", name="Mapping")).to_have_attribute("aria-selected", "true")
    assert _storage(page) == before


def test_the_lines_do_not_take_a_click_meant_for_a_card_and_the_explorer_stays_usable_in_mapping(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _editor(page, agents_url, api)
    page.get_by_role("tab", name="Mapping").click()
    for name in ("Get comments", "Fetch", "Ask", "Trigger"):
        x, y = centre(_card(page, name))
        top = page.evaluate(
            "([x, y]) => document.elementFromPoint(x, y).closest('.ge-node')?.getAttribute('aria-label')",
            [x, y],
        )
        assert top is not None and top.endswith(f": {name}"), (name, top)
    # a line is no connection: it has no bar with a pencil and a bin
    assert page.locator(".ge-mapline .ge-edge-bar").count() == 0
    page.locator("[data-explorer-open]").click()
    explorer = page.locator("[data-mapping-explorer]")
    expect(explorer).to_be_visible()
    page.get_by_role("tab", name="Definition").click()
    expect(explorer).to_be_visible()  # the explorer is open in both tabs
    page.get_by_role("tab", name="Mapping").click()
    expect(explorer).to_be_visible()
    expect(page.locator(LINE)).to_have_count(2)


# ── step A: the connections of the flow are inert in Mapping, a line can be selected and read ──

_FREE_POINT = """
group => {
  const hit = group.querySelector('.ge-mapline__hit'), line = group.querySelector('.ge-mapline__line');
  const matrix = line.getScreenCTM(), total = line.getTotalLength();
  const screen = (at) => { const p = line.getPointAtLength(at); const q = new DOMPoint(p.x, p.y).matrixTransform(matrix); return {x: q.x, y: q.y}; };
  const mine = (p) => document.elementFromPoint(p.x, p.y)?.closest('.ge-mapline') === group && document.elementFromPoint(p.x, p.y) === hit;
  // 20 units from each end, as always; a line too short to have a window worth the name (45 units: 5 of them) is looked at again with a margin of a sixth of its length (4 at least), so a stretch that takes the pointer
  // near an end is found. The test of the element under the point is the same in both rounds: a line that takes the pointer nowhere finds no point.
  for (const margin of [20, Math.min(20, Math.max(4, total / 6))]) {
    for (let at = margin; at < total - margin; at += 4) {
      const p = screen(at), before = screen(at - 2), after = screen(at + 2);
      if (!mine(p)) continue;
      const length = Math.hypot(after.x - before.x, after.y - before.y) || 1;
      return {x: p.x, y: p.y, nx: -(after.y - before.y) / length, ny: (after.x - before.x) / length};
    }
  }
  return null;
}
"""


#: `_FREE_POINT` of the line whose id is given, found in the same script that measures it. The editor draws every line again (new groups, see `_WATCH`) when the
#: check of the references answers, a moment after each change: a group found in one call to the page and measured in the next may be gone by then, and a group
#: that is no longer in the page has no point that takes the pointer. The id of a line stays the same when it is drawn again.
_FREE_POINT_OF = (
    "id => {\n"
    "  const group = [...document.querySelectorAll('.ge-mapline')].find((each) => each.dataset.mappingId === id);\n"
    "  return group ? (" + _FREE_POINT + ")(group) : null;\n"
    "}"
)


def _free_point(page: Page, line: Locator) -> dict[str, float]:
    """A point on the line that takes the pointer (not under a card, not on the pill), in page pixels, with the unit normal of the line there. The line is waited
    for, then found by its id and measured in one script (`_FREE_POINT_OF`)."""
    found: dict[str, float] | None = page.evaluate(
        _FREE_POINT_OF, line.get_attribute("data-mapping-id")
    )
    assert found is not None, "no free stretch of the line takes the pointer"
    return found


def _background(page: Page) -> tuple[float, float]:
    """A place on the empty canvas (the bottom right of the view, clear of the cards and of the details)."""
    box = page.locator("[data-viewport]").bounding_box()
    assert box is not None
    return box["x"] + box["width"] - 40, box["y"] + box["height"] - 40


def _under(page: Page, x: float, y: float) -> str | None:
    found: str | None = page.evaluate(
        """([x, y]) => { const e = document.elementFromPoint(x, y)?.closest('.ge-mapline, .ge-node, .ge-edge, .ge-port');
          return e ? e.className.baseVal ?? e.className : null; }""",
        [x, y],
    )
    return found


def test_in_mapping_the_pins_and_the_connections_of_the_flow_are_inert_and_in_definition_they_work(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _watch(page)
    action, ids = _editor(page, agents_url, api)
    _settled(page)
    before = api.get(graph_url(action)).json()["edges"]
    # a press on the hit area of the first connection that takes the pointer in Definition. It is sent to the element itself (as a pen or a finger does), not by moving the
    # mouse there first: the bar of a connection shows under a mouse that hovers and would take the press
    spot = page.evaluate(
        """() => {
          for (const group of document.querySelectorAll('.ge-edge')) {
            const hit = group.querySelector('.ge-edge__hit'), line = group.querySelector('.ge-edge__line'), m = line.getScreenCTM();
            for (let at = 26; at < line.getTotalLength() / 2; at += 3) {
              const p = line.getPointAtLength(at), q = new DOMPoint(p.x, p.y).matrixTransform(m);
              if (document.elementFromPoint(q.x, q.y) === hit) return [group.dataset.edgeId, q.x, q.y];
            }
          }
          return null;
        }"""
    )
    assert spot is not None
    edge_id, spot_x, spot_y = spot
    group = page.locator(f'.ge-edge[data-edge-id="{edge_id}"]')
    press = """(group, [x, y]) => {
      const init = {pointerId: 5, pointerType: 'pen', isPrimary: true, button: 0, buttons: 1, clientX: x, clientY: y, bubbles: true, cancelable: true};
      group.querySelector('.ge-edge__hit').dispatchEvent(new PointerEvent('pointerdown', init));
      group.querySelector('.ge-edge__hit').dispatchEvent(new PointerEvent('pointerup', {...init, buttons: 0})); }"""
    # Definition: a press on a connection selects it (the control to compare with)
    group.evaluate(press, [spot_x, spot_y])
    expect(page.locator(".ge-edge.is-selected")).to_have_count(1)
    page.mouse.click(*_background(page))  # the background: nothing is selected
    expect(page.locator(".ge-edge.is-selected")).to_have_count(0)

    _show_mapping(page)
    # a pin takes no pointer: what is under its middle is the card or the canvas, never the pin
    port = page.locator(".ge-port").first
    x, y = centre(port)
    assert (
        page.evaluate("([x, y]) => document.elementFromPoint(x, y)?.closest('.ge-port')", [x, y])
        is None
    )
    expect(port).to_have_css("pointer-events", "none")
    # a connection of the flow takes no pointer (the stylesheet), and a press that is sent to it anyway selects nothing and brings up no bar (the guard of the canvas)
    hit = group.locator(".ge-edge__hit")
    expect(hit).to_have_css("pointer-events", "none")
    group.evaluate(press, [spot_x, spot_y])
    expect(page.locator(".ge-edge.is-selected")).to_have_count(0)
    expect(page.locator(".ge-edge-bar")).to_be_hidden()
    # a drag from a pin draws no connection and makes none
    out = page.locator(".ge-port[data-direction='output']").first
    ox, oy = centre(out)
    page.mouse.move(ox, oy)
    page.mouse.down()
    page.mouse.move(ox + 90, oy + 10, steps=5)
    expect(page.locator(".ge-edge__line--draft")).to_have_count(0)
    expect(page.locator(".ge-viewport.is-connecting")).to_have_count(0)
    page.mouse.up()
    assert api.get(graph_url(action)).json()["edges"] == before
    # the keyboard: a connection that was selected in Definition is not selected in Mapping, so Delete removes nothing
    page.get_by_role("tab", name="Definition").click()
    group.evaluate(press, [spot_x, spot_y])
    expect(page.locator(".ge-edge.is-selected")).to_have_count(1)
    page.get_by_role("tab", name="Mapping").click()
    expect(page.locator(".ge-edge.is-selected")).to_have_count(0)
    page.locator("[data-viewport]").focus()
    page.keyboard.press("Delete")
    page.keyboard.press("Backspace")
    assert api.get(graph_url(action)).json()["edges"] == before
    expect(page.locator(".ge-edge")).to_have_count(4)
    # and back in Definition the connection is selectable again, and the pin is a pin again
    page.get_by_role("tab", name="Definition").click()
    expect(page.locator(".ge-port").first).to_have_css("pointer-events", "auto")
    group.evaluate(press, [spot_x, spot_y])
    expect(page.locator(".ge-edge.is-selected")).to_have_count(1)
    assert ids  # (the ids of the nodes are only needed by the other tests)


def test_a_line_is_selected_by_the_mouse_and_the_details_say_where_each_reference_sits(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _watch(page)
    _, ids = _editor(page, agents_url, api)
    _show_mapping(page)
    line = _line(page, "Fetch", "Ask", ids)
    details = page.locator(".ge-mapline-details")
    expect(details).to_be_hidden()
    point = _free_point(page, line)
    page.mouse.click(point["x"], point["y"])
    expect(line).to_have_class(re.compile(r"is-selected"))
    expect(_line(page, "Get comments", "Fetch", ids)).not_to_have_class(re.compile(r"is-selected"))
    expect(details).to_be_visible()
    expect(details.locator("strong")).to_have_text("Fetch → Ask")
    rows = details.locator("li")
    expect(rows).to_have_count(2)
    expect(rows.nth(0).locator("code")).to_have_text("${node:Fetch.output}")
    expect(rows.nth(0)).to_contain_text("in Ask, setting URL")
    expect(rows.nth(1).locator("code")).to_have_text("${node:Fetch.data.status}")
    expect(rows.nth(1)).to_contain_text("in Ask, setting Body")
    # the buttons are the one that closes it and an Edit and a Remove for each reference (tests/e2e/test_mapping_edit.py, test_mapping_remove.py): nothing else in it changes anything
    expect(details.get_by_role("button")).to_have_count(5)
    expect(details.get_by_role("button").first).to_have_accessible_name("Close the mapping details")
    expect(details.get_by_role("button", name="Edit")).to_have_count(2)
    expect(details.get_by_role("button", name="Remove")).to_have_count(2)
    # the line is a button for a screen reader, says where it goes and what it holds, and says it is open
    expect(line).to_have_attribute("role", "button")
    expect(line).to_have_attribute("aria-expanded", "true")
    expect(line).to_have_attribute(
        "aria-label",
        "Mapping from Fetch to Ask: output, status, 2 references. Press Enter to show where they sit.",
    )
    # another line replaces the details; the empty canvas closes them
    other = _line(page, "Get comments", "Fetch", ids)
    point = _free_point(page, other)
    page.mouse.click(point["x"], point["y"])
    expect(other).to_have_class(re.compile(r"is-selected"))
    expect(line).not_to_have_class(re.compile(r"is-selected"))
    expect(details.locator("li")).to_have_count(1)
    expect(details.locator("li code")).to_have_text("${node:Get comments.data.items}")
    expect(details.locator("li")).to_contain_text("in Fetch, setting URL")
    page.mouse.click(*_background(page))
    expect(details).to_be_hidden()
    expect(page.locator(".ge-mapline.is-selected")).to_have_count(0)
    # selecting a line is no change of the graph and nothing is kept in the browser
    assert _storage(page)["local"] == {}


def test_a_line_is_selected_by_a_tap_and_by_the_keyboard_and_the_selection_and_focus_survive_a_redraw(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _watch(page)
    _, ids = _editor(page, agents_url, api)
    _show_mapping(page)
    line = _line(page, "Fetch", "Ask", ids)
    details = page.locator(".ge-mapline-details")
    # a tap: the same press as a mouse, from a touch pointer (there is no hover on a phone)
    point = _free_point(page, line)
    page.evaluate(
        """([x, y]) => { const target = document.elementFromPoint(x, y);
          const init = {pointerId: 7, pointerType: 'touch', isPrimary: true, button: 0, buttons: 1, clientX: x, clientY: y, bubbles: true, cancelable: true};
          target.dispatchEvent(new PointerEvent('pointerdown', init));
          target.dispatchEvent(new PointerEvent('pointerup', {...init, buttons: 0})); }""",
        [point["x"], point["y"]],
    )
    expect(line).to_have_class(re.compile(r"is-selected"))
    expect(details).to_be_visible()
    page.mouse.click(*_background(page))
    expect(details).to_be_hidden()
    # the keyboard: the line is in the tab order, Enter selects it and Escape lets go of it, the focus staying on the line
    other = _line(page, "Get comments", "Fetch", ids)
    other.focus()
    expect(other).to_have_attribute("tabindex", "0")
    page.keyboard.press("Enter")
    expect(other).to_have_class(re.compile(r"is-selected"))
    expect(details).to_be_visible()
    expect(other).to_be_focused()
    page.keyboard.press("Escape")
    expect(details).to_be_hidden()
    expect(page.locator(".ge-mapline.is-selected")).to_have_count(0)
    expect(other).to_be_focused()
    page.keyboard.press("Space")
    expect(other).to_have_class(re.compile(r"is-selected"))
    # a redraw keeps the selection and the details: a card moved with the keys (it is not picked by that) draws the lines again
    ask = _card(page, "Ask")
    ask.focus()
    before = ask.evaluate("e => e.offsetTop")
    page.keyboard.press("ArrowDown")
    assert ask.evaluate("e => e.offsetTop") > before
    expect(_line(page, "Get comments", "Fetch", ids)).to_have_class(re.compile(r"is-selected"))
    expect(details).to_be_visible()
    # pressing a card picks the card and ends the selection of the line; the details are now the card's own (ADR-181 addendum 1)
    x, y = centre(_card(page, "Fetch"))
    page.mouse.click(x, y)
    expect(page.locator(".ge-mapline.is-selected")).to_have_count(0)
    expect(details.locator(".ge-mapline-details__title")).to_have_text("Fetch")
    # leaving the tab ends the selection with it
    page.get_by_role("tab", name="Definition").click()
    expect(details).to_be_hidden()
    page.get_by_role("tab", name="Mapping").click()
    expect(page.locator(".ge-mapline.is-selected")).to_have_count(0)


def test_the_hit_area_of_a_line_is_24_screen_pixels_whatever_the_zoom(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _watch(page)
    _, ids = _editor(page, agents_url, api)
    _show_mapping(page)
    line = _line(page, "Fetch", "Ask", ids)
    for step in range(3):
        point = _free_point(page, line)
        for distance, expected in ((9.0, True), (15.0, False)):
            for sign in (1, -1):
                x = point["x"] + sign * distance * point["nx"]
                y = point["y"] + sign * distance * point["ny"]
                found = _under(page, x, y)
                assert (found is not None and "ge-mapline" in found) is expected, (
                    step,
                    distance,
                    sign,
                    found,
                )
        page.locator("[data-zoom-out]").click()
        page.wait_for_timeout(120)
    zoom = page.locator("[data-zoom-label]").text_content()
    assert (
        zoom is not None and int(zoom.strip("%")) < 80
    )  # it was tried at a zoom that shrinks the world


def _overlaps_a_card(page: Page, pill: Locator) -> bool:
    box = pill.bounding_box()
    assert box is not None
    found: bool = page.evaluate(
        """box => [...document.querySelectorAll('.ge-node:not(.ge-node--stage)')].some(n => { const r = n.getBoundingClientRect();
          return box.x < r.right && box.x + box.width > r.left && box.y < r.bottom && box.y + box.height > r.top; })""",
        box,
    )
    return found


def test_the_lines_run_behind_the_cards_and_the_label_sits_on_a_free_stretch_where_it_takes_the_pointer(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _watch(page)
    _, ids = _editor(
        page, agents_url, api, spacing=450
    )  # a gap between the cards that a label fits in
    _show_mapping(page)
    # no pale copy of a line shows over a card any more: the cards cover the lines
    expect(page.locator(".ge-mapline__through")).to_have_count(0)
    for source, target in (("Get comments", "Fetch"), ("Fetch", "Ask")):
        line = _line(page, source, target, ids)
        pill = line.locator(".ge-mapline__label")
        assert not _overlaps_a_card(page, pill), (source, target)
        # the label takes the pointer: a press on it selects the line
        x, y = centre(pill)
        assert (
            page.evaluate(
                "([x, y]) => document.elementFromPoint(x, y)?.closest('.ge-mapline')?.dataset.mappingFrom",
                [x, y],
            )
            == ids[source]
        )
        page.mouse.click(x, y)
        expect(line).to_have_class(re.compile(r"is-selected"))
    # and a card keeps the pointer where a line runs behind it
    x, y = centre(_card(page, "Fetch"))
    assert "ge-node" in (_under(page, x, y) or "")


def test_a_label_that_does_not_fit_between_the_cards_takes_no_pointer_from_a_card(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _watch(page)
    _, ids = _editor(
        page, agents_url, api
    )  # the cards are 50 apart: the label is wider than the gap
    _show_mapping(page)
    line = _line(page, "Fetch", "Ask", ids)
    pill = line.locator(".ge-mapline__label")
    expect(pill).to_have_class(re.compile(r"is-over-card"))
    box = pill.bounding_box()
    assert box is not None
    # a point of the label that is over the card: what is there is the card
    x, y = box["x"] + box["width"] - 4, box["y"] + box["height"] / 2
    assert "ge-node" in (_under(page, x, y) or ""), _under(page, x, y)
    page.mouse.click(x, y)
    expect(page.locator(".ge-mapline.is-selected")).to_have_count(0)
    # the line itself can still be picked on the free stretch between the cards
    point = _free_point(page, line)
    page.mouse.click(point["x"], point["y"])
    expect(line).to_have_class(re.compile(r"is-selected"))


def test_the_class_of_a_line_is_its_own_and_does_not_touch_the_rows_of_a_placed_action(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _editor(page, agents_url, api)
    page.get_by_role("tab", name="Mapping").click()
    line = page.locator(LINE).first
    assert line.evaluate("e => getComputedStyle(e).display") != "flex"


def test_a_line_that_is_selected_stays_selected_and_focused_when_the_graph_is_changed_elsewhere_and_goes_with_its_last_reference(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _editor(page, agents_url, api)
    page.get_by_role("tab", name="Mapping").click()
    details = page.locator(".ge-mapline-details")
    # the graph is changed elsewhere (another client) while a line is selected and has the focus: it is drawn again, still selected, still holding the focus, the details follow
    line = _line(page, "Fetch", "Ask", ids)
    line.focus()
    page.keyboard.press("Enter")
    expect(details.locator("li")).to_have_count(2)
    api.patch(
        f"{graph_url(action)}/nodes/{ids['Ask']}",
        json={"config": {"url": "http://example.test/plain"}},
    ).raise_for_status()
    expect(details.locator("li")).to_have_count(1)
    expect(details.locator("li code")).to_have_text("${node:Fetch.data.status}")
    expect(_line(page, "Fetch", "Ask", ids)).to_have_class(re.compile(r"is-selected"))
    expect(_line(page, "Fetch", "Ask", ids)).to_be_focused()
    # the last reference of the line goes: the line is gone and so is its selection
    api.patch(
        f"{graph_url(action)}/nodes/{ids['Ask']}",
        json={"config": {"body": "plain"}},
    ).raise_for_status()
    expect(_line(page, "Fetch", "Ask", ids)).to_have_count(0)
    expect(details).to_be_hidden()
