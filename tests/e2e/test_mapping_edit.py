"""In the browser: a mapping that is there is edited and moved in the Mapping tab (static/js/editor/mapping-edit.js, mapping-edit-model.js, mapping-picker.js, ADR-163).

The details of a selected line have an Edit button for each reference. It opens the picker on the value the reference names and on the place it stands in; the user may choose another value
(the reference is replaced where it stands), another place (a move, into the same node or another one) or both. Nothing is written before the button of the change; a move to another setting
writes the new place first and then clears the old one, so that a refusal between the two never leaves the reference in none. One Undo takes a change back whole.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx
from playwright.sync_api import Page, Route, expect

from tests.e2e.helpers import eventually
from tests.e2e.test_agents import agents_url, api, llm, signed_in
from tests.e2e.test_mapping_create import ALERT, PICKER, UNDO, _config, _patches, _place, _value
from tests.e2e.test_mapping_remove import DETAILS, REDO, _select
from tests.e2e.test_mapping_tab import _editor, _line
from tests.helpers import graph_url, node

__all__ = [
    "agents_url",
    "api",
    "llm",
    "signed_in",
]  # the fixtures of the agent browser tests, used by name

CHANGE = {"name": "Change", "exact": True}


def _open_edit(page: Page, ids: dict[str, str], row: int = 0) -> None:
    """Select the line Fetch -> Ask and press the Edit button of its reference number `row`."""
    _select(page, ids, "Fetch", "Ask")
    page.locator(f"{DETAILS} li").nth(row).get_by_role("button", name="Edit").click()
    expect(page.locator(PICKER)).to_be_visible()


def _with_other(
    page: Page, agents_url: str, api: httpx.Client
) -> tuple[dict[str, Any], dict[str, str]]:
    """The graph of ``_editor`` with one more HTTP node, "Other" (a URL that has text, an empty body), under the row; the Mapping tab shown."""
    action, ids = _editor(page, agents_url, api)
    other = node(api, action, "http", name="Other", config={"url": "http://other.test/"})
    ids["Other"] = other["id"]
    api.patch(
        f"{graph_url(action)}/nodes/{other['id']}", json={"x": 640, "y": 320}
    ).raise_for_status()
    page.reload()
    expect(page.locator(".ge-node").first).to_be_visible()
    page.get_by_role("tab", name="Mapping").click()
    return action, ids


def _ref(ids: dict[str, str], name: str, path: str) -> str:
    return f"${{node:{ids[name]}.{path}}}"


def _stored(page: Page, api: httpx.Client, action: dict[str, Any], node_id: str, key: str) -> Any:
    """What the node stores under `key` once the change (an Undo is a request of its own) has been saved: two readings in a row that agree."""
    last: Any = object()
    for _ in range(40):
        now = _config(api, action, node_id).get(key)
        if now == last:
            return now
        last = now
        page.wait_for_timeout(150)
    return last


def _undo(page: Page) -> None:
    """Press Undo and wait for its notice: the history awaits each write of the step, and says "Undone: ..." once the server has answered them all (mapping-edit.js step)."""
    page.locator(UNDO).click()
    expect(page.locator(ALERT)).to_contain_text("Undone")


def _redo(page: Page) -> None:
    """Press Redo and wait for its notice, "Done again: ...", which comes once every write of the step is answered. Before the click the notice holds the Undo."""
    page.locator(REDO).click()
    expect(page.locator(ALERT)).to_contain_text("Done again")


def _change(page: Page) -> None:
    page.locator(PICKER).get_by_role("button", **CHANGE).click()  # type: ignore[arg-type]
    expect(page.locator(PICKER)).to_be_hidden()


def test_edit_opens_the_picker_on_the_value_and_the_place_of_the_reference_and_writes_nothing(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _editor(page, agents_url, api)
    page.get_by_role("tab", name="Mapping").click()
    config = _config(api, action, ids["Ask"])
    patches = _patches(page)
    _select(page, ids, "Fetch", "Ask")
    edit = page.locator(f"{DETAILS} li").nth(0).get_by_role("button", name="Edit")
    expect(edit).to_have_accessible_name("Edit ${node:Fetch.output} in Ask, setting URL")
    edit.click()
    picker = page.locator(PICKER)
    expect(picker).to_have_accessible_name("Edit a mapping")
    # both sides are prefilled: the node it comes from and the node that holds it, the value, and the place
    expect(picker.locator("select").nth(0)).to_have_value(ids["Fetch"])
    expect(picker.locator("select").nth(1)).to_have_value(ids["Ask"])
    expect(_value(page, "output")).to_have_attribute("aria-selected", "true")
    expect(_place(page, "URL")).to_have_attribute("aria-selected", "true")
    expect(_place(page, "URL")).to_contain_text("current place")
    expect(_place(page, "Body")).to_have_attribute("aria-selected", "false")
    # the same value in the same place changes nothing, and the button is off
    expect(picker.get_by_role("button", **CHANGE)).to_be_disabled()  # type: ignore[arg-type]
    expect(picker.locator(".mp__result")).to_contain_text("Nothing would change")
    page.wait_for_timeout(300)
    assert patches == []
    assert _config(api, action, ids["Ask"]) == config


def test_cancel_and_escape_write_nothing_and_the_focus_goes_back_to_the_edit_button(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _editor(page, agents_url, api)
    page.get_by_role("tab", name="Mapping").click()
    config = _config(api, action, ids["Ask"])
    patches = _patches(page)
    _open_edit(page, ids)
    _value(page, "exit_code").click()
    expect(page.locator(".mp__preview")).to_be_visible()  # a change is shown, not made
    page.locator(PICKER).get_by_role("button", name="Cancel").click()
    expect(page.locator(PICKER)).to_be_hidden()
    edit = page.locator(f"{DETAILS} li").nth(0).get_by_role("button", name="Edit")
    expect(edit).to_be_focused()
    edit.click()
    _place(page, "Body").click()
    page.keyboard.press("Escape")
    expect(page.locator(PICKER)).to_be_hidden()
    expect(edit).to_be_focused()
    page.wait_for_timeout(300)
    assert patches == []
    assert _config(api, action, ids["Ask"]) == config
    expect(page.locator(UNDO)).to_be_disabled()


def test_another_value_for_the_same_place_replaces_the_reference_where_it_stands_with_one_request_and_undo_and_redo_take_it_back_and_forth(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _editor(page, agents_url, api)
    page.get_by_role("tab", name="Mapping").click()
    body = _config(api, action, ids["Ask"])["body"]
    patches = _patches(page)
    _open_edit(page, ids)
    _value(page, "exit_code").click()
    preview = page.locator(".mp__preview")
    expect(preview).to_contain_text("Changed in Ask, setting URL:")
    expect(preview.locator(".mp__preview-before")).to_have_text(
        "http://example.test/${node:Fetch.output}"
    )
    expect(preview.locator(".mp__preview-after")).to_have_text(
        "http://example.test/${node:Fetch.exit_code}"
    )
    page.wait_for_timeout(300)
    assert patches == []  # nothing is written before the button
    _change(page)
    wanted = f"http://example.test/{_ref(ids, 'Fetch', 'exit_code')}"
    assert len(patches) == 1
    assert json.loads(patches[0].post_data or "{}") == {"config": {"url": wanted}}
    config = _config(api, action, ids["Ask"])
    assert (config["url"], config["body"]) == (wanted, body)  # the other setting is as it was
    # the line is selected again, with the new reference in its details, and the focus is on it
    expect(page.locator(DETAILS)).to_be_visible()
    expect(page.locator(f"{DETAILS} li code").nth(0)).to_have_text("${node:Fetch.exit_code}")
    expect(_line(page, "Fetch", "Ask", ids)).to_be_focused()
    expect(page.locator(ALERT)).to_contain_text(
        "Changed ${node:Fetch.output} to ${node:Fetch.exit_code} in Ask, setting URL."
    )
    _undo(page)
    assert (
        _stored(page, api, action, ids["Ask"], "url")
        == f"http://example.test/{_ref(ids, 'Fetch', 'output')}"
    )
    _redo(page)
    assert _stored(page, api, action, ids["Ask"], "url") == wanted


def test_a_move_inside_a_node_into_another_setting_writes_the_new_place_first_never_overwrites_it_and_one_undo_takes_both_back(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _editor(page, agents_url, api)
    page.get_by_role("tab", name="Mapping").click()
    before = _config(api, action, ids["Ask"])
    patches = _patches(page)
    _open_edit(page, ids)
    _place(page, "Body").click()
    preview = page.locator(".mp__preview")
    expect(preview.locator(".mp__preview-where").nth(0)).to_have_text("Put into Ask, setting Body:")
    expect(preview.locator(".mp__preview-where").nth(1)).to_have_text(
        "Taken out of Ask, setting URL:"
    )
    page.wait_for_timeout(300)
    assert patches == []
    _change(page)
    # two requests, the new place first; the text that was in the new place stays and the reference is appended to it
    assert [list(json.loads(p.post_data or "{}")["config"]) for p in patches] == [["body"], ["url"]]
    after = _config(api, action, ids["Ask"])
    assert after["body"] == f"{before['body']} {_ref(ids, 'Fetch', 'output')}"
    assert after["url"] == "http://example.test/"
    expect(page.locator(ALERT)).to_contain_text(
        "Moved ${node:Fetch.output} from Ask, setting URL, to Ask, setting Body."
    )
    expect(_line(page, "Fetch", "Ask", ids)).to_be_focused()
    _undo(page)
    assert _stored(page, api, action, ids["Ask"], "url") == before["url"]
    assert _stored(page, api, action, ids["Ask"], "body") == before["body"]
    _redo(page)
    assert _stored(page, api, action, ids["Ask"], "body") == after["body"]
    assert _stored(page, api, action, ids["Ask"], "url") == after["url"]


def test_a_redo_is_done_when_its_notice_says_so_not_when_two_readings_of_the_server_agree(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    """CI run 50548265112: after the Redo of a move the test read the server twice, 150 ms apart, while the Redo's first write was still on its way (sent, not answered), so
    both readings had the value from before the Redo. The write is held here until the page has been looked at: the server still holds the older value and the notice is not
    shown yet; once the write is answered the notice comes and the server holds the new place."""
    page = signed_in
    action, ids = _editor(page, agents_url, api)
    page.get_by_role("tab", name="Mapping").click()
    before = _config(api, action, ids["Ask"])
    _open_edit(page, ids)
    _place(page, "Body").click()
    _change(page)
    after = _config(api, action, ids["Ask"])
    _undo(page)
    assert _stored(page, api, action, ids["Ask"], "body") == before["body"]
    held: list[Route] = []

    def hold_the_first(route: Route) -> None:
        if route.request.method == "PATCH" and not held:
            held.append(route)
        else:
            route.continue_()

    page.route(re.compile(r".*/nodes/[^/?]+$"), hold_the_first)
    page.locator(REDO).click()
    eventually(
        lambda: bool(held), True, page=page
    )  # the first write of the Redo is on its way and held
    assert _config(api, action, ids["Ask"])["body"] == before["body"]
    expect(page.locator(ALERT)).not_to_contain_text("Done again")
    held[0].continue_()
    expect(page.locator(ALERT)).to_contain_text("Done again")
    assert _config(api, action, ids["Ask"])["body"] == after["body"]


def test_a_move_to_another_node_writes_that_node_first_selects_the_new_line_and_undo_and_redo_restore_both(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _with_other(page, agents_url, api)
    ask = _config(api, action, ids["Ask"])
    other = _config(api, action, ids["Other"])
    patches = _patches(page)
    _open_edit(page, ids)
    page.locator(PICKER).locator("select").nth(1).select_option(ids["Other"])
    _place(page, "URL").click()
    expect(page.locator(".mp__preview .mp__preview-where").nth(0)).to_have_text(
        "Put into Other, setting URL:"
    )
    _change(page)
    assert [p.url.rsplit("/", 1)[-1] for p in patches] == [ids["Other"], ids["Ask"]]
    moved = _config(api, action, ids["Other"])
    assert moved["url"] == f"{other.get('url', '')}{_ref(ids, 'Fetch', 'output')}"
    assert _config(api, action, ids["Ask"])["url"] == "http://example.test/"
    # the line of the moved reference is the one that is selected now
    expect(_line(page, "Fetch", "Other", ids)).to_be_focused()
    expect(page.locator(f"{DETAILS} li code")).to_have_text("${node:Fetch.output}")
    _undo(page)
    assert _stored(page, api, action, ids["Ask"], "url") == ask["url"]
    assert _stored(page, api, action, ids["Other"], "url") == other.get("url", "")
    _redo(page)
    assert _stored(page, api, action, ids["Other"], "url") == moved["url"]
    assert _stored(page, api, action, ids["Ask"], "url") == "http://example.test/"


def test_a_move_whose_second_write_is_refused_puts_the_first_one_back_and_says_so(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _with_other(page, agents_url, api)
    ask = _config(api, action, ids["Ask"])
    other = _config(api, action, ids["Other"])
    seen: list[str] = []

    def refuse_the_old_place(route: Route) -> None:
        if route.request.method == "PATCH":
            seen.append(route.request.url.rsplit("/", 1)[-1])
            if route.request.url.endswith(ids["Ask"]):
                route.fulfill(
                    status=422, content_type="application/json", body='{"detail": "not like this"}'
                )
                return
        route.continue_()

    _open_edit(page, ids)
    page.locator(PICKER).locator("select").nth(1).select_option(ids["Other"])
    _place(page, "URL").click()
    page.route("**/nodes/*", refuse_the_old_place)
    page.locator(PICKER).get_by_role("button", **CHANGE).click()  # type: ignore[arg-type]
    expect(page.locator(PICKER).locator(".mp__error")).to_contain_text(
        "Not moved: Ask, setting URL was not changed (not like this). The reference is where it was."
    )
    # the new place was written and put back: the reference is where it was and nothing is in the history
    assert seen == [ids["Other"], ids["Ask"], ids["Other"]]
    assert _stored(page, api, action, ids["Ask"], "url") == ask["url"]
    assert _stored(page, api, action, ids["Other"], "url") == other.get("url", "")
    expect(page.locator(UNDO)).to_be_disabled()
    expect(page.locator(PICKER)).to_be_visible()  # the choice is kept


def test_a_move_that_cannot_be_put_back_says_in_words_where_the_reference_stands_and_one_undo_takes_it_out_of_the_new_place(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _with_other(page, agents_url, api)
    other = _config(api, action, ids["Other"])
    seen = {"other": 0}

    def break_after_the_first(route: Route) -> None:
        if route.request.method == "PATCH":
            if route.request.url.endswith(ids["Other"]):
                seen["other"] += 1
                if seen["other"] == 1:
                    route.continue_()
                    return
            route.fulfill(
                status=422, content_type="application/json", body='{"detail": "not like this"}'
            )
            return
        route.continue_()

    _open_edit(page, ids)
    page.locator(PICKER).locator("select").nth(1).select_option(ids["Other"])
    _place(page, "URL").click()
    page.route("**/nodes/*", break_after_the_first)
    page.locator(PICKER).get_by_role("button", **CHANGE).click()  # type: ignore[arg-type]
    expect(page.locator(PICKER)).to_be_hidden()
    expect(page.locator(ALERT)).to_contain_text(
        "Only half moved: the reference is in Other, setting URL, and still in Ask, setting URL."
    )
    assert _config(api, action, ids["Other"])["url"] == (
        f"{other.get('url', '')}{_ref(ids, 'Fetch', 'output')}"
    )
    assert _ref(ids, "Fetch", "output") in _config(api, action, ids["Ask"])["url"]
    expect(page.locator(UNDO)).to_be_enabled()
    page.unroute("**/nodes/*")
    _undo(page)
    assert _stored(page, api, action, ids["Other"], "url") == other.get("url", "")
    assert _ref(ids, "Fetch", "output") in _config(api, action, ids["Ask"])["url"]


def test_a_move_into_a_new_output_field_makes_the_field_and_takes_the_reference_out_of_its_old_place(
    signed_in: Page, agents_url: str, api: httpx.Client
) -> None:
    page = signed_in
    action, ids = _editor(page, agents_url, api)
    page.get_by_role("tab", name="Mapping").click()
    patches = _patches(page)
    _open_edit(page, ids)
    page.locator(PICKER).locator("select").nth(1).select_option(ids["Output"])
    _place(page, "+ New output field").click()
    expect(page.locator(PICKER).locator(".mp__name-input")).to_have_value("fetch_output")
    _change(page)
    assert [p.url.rsplit("/", 1)[-1] for p in patches] == [ids["Output"], ids["Ask"]]
    fields = _config(api, action, ids["Output"])["outputs"]
    assert [(f["name"], f["value"], f["description"]) for f in fields] == [
        ("fetch_output", _ref(ids, "Fetch", "output"), "Fetch.output")
    ]
    assert _config(api, action, ids["Ask"])["url"] == "http://example.test/"
    expect(_line(page, "Fetch", "Output", ids)).to_have_count(1)
