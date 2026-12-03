"""In the browser: the life of a conversation in the assistant panel and its history (card 274, ADR-125 addendum).

The assistant answers from the FAKE model server of the tests, so every answer is deterministic ("Answer to: <message>"). A reload and a hard
reload continue the conversation of the tab (its id is in ``sessionStorage``), a second browser context is a new tab session and begins a new
one whose predecessor is in the history, an old conversation opens with its messages, a finished one can be deleted (a running one has no
button), a stored id that is gone begins a new conversation without a word, and the list pages by 20.
"""

from __future__ import annotations

import re
import time

import httpx
from playwright.sync_api import Page, expect

from tests.agent_support import TOKEN, FakeLlm, completion
from tests.e2e.test_agents import agents_url, api, llm, signed_in
from tests.e2e.test_assistant_chat import (
    INPUT,
    LOG,
    PANEL,
    SLOW,
    _configure,
    _open,
    _say,
    panel,
)

__all__ = ["agents_url", "api", "llm", "panel", "signed_in"]

SESSIONS = "/api/assistant/sessions"
KEY = "oa.assistant.session"
ROWS = ".assistant-history__item"


def _history(page: Page) -> None:
    page.get_by_role("button", name="History").click()
    expect(page.locator(".assistant-history")).to_be_visible()


def _stored(page: Page) -> str | None:
    return page.evaluate(f"sessionStorage.getItem('{KEY}')")  # type: ignore[no-any-return]


def _run(page: Page, base: str, text: str) -> str:
    """A finished conversation made through the app's own route (one at a time: wait until it has ended)."""
    started = page.request.post(f"{base}{SESSIONS}", data={"message": text})
    assert started.status == 201, started.text()
    session_id: str = started.json()["id"]
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if page.request.get(f"{base}{SESSIONS}/{session_id}").json()["status"] != "running":
            return session_id
        time.sleep(0.05)
    raise AssertionError(f"the conversation {text!r} did not end")


def _sign_in_elsewhere(page: Page, base: str) -> Page:
    """A second browser context: its own cookies and its own sessionStorage, as a second browser (a new tab session) has."""
    other = page.context.browser.new_context()  # type: ignore[union-attr]
    second = other.new_page()
    second.goto(f"{base}/login")
    second.fill("#token", TOKEN)
    second.click("button[type=submit]")
    expect(second.locator(".lane")).to_have_count(3)
    return second


def test_reload_and_hard_reload_continue_the_conversation(
    panel: Page, api: httpx.Client, llm: FakeLlm, agents_url: str
) -> None:
    _configure(api, llm, ["list_pipelines"])
    llm.script[:] = []
    page = panel
    _open(page)
    _say(page, "Remember me")
    log = page.locator(LOG)
    expect(log.locator(".assistant-msg--assistant")).to_contain_text(
        "Answer to: Remember me", timeout=SLOW
    )
    first = _stored(page)
    assert first
    page.reload()  # F5
    expect(log.locator(".assistant-msg--user")).to_have_text("Remember me", timeout=SLOW)
    assert _stored(page) == first
    # Ctrl+Shift+R: a reload that ignores the cache; the browser session (and so sessionStorage) goes on
    page.context.new_cdp_session(page).send("Page.reload", {"ignoreCache": True})
    expect(page.locator(f"{PANEL}[data-ready][data-chat=ready]")).to_be_attached()
    expect(log.locator(".assistant-msg--user")).to_have_text("Remember me", timeout=SLOW)
    assert _stored(page) == first
    # the next message continues the same conversation: no second one is made
    _say(page, "And again")
    expect(log.locator(".assistant-msg--assistant")).to_have_count(2, timeout=SLOW)
    assert _stored(page) == first
    assert len(page.request.get(f"{agents_url}{SESSIONS}").json()) == 1


def test_a_new_browser_session_begins_a_new_conversation_and_the_old_one_is_in_its_history(
    panel: Page, api: httpx.Client, llm: FakeLlm, agents_url: str
) -> None:
    _configure(api, llm, ["list_pipelines"])
    llm.script[:] = []
    page = panel
    _open(page)
    _say(page, "First tab question")
    expect(page.locator(LOG).locator(".assistant-msg--assistant")).to_have_count(1, timeout=SLOW)
    first = _stored(page)
    second = _sign_in_elsewhere(page, agents_url)
    try:
        _open(second)
        assert _stored(second) is None  # a new tab session starts empty
        expect(second.locator(LOG).locator("li")).to_have_count(0)
        _history(second)
        row = second.locator(ROWS)
        expect(row).to_have_count(1)
        expect(row.locator(".assistant-history__title")).to_have_text("First tab question")
        expect(row.locator(".assistant-history__status")).to_have_text("Done")
        # the server's zone-less UTC time is read as UTC: a conversation of a moment ago is "just now" (or minutes), never hours
        expect(row.locator("time")).to_contain_text(re.compile(r"just now|\d+ minutes? ago"))
        expect(row).not_to_have_attribute(
            "data-current", "true"
        )  # it is not this tab's conversation
        row.locator(".assistant-history__open").click()
        # opening shows the messages and takes the id into this tab; the chat is back in front
        expect(second.locator(".assistant-history")).to_be_hidden()
        expect(second.locator(LOG).locator(".assistant-msg--user")).to_have_text(
            "First tab question", timeout=SLOW
        )
        expect(second.locator(LOG).locator(".assistant-msg--assistant")).to_contain_text(
            "Answer to: First tab question"
        )
        assert _stored(second) == first
        expect(second.locator(INPUT)).to_be_focused()
        _history(second)
        expect(second.locator(ROWS)).to_have_attribute("data-current", "true")
        expect(second.locator(ROWS).get_by_text("Open", exact=True)).to_be_visible()
        # the first tab still has its own
        assert _stored(page) == first
    finally:
        second.context.close()


def test_a_finished_conversation_is_deleted_after_a_second_step_and_a_running_one_has_no_button(
    panel: Page, api: httpx.Client, llm: FakeLlm, agents_url: str
) -> None:
    _configure(api, llm, ["list_pipelines"])
    llm.script[:] = []
    page = panel
    _open(page)
    _say(page, "Keep me")
    expect(page.locator(LOG).locator(".assistant-msg--assistant")).to_have_count(1, timeout=SLOW)
    kept = _stored(page)
    gone = _run(page, agents_url, "Delete me")
    _history(page)
    rows = page.locator(ROWS)
    expect(rows).to_have_count(2)
    target = page.locator(f"{ROWS}[data-id='{gone}']")
    target.get_by_role("button", name="Delete conversation: Delete me").click()
    # the second step: Delete or Cancel; Cancel keeps it
    target.get_by_role("button", name="Cancel").click()
    expect(rows).to_have_count(2)
    target.get_by_role("button", name="Delete conversation: Delete me").click()
    page.keyboard.press("Escape")  # drops the question first: the list stays, the panel stays
    expect(target.get_by_role("button", name="Cancel")).to_have_count(0)
    expect(page.locator(".assistant-history")).to_be_visible()
    target.get_by_role("button", name="Delete conversation: Delete me").click()
    target.get_by_role("button", name="Confirm deleting: Delete me").click()
    expect(rows).to_have_count(1)
    assert page.request.get(f"{agents_url}{SESSIONS}/{gone}").status == 404
    # the open conversation of the tab: deleting it empties the chat and the tab's id
    current = page.locator(f"{ROWS}[data-id='{kept}']")
    expect(current).to_have_attribute("data-current", "true")
    current.get_by_role("button", name="Delete conversation: Keep me").click()
    current.get_by_role("button", name="Confirm deleting: Keep me").click()
    expect(rows).to_have_count(0)
    expect(page.locator(".assistant-history__empty")).to_have_text("No conversations yet.")
    assert _stored(page) is None
    page.get_by_role("button", name="History").click()  # back to the chat
    expect(page.locator(LOG).locator("li")).to_have_count(0)
    assert page.request.get(f"{agents_url}{SESSIONS}").json() == []

    # a run in another tab session: the history shows it as running, with no delete, and the mark follows when it ends
    llm.script[:] = [(200, completion("slow"), None, 12)]
    running = page.request.post(f"{agents_url}{SESSIONS}", data={"message": "Long one"})
    assert running.status == 201
    running_id = running.json()["id"]
    _history(page)
    mine = page.locator(f"{ROWS}[data-id='{running_id}']")
    expect(mine).to_have_attribute("data-status", "running", timeout=SLOW)
    expect(mine.locator(".assistant-history__status")).to_have_text("Running")
    expect(mine.locator("[data-history-delete]")).to_have_count(0)
    page.request.post(f"{agents_url}{SESSIONS}/{running_id}/stop")
    expect(mine).to_have_attribute(
        "data-status", "stopped", timeout=SLOW
    )  # the list reads again while something runs
    expect(mine.locator("[data-history-delete]")).to_have_count(1)


def test_a_stored_id_of_a_deleted_conversation_begins_a_new_one_without_a_word(
    panel: Page, api: httpx.Client, llm: FakeLlm, agents_url: str
) -> None:
    _configure(api, llm, ["list_pipelines"])
    llm.script[:] = []
    page = panel
    gone = _run(page, agents_url, "Soon gone")
    assert page.request.delete(f"{agents_url}{SESSIONS}/{gone}").status == 204
    page.evaluate(f"sessionStorage.setItem('{KEY}', '{gone}')")
    _open(page)
    expect(page.locator(INPUT)).to_be_visible()
    expect(page.locator(LOG).locator("li")).to_have_count(0)
    expect(page.locator(".assistant-chat__note")).to_be_hidden()
    page.wait_for_function(f"() => sessionStorage.getItem('{KEY}') === null")
    _say(page, "A fresh start")  # and the tab goes on with a new conversation
    expect(page.locator(LOG).locator(".assistant-msg--assistant")).to_have_count(1, timeout=SLOW)
    assert _stored(page) not in (None, gone)


def test_the_empty_history_says_so_and_escape_goes_back_to_the_chat_before_it_closes_the_panel(
    panel: Page, api: httpx.Client, llm: FakeLlm
) -> None:
    _configure(api, llm, ["list_pipelines"])
    page = panel
    _open(page)
    _history(page)
    expect(page.locator(".assistant-history__empty")).to_have_text("No conversations yet.")
    expect(page.locator(ROWS)).to_have_count(0)
    expect(page.get_by_role("button", name="Load more")).to_be_hidden()
    expect(page.locator(INPUT)).to_be_hidden()  # the list is in place of the chat
    expect(page.get_by_role("button", name="History")).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("Escape")
    expect(page.locator(".assistant-history")).to_be_hidden()
    expect(page.locator(PANEL)).to_be_visible()  # the first Escape went back to the chat
    expect(page.locator(INPUT)).to_be_visible()
    expect(page.get_by_role("button", name="History")).to_have_attribute("aria-pressed", "false")
    page.keyboard.press("Escape")
    expect(page.locator(PANEL)).to_be_hidden()  # the second closes the panel


def test_the_header_buttons_keep_their_order_and_names(
    panel: Page, api: httpx.Client, llm: FakeLlm
) -> None:
    _configure(api, llm, ["list_pipelines"])
    llm.script[:] = []
    page = panel
    _open(page)
    _say(page, "Name the buttons")
    expect(page.locator(LOG).locator(".assistant-msg--assistant")).to_have_count(1, timeout=SLOW)
    names = page.locator(".assistant-panel__tools button").evaluate_all(
        "els => els.filter(e => !e.hidden).map(e => e.getAttribute('aria-label'))"
    )
    assert names == [
        "History",
        "New conversation",
        "Undock",
        "Close assistant",
    ]  # card 277 adds Undock before Close
    # the history does not disable "New conversation": it shows the chat and clears it
    _history(page)
    page.get_by_role("button", name="New conversation").click()
    expect(page.locator(".assistant-history")).to_be_hidden()
    expect(page.locator(LOG).locator("li")).to_have_count(0)
    expect(page.locator(INPUT)).to_be_focused()


def test_the_list_pages_by_twenty_and_load_more_adds_the_rest(
    panel: Page, api: httpx.Client, llm: FakeLlm, agents_url: str
) -> None:
    _configure(api, llm, ["list_pipelines"])
    llm.script[:] = []
    page = panel
    ids = [_run(page, agents_url, f"Question {n:02d}") for n in range(23)]
    _open(page)
    _history(page)
    rows = page.locator(ROWS)
    expect(rows).to_have_count(20)
    more = page.get_by_role("button", name="Load more")
    expect(more).to_be_visible()
    expect(rows.first.locator(".assistant-history__title")).to_have_text(
        "Question 22"
    )  # newest first
    more.click()
    expect(rows).to_have_count(23)
    expect(more).to_be_hidden()  # a short page is the end
    expect(rows.last.locator(".assistant-history__title")).to_have_text("Question 00")
    titles = rows.locator(".assistant-history__title").all_text_contents()
    assert len(set(titles)) == 23  # nothing twice
    assert len(ids) == 23  # made through the app's own route


def test_the_delete_icon_of_a_conversation_turns_red_on_hover_like_every_delete_icon(
    panel: Page, api: httpx.Client, llm: FakeLlm, agents_url: str
) -> None:
    """The catalog rule (docs/guides/ui-catalog.md): an icon that deletes carries `is-danger` and turns red on hover and focus, not the accent colour."""
    _configure(api, llm, ["list_pipelines"])
    llm.script[:] = []
    page = panel
    _open(page)
    gone = _run(page, agents_url, "Delete me")
    _history(page)
    button = page.locator(f"{ROWS}[data-id='{gone}']").locator("[data-history-delete]")
    expect(button).to_have_class(re.compile(r"\bis-danger\b"))
    button.hover()
    danger = page.evaluate(
        "getComputedStyle(document.documentElement).getPropertyValue('--color-danger').trim()"
    )
    probe = page.evaluate(
        "(c) => { const e = document.createElement('i'); e.style.color = c; document.body.append(e);"
        " const v = getComputedStyle(e).color; e.remove(); return v; }",
        danger,
    )
    expect(button).to_have_css("border-color", probe)  # waits for the colour transition to end
