"""In the browser: a mapping is made in the Mapping tab (static/js/editor/canvas.js, mapping-picker.js, mapping-targets-model.js, mapping-edit.js, ADR-160).

A node that leaves a value to map has an anchor of its own in the Mapping tab, apart from the ports of the flow. A drag from it to another node, the key M on a node or the entry of the
node's menu opens the picker: the values of the source on the left, the places of the target on the right, the result below. Nothing is written before Map; then one request holds the one
setting, the reference goes in as the whole value of an empty place or is appended at the end of a place with text, and the change can be undone.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx
from playwright.sync_api import Locator, Page, Request, Route, expect

from tests.e2e.helpers import centre
from tests.e2e.test_agents import agents_url, api, llm, signed_in
from tests.e2e.test_mapping_tab import _card, _editor, _line, _storage
from tests.helpers import graph_url

__all__ = [
    "agents_url",
    "api",
    "llm",
    "signed_in",
]  # the fixtures of the agent browser tests, used by name

PICKER = "[data-mapping-picker]"
ALERT = "[data-alert]"
UNDO = "[data-mapping-undo]"
LINE = ".ge-mapline"


def _config(api: httpx.Client, action: dict[str, Any], node_id: str) -> dict[str, Any]:
    nodes = api.get(graph_url(action)).json()["nodes"]
    config: dict[str, Any] = next(n for n in nodes if n["id"] == node_id)["config"]
    return config


def _patches(page: Page) -> list[Request]:
    sent: list[Request] = []
    page.on(
        "request", lambda r: sent.append(r) if r.method == "PATCH" and "/nodes/" in r.url else None
    )
    return sent


def _anchor(page: Page, name: str) -> Locator:
    return _card(page, name).locator(".ge-anchor")


def _drag(page: Page, source: str, target: str) -> None:
    """Press the anchor of the source, move to the middle of the target and let go."""
    x, y = centre(_anchor(page, source))
    page.mouse.move(x, y)
    page.mouse.down()
    tx, ty = centre(_card(page, target))
    page.mouse.move(tx, ty, steps=8)
    page.mouse.up()


def _value(page: Page, label: str) -> Locator:
    return page.locator(f'{PICKER} [role="treeitem"][aria-label^="{label}"]')


def _place(page: Page, label: str) -> Locator:
    return page.locator(f'{PICKER} [role="option"][aria-label^="{label}"]')


def _mapping(
    page: Page, agents_url: str, api: httpx.Client, trigger_inputs: bool = True
) -> tuple[dict[str, Any], dict[str, str]]:
    action, ids = _editor(page, agents_url, api, trigger_inputs=trigger_inputs)
    page.get_by_role("tab", name="Mapping").click()
    expect(page.locator(LINE)).to_have_count(2)
    return action, ids


def test_a_node_that_leaves_a_value_has_an_anchor_of_its_own_in_mapping_and_in_definition_nothing_changes(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    # the Trigger declares no input: then it leaves nothing to map (one that declares inputs has an anchor for them, ADR-160 addendum 1)
    _editor(page, agents_url, api, trigger_inputs=False)
    expect(page.locator(".ge-anchor")).to_have_count(
        0
    )  # Definition: no anchor, the ports as they were
    ports = page.locator(".ge-port:visible").count()
    page.get_by_role("tab", name="Mapping").click()
    for name in ("Get comments", "Fetch", "Ask"):
        expect(_anchor(page, name)).to_have_count(1)
    for name in ("Trigger", "Output"):  # they leave nothing to map
        expect(_anchor(page, name)).to_have_count(0)
    expect(page.locator(".ge-anchor")).to_have_count(3)
    # it is a mark of its own: not a port, not under one, with the pointer of its own
    anchor = _anchor(page, "Fetch")
    expect(anchor).not_to_have_class(re.compile(r"ge-port"))
    ax, ay = centre(anchor)
    assert page.evaluate(
        "([x, y]) => document.elementFromPoint(x, y).className", [ax, ay]
    ).startswith("ge-anchor")
    for port in _card(page, "Fetch").locator(".ge-port").all():
        box = port.bounding_box()
        if box is None:  # a port that is not shown (no On Fail)
            continue
        assert not (
            box["x"] <= ax <= box["x"] + box["width"] and box["y"] <= ay <= box["y"] + box["height"]
        )
    expect(anchor).to_have_attribute(
        "title", re.compile(r"^Drag from here to another node to map a value from Fetch")
    )
    # and back in Definition they are gone again, with the ports as they were
    page.get_by_role("tab", name="Definition").click()
    expect(page.locator(".ge-anchor")).to_have_count(0)
    assert page.locator(".ge-port:visible").count() == ports


def test_a_drag_from_an_anchor_opens_the_picker_at_the_target_and_nothing_is_written_until_map(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _mapping(page, agents_url, api)
    edges = api.get(graph_url(action)).json()["edges"]
    before = _config(api, action, ids["Ask"])
    patches = _patches(page)
    _drag(page, "Get comments", "Ask")
    picker = page.locator(PICKER)
    expect(picker).to_be_visible()
    expect(picker).to_have_accessible_name("Map a value")
    expect(picker.locator("select").nth(0)).to_have_value(ids["Get comments"])
    expect(picker.locator("select").nth(1)).to_have_value(ids["Ask"])
    expect(picker.get_by_role("heading", name="Value from Get comments")).to_be_visible()
    expect(picker.get_by_role("heading", name="Goes into Ask")).to_be_visible()
    # it stands next to the target card, and the canvas is not made inert
    card, box = _card(page, "Ask").bounding_box(), picker.bounding_box()
    assert card is not None and box is not None
    apart = (
        box["y"] >= card["y"] + card["height"] - 1
        or box["y"] + box["height"] <= card["y"] + 1
        or box["x"] >= card["x"] + card["width"] - 1
        or box["x"] + box["width"] <= card["x"] + 1
    )
    assert apart, f"the picker {box} covers the card {card}"
    # the values of the source are the explorer's own, without words about the flow
    expect(_value(page, "output")).to_be_visible()
    expect(_value(page, "output")).to_contain_text("text")
    expect(picker).not_to_contain_text("available")
    # the places of the target: its texts that take references
    for label in ("URL", "Headers", "Body"):
        expect(_place(page, label)).to_be_visible()
    expect(_place(page, "URL")).to_contain_text("has text")
    expect(_place(page, "Headers")).to_contain_text("empty")
    expect(picker.get_by_role("button", name="Map", exact=True)).to_be_disabled()
    _value(page, "output").click()
    _place(page, "Headers").click()
    expect(picker.locator(".mp__result")).to_contain_text("Result in Ask, setting Headers:")
    expect(picker.locator(".mp__result-text")).to_have_text("${node:Get comments.output}")
    expect(picker.locator(".mp__result")).to_contain_text("The reference becomes the whole value.")
    page.wait_for_timeout(300)
    assert patches == []  # nothing was written
    assert _config(api, action, ids["Ask"]) == before
    expect(page.locator(LINE)).to_have_count(2)
    expect(page.locator(".ge-edge")).to_have_count(len(edges))  # no connection of the flow is made
    picker.get_by_role("button", name="Map", exact=True).click()
    expect(picker).to_be_hidden()
    expect(page.locator(LINE)).to_have_count(3)
    # one request holds the one setting
    assert len(patches) == 1
    assert json.loads(patches[0].post_data or "{}") == {
        "config": {"headers": f"${{node:{ids['Get comments']}.output}}"}
    }
    after = _config(api, action, ids["Ask"])
    assert {k: v for k, v in after.items() if k != "headers"} == {
        k: v for k, v in before.items() if k != "headers"
    }
    assert api.get(graph_url(action)).json()["edges"] == edges
    expect(page.locator(ALERT)).to_contain_text(
        "Mapped ${node:Get comments.output} into Ask, setting Headers."
    )
    expect(_line(page, "Get comments", "Ask", ids)).to_have_count(1)
    expect(_card(page, "Ask")).to_be_focused()


def test_a_value_is_appended_at_the_end_of_a_place_with_text_and_nothing_is_overwritten(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _mapping(page, agents_url, api)
    url, body = (_config(api, action, ids["Ask"])[key] for key in ("url", "body"))
    _drag(page, "Get comments", "Ask")
    _value(page, "output").click()
    _place(page, "URL").click()
    # a single-line place: nothing between the text and the reference; the preview shows the result with the names of the nodes
    expect(page.locator(f"{PICKER} .mp__result-text")).to_have_text(
        "http://example.test/${node:Fetch.output}${node:Get comments.output}"
    )
    expect(page.locator(f"{PICKER} .mp__result")).to_contain_text("added at the end")
    _place(page, "Body").click()
    # a place of several lines: one space
    page.get_by_role("button", name="Map", exact=True).click()
    expect(page.locator(PICKER)).to_be_hidden()
    config = _config(api, action, ids["Ask"])
    assert config["url"] == url
    assert config["body"] == f"{body} ${{node:{ids['Get comments']}.output}}"


def test_cancel_escape_and_a_press_outside_write_nothing_and_give_the_focus_back(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _mapping(page, agents_url, api)
    before = _config(api, action, ids["Ask"])
    patches = _patches(page)
    picker = page.locator(PICKER)
    for how in ("cancel", "escape", "outside", "close"):
        _drag(page, "Get comments", "Ask")
        expect(picker).to_be_visible()
        _value(page, "output").click()
        _place(page, "Body").click()
        if how == "cancel":
            picker.get_by_role("button", name="Cancel").click()
        elif how == "escape":
            page.keyboard.press("Escape")
        elif how == "close":
            picker.get_by_role("button", name="Close").click()
        else:
            box = page.locator("[data-viewport]").bounding_box()
            assert box is not None
            page.mouse.click(box["x"] + box["width"] - 30, box["y"] + box["height"] - 30)
        expect(picker).to_be_hidden()
        if how in ("cancel", "escape", "close"):
            expect(_card(page, "Get comments")).to_be_focused()  # back where the drag began
    page.wait_for_timeout(300)
    assert patches == []
    assert _config(api, action, ids["Ask"]) == before
    expect(page.locator(UNDO)).to_be_disabled()
    expect(page.locator(".ge-mapline__line--draft")).to_have_count(0)
    expect(page.locator(".is-map-target, .is-map-refused, .is-map-over")).to_have_count(0)


def test_a_drop_on_a_node_with_no_place_says_why_in_words_and_writes_nothing(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, _ = _mapping(page, agents_url, api)
    patches = _patches(page)
    graph = api.get(graph_url(action)).json()
    # while the drag is on, the cards that take a value are marked and the others are dimmed with a dashed frame
    x, y = centre(_anchor(page, "Get comments"))
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 20, y + 80, steps=4)
    # the Output takes a value into a field of it, or a new one (ADR-161)
    for name in ("Fetch", "Ask", "Output"):
        expect(_card(page, name)).to_have_class(re.compile(r"is-map-target"))
    expect(_card(page, "Trigger")).to_have_class(re.compile(r"is-map-refused"))
    expect(_card(page, "Get comments")).not_to_have_class(re.compile(r"is-map-(target|refused)"))
    page.keyboard.press(
        "Escape"
    )  # a drag is given up with Escape; letting go afterwards does nothing
    page.mouse.up()
    expect(page.locator(PICKER)).to_be_hidden()
    expect(page.locator(".is-map-target, .is-map-refused")).to_have_count(0)
    # the Trigger takes no reference
    _drag(page, "Get comments", "Trigger")
    expect(page.locator(ALERT)).to_contain_text("Trigger takes no references in its settings.")
    expect(page.locator(PICKER)).to_be_hidden()
    # the Output has a place, even with no field yet: a new one (ADR-161)
    _drag(page, "Get comments", "Output")
    expect(page.locator(PICKER)).to_be_visible()
    expect(_place(page, "+ New output field")).to_be_visible()
    expect(page.locator(PICKER).locator(":focus")).to_have_count(1)
    page.keyboard.press("Escape")
    expect(page.locator(PICKER)).to_be_hidden()
    # a drop on the node itself, or on the empty canvas, does nothing at all
    _drag(page, "Fetch", "Fetch")
    expect(page.locator(PICKER)).to_be_hidden()
    x, y = centre(_anchor(page, "Fetch"))
    page.mouse.move(x, y)
    page.mouse.down()
    box = page.locator("[data-viewport]").bounding_box()
    assert box is not None
    page.mouse.move(box["x"] + box["width"] - 30, box["y"] + box["height"] - 30, steps=5)
    page.mouse.up()
    expect(page.locator(PICKER)).to_be_hidden()
    page.wait_for_timeout(300)
    assert patches == []
    assert api.get(graph_url(action)).json() == graph


def test_the_key_m_and_the_menu_entry_open_the_picker_with_the_target_still_to_choose(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    # the Trigger declares no input, so it is a node that leaves no value (one that declares inputs has an anchor for them, ADR-160 addendum 1)
    _, ids = _mapping(page, agents_url, api, trigger_inputs=False)
    patches = _patches(page)
    picker = page.locator(PICKER)
    # the key on a focused node
    _card(page, "Fetch").focus()
    page.keyboard.press("m")
    expect(picker).to_be_visible()
    to = picker.get_by_label("To", exact=True)
    expect(to).to_be_focused()
    expect(to).to_have_value("")
    expect(picker.get_by_role("heading", name="Value from Fetch")).to_be_visible()
    expect(picker.get_by_role("heading", name="Goes into", exact=True)).to_be_visible()
    expect(picker).to_contain_text("Choose the node it goes into.")
    # only nodes with a place are offered, never the source itself
    options = to.locator("option").all_text_contents()
    assert options == ["Choose a node", "Output", "Ask"], (
        options
    )  # Get comments is a read: it has no text that takes a reference; the Output has a place for a new field
    to.select_option(label="Ask")
    _value(page, "output").click()
    expect(
        picker.get_by_role("button", name="Map", exact=True)
    ).to_be_disabled()  # no place is chosen for the user
    page.keyboard.press("Escape")
    expect(picker).to_be_hidden()
    expect(_card(page, "Fetch")).to_be_focused()
    # the menu entry (a touch route: the right button here)
    _card(page, "Fetch").click(button="right")
    page.get_by_role("menuitem", name="Map a value from here...").click()
    expect(picker).to_be_visible()
    expect(picker.get_by_label("From", exact=True)).to_have_value(ids["Fetch"])
    expect(
        picker.get_by_label("To", exact=True)
    ).to_be_focused()  # the menu has given the focus back to the card: the picker takes it
    # a node that leaves no value says so
    page.keyboard.press("Escape")
    expect(picker).to_be_hidden()
    _card(page, "Trigger").focus()
    page.keyboard.press("m")
    expect(page.locator(ALERT)).to_contain_text("Trigger leaves no value to map.")
    expect(picker).to_be_hidden()
    _card(page, "Trigger").click(button="right")
    expect(page.get_by_role("menuitem", name="Map a value from here...")).to_have_count(0)
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    assert patches == []
    # in Definition neither the key nor the entry is there
    page.get_by_role("tab", name="Definition").click()
    _card(page, "Fetch").focus()
    page.keyboard.press("m")
    expect(picker).to_be_hidden()
    _card(page, "Fetch").click(button="right")
    expect(page.get_by_role("menuitem", name="Map a value from here...")).to_have_count(0)


def test_a_press_on_the_anchor_without_a_drag_and_the_button_of_the_node_open_the_picker_for_touch(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _, ids = _mapping(page, agents_url, api)
    picker = page.locator(PICKER)
    # a tap on the anchor (a press that does not move) is the route for a screen that cannot drag: the target is chosen in the picker
    _anchor(page, "Ask").click()
    expect(picker).to_be_visible()
    expect(picker.get_by_label("From", exact=True)).to_have_value(ids["Ask"])
    expect(picker.get_by_label("To", exact=True)).to_have_value("")
    expect(picker.locator(":focus")).to_have_count(
        1
    )  # the picker takes the focus a frame after it is shown; Escape is read inside it
    page.keyboard.press("Escape")
    expect(picker).to_be_hidden()
    # the "..." button of the node's bar opens the menu with the entry
    _card(page, "Fetch").click(position={"x": 30, "y": 8})
    _card(page, "Fetch").locator("[data-node-action=more]").click()
    page.get_by_role("menuitem", name="Map a value from here...").click()
    expect(picker).to_be_visible()
    expect(picker.get_by_label("From", exact=True)).to_have_value(ids["Fetch"])


def test_the_picker_is_used_with_the_keyboard_alone_and_a_value_is_mapped_with_ctrl_enter(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _mapping(page, agents_url, api)
    _card(page, "Fetch").focus()
    page.keyboard.press("m")
    picker = page.locator(PICKER)
    to = picker.get_by_label("To", exact=True)
    expect(to).to_be_focused()
    to.select_option(label="Ask")
    # the tree: arrows, Enter chooses (and nothing is written by Enter)
    page.keyboard.press("Tab")
    expect(picker.get_by_role("button", name="Close")).to_be_focused()
    page.keyboard.press("Tab")
    expect(picker.get_by_label("Search the values of this node")).to_be_focused()
    page.keyboard.type("exit")
    expect(picker.locator('[role="treeitem"]')).to_have_count(1)
    page.keyboard.press("ArrowDown")
    expect(_value(page, "exit_code")).to_be_focused()
    page.keyboard.press("Enter")
    expect(_value(page, "exit_code")).to_have_attribute("aria-selected", "true")
    patches = _patches(page)
    page.keyboard.press("Enter")  # a second Enter on the chosen value writes nothing either
    page.wait_for_timeout(200)
    assert patches == []
    # the places: arrows move, Enter chooses; a disabled one is reached but not chosen
    picker.get_by_label("Search the places of this node").focus()
    page.keyboard.press("ArrowDown")
    expect(_place(page, "URL")).to_be_focused()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    expect(_place(page, "Headers")).to_have_attribute("aria-selected", "true")
    expect(picker.locator(".mp__result-text")).to_have_text("${node:Fetch.exit_code}")
    page.keyboard.press("Control+Enter")
    expect(picker).to_be_hidden()
    assert len(patches) == 1
    assert _config(api, action, ids["Ask"])["headers"] == f"${{node:{ids['Fetch']}.exit_code}}"


def test_a_value_that_does_not_fit_the_place_is_refused_with_words_and_never_cut(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _mapping(page, agents_url, api)
    long = "a" * 1990
    api.patch(
        f"{graph_url(action)}/nodes/{ids['Ask']}", json={"config": {"url": long}}
    ).raise_for_status()
    page.reload()
    expect(page.locator(".ge-node").first).to_be_visible()
    page.get_by_role("tab", name="Mapping").click()
    patches = _patches(page)
    _drag(page, "Get comments", "Ask")
    _value(page, "output").click()
    _place(page, "URL").click()
    picker = page.locator(PICKER)
    expect(picker.locator(".mp__result")).to_contain_text(
        "The reference does not fit: the setting takes 2000 characters at most and would hold 2041."
    )
    expect(picker.get_by_role("button", name="Map", exact=True)).to_be_disabled()
    # another place of the same node takes it
    _place(page, "Headers").click()
    expect(picker.get_by_role("button", name="Map", exact=True)).to_be_enabled()
    page.keyboard.press("Escape")
    assert patches == []
    assert _config(api, action, ids["Ask"])["url"] == long


def test_a_refusal_of_the_server_is_shown_in_the_picker_and_the_choice_is_kept(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _mapping(page, agents_url, api)
    before = _config(api, action, ids["Ask"])
    refusing = {"on": True}

    def answer(route: Route) -> None:
        if route.request.method == "PATCH" and refusing["on"]:
            route.fulfill(
                status=422, content_type="application/json", body='{"detail": "not like this"}'
            )
        else:
            route.continue_()

    page.route("**/nodes/*", answer)
    _drag(page, "Get comments", "Ask")
    picker = page.locator(PICKER)
    _value(page, "output").click()
    _place(page, "Headers").click()
    picker.get_by_role("button", name="Map", exact=True).click()
    expect(picker.get_by_role("alert")).to_have_text("The change was not saved: not like this")
    expect(picker).to_be_visible()
    expect(_value(page, "output")).to_have_attribute("aria-selected", "true")
    expect(_place(page, "Headers")).to_have_attribute("aria-selected", "true")
    assert _config(api, action, ids["Ask"]) == before
    expect(page.locator(UNDO)).to_be_disabled()  # no entry for what was not written
    expect(page.locator(LINE)).to_have_count(2)
    # it goes through when the server takes it, with nothing chosen again
    refusing["on"] = False
    picker.get_by_role("button", name="Map", exact=True).click()
    expect(picker).to_be_hidden()
    assert _config(api, action, ids["Ask"])["headers"] == f"${{node:{ids['Get comments']}.output}}"


def test_a_create_is_undone_and_done_again_and_the_node_window_shows_the_text(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _mapping(page, agents_url, api)
    before = _config(api, action, ids["Ask"])
    _drag(page, "Get comments", "Ask")
    _value(page, "output").click()
    _place(page, "Body").click()
    page.get_by_role("button", name="Map", exact=True).click()
    expect(page.locator(LINE)).to_have_count(3)
    notice = page.locator(ALERT)
    expect(notice).to_contain_text("Mapped ${node:Get comments.output} into Ask, setting Body.")
    expect(page.locator(UNDO)).to_be_enabled()
    # the node window shows the text with the reference, in the names of the nodes
    _card(page, "Ask").dblclick(position={"x": 30, "y": 5})
    dialog = page.locator("#node-modal")
    expect(dialog.get_by_label("Body", exact=True)).to_have_value(
        re.compile(r"\$\{node:Get comments\.output\}$")
    )
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    # Undo by the notice's button, the key, the button in the bar
    notice.get_by_role("button", name="Undo").click()
    expect(notice).to_contain_text("Undone: Mapped")
    expect(page.locator(LINE)).to_have_count(2)
    assert _config(api, action, ids["Ask"])["body"] == before["body"]
    notice.get_by_role("button", name="Redo").click()
    expect(page.locator(LINE)).to_have_count(3)
    assert (
        _config(api, action, ids["Ask"])["body"]
        == f"{before['body']} ${{node:{ids['Get comments']}.output}}"
    )
    page.locator("[data-viewport]").focus()
    page.keyboard.press("Control+z")
    expect(page.locator(LINE)).to_have_count(2)
    page.keyboard.press("Control+Shift+z")
    expect(page.locator(LINE)).to_have_count(3)


def test_a_change_of_the_graph_from_outside_closes_the_picker_and_writes_nothing(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _mapping(page, agents_url, api)
    _drag(page, "Get comments", "Ask")
    picker = page.locator(PICKER)
    _value(page, "output").click()
    _place(page, "Body").click()
    expect(picker).to_be_visible()
    # another client changes the draft (a change within two seconds of the editor's own write is taken for its echo: wait that out)
    page.wait_for_timeout(2300)
    patches = _patches(page)
    api.patch(
        f"{graph_url(action)}/nodes/{ids['Ask']}", json={"config": {"body": "changed elsewhere"}}
    ).raise_for_status()
    expect(picker).to_be_hidden()
    assert patches == []
    assert _config(api, action, ids["Ask"])["body"] == "changed elsewhere"


def test_the_picker_opens_no_window_over_a_node_window_and_a_node_window_closes_it(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _mapping(page, agents_url, api)
    _drag(page, "Get comments", "Ask")
    expect(page.locator(PICKER)).to_be_visible()
    # the picker takes the focus one animation frame after it opens (mapping-picker.js, requestAnimationFrame in open()): a card focused
    # before that loses the focus to the picker's row and the Enter goes to the picker
    expect(page.locator(PICKER).locator(":focus")).to_have_count(1)
    _card(page, "Fetch").focus()
    page.keyboard.press(
        "Enter"
    )  # the picker may stand over the card: the key opens its window all the same
    expect(page.locator("#node-modal")).to_be_visible()
    expect(page.locator(PICKER)).to_be_hidden()
    page.keyboard.press("Escape")
    expect(page.locator("#node-modal")).to_be_hidden()
    # leaving the Mapping tab closes it as well
    _drag(page, "Get comments", "Ask")
    expect(page.locator(PICKER)).to_be_visible()
    page.get_by_role("tab", name="Definition").click()
    expect(page.locator(PICKER)).to_be_hidden()


def test_on_a_narrow_screen_the_picker_is_a_sheet_in_two_steps(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    page.set_viewport_size({"width": 520, "height": 800})
    action, ids = _mapping(page, agents_url, api)
    patches = _patches(page)
    _card(page, "Get comments").focus()
    page.keyboard.press("m")
    picker = page.locator(PICKER)
    expect(picker).to_be_visible()
    expect(picker).to_have_class(re.compile(r"mp--narrow"))
    box, view = picker.bounding_box(), page.viewport_size
    assert box is not None and view is not None
    # at the bottom of the window, as wide as the board: the strip of the sidebar stays beside it
    strip = page.locator(".sidebar").bounding_box()
    assert strip is not None
    assert box["y"] + box["height"] >= view["height"] - 2
    assert abs(box["x"] - (strip["x"] + strip["width"])) <= 1
    assert box["x"] + box["width"] >= view["width"] - 2
    picker.get_by_label("To", exact=True).select_option(label="Ask")
    # step one: the value; the place is not shown yet
    expect(picker.get_by_role("heading", name="Value from Get comments")).to_be_visible()
    expect(picker.get_by_role("heading", name="Goes into Ask")).to_be_hidden()
    next_button = picker.get_by_role("button", name="Next")
    expect(next_button).to_be_disabled()
    expect(picker.get_by_role("button", name="Map", exact=True)).to_be_hidden()
    _value(page, "output").click()
    next_button.click()
    # step two: the place, with the result and the Map button
    expect(picker.get_by_role("heading", name="Goes into Ask")).to_be_visible()
    expect(picker.get_by_role("heading", name="Value from Get comments")).to_be_hidden()
    _place(page, "Headers").click()
    expect(picker.locator(".mp__result-text")).to_have_text("${node:Get comments.output}")
    picker.get_by_role("button", name="Back").click()
    expect(picker.get_by_role("heading", name="Value from Get comments")).to_be_visible()
    picker.get_by_role("button", name="Next").click()
    assert patches == []
    picker.get_by_role("button", name="Map", exact=True).click()
    expect(picker).to_be_hidden()
    assert _config(api, action, ids["Ask"])["headers"] == f"${{node:{ids['Get comments']}.output}}"


def test_on_a_narrow_screen_the_sheet_is_never_under_the_sidebar_collapsed_or_expanded(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    page.set_viewport_size({"width": 520, "height": 800})
    _mapping(page, agents_url, api)
    sidebar, picker = page.locator(".sidebar"), page.locator(PICKER)
    collapsed = sidebar.bounding_box()
    assert collapsed is not None
    for expanded in (False, True):
        if expanded:  # the expanded sidebar overlays the board, it takes no width from it
            page.locator("[data-sidebar-toggle]").click()
            expect(page.locator("html")).to_have_attribute("data-sidebar", "expanded")
            page.wait_for_function(
                "(w) => document.querySelector('.sidebar').getBoundingClientRect().width > w + 40",
                arg=collapsed["width"],
            )
        _card(page, "Get comments").focus()
        page.keyboard.press("m")
        expect(picker).to_be_visible()
        box = picker.bounding_box()
        assert box is not None
        assert box["x"] >= collapsed["x"] + collapsed["width"] - 1  # beside the strip
        # every corner of the sheet that the strip does not cover, also where the expanded sidebar reaches, is the picker's
        points = [(box["x"] + 4, box["y"] + box["height"] - 20), (box["x"] + 4, box["y"] + 40)]
        for x, y in points:
            assert page.evaluate(
                "([x, y]) => Boolean(document.elementFromPoint(x, y)?.closest('[data-mapping-picker]'))",
                [x, y],
            ), (expanded, x, y)
        expect(picker.locator(":focus")).to_have_count(
            1
        )  # Escape is read inside the picker, which takes the focus a frame after it is shown
        page.keyboard.press("Escape")
        expect(picker).to_be_hidden()


def test_nothing_of_the_picker_is_stored_in_the_browser(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    _mapping(page, agents_url, api)
    before = _storage(page)
    _drag(page, "Get comments", "Ask")
    _value(page, "output").click()
    _place(page, "Headers").click()
    page.get_by_role("button", name="Map", exact=True).click()
    expect(page.locator(LINE)).to_have_count(3)
    assert _storage(page) == before
    # a reload opens on Definition, with no anchor and no picker
    page.reload()
    expect(page.locator(".ge-node").first).to_be_visible()
    expect(page.locator(".ge-anchor")).to_have_count(0)
    expect(page.locator(PICKER)).to_be_hidden()
