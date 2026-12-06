"""Why a run failed, on the execution page: the text of the error is at the node that failed (up to 100 characters directly, a longer one behind the
link "Show error" that opens the whole text in the reader window), and the top of the page says that the run failed and why. The rules of the text are
in tests/js/failure-model.test.mjs."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import Locator, Page, expect

from tests.e2e.helpers import execution_of, flow_url, run_started
from tests.helpers import build_definition, build_pipeline, connect, kind_of, link, node

SHORT = "Field 'n' (number): 'abc' is not a number"
LONG_NAME = "a_variable_with_a_name_that_is_rather_long_" + "x" * 20
LONG = f"Field 'a': ${{var.{LONG_NAME}}}: variable '{LONG_NAME}' is not set"


def _failing_run(api: httpx.Client, fields: str) -> dict[str, Any]:
    """A pipeline with one action: an Edit Fields node that passes, then one whose ``fields`` cannot be worked out (so the run ends failed)."""
    definition = build_definition(api, "Prepare", output=None, fail_enabled=True)
    trigger, output = kind_of(api, definition, "trigger"), kind_of(api, definition, "output")
    first = node(api, definition, "set", name="Say hello", config={"fields": "greeting = hello"})
    second = node(api, definition, "set", name="Break", config={"fields": fields})
    connect(api, definition, trigger, "out", first, "in")
    connect(api, definition, first, "pass", second, "in")
    connect(api, definition, second, "pass", output, "pass")
    connect(api, definition, second, "fail", output, "fail")
    pipeline = build_pipeline(api, stages=1, name="Broken flow", stage_name="Check")
    link(api, pipeline, pipeline["stages"][0][1], definition)
    return pipeline


def _open(page: Page, base_url: str, api: httpx.Client, fields: str) -> dict[str, Any]:
    task: dict[str, Any] = api.post("/api/tasks", json={"title": "Item"}).json()
    run_started(api, task, _failing_run(api, fields))
    page.goto(flow_url(base_url, task, execution_of(api, task)))
    expect(page.locator(".ge-node").first).to_be_visible()
    return task


def _enter_the_action(page: Page) -> None:
    page.locator(".ge-node--action").click()
    expect(page.locator("[data-crumbs] li")).to_have_count(2)


def _node_named(page: Page, name: str) -> Locator:
    return page.locator(f'.ge-node[aria-label*="{name}"]')


def test_a_short_error_is_shown_whole_at_the_node_that_failed_and_nowhere_else(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _open(page, base_url, api, "n: number = abc")
    # the pipeline: the action says what failed inside it, the other nodes say nothing
    expect(page.locator(".ef-error")).to_have_count(1)
    expect(page.locator(".ge-node--action .ef-error")).to_have_text(SHORT)
    expect(page.locator(".ef-error__link")).to_have_count(0)
    _enter_the_action(page)
    expect(page.locator(".ef-error")).to_have_count(1)  # the node that passed shows nothing
    expect(_node_named(page, "Break").locator(".ef-error")).to_have_text(SHORT)
    expect(_node_named(page, "Say hello").locator(".ef-error")).to_have_count(0)


def test_the_top_of_the_page_says_that_the_run_failed_and_why(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _open(page, base_url, api, "n: number = abc")
    bar = page.locator("[data-run-failure] [data-alert]")
    expect(bar).to_be_visible()
    expect(bar).to_contain_text("The run failed:")
    expect(bar).to_contain_text(SHORT)
    expect(bar.get_by_role("button")).to_be_hidden()  # a short text needs no link


def test_a_long_error_is_a_short_line_with_a_link_that_opens_the_whole_text(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _open(page, base_url, api, f"a = ${{var.{LONG_NAME}}}")
    _enter_the_action(page)
    failing = _node_named(page, "Break")
    expect(failing.locator(".ef-error__text")).to_have_text("This step failed.")
    link_ = failing.get_by_role("button", name="Show error")
    expect(link_).to_be_visible()
    expect(page.locator("#reader-modal")).not_to_be_visible()
    link_.click()
    reader = page.locator("#reader-modal")
    expect(reader).to_be_visible()
    expect(reader.locator(".modal__title")).to_have_text("Error of Break")
    expect(reader.locator("[data-reader-body]")).to_contain_text(LONG)
    expect(reader.get_by_role("button", name="Copy")).to_be_visible()
    page.keyboard.press("Escape")
    expect(reader).not_to_be_visible()
    expect(failing).to_be_focused()  # the focus is back at the node


def test_the_link_works_with_the_keyboard_alone(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _open(page, base_url, api, f"a = ${{var.{LONG_NAME}}}")
    _enter_the_action(page)
    failing = _node_named(page, "Break")
    failing.focus()
    page.keyboard.press("Tab")
    link_ = failing.get_by_role("button", name="Show error")
    expect(link_).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.locator("#reader-modal")).to_be_visible()
    expect(page.locator("#reader-modal [data-reader-body]")).to_contain_text(LONG)
    page.keyboard.press("Escape")
    expect(page.locator("#reader-modal")).not_to_be_visible()
    expect(failing).to_be_focused()
    expect(page.locator(".ge-node--action")).to_have_count(
        0
    )  # Enter on the link did not leave the action


def test_a_long_error_at_the_top_has_the_same_link_and_the_same_window(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _open(page, base_url, api, f"a = ${{var.{LONG_NAME}}}")
    bar = page.locator("[data-run-failure] [data-alert]")
    expect(bar).to_contain_text("The run failed.")
    button = bar.get_by_role("button", name="Show error")
    button.click()
    reader = page.locator("#reader-modal")
    expect(reader.locator(".modal__title")).to_have_text("Why the run failed")
    expect(reader.locator("[data-reader-body]")).to_contain_text(LONG)
    page.keyboard.press("Escape")
    expect(reader).not_to_be_visible()
    expect(button).to_be_focused()
