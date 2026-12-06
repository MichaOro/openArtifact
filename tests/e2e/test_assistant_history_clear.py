"""In the browser: "Clear history" of the assistant panel's history list.

A trash button right of the heading looks like the trash of the rows, shows its words ("Clear history", red) when the pointer is over it,
and opens the app's own confirmation window with the number of conversations that go. Cancel keeps everything; Confirm removes every
finished conversation (a running one is kept) and the list is empty. The answers come from the fake model server of the tests.
"""

from __future__ import annotations

import re

import httpx
from playwright.sync_api import Page, expect

from tests.agent_support import FakeLlm, completion
from tests.e2e.test_agents import agents_url, api, llm, signed_in
from tests.e2e.test_assistant_chat import SLOW, _configure, _open, panel
from tests.e2e.test_assistant_history import ROWS, SESSIONS, _history, _run

__all__ = ["agents_url", "api", "llm", "panel", "signed_in"]

CLEAR = ".assistant-history [data-assistant-history-clear]"
DIALOG = "#assistant-clear-modal"


def _count(page: Page, base: str) -> int:
    return len(page.request.get(f"{base}{SESSIONS}").json())


def test_the_button_shows_its_words_on_hover_and_cancel_keeps_the_history_while_confirm_empties_it(
    panel: Page, api: httpx.Client, llm: FakeLlm, agents_url: str
) -> None:
    _configure(api, llm, ["list_pipelines"])
    llm.script[:] = []
    page = panel
    _open(page)
    _history(page)
    expect(page.locator(CLEAR)).to_be_hidden()  # an empty history has nothing to clear
    for text in ("First question", "Second question", "Third question"):
        _run(page, agents_url, text)
    page.get_by_role(
        "button", name="History"
    ).click()  # back to the chat and again: the list is read anew
    _history(page)
    expect(page.locator(ROWS)).to_have_count(3)

    button = page.locator(CLEAR)
    label = button.locator(".assistant-history__clear-label")
    expect(button).to_have_class(re.compile(r"\bis-danger\b"))
    expect(button).to_have_class(re.compile(r"\bicon-button\b"))
    expect(button).to_have_accessible_name("Clear history")
    expect(label).to_have_css("opacity", "0")  # at rest only the trash shows
    at_rest = button.bounding_box()
    assert at_rest is not None
    button.hover()
    expect(label).to_have_css("opacity", "1")
    expect(label).to_be_visible()
    expect(label).to_have_text("Clear history")
    danger = page.evaluate(
        "getComputedStyle(document.documentElement).getPropertyValue('--color-danger').trim()"
    )
    probe = page.evaluate(
        "(c) => { const e = document.createElement('i'); e.style.color = c; document.body.append(e);"
        " const v = getComputedStyle(e).color; e.remove(); return v; }",
        danger,
    )
    expect(button).to_have_css("border-color", probe)  # the shared red of every delete icon
    grown = button.bounding_box()
    assert grown is not None
    assert grown["width"] > at_rest["width"] + 40, "the button grew by its words"
    assert abs((grown["x"] + grown["width"]) - (at_rest["x"] + at_rest["width"])) < 1, (
        "and grew to the left: its right edge stays"
    )

    button.click()  # one click opens the question
    dialog = page.locator(DIALOG)
    expect(dialog).to_be_visible()
    expect(dialog.locator(".modal__title")).to_have_text("Clear history?")
    expect(dialog.locator("[data-confirm-message]")).to_have_text(
        "Delete all 3 conversations? This cannot be undone."
    )
    expect(dialog.locator("[data-clear-note]")).to_be_hidden()
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).to_be_hidden()
    expect(page.locator(ROWS)).to_have_count(3)
    assert _count(page, agents_url) == 3, "cancel deleted nothing"

    button.click()
    expect(dialog).to_be_visible()  # the number is read first, then the window opens
    page.keyboard.press("Escape")  # the window closes first, the list and the panel stay
    expect(dialog).to_be_hidden()
    expect(page.locator(".assistant-history")).to_be_visible()
    assert _count(page, agents_url) == 3

    button.click()
    expect(dialog).to_be_visible()
    dialog.get_by_role("button", name="Clear history").click()
    expect(dialog).to_be_hidden()
    expect(page.locator(ROWS)).to_have_count(0)
    expect(page.locator(".assistant-history__empty")).to_have_text("No conversations yet.")
    expect(button).to_be_hidden()
    assert page.request.get(f"{agents_url}{SESSIONS}").json() == []


def test_a_running_conversation_is_named_in_the_window_and_kept(
    panel: Page, api: httpx.Client, llm: FakeLlm, agents_url: str
) -> None:
    _configure(api, llm, ["list_pipelines"])
    llm.script[:] = []
    page = panel
    _open(page)
    _run(page, agents_url, "Done one")
    _run(page, agents_url, "Done two")
    llm.script[:] = [(200, completion("slow"), None, 12)]
    started = page.request.post(f"{agents_url}{SESSIONS}", data={"message": "Long one"})
    assert started.status == 201
    running_id = started.json()["id"]
    _history(page)
    mine = page.locator(f"{ROWS}[data-id='{running_id}']")
    expect(mine).to_have_attribute("data-status", "running", timeout=SLOW)
    expect(page.locator(ROWS)).to_have_count(3)

    button = page.locator(CLEAR)
    button.focus()
    page.keyboard.press("Enter")  # the keyboard opens the question like a click
    dialog = page.locator(DIALOG)
    expect(dialog.locator("[data-confirm-message]")).to_have_text(
        "Delete all 2 conversations? This cannot be undone."
    )
    expect(dialog.locator("[data-clear-note]")).to_have_text("A running conversation is kept.")
    dialog.get_by_role("button", name="Clear history").click()
    expect(dialog).to_be_hidden()
    expect(page.locator(ROWS)).to_have_count(1)
    expect(mine).to_have_attribute("data-status", "running")
    expect(button).to_be_hidden()  # only a running one is left: nothing to clear
    page.request.post(f"{agents_url}{SESSIONS}/{running_id}/stop")
