"""Settings, Personal: the run limits and the assistant (explicit Save) are not drawn under a person who has typed and not saved yet. What is
read unasked (the re-read after a reconnect of the event stream, the retry of the banner) leaves the typed number and the focus; the answer of a
Save does not take away what was typed in the next field while the save was on its way."""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager

import httpx
import pytest
from playwright.sync_api import Page, Route, expect

RUN_LIMITS = "/api/settings/run-limits"
ASSISTANT = "/api/settings/assistant"
# A reconnect of the event stream is the browser's `open` event on the page's EventSource: the page re-reads what it may have missed.
_SOURCES = """(() => { window.__sources = []; const Source = window.EventSource;
  window.EventSource = class extends Source { constructor(...args) { super(...args); window.__sources.push(this); } }; })();"""

STEPS = 'input[name="max_steps"]'
ITEMS = 'input[name="list_max_items"]'
ITERATIONS = '#st-panel-assistant [data-field="max_iterations"] input'
TIMEOUT = '#st-panel-assistant [data-field="total_timeout_seconds"] input'


@pytest.fixture(autouse=True)
def _clean(api: httpx.Client, page: Page) -> Iterator[None]:
    yield
    page.unroute_all(behavior="wait")
    api.put(RUN_LIMITS, json={"max_steps": 1000, "list_max_items": 100}).raise_for_status()
    api.put(
        ASSISTANT, json={"max_iterations": 100, "token_budget": None, "total_timeout_seconds": 900}
    ).raise_for_status()


def _open(page: Page, base_url: str, tab: str, field: str) -> None:
    page.add_init_script(_SOURCES)
    page.goto(f"{base_url}/settings/personal#{tab}")
    expect(page.locator(field)).to_be_visible()
    page.wait_for_function("() => window.__sources.length > 0")


def _type(page: Page, field: str, text: str) -> None:
    box = page.locator(field)
    box.click()
    box.press("Control+a")
    box.press_sequentially(text)
    expect(box).to_have_value(text)


def _reconnect(page: Page, url: str, more: str = "") -> None:
    """The stream opens again: the panel reads its setting (`url`, and for the assistant its options). The test waits for the answers and
    for the frame after them, in which a panel that draws them has drawn."""
    with (
        page.expect_response(lambda r: r.url.endswith(url) and r.request.method == "GET"),
        page.expect_response(lambda r: r.url.endswith(url + more) and r.request.method == "GET"),
    ):
        page.evaluate("() => window.__sources[0].dispatchEvent(new Event('open'))")
    page.evaluate(
        "() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))"
    )


class _Held:
    """The PUT of a Save, held until the test lets it go; after `release()` every PUT passes."""

    def __init__(self) -> None:
        self.routes: list[Route] = []
        self.holding = True

    def route(self, route: Route) -> None:
        if self.holding and route.request.method == "PUT":
            self.routes.append(route)
        else:
            route.continue_()

    def release(self) -> None:
        self.holding = False
        for route in self.routes:
            route.continue_()
        self.routes.clear()


@contextmanager
def _held_save(page: Page, url: str) -> Iterator[_Held]:
    """Holds the PUT of a Save until `release()`; one still held when the test ends (it failed) is let go."""
    held = _Held()
    page.route(re.compile(rf".*{re.escape(url)}$"), held.route)
    try:
        yield held
    finally:
        held.release()


def test_run_limits_read_after_a_reconnect_keep_the_number_typed_and_not_saved(
    page: Page, base_url: str
) -> None:
    _open(page, base_url, "execution", STEPS)
    _type(page, STEPS, "777")
    _reconnect(page, RUN_LIMITS)
    expect(page.locator(STEPS)).to_have_value("777")
    expect(page.locator(STEPS)).to_be_focused()
    expect(page.locator("[data-run-limits] [data-submit]")).to_be_enabled()


def test_run_limits_save_answered_while_the_next_field_is_typed_keeps_what_is_typed(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _open(page, base_url, "execution", STEPS)
    submit = page.locator("[data-run-limits] [data-submit]")
    status = page.locator("[data-run-limits] [data-limits-status]")
    with _held_save(page, RUN_LIMITS) as held:
        _type(page, STEPS, "777")
        submit.click()
        expect(status).to_have_text("Saving…")
        _type(page, ITEMS, "55")  # the answer is not here yet
        held.release()
        expect(status).to_contain_text("Saved")
    expect(page.locator(STEPS)).to_have_value("777")
    expect(page.locator(ITEMS)).to_have_value("55")
    expect(page.locator(ITEMS)).to_be_focused()
    expect(submit).to_be_enabled()
    submit.click()
    expect(status).to_contain_text("Saved")
    assert api.get(RUN_LIMITS).json()["list_max_items"] == 55


def test_assistant_read_after_a_reconnect_keeps_the_number_typed_and_not_saved(
    page: Page, base_url: str
) -> None:
    _open(page, base_url, "assistant", ITERATIONS)
    _type(page, ITERATIONS, "77")
    _reconnect(page, ASSISTANT, "/options")
    expect(page.locator(ITERATIONS)).to_have_value("77")
    expect(page.locator(ITERATIONS)).to_be_focused()
    expect(page.locator("[data-assistant-save]")).to_be_enabled()


def test_assistant_save_answered_while_the_next_field_is_typed_keeps_what_is_typed(
    page: Page, base_url: str, api: httpx.Client
) -> None:
    _open(page, base_url, "assistant", ITERATIONS)
    status = page.locator("[data-assistant-status]")
    with _held_save(page, ASSISTANT) as held:
        _type(page, ITERATIONS, "77")
        page.locator("[data-assistant-save]").click()
        expect(status).to_have_text("Saving…")
        _type(page, TIMEOUT, "555")  # the answer is not here yet
        held.release()
        expect(status).to_have_text("Not saved")
    expect(page.locator(ITERATIONS)).to_have_value("77")
    expect(page.locator(TIMEOUT)).to_have_value("555")
    expect(page.locator(TIMEOUT)).to_be_focused()
    page.locator("[data-assistant-save]").click()
    expect(status).to_contain_text("Saved")
    assert api.get(ASSISTANT).json()["total_timeout_seconds"] == 555
