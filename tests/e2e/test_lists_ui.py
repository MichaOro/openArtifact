"""The user interface of lists (card #237, stage B): the three entries of the reference menu for a list, the list in the detail of a step and the
limit *Items per list* on Settings > Personal > Execution."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.e2e.helpers import Board, start, wait_executions
from tests.helpers import build_definition, build_pipeline, connect, kind_of, link, node


def test_the_menu_offers_a_list_as_the_whole_list_the_number_and_the_first_item(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    definition: dict[str, Any] = api.post("/api/actions", json={"name": "Lists"}).json()
    node(api, definition, "split_list", name="Split", x=0, y=200, config={"source": "a\nb"})
    node(api, definition, "http", name="Call", x=0, y=420)
    page.goto(f"{base_url}/actions/{definition['slug']}")
    expect(page.locator(".ge-node--output")).to_be_visible()
    page.click("[data-zoom-fit]")
    page.locator(".ge-node[aria-label^='HTTP request:']").dblclick(position={"x": 30, "y": 5})
    url = page.locator(".ge-inspector").get_by_label("URL")
    url.click()
    url.press_sequentially("https://example.org/${(Split).data.items")
    options = page.get_by_role("listbox", name="References").get_by_role("option")
    expect(options).to_have_count(3)
    expect(options.nth(0)).to_contain_text("(Split).data.items")
    expect(options.nth(0)).to_contain_text("the whole list items")
    expect(options.nth(1)).to_contain_text("(Split).data.items.length")
    expect(options.nth(1)).to_contain_text("number of items of items")
    expect(options.nth(2)).to_contain_text("(Split).data.items.0")
    expect(options.nth(2)).to_contain_text("any other number: .N")
    # Split List only cuts a text that is already in the run: no hint about content from outside
    expect(page.get_by_text("Content from outside")).to_have_count(0)
    options.nth(1).click()
    expect(url).to_have_value("https://example.org/${node:Split.data.items.length}")


def test_a_step_that_left_a_list_shows_it_numbered_and_folded(
    board: Board, api: httpx.Client
) -> None:
    pipeline = build_pipeline(api, stages=1, name="List flow", stage_name="List stage")
    definition = build_definition(api, "Split lines", output=None)
    trigger, output = kind_of(api, definition, "trigger"), kind_of(api, definition, "output")
    split = node(
        api, definition, "split_list", name="Split", config={"source": "alpha\nbeta\ngamma"}
    )
    connect(api, definition, trigger, "out", split, "in")
    connect(api, definition, split, "pass", output, "pass")
    link(api, pipeline, pipeline["stages"][0][1], definition)
    task = board.create("Item")
    start(api, task, pipeline)
    wait_executions(api, task, ["done"])
    dialog = board.open().open_card("Item").open_history()
    dialog.row(1).locator(".history-row__open").click()
    step = dialog.detail.locator('.history-step[data-kind="split_list"]')
    summary = step.locator("[data-step-lists] summary")
    expect(summary).to_have_text("items: 3 items")
    rows = step.locator("[data-step-lists] li")
    expect(rows.first).to_be_hidden()  # folded
    summary.click()
    expect(rows).to_have_text(["alpha", "beta", "gamma"])
    expect(step.locator("[data-step-lists] ol")).to_have_css("list-style-type", "decimal")


def test_the_limit_items_per_list_is_saved_and_refused_outside_one_to_a_thousand(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    api.put("/api/settings/run-limits", json={"list_max_items": 200})
    page.goto(f"{base_url}/settings/personal#execution")
    panel = page.locator("#st-panel-execution")
    expect(panel).to_be_visible()
    items = panel.get_by_label("Items per list")
    save = panel.locator("[data-submit]")
    expect(items).to_have_value("200")
    expect(save).to_be_disabled()
    items.fill("350")
    save.click()
    expect(panel.locator("[data-limits-status]")).to_contain_text("Saved")
    assert api.get("/api/settings/run-limits").json()["list_max_items"] == 350
    for refused in ("0", "1001"):
        items.fill(refused)
        save.click()
        expect(panel.locator("[data-limits-error]")).to_be_visible()
        assert api.get("/api/settings/run-limits").json()["list_max_items"] == 350, refused
    api.put("/api/settings/run-limits", json={"list_max_items": 200})
