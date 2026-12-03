"""The node window with two registers (card #456): a double click on an If node opens it directly, with the registers Conditions and Settings."""

from __future__ import annotations

import re
from typing import Any

import httpx
from playwright.sync_api import Locator, Page, expect

from tests.e2e.helpers import eventually, pick_node
from tests.helpers import graph_url

WINDOW = "#node-window"
INSPECTOR = "#node-modal"


def _open_action(page: Page, base_url: str, api: httpx.Client) -> dict[str, Any]:
    definition: dict[str, Any] = api.post("/api/actions", json={"name": "Triage"}).json()
    page.goto(f"{base_url}/actions/{definition['slug']}")
    expect(page.locator(".ge-node--output")).to_be_visible()
    return definition


def _add(page: Page, kind: str) -> Locator:
    page.click("[data-add-menu]")
    pick_node(page, kind)
    node = page.locator(f".ge-node--{kind}")
    expect(node).to_have_count(1)
    return node


def _if_on_canvas(page: Page, base_url: str, api: httpx.Client) -> tuple[dict[str, Any], Locator]:
    definition = _open_action(page, base_url, api)
    return definition, _add(page, "if")


def _window(
    page: Page, base_url: str, api: httpx.Client
) -> tuple[dict[str, Any], Locator, Locator]:
    """An action with an If node, opened by a double click."""
    definition, node = _if_on_canvas(page, base_url, api)
    node.dblclick(position={"x": 30, "y": 5})
    window = page.locator(WINDOW)
    expect(window).to_be_visible()
    return definition, node, window


def _config(api: httpx.Client, definition: dict[str, Any], kind: str = "if") -> dict[str, Any]:
    nodes = api.get(graph_url(definition)).json()["nodes"]
    config: dict[str, Any] = next(n for n in nodes if n["kind"] == kind)["config"] or {}
    return config


def _rows(window: Locator) -> Locator:
    return window.locator(".rb-row--expression")


def test_a_double_click_opens_the_window_directly_on_the_conditions_not_the_inspector(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _, node, window = _window(page, base_url, api)
    expect(page.locator(INSPECTOR)).not_to_be_visible()  # the inspector is gone for the If
    name = node.locator(".ge-node__name").inner_text()
    expect(window.locator(".modal__title")).to_have_text(
        f"If \u2013 {name}"
    )  # the kind and the name, said once
    tabs = window.get_by_role("tab")
    expect(tabs).to_have_text(["Conditions", "Settings"])
    expect(window.get_by_role("tab", name="Conditions")).to_have_attribute("aria-selected", "true")
    expect(window.get_by_role("tabpanel")).to_have_count(1)  # the other register is hidden
    expect(window.get_by_role("tabpanel")).to_contain_text("Limits")
    expect(_rows(window)).to_have_count(1)  # the rows are there at once, no button to press first
    expect(_rows(window).get_by_label("Value", exact=True)).to_be_focused()


def test_a_single_click_selects_the_node_and_opens_nothing(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _, node = _if_on_canvas(page, base_url, api)
    node.click(position={"x": 30, "y": 5})
    expect(node).to_have_class(re.compile(r"is-selected"))
    page.wait_for_timeout(400)
    expect(page.locator(WINDOW)).not_to_be_visible()
    expect(page.locator(INSPECTOR)).not_to_be_visible()


def test_enter_on_the_selected_node_and_the_menu_entry_edit_open_the_same_window(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _, node = _if_on_canvas(page, base_url, api)
    node.focus()
    page.keyboard.press("Enter")
    window = page.locator(WINDOW)
    expect(window).to_be_visible()
    page.keyboard.press("Escape")
    expect(window).not_to_be_visible()
    expect(node).to_be_focused()  # the focus is back on the node
    node.click(button="right", position={"x": 30, "y": 5})
    page.get_by_role("menuitem", name="Edit").click()
    expect(window).to_be_visible()
    expect(page.locator(INSPECTOR)).not_to_be_visible()


def test_a_node_of_another_kind_still_opens_the_inspector(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _open_action(page, base_url, api)
    node = _add(page, "switch")
    node.dblclick(position={"x": 30, "y": 5})
    expect(page.locator(INSPECTOR)).to_be_visible()
    expect(page.locator(WINDOW)).not_to_be_visible()
    expect(page.locator(INSPECTOR).get_by_role("tab")).to_have_count(0)


def test_the_registers_follow_the_aria_tabs_pattern_and_the_arrows_switch_between_them(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _, _, window = _window(page, base_url, api)
    strip = window.get_by_role("tablist")
    expect(strip).to_have_count(1)
    conditions, settings = (
        window.get_by_role("tab", name="Conditions"),
        window.get_by_role("tab", name="Settings"),
    )
    panel = window.get_by_role("tabpanel")
    expect(panel).to_have_attribute("aria-labelledby", conditions.get_attribute("id") or "")
    conditions.focus()
    page.keyboard.press("ArrowRight")
    expect(settings).to_be_focused()
    expect(settings).to_have_attribute("aria-selected", "true")
    expect(conditions).to_have_attribute("tabindex", "-1")  # one stop in the tab order
    expect(panel).to_have_attribute("aria-labelledby", settings.get_attribute("id") or "")
    expect(panel).to_contain_text("If the node fails")
    page.keyboard.press("ArrowLeft")
    expect(conditions).to_be_focused()
    expect(panel).to_contain_text("Limits")
    page.keyboard.press("End")
    expect(settings).to_be_focused()
    page.keyboard.press("Home")
    expect(conditions).to_be_focused()


def test_the_second_register_shows_the_few_settings_at_once_and_done_saves_the_change(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, node, window = _window(page, base_url, api)
    window.get_by_role("tab", name="Settings").click()
    failure = window.get_by_label("If the node fails", exact=True)
    expect(failure).to_be_visible()  # no "Add setting" first: there are few settings
    expect(failure).to_have_value("fail")
    expect(window.get_by_role("button", name="Add setting")).to_have_count(0)
    expect(window.get_by_role("tabpanel").get_by_label("Case sensitive")).to_have_count(
        0
    )  # that one is in the first register
    expect(window.get_by_role("tabpanel")).to_contain_text(
        "Checks the conditions of the first register"
    )  # what the kind does
    expect(node.locator(".ge-port--fail")).to_be_hidden()
    failure.select_option(label="Error output")
    assert _config(api, definition).get("on_failure") != "error_output", (
        "nothing is saved before Done"
    )
    window.get_by_role("button", name="Done").click()
    expect(window).not_to_be_visible()
    eventually(lambda: _config(api, definition).get("on_failure"), "error_output")
    expect(node.locator(".ge-port--fail")).to_have_attribute("data-label", "On Fail")
    expect(node).to_be_focused()


def test_a_condition_and_a_setting_are_saved_together_with_done_and_cancel_saves_neither(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, node, window = _window(page, base_url, api)
    _rows(window).get_by_label("Value", exact=True).fill("${var.priority}")
    window.get_by_role("tab", name="Settings").click()
    window.get_by_label("If the node fails", exact=True).select_option(label="Error output")
    window.get_by_role("button", name="Cancel").click()
    expect(window).not_to_be_visible()
    config = _config(api, definition)
    assert config.get("on_failure") != "error_output"  # a new node stores the default, "fail"
    assert config["conditions"]["items"][0]["left"] == "", "Cancel left the condition as it was"

    node.dblclick(position={"x": 30, "y": 5})
    expect(_rows(window).get_by_label("Value", exact=True)).to_have_value(
        ""
    )  # nothing was kept in the window
    _rows(window).get_by_label("Value", exact=True).fill("${var.priority}")
    window.get_by_role("tab", name="Settings").click()
    window.get_by_label("If the node fails", exact=True).select_option(label="Error output")
    window.get_by_role("button", name="Done").click()
    expect(window).not_to_be_visible()
    eventually(lambda: _config(api, definition).get("on_failure"), "error_output")
    assert _config(api, definition)["conditions"]["items"][0]["left"] == "${var.priority}"
    expect(node.locator(".ge-node__kind")).to_have_text("${var.priority} equals")


def test_a_node_with_a_condition_is_seen_as_defined_on_the_canvas_and_in_the_window(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, node = _if_on_canvas(page, base_url, api)
    node_id = next(
        n["id"] for n in api.get(graph_url(definition)).json()["nodes"] if n["kind"] == "if"
    )
    tree = {
        "type": "group",
        "mode": "all",
        "items": [
            {
                "type": "condition",
                "value_type": "string",
                "operator": "equals",
                "left": "${var.priority}",
                "right": "high",
            },
            {
                "type": "condition",
                "value_type": "number",
                "operator": ">",
                "left": "${var.amount}",
                "right": "100",
            },
        ],
    }
    api.patch(
        f"{graph_url(definition)}/nodes/{node_id}", json={"config": {"conditions": tree}}
    ).raise_for_status()
    page.reload()
    node = page.locator(".ge-node--if")
    expect(node.locator(".ge-node__kind")).to_have_text(
        "${var.priority} equals high (+1)"
    )  # the card: first condition and a count
    node.dblclick(position={"x": 30, "y": 5})
    window = page.locator(WINDOW)
    expect(window.get_by_role("tab", name="Conditions")).to_have_attribute("aria-selected", "true")
    expect(_rows(window)).to_have_count(2)
    expect(_rows(window).first.get_by_label("Value", exact=True)).to_have_value("${var.priority}")
    expect(window.locator("[data-window-status]")).to_have_text("Saved with the node")


def test_escape_closes_at_once_when_nothing_changed_and_asks_when_something_did(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, node, window = _window(page, base_url, api)
    page.keyboard.press("Escape")
    expect(window).not_to_be_visible()  # nothing changed: no question
    expect(page.locator("#confirm-modal")).not_to_be_visible()

    node.dblclick(position={"x": 30, "y": 5})
    _rows(window).get_by_label("Value", exact=True).fill("${var.kept}")
    page.keyboard.press("Escape")
    confirm = page.locator("#confirm-modal")
    expect(confirm).to_be_visible()
    expect(confirm.locator(".modal__title")).to_have_text("Discard changes?")
    confirm.get_by_role("button", name="Cancel").click()
    expect(confirm).not_to_be_visible()
    expect(window).to_be_visible()
    expect(_rows(window).get_by_label("Value", exact=True)).to_have_value(
        "${var.kept}"
    )  # still there
    page.keyboard.press("Escape")
    expect(confirm).to_be_visible()
    confirm.get_by_role("button", name="Discard").click()
    expect(window).not_to_be_visible()
    assert _config(api, definition)["conditions"]["items"][0]["left"] == ""
    expect(node).to_be_focused()


def test_a_change_in_the_second_register_also_asks_before_it_is_dropped(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _, _, window = _window(page, base_url, api)
    window.get_by_role("tab", name="Settings").click()
    window.get_by_label("If the node fails", exact=True).select_option(label="Error output")
    window.get_by_role("button", name="Close dialog").click()
    expect(page.locator("#confirm-modal")).to_be_visible()


def test_add_guard_and_delete_are_in_the_footer_on_the_left_and_done_and_cancel_on_the_right(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _, _, window = _window(page, base_url, api)
    footer = window.locator(".modal__footer")
    guard, delete = (
        footer.get_by_role("button", name="Add guard"),
        footer.get_by_role("button", name="Delete"),
    )
    cancel, done = (
        footer.get_by_role("button", name="Cancel"),
        footer.get_by_role("button", name="Done"),
    )
    boxes = [b.bounding_box() for b in (guard, delete, cancel, done)]
    assert all(boxes)
    guard_box, delete_box, cancel_box, done_box = boxes
    assert guard_box and delete_box and cancel_box and done_box
    assert guard_box["x"] < delete_box["x"] < cancel_box["x"] < done_box["x"], (
        "left: guard, delete; right: cancel, done"
    )
    guard.click()
    expect(page.get_by_role("dialog", name=re.compile("guard", re.I)).first).to_be_visible()


def test_delete_asks_and_removes_the_node_and_closes_the_window(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, node, window = _window(page, base_url, api)
    window.locator(".modal__footer").get_by_role("button", name="Delete").click()
    confirm = page.locator("#confirm-modal")
    expect(confirm).to_be_visible()
    expect(confirm.locator("[data-confirm-message]")).to_contain_text("if")
    confirm.get_by_role("button", name="Cancel").click()
    expect(node).to_have_count(1)  # nothing was deleted
    expect(window).to_be_visible()
    window.locator(".modal__footer").get_by_role("button", name="Delete").click()
    confirm.get_by_role("button", name="Delete").click()
    expect(window).not_to_be_visible()
    expect(page.locator(".ge-node--if")).to_have_count(0)
    assert not [n for n in api.get(graph_url(definition)).json()["nodes"] if n["kind"] == "if"]


def test_a_refusal_in_the_second_register_is_shown_in_the_window_and_it_stays_open(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, _node, window = _window(page, base_url, api)
    node_id = next(
        n["id"] for n in api.get(graph_url(definition)).json()["nodes"] if n["kind"] == "if"
    )
    window.get_by_role("tab", name="Settings").click()
    window.get_by_label("If the node fails", exact=True).select_option(label="Error output")
    api.delete(
        f"{graph_url(definition)}/nodes/{node_id}"
    )  # the node is gone on the server: Done is refused
    window.get_by_role("button", name="Done").click()
    expect(window).to_be_visible()
    expect(window.locator("[data-form-error]")).to_be_visible()


def test_on_a_narrow_screen_the_window_fits_and_the_registers_stay_reachable(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    page.set_viewport_size({"width": 390, "height": 800})
    _, _, window = _window(page, base_url, api)
    panel = window.locator(".modal__panel").bounding_box()
    assert panel and panel["x"] >= 0 and panel["x"] + panel["width"] <= 391
    assert not window.evaluate(
        "d => { const p = d.querySelector('.modal__panel'); return p.scrollWidth > p.clientWidth + 4; }"
    )
    for name in ("Conditions", "Settings"):
        tab = window.get_by_role("tab", name=name).bounding_box()
        assert tab and tab["x"] >= 0 and tab["x"] + tab["width"] <= 391
    expect(window.get_by_role("button", name="Done")).to_be_visible()
    expect(window.get_by_role("button", name="Delete")).to_be_visible()
    window.get_by_role("tab", name="Settings").click()
    expect(window.get_by_label("If the node fails", exact=True)).to_be_visible()


def test_the_window_keeps_its_size_when_the_register_is_changed(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _, _, window = _window(page, base_url, api)
    panel = window.locator(".modal__panel")
    page.wait_for_timeout(400)  # the window comes in with a short animation (modal.css)
    first = panel.bounding_box()
    window.get_by_role("tab", name="Settings").click()
    expect(window.get_by_label("If the node fails", exact=True)).to_be_visible()
    second = panel.bounding_box()
    assert first and second
    assert abs(first["height"] - second["height"]) <= 2, (first, second)  # the window does not jump
    assert abs(first["width"] - second["width"]) <= 2, (first, second)
    window.get_by_role("tab", name="Conditions").click()
    third = panel.bounding_box()
    assert third and abs(third["height"] - first["height"]) <= 2, (first, third)
