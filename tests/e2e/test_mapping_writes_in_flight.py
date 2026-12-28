"""In the browser: a step of the Mapping tab reads a setting only when no write of a setting is on its way, whoever sent that write (static/js/editor/editor.js `#saveSetting`,
persist-policy.js `flushDirty`, mapping-edit.js, mapping-history.js).

The page holds a setting in the node object, and `#saveSetting` stores the answer into it only after the server answered. A step that reads the setting while a write of it is
unanswered reads the value from before the write, and writes over what the other write is about to say. Each test holds one request with a route, does the second act, releases,
and reads what the server holds (through the API).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
from playwright.sync_api import Page, Request, Route, expect

from tests.e2e.helpers import eventually, failure_setting
from tests.e2e.test_agents import agents_url, api, llm, signed_in
from tests.e2e.test_mapping_remove import (
    ALERT,
    DETAILS,
    REDO,
    UNDO,
    _node_config,
    _select,
)
from tests.e2e.test_mapping_tab import _card, _editor
from tests.helpers import connect, graph_url, node

__all__ = [
    "agents_url",
    "api",
    "llm",
    "signed_in",
]  # the fixtures of the agent browser tests, used by name


class Wire:
    """Every PATCH of a node the page sends, in the order it leaves; the ones that `hold` says are kept back until `release`."""

    def __init__(self, page: Page) -> None:
        self.left: list[dict[str, Any]] = []  # the bodies, in the order the requests were sent
        self.held: list[Route] = []
        self.holding: Callable[[dict[str, Any]], bool] = lambda body: False
        self.once = True  # keep back only the first request that `holding` names
        page.route("**/nodes/*", self._handle)

    def _handle(self, route: Route) -> None:
        request = route.request
        if request.method != "PATCH":
            route.continue_()
            return
        body = json.loads(request.post_data or "{}")
        self.left.append(body)
        if self.holding(body):
            if self.once:
                self.holding = lambda _body: False
            self.held.append(route)
        else:
            route.continue_()

    def release(self) -> None:
        for route in self.held:
            route.continue_()
        self.held.clear()


def _urls(wire: Wire, fetch_id: str) -> list[str]:
    """The URLs the page wrote, in the order the requests left, with the id of Fetch shortened to ``F``."""
    return [
        body["config"]["url"].replace(fetch_id, "F")
        for body in wire.left
        if "url" in body.get("config", {})
    ]


#: Both references of the URL stand where "Fetch" is meant: the output, and the status.
REFERENCES = "http://example.test/${node:%(f)s.output}/${node:%(f)s.data.status}"
WITHOUT_OUTPUT = "http://example.test//${node:F.data.status}"
WITHOUT_BOTH = "http://example.test//"
WITHOUT_STATUS = "http://example.test/${node:F.output}/"
ORIGINAL = "http://example.test/${node:F.output}/${node:F.data.status}"


def _two_references(
    page: Page, agents_url: str, api: httpx.Client
) -> tuple[dict[str, Any], dict[str, str], str]:
    """The URL of Ask holds two references to Fetch; the Mapping tab is shown with the line Fetch to Ask selected. Returns the action, the ids and the URL."""
    action, ids = _editor(page, agents_url, api)
    url = REFERENCES % {"f": ids["Fetch"]}
    api.patch(
        f"{graph_url(action)}/nodes/{ids['Ask']}", json={"config": {"url": url}}
    ).raise_for_status()
    page.reload()
    expect(page.locator(".ge-node").first).to_be_visible()
    page.get_by_role("tab", name="Mapping").click()
    _select(page, ids, "Fetch", "Ask")
    return action, ids, url


def _remove(page: Page, row: int) -> None:
    page.locator(f"{DETAILS} li").nth(row).get_by_role("button", name="Remove").click()


def _hold_urls(wire: Wire) -> None:
    wire.holding = lambda body: "url" in body.get("config", {})


def _server_url(api: httpx.Client, action: dict[str, Any], ids: dict[str, str]) -> str:
    return str(_node_config(api, action, ids["Ask"])["url"]).replace(ids["Fetch"], "F")


def test_an_undo_asked_while_a_remove_is_unanswered_waits_for_it_and_undoes_it(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """Remove one reference (entry A), Remove the other (entry B, its request held), click Undo. The page does not hold the answer of B, so an Undo that reads the setting now reads the value
    before B and compares it with what A left: it finds it unchanged and writes the older value with both references over what B is about to say."""
    page = signed_in
    action, ids, _ = _two_references(page, agents_url, api)
    wire = Wire(page)
    _remove(page, 0)
    expect(page.locator(ALERT)).to_contain_text("Removed ${node:Fetch.output}")
    _hold_urls(wire)
    _remove(page, 0)
    eventually(lambda: len(wire.held), 1, page=page)
    page.locator(UNDO).click()
    wire.release()
    expect(page.locator(ALERT)).to_contain_text("Undone: Removed ${node:Fetch.data.status}")
    # B was written, then Undo undid B: the one older value with both references was never written
    assert _urls(wire, ids["Fetch"]) == [WITHOUT_OUTPUT, WITHOUT_BOTH, WITHOUT_OUTPUT]
    assert _server_url(api, action, ids) == WITHOUT_OUTPUT


def test_a_redo_asked_while_a_remove_is_unanswered_waits_for_it_and_finds_nothing_to_do_again(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """Remove (A), Undo A, Remove the other reference (its request held), click Redo. A Redo that reads the setting now reads the value before that Remove, finds what A left, and writes A's
    value over what the Remove is about to say. After the Remove has been answered there is nothing to do again (a new change forgets what was undone)."""
    page = signed_in
    action, ids, _ = _two_references(page, agents_url, api)
    wire = Wire(page)
    _remove(page, 0)
    expect(page.locator(ALERT)).to_contain_text("Removed ${node:Fetch.output}")
    page.locator(UNDO).click()
    expect(page.locator(ALERT)).to_contain_text("Undone")
    expect(page.locator(REDO)).to_be_enabled()
    _hold_urls(wire)
    _remove(page, 1)
    eventually(lambda: len(wire.held), 1, page=page)
    page.locator(REDO).click()
    wire.release()
    expect(page.locator(ALERT)).to_contain_text("No mapping change to do again")
    assert _urls(wire, ids["Fetch"]) == [WITHOUT_OUTPUT, ORIGINAL, WITHOUT_STATUS]
    assert _server_url(api, action, ids) == WITHOUT_STATUS


def test_two_undos_asked_one_right_after_the_other_both_take_effect_in_that_order(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """Two changes, then Undo (its request held) and Ctrl+Z at once. The second is asked while the first has not finished: it used to be dropped without a word, one undone for two asked."""
    page = signed_in
    action, ids, _ = _two_references(page, agents_url, api)
    wire = Wire(page)
    _remove(page, 0)
    expect(page.locator(ALERT)).to_contain_text("Removed ${node:Fetch.output}")
    _remove(page, 0)
    expect(page.locator(ALERT)).to_contain_text("Removed ${node:Fetch.data.status}")
    _hold_urls(wire)
    page.locator(UNDO).click()
    eventually(lambda: len(wire.held), 1, page=page)
    page.keyboard.press("Control+z")
    wire.release()
    expect(page.locator(UNDO)).to_be_disabled()  # both entries are undone
    assert _urls(wire, ids["Fetch"]) == [WITHOUT_OUTPUT, WITHOUT_BOTH, WITHOUT_OUTPUT, ORIGINAL]
    assert _server_url(api, action, ids) == ORIGINAL


def test_a_remove_asked_while_another_remove_of_the_same_setting_is_unanswered_does_not_write_over_it(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """Remove the first reference (its request held), Remove the second one from the details as they are drawn. The second reads the setting before the first one's answer and writes the
    older value minus its own reference: each request then holds the reference the other took out, and the one that arrives last wins."""
    page = signed_in
    action, ids, _ = _two_references(page, agents_url, api)
    wire = Wire(page)
    _hold_urls(wire)
    _remove(page, 0)
    eventually(lambda: len(wire.held), 1, page=page)
    _remove(page, 1)
    wire.release()
    expect(page.locator(ALERT)).to_contain_text("Nothing was removed")  # said, not written
    assert _urls(wire, ids["Fetch"]) == [WITHOUT_OUTPUT]
    assert _server_url(api, action, ids) == WITHOUT_OUTPUT


def test_two_removes_asked_while_a_typed_text_is_unanswered_do_not_both_read_the_setting_before_either_writes(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """The Body of Ask is typed and left, its request held. Two Removes of the two references of the URL are asked meanwhile: both wait for that write. When it is answered both are free to read; if
    both read the URL before either has written, each writes the older value minus its own reference and one removal is lost without a word. The second is asked to wait for the first."""
    page = signed_in
    action, ids, _ = _two_references(page, agents_url, api)
    wire = Wire(page)
    wire.holding = lambda body: "body" in body.get("config", {})
    _card(page, "Ask").dblclick(position={"x": 30, "y": 5})
    dialog = page.locator("#node-modal")
    expect(dialog).to_be_visible()
    body = dialog.get_by_label("Body", exact=True)
    body.fill("typed body")
    body.blur()
    eventually(lambda: len(wire.held), 1, page=page)
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    _select(page, ids, "Fetch", "Ask")
    _remove(page, 0)
    _remove(page, 1)
    wire.release()
    expect(page.locator(ALERT)).to_contain_text(
        "Nothing was removed"
    )  # the second finds the line as it was drawn no more
    assert _urls(wire, ids["Fetch"]) == [WITHOUT_OUTPUT]
    assert _server_url(api, action, ids) == WITHOUT_OUTPUT
    assert _node_config(api, action, ids["Ask"])["body"] == "typed body"


def test_an_undo_asked_after_a_control_that_saves_at_once_was_left_waits_for_its_write_and_finds_the_setting_changed(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """A reference is removed from the optional setting "Git reference" of a GitHub node (entry A). In the node window the bin of that setting (use the default again) saves at once; its request is
    held and the window is left; then Undo. Undo used to read the setting before the bin's write and write the text with the reference back, whichever of the two requests arrived last."""
    from tests.e2e.test_agent_node_mapping import _action

    page = signed_in
    action = _action(api, "github", operation="Get file")
    nodes = api.get(graph_url(action)).json()["nodes"]
    ids = {n["name"]: n["id"] for n in nodes}
    for index, each in enumerate(nodes):
        api.patch(
            f"{graph_url(action)}/nodes/{each['id']}", json={"x": 40 + (index % 5) * 300, "y": 120}
        ).raise_for_status()
    reference = f"${{node:{ids['Fetch']}.output}}/${{node:{ids['Fetch']}.data.status}}"
    api.patch(
        f"{graph_url(action)}/nodes/{ids['Ask']}", json={"config": {"ref": reference}}
    ).raise_for_status()
    page.goto(f"{agents_url}/actions/{action['slug']}")
    expect(page.locator(".ge-node").first).to_be_visible()
    page.get_by_role("tab", name="Mapping").click()
    _select(page, ids, "Fetch", "Ask")
    _remove(page, 0)
    expect(page.locator(ALERT)).to_contain_text("Removed ${node:Fetch.output}")
    wire = Wire(page)
    wire.holding = lambda body: "ref" in body.get("config", {})
    _card(page, "Ask").dblclick(position={"x": 30, "y": 5})
    dialog = page.locator("#node-modal")
    expect(dialog).to_be_visible()
    dialog.get_by_role("button", name="Use the default again: Git reference").click()
    eventually(lambda: len(wire.held), 1, page=page)
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    page.locator(UNDO).click()
    wire.release()
    expect(page.locator(ALERT)).to_contain_text("Not undone: the setting was changed since")
    assert wire.left == [{"config": {"ref": None}}]  # the bin's request is the only one
    assert not _node_config(api, action, ids["Ask"]).get("ref")


def test_a_setting_that_makes_the_graph_reload_is_saved_with_the_mapping_tab_on_and_the_next_step_goes_through(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """Waiting for the writes on their way must not be waited for by what a save does after the answer: the notice and the reload of the graph (`#announce`). A node leaves its error output
    while the Mapping tab is on; the connection at that output goes (the server says so, the page reloads the graph), and a Remove after it is written."""
    page = signed_in
    action, ids = _editor(page, agents_url, api)
    nodes = {n["id"]: n for n in api.get(graph_url(action)).json()["nodes"]}
    handler = node(api, action, "code", name="Handler", config={"code": "true"})
    api.patch(
        f"{graph_url(action)}/nodes/{handler['id']}", json={"x": 640, "y": 360}
    ).raise_for_status()
    connect(api, action, nodes[ids["Ask"]], "fail", handler, "in")
    page.reload()
    expect(page.locator(".ge-edge--fail")).to_have_count(1)
    page.get_by_role("tab", name="Mapping").click()
    _card(page, "Ask").dblclick(position={"x": 30, "y": 5})
    dialog = page.locator("#node-modal")
    expect(dialog).to_be_visible()
    failure_setting(page).select_option(label="Stop the run")
    expect(page.locator(ALERT)).to_contain_text("Disconnected 1 connection")
    expect(page.locator(".ge-edge--fail")).to_have_count(0)  # the graph was read again
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    _select(page, ids, "Fetch", "Ask")
    _remove(page, 0)
    expect(page.locator(ALERT)).to_contain_text("Removed")
    assert _node_config(api, action, ids["Ask"])["url"] == "http://example.test/"


def test_a_draw_that_waits_for_a_field_runs_when_the_field_is_left_and_the_write_of_another_setting_is_answered(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """A text of the node window is left and its request is held; the next field has the focus; the graph changes from outside, which draws the window again. The draw waits for the field, and
    when the field is left it waits for the write on its way (`whenFieldFree`); the write is not waiting for the draw, so when it is answered the draw runs."""
    page = signed_in
    page.add_init_script(
        "window.__sources = []; const Real = window.EventSource;"
        "window.EventSource = class extends Real { constructor(...a) { super(...a); window.__sources.push(this); } };"
    )
    action, ids = _editor(page, agents_url, api)
    wire = Wire(page)
    _hold_urls(wire)
    _card(page, "Ask").dblclick(position={"x": 30, "y": 5})
    dialog = page.locator("#node-modal")
    expect(dialog).to_be_visible()
    body = dialog.get_by_label("Body", exact=True)
    handle = body.element_handle()
    assert handle is not None
    dialog.get_by_label("URL", exact=True).fill("http://example.test/typed")
    body.click()  # the URL is left: its request is held; the Body has the focus
    eventually(lambda: len(wire.held), 1, page=page)
    guards: list[Request] = []
    page.on("request", lambda r: guards.append(r) if r.url.endswith("/api/guards") else None)
    page.evaluate(
        "id => window.__sources.forEach(s => s.dispatchEvent(new MessageEvent('graph.changed', {data: JSON.stringify({graph_ids: [id]})})))",
        action["id"],
    )
    # the editor asks for the guards right after it asked for the draw of the window: the draw is waiting for the field
    eventually(lambda: len(guards), 1, page=page)
    assert handle.evaluate("e => e.isConnected"), "the draw waits for the field"
    body.blur()
    assert handle.evaluate("e => e.isConnected"), "the draw waits for the write on its way"
    wire.release()
    eventually(lambda: handle.evaluate("e => e.isConnected"), False, page=page)  # drawn again
    eventually(lambda: _node_config(api, action, ids["Ask"])["url"], "http://example.test/typed")
