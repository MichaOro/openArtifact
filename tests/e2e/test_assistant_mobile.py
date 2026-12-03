"""In the browser: the assistant panel on a smartphone (card 276, ADR-125 addendum).

At 390 x 844 with touch the panel is the whole screen above the navigation, the page behind does not scroll, the close control is a
44 px touch target, the input stays inside the visible area when the on-screen keyboard shrinks it (a reduced ``visualViewport`` is
simulated: a test browser has no keyboard), a long answer with a code block and a long word does not widen the conversation, and
resizing across the 640 px line keeps the conversation and restores the 28rem overlay. German texts do not overflow.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from playwright.sync_api import FloatRect, Page, ViewportSize, expect

from tests.agent_support import FakeLlm, completion
from tests.e2e.test_agents import _provider, agents_url, api, llm, signed_in
from tests.helpers import build_pipeline, graph_url
from tests.test_assistant_session import tool_call

__all__ = ["agents_url", "api", "llm", "signed_in"]

ENTRY = "[data-panel-toggle='assistant']"
PANEL = "#assistant-panel"
INPUT = "[data-assistant-footer] textarea"
BODY = "[data-assistant-body]"
LOG = f"{BODY} [role=log]"
SLOW = 20_000
SETTING = "/api/settings/assistant"
UNSET: dict[str, Any] = {
    "provider_id": None,
    "model": None,
    "enabled_tools": [],
    "allow_writes": False,
    "max_iterations": 100,
    "token_budget": None,
    "total_timeout_seconds": 900,
}
PHONE = ViewportSize(width=390, height=844)
SCREENS = Path(
    os.environ.get("OPENARTIFACT_SCREENS", "")
)  # screenshots go outside the repository, only when asked
LONG_WORD = "Supercalifragilistic" * 8
CODE = (
    "x = 'a very long line of code that must scroll inside its block and never widen the page' * 3"
)


@pytest.fixture
def browser_context_args(browser_context_args: dict[str, Any]) -> dict[str, Any]:
    """A phone: 390 x 844, touch, a mobile browser."""
    return {
        **browser_context_args,
        "viewport": PHONE,
        "has_touch": True,
        "is_mobile": True,
        "color_scheme": "light",
    }


@pytest.fixture
def phone(signed_in: Page, api: httpx.Client, agents_url: str, llm: FakeLlm) -> Iterator[Page]:
    page = signed_in
    provider = _provider(api, llm)
    api.put(
        SETTING,
        json={
            "provider_id": provider["id"],
            "model": "small",
            "enabled_tools": ["list_pipelines", "start_pipeline", "get_artifact"],
            "allow_writes": True,
        },
    ).raise_for_status()
    yield page
    for found in page.request.get(f"{agents_url}/api/assistant/sessions").json():
        if found["status"] == "running":
            page.request.post(f"{agents_url}/api/assistant/sessions/{found['id']}/stop")
        page.request.delete(f"{agents_url}/api/assistant/sessions/{found['id']}")
    api.put(SETTING, json=UNSET).raise_for_status()


def _open(page: Page) -> None:
    expect(page.locator(f"{PANEL}[data-ready]")).to_be_attached()
    page.reload()
    expect(page.locator(f"{PANEL}[data-ready][data-chat=ready]")).to_be_attached()
    if page.locator(PANEL).is_hidden():
        page.locator(ENTRY).tap()
    expect(page.locator(PANEL)).to_be_visible()


def _say(page: Page, text: str) -> None:
    field = page.locator(INPUT)
    field.fill(text)
    field.press("Enter")


def _box(page: Page, selector: str) -> FloatRect:
    box = page.locator(selector).bounding_box()
    assert box is not None, selector
    return box


def _no_overflow(page: Page, selector: str) -> None:
    sizes = page.eval_on_selector(selector, "e => [e.scrollWidth, e.clientWidth]")
    assert sizes[0] <= sizes[1], f"{selector} overflows horizontally: {sizes}"


def _settled(page: Page) -> None:
    """The panel has stopped moving (its place is final)."""
    page.wait_for_function(
        "() => document.querySelector('#assistant-panel').getAnimations().length === 0"
    )


def _shot(page: Page, name: str) -> None:
    if SCREENS.name:
        SCREENS.mkdir(parents=True, exist_ok=True)
        page.wait_for_timeout(
            400
        )  # a change of theme fades: the picture is taken when it has settled
        page.screenshot(path=str(SCREENS / f"{name}.png"))


def test_the_panel_is_the_whole_screen_and_the_close_control_is_a_touch_target(
    phone: Page,
) -> None:
    page = phone
    _open(page)
    box = _box(page, PANEL)
    assert (box["x"], box["y"], box["width"], box["height"]) == (0, 0, 390, 844)
    # it is above the navigation: the point in the middle of the rail belongs to the panel
    assert page.evaluate(
        "() => document.elementFromPoint(20, 400).closest('#assistant-panel') !== null"
    )
    close = page.get_by_role("button", name="Close assistant")
    size = close.bounding_box()
    assert size is not None and size["width"] >= 44 and size["height"] >= 44
    # the page behind does not scroll while it is open, and scrolls again after the close
    assert page.evaluate("getComputedStyle(document.body).overflow") == "hidden"
    assert page.evaluate("getComputedStyle(document.documentElement).overflow") == "hidden"
    assert page.evaluate("document.elementFromPoint(195, 400).closest('.content')") is None
    close.tap()
    expect(page.locator(PANEL)).to_be_hidden()
    assert page.evaluate("getComputedStyle(document.body).overflow") != "hidden"
    expect(page.locator(ENTRY)).to_be_visible()  # the entry is in the rail of the narrow navigation


def test_the_input_stays_inside_the_visible_area_when_the_keyboard_shrinks_it(phone: Page) -> None:
    page = phone
    _open(page)
    # no keyboard: the input is at the bottom of the screen (it shows once the shell has read the options)
    expect(page.locator(INPUT)).to_be_visible()
    assert _box(page, INPUT)["y"] + _box(page, INPUT)["height"] <= 844
    # a keyboard: the visual viewport is 480 px high (a test browser has none, so the viewport reports it)
    page.evaluate(
        """() => {
            Object.defineProperty(window.visualViewport, 'height', { get: () => 480, configurable: true });
            window.visualViewport.dispatchEvent(new Event('resize'));
        }"""
    )
    assert _box(page, PANEL)["height"] == 480
    field = _box(page, INPUT)
    assert field["y"] >= 0 and field["y"] + field["height"] <= 480
    expect(page.locator(INPUT)).to_be_visible()
    assert page.eval_on_selector(INPUT, "e => parseFloat(getComputedStyle(e).fontSize)") >= 16
    # the keyboard goes: the panel is the whole screen again
    page.evaluate(
        """() => {
            delete window.visualViewport.height;
            window.visualViewport.dispatchEvent(new Event('resize'));
        }"""
    )
    assert _box(page, PANEL)["height"] == 844


def test_a_long_answer_does_not_overflow_and_the_conversation_survives_a_resize(
    phone: Page, llm: FakeLlm
) -> None:
    answer = f"A word: {LONG_WORD}\n\n```py\n{CODE}\n```\n\nand a tail."
    llm.script[:] = [(200, tool_call("list_pipelines", {})), (200, completion(answer))]
    page = phone
    _open(page)
    _say(page, f"question {LONG_WORD}")
    body = page.locator(".assistant-msg--assistant .assistant-msg__body")
    expect(body).to_contain_text("and a tail.", timeout=SLOW)
    for selector in (BODY, LOG, ".assistant-msg__body", ".assistant-msg--user"):
        _no_overflow(page, selector)
    pre = page.locator(".assistant-msg__body pre").first
    # the code block scrolls inside itself
    sizes = pre.evaluate("e => [e.scrollWidth, e.clientWidth]")
    assert sizes[0] > sizes[1]
    assert page.evaluate(
        "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
    )
    page.locator(".assistant-tool summary").tap()
    _no_overflow(page, BODY)
    # a tap on Send is not needed: Enter sent it; the text field is empty and 16 px
    expect(page.locator(INPUT)).to_have_value("")
    # across the 640 px line: the desktop overlay (28rem next to the navigation), the same conversation, still open
    page.set_viewport_size(ViewportSize(width=1000, height=800))
    _settled(page)
    box = _box(page, PANEL)
    assert box["width"] == 448 and box["x"] > 0
    expect(page.locator(".assistant-msg--user")).to_contain_text("question")
    expect(body).to_contain_text("and a tail.")
    assert page.evaluate("getComputedStyle(document.body).overflow") != "hidden"
    page.set_viewport_size(PHONE)
    _settled(page)
    box = _box(page, PANEL)
    assert (box["x"], box["width"], box["height"]) == (0, 390, 844)
    expect(body).to_contain_text("and a tail.")
    _shot(page, "phone-conversation-light")
    page.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")
    _shot(page, "phone-conversation-dark")


def test_the_confirmation_block_fits_and_german_texts_do_not_overflow(
    phone: Page, api: httpx.Client, llm: FakeLlm
) -> None:
    flow = build_pipeline(api, stages=1)
    assert api.post(f"{graph_url(flow)}/publish", json={"acknowledge": True}).status_code == 200
    stage, action = flow["stages"][0]
    card = api.post(
        "/api/tasks",
        json={
            "title": "Item 1",
            "status": "backlog",
            "pipeline_id": flow["id"],
            "stage_id": stage["id"],
            "action_id": action["id"],
        },
    ).json()
    page = phone
    page.context.add_cookies([{"name": "oa_lang", "value": "de", "url": page.url}])
    _open(page)
    llm.script[:] = [
        (200, tool_call("start_pipeline", {"artifact": str(card["number"]), "pipeline": "Flow"})),
        (200, completion("Ich brauche Ihre Bestätigung.")),
    ]
    _say(page, "Starte die Pipeline")
    block = page.locator(".assistant-ask").first
    expect(block).to_be_visible(timeout=SLOW)
    expect(block.get_by_role("button", name="Bestätigen")).to_be_visible()
    for selector in (BODY, ".assistant-ask", "[data-assistant-footer]", ".assistant-panel__header"):
        _no_overflow(page, selector)
    for button in block.get_by_role("button").all():
        size = button.bounding_box()
        assert size is not None and size["height"] >= 44
        assert size["x"] >= 0 and size["x"] + size["width"] <= 390
    header = page.locator(".assistant-panel__header")
    assert page.get_by_role("button", name="Assistent schließen").bounding_box()["x"] + 44 <= 390  # type: ignore[index]
    assert header.bounding_box()["width"] == 390  # type: ignore[index]
    _shot(page, "phone-confirmation-light")
    page.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")
    _shot(page, "phone-confirmation-dark")
    page.evaluate("document.documentElement.setAttribute('data-theme', 'light')")
    # the header keeps the new-conversation control reachable beside the close control (touch targets)
    new = page.get_by_role("button", name="Neue Unterhaltung")
    size = new.bounding_box()
    assert size is not None and size["width"] >= 44 and size["height"] >= 44
    new.tap()
    expect(page.locator(".assistant-ask")).to_have_count(0)
