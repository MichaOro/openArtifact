"""In the browser: the Edit Fields node, the operators of Switch cases and Settings > Personal > Execution."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.helpers import eventually
from tests.e2e.test_execution_nodes import _add, _config, _open_action, _select


def test_an_edit_fields_node_is_added_and_its_fields_are_saved(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition = _open_action(page, base_url, api)
    card = _add(page, "set")
    expect(card.locator(".ge-node__kind")).to_have_text("no field yet")
    window = page.locator("#node-window")  # _add opened the node's window; Done saves it
    fields = window.get_by_role("textbox", name="Fields", exact=True)
    fields.fill("priority = high\nscore = ${var.points}")
    window.get_by_role("button", name="Done").click()
    expect(window).to_be_hidden()
    _config(api, definition, "set", fields="priority = high\nscore = ${var.points}")
    expect(card.locator(".ge-node__kind")).to_have_text("priority, score")
    card.dblclick(position={"x": 30, "y": 5})
    window.get_by_role("tab", name="Settings").click()
    window.get_by_role("tabpanel").get_by_label("Value types").select_option("detect")
    window.get_by_role("button", name="Done").click()
    expect(window).to_be_hidden()
    _config(api, definition, "set", value_types="detect")
    card.dblclick(position={"x": 30, "y": 5})
    fields.fill("Bad = 1")
    window.get_by_role("button", name="Done").click()
    expect(
        window.locator(".field__error").filter(has_text="is not a variable name")
    ).to_be_visible()
    _config(
        api, definition, "set", fields="priority = high\nscore = ${var.points}"
    )  # refused: kept


def test_a_switch_case_gets_an_operator_and_its_port_follows_it(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition = _open_action(page, base_url, api)
    card = _add(page, "switch")
    inspector = _select(page, "switch")
    expect(card.locator('[data-port="case_1"]')).to_be_hidden()  # unused: no output
    inspector.get_by_label("Value", exact=True).fill("${var.score}")
    inspector.get_by_label("Value", exact=True).press("Enter")
    case_1 = inspector.locator('details[data-group="Case 1"]')
    case_1.get_by_label("Operator").select_option("is empty")
    _config(api, definition, "switch", case_operator_1="is empty")
    expect(card.locator('[data-port="case_1"]')).to_have_count(
        1
    )  # needs no value: the output is there
    case_1.get_by_label("Operator").select_option("greater than")
    case_1.get_by_label("Compare with").fill("10")
    case_1.get_by_label("Compare with").press("Enter")
    _config(api, definition, "switch", case_operator_1="greater than", case_1="10")
    expect(card.locator('[data-port="case_1"]')).to_have_attribute(
        "data-label", "> 10"
    )  # labelled with the rule


def test_run_limits_are_shown_changed_and_refused_outside_their_bounds(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    api.put("/api/settings/run-limits", json={"max_steps": 1000, "time_limit_minutes": 0})
    page.goto(f"{base_url}/settings/personal#execution")  # the tab is in the address
    panel = page.locator("#st-panel-execution")
    expect(panel).to_be_visible()
    expect(page.get_by_role("tab", name="Execution")).to_have_attribute("aria-selected", "true")
    expect(page.locator('.nav-link[aria-current="page"]')).to_have_text("Personal")
    steps = panel.get_by_label("Steps per execution")
    minutes = panel.get_by_label("Time limit per execution")
    save = panel.locator("[data-submit]")
    expect(steps).to_have_value("1000")
    expect(minutes).to_have_value("0")
    expect(
        panel.locator("[data-concurrent]")
    ).not_to_be_empty()  # the operator's setting, read-only
    expect(panel).to_contain_text("OPENARTIFACT_MAX_CONCURRENT_RUNS")
    expect(save).to_be_disabled()  # nothing changed yet
    steps.fill("250")
    minutes.fill("15")
    save.click()
    expect(panel.locator("[data-limits-status]")).to_contain_text("Saved")
    limits: dict[str, Any] = api.get("/api/settings/run-limits").json()
    assert (limits["max_steps"], limits["time_limit_minutes"]) == (250, 15)
    steps.fill("5")
    save.click()
    # this form's own error line: the page has the form view's line and the hidden confirm window has one too
    expect(panel.locator("[data-limits-error]")).to_be_visible()
    eventually(lambda: api.get("/api/settings/run-limits").json()["max_steps"], 250)
    api.put("/api/settings/run-limits", json={"max_steps": 1000, "time_limit_minutes": 0})


def test_the_old_run_limits_address_lands_on_the_execution_tab(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    api.put("/api/settings/run-limits", json={"max_steps": 1000, "time_limit_minutes": 0})
    page.goto(f"{base_url}/settings/run-limits")
    assert page.url.endswith("/settings/personal#execution")
    expect(page.locator("#st-panel-execution")).to_be_visible()
    expect(page.get_by_label("Steps per execution")).to_have_value("1000")
    # the sub-menu of Settings no longer lists the page
    expect(page.locator('a[href="/settings/run-limits"]')).to_have_count(0)
    expect(page.locator(".nav-link", has_text="Run limits")).to_have_count(0)
