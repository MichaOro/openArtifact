"""In the browser: a reference is removed in the Mapping tab and the change is undone and done again (static/js/editor/mapping-edit.js, mapping-text-model.js,
mapping-history.js, ADR-159).

A mapping is a reference in the text of a setting. Remove, in the details of a selected line, takes that one reference out of that one setting: one request that holds only that
setting, the words around it as they were. The nodes and the connections of the flow are not touched. Undo and Redo cover these changes and nothing else, work in the Mapping tab
only, and say so. A setting that was changed since is never written over.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx
from playwright.sync_api import Page, Request, Route, expect

from tests.e2e.helpers import eventually
from tests.e2e.test_agents import agents_url, api, llm, signed_in
from tests.e2e.test_mapping_tab import (
    LINE,
    _card,
    _editor,
    _free_point,
    _line,
    _storage,
)
from tests.helpers import graph_url

__all__ = [
    "agents_url",
    "api",
    "llm",
    "signed_in",
]  # the fixtures of the agent browser tests, used by name

DETAILS = ".ge-mapline-details"
ALERT = "[data-alert]"
UNDO = "[data-mapping-undo]"
REDO = "[data-mapping-redo]"


def _node_config(api: httpx.Client, action: dict[str, Any], node_id: str) -> dict[str, Any]:
    nodes = api.get(graph_url(action)).json()["nodes"]
    config: dict[str, Any] = next(n for n in nodes if n["id"] == node_id)["config"]
    return config


def _select(page: Page, ids: dict[str, str], source: str, target: str) -> None:
    point = _free_point(page, _line(page, source, target, ids))
    page.mouse.click(point["x"], point["y"])
    expect(page.locator(DETAILS)).to_be_visible()


def _patches(page: Page) -> list[Request]:
    """The requests that change a node, collected from now on (the list grows as they are made)."""
    sent: list[Request] = []
    page.on(
        "request", lambda r: sent.append(r) if r.method == "PATCH" and "/nodes/" in r.url else None
    )
    return sent


def _graph(api: httpx.Client, action: dict[str, Any]) -> dict[str, Any]:
    found: dict[str, Any] = api.get(graph_url(action)).json()
    return found


def test_remove_takes_one_reference_out_of_one_setting_with_one_request_and_touches_nothing_else(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _editor(page, agents_url, api)
    page.get_by_role("tab", name="Mapping").click()
    graph_before = _graph(api, action)
    body_before = _node_config(api, action, ids["Ask"])["body"]
    patches = _patches(page)
    _select(page, ids, "Fetch", "Ask")
    rows = page.locator(f"{DETAILS} li")
    expect(rows).to_have_count(2)
    remove = rows.nth(0).get_by_role("button", name="Remove")
    expect(remove).to_have_accessible_name("Remove ${node:Fetch.output} from Ask, setting URL")
    remove.click()
    # one request, holding the one setting that holds the reference and no other
    expect(page.locator(ALERT)).to_contain_text(
        "Removed ${node:Fetch.output} from Ask, setting URL."
    )
    assert len(patches) == 1
    assert json.loads(patches[0].post_data or "{}") == {"config": {"url": "http://example.test/"}}
    config = _node_config(api, action, ids["Ask"])
    assert config["url"] == "http://example.test/"
    assert config["body"] == body_before  # the other setting, with its references, is as it was
    # the line stays with the reference that is left; the details follow
    expect(rows).to_have_count(1)
    expect(rows.locator("code")).to_have_text("${node:Fetch.data.status}")
    # the nodes and the connections of the flow are the same as before
    graph_after = _graph(api, action)
    assert graph_after["edges"] == graph_before["edges"]
    assert [(n["id"], n["name"], n["x"], n["y"]) for n in graph_after["nodes"]] == [
        (n["id"], n["name"], n["x"], n["y"]) for n in graph_before["nodes"]
    ]
    expect(page.locator(".ge-edge")).to_have_count(len(graph_before["edges"]))


def test_a_reference_that_stands_twice_in_a_field_loses_only_the_one_that_was_chosen(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _editor(page, agents_url, api)
    api.patch(
        f"{graph_url(action)}/nodes/{ids['Ask']}",
        json={
            "config": {
                "body": f"A ${{node:{ids['Fetch']}.data.status}} B ${{node:{ids['Fetch']}.data.status}} C"
            }
        },
    ).raise_for_status()
    page.reload()
    expect(page.locator(".ge-node").first).to_be_visible()
    page.get_by_role("tab", name="Mapping").click()
    _select(page, ids, "Fetch", "Ask")
    rows = page.locator(f"{DETAILS} li")
    expect(rows).to_have_count(3)  # the url, and the reference twice
    rows.nth(2).get_by_role("button", name="Remove").click()
    expect(page.locator(ALERT)).to_contain_text("Removed")
    assert (
        _node_config(api, action, ids["Ask"])["body"]
        == f"A ${{node:{ids['Fetch']}.data.status}} B C"
    )


def test_a_field_that_was_only_the_reference_is_left_empty_and_the_server_takes_it(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _editor(page, agents_url, api)
    api.patch(
        f"{graph_url(action)}/nodes/{ids['Ask']}",
        json={"config": {"body": f"${{node:{ids['Fetch']}.data.status}}"}},
    ).raise_for_status()
    page.reload()
    expect(page.locator(".ge-node").first).to_be_visible()
    page.get_by_role("tab", name="Mapping").click()
    _select(page, ids, "Fetch", "Ask")
    page.locator(f"{DETAILS} li").nth(1).get_by_role("button", name="Remove").click()
    expect(page.locator(ALERT)).to_contain_text(
        "Removed ${node:Fetch.data.status} from Ask, setting Body"
    )
    assert _node_config(api, action, ids["Ask"])["body"] == ""
    page.locator(UNDO).click()
    expect(page.locator(ALERT)).to_contain_text("Undone")
    assert "${node:" in _node_config(api, action, ids["Ask"])["body"]


def test_undo_and_redo_by_the_notice_the_keys_and_the_buttons_and_the_node_window_shows_the_text_without_the_reference(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _editor(page, agents_url, api)
    original = _node_config(api, action, ids["Ask"])["url"]
    page.get_by_role("tab", name="Mapping").click()
    undo, redo = page.locator(UNDO), page.locator(REDO)
    # nothing was changed yet: the buttons are there and cannot be used, and say what they cover
    expect(undo).to_be_visible()
    expect(undo).to_be_disabled()
    expect(redo).to_be_disabled()
    expect(undo).to_have_accessible_name("Undo mapping change")
    expect(undo).to_have_attribute("title", re.compile(r"Mapping tab only"))
    expect(redo).to_have_attribute("title", re.compile(r"Mapping tab only"))
    _select(page, ids, "Fetch", "Ask")
    page.locator(f"{DETAILS} li").nth(0).get_by_role("button", name="Remove").click()
    expect(page.locator(ALERT)).to_contain_text("Removed")
    expect(undo).to_be_enabled()
    expect(redo).to_be_disabled()
    # the node window shows the text without the reference
    _card(page, "Ask").dblclick(position={"x": 30, "y": 5})
    dialog = page.locator("#node-modal")
    expect(dialog).to_be_visible()
    expect(dialog.get_by_label("URL", exact=True)).to_have_value("http://example.test/")
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    # Undo in the notice
    page.locator(ALERT).get_by_role("button", name="Undo").click()
    expect(page.locator(ALERT)).to_contain_text("Undone: Removed ${node:Fetch.output}")
    assert _node_config(api, action, ids["Ask"])["url"] == original
    expect(undo).to_be_disabled()
    expect(redo).to_be_enabled()
    _card(page, "Ask").dblclick(position={"x": 30, "y": 5})
    expect(dialog.get_by_label("URL", exact=True)).to_have_value(
        "http://example.test/${node:Fetch.output}"
    )
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    # Redo in the notice, undo and redo by the keys, with the focus on the canvas and on a button
    page.locator(ALERT).get_by_role("button", name="Redo").click()
    expect(page.locator(ALERT)).to_contain_text("Done again")
    assert _node_config(api, action, ids["Ask"])["url"] == "http://example.test/"
    page.locator("[data-viewport]").focus()
    page.keyboard.press("Control+z")
    expect(page.locator(ALERT)).to_contain_text("Undone")
    assert _node_config(api, action, ids["Ask"])["url"] == original
    page.keyboard.press("Control+Shift+Z")
    expect(page.locator(ALERT)).to_contain_text("Done again")
    assert _node_config(api, action, ids["Ask"])["url"] == "http://example.test/"
    undo.click()
    expect(undo).to_be_disabled()
    assert _node_config(api, action, ids["Ask"])["url"] == original
    redo.focus()  # a button has the focus: the keys work there as well
    page.keyboard.press("Control+y")
    expect(redo).to_be_disabled()
    assert _node_config(api, action, ids["Ask"])["url"] == "http://example.test/"
    # nothing left to do again, and it is said, with what undo covers
    page.keyboard.press("Control+y")
    expect(page.locator(ALERT)).to_contain_text("No mapping change to do again")
    expect(page.locator(ALERT)).to_contain_text("Mapping tab only")


def test_undo_and_redo_are_for_the_mapping_tab_only(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _editor(page, agents_url, api)
    original = _node_config(api, action, ids["Ask"])["url"]
    page.get_by_role("tab", name="Mapping").click()
    _select(page, ids, "Fetch", "Ask")
    page.locator(f"{DETAILS} li").nth(0).get_by_role("button", name="Remove").click()
    expect(page.locator(ALERT)).to_contain_text("Removed")
    # in Definition the buttons are gone, the notice with the button is gone, and the keys do nothing
    page.get_by_role("tab", name="Definition").click()
    expect(page.locator(UNDO)).to_be_hidden()
    expect(page.locator(REDO)).to_be_hidden()
    expect(page.locator(ALERT)).to_be_hidden()
    page.locator("[data-viewport]").focus()
    page.keyboard.press("Control+z")
    page.wait_for_timeout(300)
    assert _node_config(api, action, ids["Ask"])["url"] == "http://example.test/"
    # back in Mapping the history is still there
    page.get_by_role("tab", name="Mapping").click()
    expect(page.locator(UNDO)).to_be_enabled()
    page.keyboard.press("Control+z")
    expect(page.locator(ALERT)).to_contain_text("Undone")
    assert _node_config(api, action, ids["Ask"])["url"] == original


def test_a_setting_that_was_changed_since_is_not_written_over_by_undo(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _editor(page, agents_url, api)
    page.get_by_role("tab", name="Mapping").click()
    _select(page, ids, "Fetch", "Ask")
    page.locator(f"{DETAILS} li").nth(0).get_by_role("button", name="Remove").click()
    expect(page.locator(ALERT)).to_contain_text("Removed")
    # the user types into the setting in the node window
    _card(page, "Ask").dblclick(position={"x": 30, "y": 5})
    dialog = page.locator("#node-modal")
    url = dialog.get_by_label("URL", exact=True)
    url.fill("http://example.test/typed")
    url.blur()
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    patches = _patches(page)
    page.locator(UNDO).click()
    expect(page.locator(ALERT)).to_contain_text("Not undone: the setting was changed since")
    assert patches == []  # nothing was sent
    assert _node_config(api, action, ids["Ask"])["url"] == "http://example.test/typed"
    expect(page.locator(UNDO)).to_be_disabled()


def test_an_undo_waits_for_the_write_of_a_setting_typed_just_before_and_does_not_write_over_it(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """The write of the typed text is still unanswered when Undo is clicked (the node holds the new text only once it is answered): Undo waits for it, then finds the setting changed."""
    page = signed_in
    action, ids = _editor(page, agents_url, api)
    page.get_by_role("tab", name="Mapping").click()
    _select(page, ids, "Fetch", "Ask")
    page.locator(f"{DETAILS} li").nth(0).get_by_role("button", name="Remove").click()
    expect(page.locator(ALERT)).to_contain_text("Removed")
    held: list[Route] = []

    def hold_typed(route: Route) -> None:
        if route.request.method == "PATCH" and "typed" in (route.request.post_data or ""):
            held.append(route)  # the request is kept back: the page has no answer yet
        else:
            route.continue_()

    page.route("**/nodes/*", hold_typed)
    _card(page, "Ask").dblclick(position={"x": 30, "y": 5})
    dialog = page.locator("#node-modal")
    url = dialog.get_by_label("URL", exact=True)
    url.fill("http://example.test/typed")
    url.blur()
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    # wait for the named state: the request of the typed text has reached the route and is held (a Playwright call lets the handler run)
    eventually(lambda: len(held), 1, page=page)
    patches = _patches(page)
    page.locator(
        UNDO
    ).click()  # the click handler runs up to its first await before click() returns
    held[0].continue_()  # now the write is answered
    expect(page.locator(ALERT)).to_contain_text("Not undone: the setting was changed since")
    assert patches == []  # nothing was sent
    assert _node_config(api, action, ids["Ask"])["url"] == "http://example.test/typed"
    expect(page.locator(UNDO)).to_be_disabled()


def test_a_change_of_the_graph_from_outside_clears_the_history(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _editor(page, agents_url, api)
    page.get_by_role("tab", name="Mapping").click()
    _select(page, ids, "Fetch", "Ask")
    page.locator(f"{DETAILS} li").nth(0).get_by_role("button", name="Remove").click()
    expect(page.locator(UNDO)).to_be_enabled()
    # another client changes the draft (a change within two seconds of the editor's own write is taken for its echo, draft-follow-model.js: wait that out)
    page.wait_for_timeout(2300)
    api.patch(
        f"{graph_url(action)}/nodes/{ids['Ask']}", json={"config": {"body": "plain"}}
    ).raise_for_status()
    expect(page.locator(UNDO)).to_be_disabled()
    expect(page.locator(REDO)).to_be_disabled()


def test_a_refused_write_changes_nothing_and_leaves_no_entry_in_the_history(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _editor(page, agents_url, api)
    page.get_by_role("tab", name="Mapping").click()
    _select(page, ids, "Fetch", "Ask")

    def refuse(route: Route) -> None:
        if route.request.method == "PATCH":
            route.fulfill(
                status=422, content_type="application/json", body='{"detail": "not like this"}'
            )
        else:
            route.continue_()

    page.route("**/nodes/*", refuse)
    page.locator(f"{DETAILS} li").nth(0).get_by_role("button", name="Remove").click()
    expect(page.locator(ALERT)).to_contain_text("The change was not saved: not like this")
    expect(page.locator(UNDO)).to_be_disabled()
    expect(page.locator(f"{DETAILS} li")).to_have_count(2)
    assert "${node:" in _node_config(api, action, ids["Ask"])["url"]


def test_delete_on_a_line_removes_its_only_reference_and_with_several_asks_which(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _editor(page, agents_url, api)
    page.get_by_role("tab", name="Mapping").click()
    patches = _patches(page)
    # a line with two references: nothing is removed, the references are shown and the focus goes to the first Remove
    two = _line(page, "Fetch", "Ask", ids)
    two.focus()
    page.keyboard.press("Delete")
    expect(page.locator(DETAILS)).to_be_visible()
    expect(
        page.locator(f"{DETAILS} li").nth(0).get_by_role("button", name="Remove")
    ).to_be_focused()
    expect(page.locator(ALERT)).to_contain_text("This line holds 2 references")
    page.wait_for_timeout(300)
    assert patches == []
    # a line with one reference: it is removed, the line is gone, the focus is on the node that held it, and the flow is as it was
    edges = len(_graph(api, action)["edges"])
    one = _line(page, "Get comments", "Fetch", ids)
    one.focus()
    page.keyboard.press("Delete")
    expect(page.locator(ALERT)).to_contain_text(
        "Removed ${node:Get comments.data.items} from Fetch"
    )
    expect(one).to_have_count(0)
    expect(_card(page, "Fetch")).to_be_focused()
    assert len(patches) == 1
    assert _node_config(api, action, ids["Fetch"])["url"] == "http://example.test/"
    assert len(_graph(api, action)["edges"]) == edges
    expect(page.locator(LINE)).to_have_count(1)
    # and it comes back with Undo
    page.keyboard.press("Control+z")
    expect(page.locator(LINE)).to_have_count(2)
    assert "${node:" in _node_config(api, action, ids["Fetch"])["url"]


def test_the_history_is_not_kept_in_the_browser_and_a_reload_forgets_it(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _, ids = _editor(page, agents_url, api)
    before = _storage(page)
    page.get_by_role("tab", name="Mapping").click()
    _select(page, ids, "Get comments", "Fetch")
    page.locator(f"{DETAILS} li").nth(0).get_by_role("button", name="Remove").click()
    expect(page.locator(ALERT)).to_contain_text("Removed")
    page.locator(UNDO).click()
    expect(page.locator(ALERT)).to_contain_text("Undone")
    assert _storage(page) == before  # neither the change nor the history is kept in the browser
    # a reload forgets it
    page.reload()
    expect(page.locator(".ge-node").first).to_be_visible()
    page.get_by_role("tab", name="Mapping").click()
    expect(page.locator(UNDO)).to_be_disabled()
