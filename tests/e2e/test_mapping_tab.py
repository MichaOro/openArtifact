"""In the browser: the Mapping tab of the action editor (static/js/editor/view-tabs.js, canvas.js, mapping-lines-model.js, ADR-152).

The header of an action's editor has two tabs, Definition and Mapping. In Mapping the references in the settings of the nodes are drawn as dotted lines from the node
whose data is addressed to the node that uses it, with the last segment of the reference on them; a node with no mapping is greyed in the look of a card that has not run
(ADR-148) and stays fully usable. The tab is not stored: the editor opens on Definition. A pipeline's editor has no tabs.
"""

from __future__ import annotations

import re
from typing import Any

import httpx
from playwright.sync_api import Locator, Page, expect

from tests.e2e.helpers import centre
from tests.e2e.test_agent_node_mapping import _action
from tests.e2e.test_agents import agents_url, api, llm, signed_in
from tests.helpers import build_pipeline, graph_url

__all__ = [
    "agents_url",
    "api",
    "llm",
    "signed_in",
]  # the fixtures of the agent browser tests, used by name

TABS = "[data-view-tabs]"
LINE = ".ge-mapping"


def _editor(
    page: Page, agents_url: str, api: httpx.Client
) -> tuple[dict[str, Any], dict[str, str]]:
    """Trigger -> "Get comments" -> "Fetch" -> "Ask" -> Output, laid out in a row, where Fetch uses ``data.items`` of Get comments and Ask uses the ``output`` and the
    ``status`` of Fetch (two references of one pair). The Trigger and the Output have no mapping. Returns the action and the ids by name."""
    action = _action(api, "http")
    nodes = api.get(graph_url(action)).json()["nodes"]
    ids = {n["name"]: n["id"] for n in nodes}
    for index, each in enumerate(nodes):
        api.patch(
            f"{graph_url(action)}/nodes/{each['id']}",
            json={"x": 40 + (index % 5) * 300, "y": 120},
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


def test_a_pipeline_editor_has_no_tabs(signed_in: Page, agents_url: str, api: httpx.Client) -> None:
    pipeline = build_pipeline(api)
    signed_in.goto(f"{agents_url}/pipelines/{pipeline['slug']}")
    expect(signed_in.locator(".ge-node").first).to_be_visible()
    expect(signed_in.locator(TABS)).to_have_count(0)
    expect(signed_in.locator("[data-zoom-fit]")).to_be_visible()


def test_in_mapping_the_card_with_no_mapping_is_grey_the_others_keep_their_colour_and_definition_shows_none_of_it(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _editor(page, agents_url, api)
    page.get_by_role("tab", name="Mapping").click()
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
    expect(first.locator(".ge-mapping__label text")).to_have_text("items")
    expect(second.locator(".ge-mapping__label text")).to_have_text("output, status")
    # no line for the card, for Ask's reference to itself, or the other way round
    expect(_line(page, "Fetch", "Get comments", ids)).to_have_count(0)
    expect(_line(page, "Ask", "Ask", ids)).to_have_count(0)
    # it goes the way the data goes: it starts at the side of the addressed card and ends, with the arrow, at the side of the card that uses it
    ends = first.locator(".ge-mapping__line").evaluate(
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
        first.locator(".ge-mapping__line").evaluate("e => getComputedStyle(e).strokeDasharray")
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
    line = _line(page, "Get comments", "Fetch", ids).locator(".ge-mapping__line")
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
    # a click on a line selects nothing and deletes nothing: there is no bar on it
    assert page.locator(".ge-mapping .ge-edge-bar").count() == 0
    page.locator("[data-explorer-open]").click()
    explorer = page.locator("[data-mapping-explorer]")
    expect(explorer).to_be_visible()
    page.get_by_role("tab", name="Definition").click()
    expect(explorer).to_be_visible()  # the explorer is open in both tabs
    page.get_by_role("tab", name="Mapping").click()
    expect(explorer).to_be_visible()
    expect(page.locator(LINE)).to_have_count(2)
