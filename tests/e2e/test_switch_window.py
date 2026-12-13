"""The Rules of a Switch node (ADR-167): a list of rules with the name of an output each, the fallback and the case switch, in the first register of the
node window, opened by a double click."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import Locator, Page, expect

from tests.e2e.helpers import eventually, pick_node
from tests.helpers import (
    build_definition,
    connect,
    graph_url,
    kind_of,
    node,
    switch_config,
    switch_rule,
)

DIALOG = "#node-window"
TIER = "${var.tier}"


def _open_action(page: Page, base_url: str, api: httpx.Client) -> dict[str, Any]:
    definition: dict[str, Any] = api.post("/api/actions", json={"name": "Triage"}).json()
    page.goto(f"{base_url}/actions/{definition['slug']}")
    expect(page.locator(".ge-node--output")).to_be_visible()
    return definition


def _new_switch(
    page: Page, base_url: str, api: httpx.Client
) -> tuple[dict[str, Any], Locator, Locator]:
    """An action with a new Switch on its canvas and its window open."""
    definition = _open_action(page, base_url, api)
    page.click("[data-add-menu]")
    pick_node(page, "switch")
    card = page.locator(".ge-node--switch")
    expect(card).to_have_count(1)
    card.dblclick(position={"x": 30, "y": 5})
    window = page.locator(DIALOG)
    expect(window).to_be_visible()
    return definition, card, window


def _stored_switch(definition: dict[str, Any], api: httpx.Client) -> dict[str, Any]:
    switch: dict[str, Any] = kind_of(api, definition, "switch")
    return switch


def _config(api: httpx.Client, definition: dict[str, Any]) -> dict[str, Any]:
    config: dict[str, Any] = _stored_switch(definition, api)["config"] or {}
    return config


def _rules(window: Locator) -> Locator:
    return window.locator("[data-switch-rule]")


def _fill_rule(rule: Locator, name: str, left: str, right: str) -> None:
    rule.locator("[data-switch-name]").fill(name)
    row = rule.locator(".rb-row--expression").first
    row.get_by_label("Value", exact=True).fill(left)
    row.get_by_label("Compare with", exact=True).fill(right)


def _stored(api: httpx.Client, definition: dict[str, Any]) -> list[tuple[str, str]]:
    """The names and the compared texts of the stored rules, in order."""
    return [
        (rule["name"], rule["conditions"]["items"][0]["right"])
        for rule in _config(api, definition)["rules"]
    ]


def _edges(api: httpx.Client, definition: dict[str, Any]) -> list[tuple[str, str]]:
    edges = api.get(graph_url(definition)).json()["edges"]
    return sorted((e["source_port"], e["target_port"]) for e in edges)


def test_a_new_switch_opens_a_window_with_one_rule_and_the_fallback_none(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _, card, window = _new_switch(page, base_url, api)
    expect(page.locator(".ge-inspector")).not_to_be_visible()
    expect(window.locator(".modal__title")).to_contain_text("Switch")
    expect(window.get_by_role("tab", name="Rules")).to_have_attribute("aria-selected", "true")
    expect(_rules(window)).to_have_count(1)
    expect(window.locator("[data-switch-fallback]")).to_have_value("none")
    expect(window.locator(".cd-side")).to_contain_text("Rules: 1 of 20")
    expect(window.locator("[data-switch-remove]")).to_be_disabled()  # a Switch needs one rule
    page.keyboard.press("Escape")
    expect(window).not_to_be_visible()
    expect(card.locator(".ge-node__kind")).to_have_text("1 rule")
    expect(card.locator(".ge-port:not([hidden])[data-direction=output]")).to_have_count(1)


def test_three_named_rules_and_else_are_saved_with_done_and_shown_on_the_card(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, card, window = _new_switch(page, base_url, api)
    _fill_rule(_rules(window).nth(0), "Gold", TIER, "gold")
    for place, (name, right) in enumerate((("Silver", "silver"), ("Bronze", "bronze")), start=1):
        window.get_by_role("button", name="Add rule").click()
        _fill_rule(_rules(window).nth(place), name, TIER, right)
    expect(window.locator(".cd-side")).to_contain_text("Rules: 3 of 20")
    window.locator("[data-switch-fallback]").select_option("else")
    window.locator("[data-switch-else-name]").fill("Rest")
    window.get_by_role("button", name="Done").click()
    expect(window).not_to_be_visible()
    eventually(
        lambda: _stored(api, definition),
        [("Gold", "gold"), ("Silver", "silver"), ("Bronze", "bronze")],
    )
    config = _config(api, definition)
    assert [rule["id"] for rule in config["rules"]] == ["r1", "r2", "r3"]
    assert (config["fallback"], config["fallback_name"]) == ("else", "Rest")
    expect(card.locator(".ge-node__kind")).to_have_text("3 rules · Rest")
    expect(card.locator(".ge-port--case_1")).to_have_attribute("data-label", "Gold")
    expect(card.locator(".ge-port--case_3")).to_have_attribute("data-label", "Bronze")
    expect(card.locator(".ge-port--case_4")).to_be_hidden()
    expect(card.locator(".ge-port--else")).to_have_attribute("data-label", "Rest")
    card.dblclick(position={"x": 30, "y": 5})  # the window shows what is stored
    expect(_rules(window).nth(1).locator("[data-switch-name]")).to_have_value("Silver")
    expect(window.locator("[data-switch-fallback]")).to_have_value("else")
    expect(window.locator("[data-switch-else-name]")).to_have_value("Rest")


def test_cancel_leaves_the_rules_as_they_were(page: Page, base_url: str, api: httpx.Client) -> None:
    definition, card, window = _new_switch(page, base_url, api)
    _fill_rule(_rules(window).nth(0), "Gold", TIER, "gold")
    window.get_by_role("button", name="Add rule").click()
    window.get_by_role("button", name="Cancel").click()
    expect(window).not_to_be_visible()
    assert len(_config(api, definition).get("rules", [None])) == 1
    expect(card.locator(".ge-node__kind")).to_have_text("1 rule")


def test_moving_a_rule_takes_its_connection_with_it_and_removing_one_drops_it(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition = build_definition(api, "Routing", output=None)
    output = kind_of(api, definition, "output")
    node(
        api,
        definition,
        "switch",
        name="Route",
        config=switch_config(
            switch_rule("Gold", TIER, right="gold"),
            switch_rule("Silver", TIER, right="silver"),
            switch_rule("Bronze", TIER, right="bronze"),
        ),
        x=300,
        y=200,
    )
    switch = kind_of(api, definition, "switch")
    connect(api, definition, switch, "case_2", output, "pass")
    page.goto(f"{base_url}/actions/{definition['slug']}")
    card = page.locator(".ge-node--switch")
    card.dblclick(position={"x": 30, "y": 5})
    window = page.locator(DIALOG)
    expect(window).to_be_visible()
    _rules(window).nth(1).get_by_role("button", name="Move Rule 2 up").click()
    expect(_rules(window).nth(0).locator("[data-switch-name]")).to_have_value("Silver")
    window.get_by_role("button", name="Done").click()
    expect(window).not_to_be_visible()
    eventually(
        lambda: [rule["name"] for rule in _config(api, definition)["rules"]],
        ["Silver", "Gold", "Bronze"],
    )
    eventually(
        lambda: _edges(api, definition), [("case_1", "pass")]
    )  # Silver is the first rule now
    card.dblclick(position={"x": 30, "y": 5})
    _rules(window).nth(0).get_by_role("button", name="Remove rule 1").click()
    expect(_rules(window)).to_have_count(2)
    window.get_by_role("button", name="Done").click()
    expect(window).not_to_be_visible()
    eventually(
        lambda: [rule["name"] for rule in _config(api, definition)["rules"]], ["Gold", "Bronze"]
    )
    eventually(
        lambda: _edges(api, definition), []
    )  # the output of the removed rule is gone with its connection
    expect(card.locator(".ge-port--case_3")).to_be_hidden()


def test_the_fallback_may_be_the_output_of_a_rule(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, card, window = _new_switch(page, base_url, api)
    _fill_rule(_rules(window).nth(0), "Gold", TIER, "gold")
    window.get_by_role("button", name="Add rule").click()
    _fill_rule(_rules(window).nth(1), "Silver", TIER, "silver")
    window.locator("[data-switch-fallback]").select_option("rule")
    expect(window.locator("[data-switch-else-name]")).to_be_hidden()
    window.locator("[data-switch-fallback-rule]").select_option(label="Rule 2: Silver")
    window.get_by_role("button", name="Done").click()
    expect(window).not_to_be_visible()
    eventually(
        lambda: (_config(api, definition)["fallback"], _config(api, definition)["fallback_rule"]),
        ("rule", "r2"),
    )
    expect(card.locator(".ge-node__kind")).to_have_text("2 rules · same as a rule")
    expect(card.locator(".ge-port--else")).to_be_hidden()  # no output of its own


def test_a_refusal_of_the_server_stays_in_the_window_and_is_shown_on_the_rule_it_names(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition, _, window = _new_switch(page, base_url, api)
    _fill_rule(_rules(window).nth(0), "Gold", TIER, "gold")
    window.get_by_role("button", name="Add rule").click()
    _fill_rule(_rules(window).nth(1), "Silver", TIER, "x" * 501)
    window.get_by_role("button", name="Done").click()
    expect(window).to_be_visible()
    problem = _rules(window).nth(1).locator(".rb-problem")
    expect(problem).to_contain_text("longer than 500")
    expect(_rules(window).nth(1).locator(".rb-row--expression").first).to_have_attribute(
        "data-problem", "error"
    )
    expect(_rules(window).nth(0).locator(".rb-row--expression").first).not_to_have_attribute(
        "data-problem", "error"
    )
    assert len(_config(api, definition).get("rules", [None])) == 1, "nothing was stored"
    _rules(window).nth(1).get_by_label("Compare with", exact=True).fill("fine")
    window.get_by_role("button", name="Done").click()
    expect(window).not_to_be_visible()
    eventually(lambda: _stored(api, definition), [("Gold", "gold"), ("Silver", "fine")])


def test_the_value_of_a_rule_offers_references_and_the_error_kinds(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _, _, window = _new_switch(page, base_url, api)
    left = _rules(window).nth(0).get_by_label("Value", exact=True)
    left.click()
    left.press_sequentially("${")
    expect(page.get_by_role("listbox", name="References")).to_be_visible()
    left.press("Escape")
    left.fill("${(Ask).error_kind}")
    right = _rules(window).nth(0).get_by_label("Compare with", exact=True)
    right.focus()
    expect(right).to_have_attribute("list", "error-kinds-list")
