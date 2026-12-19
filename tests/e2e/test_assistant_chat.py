"""In the browser: the conversation in the assistant panel (card 275, ADR-125 addendum).

The assistant answers from a FAKE model server of the test (``tests/agent_support.py``), so every answer is deterministic and no network is
needed: a question is answered and shown, a tool call is one quiet line, Stop ends a slow run, a second conversation meets "busy", a hostile
answer is text, and a start happens only after the click on Confirm (one execution), never after Decline. Without a provider and model the
input is gone.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from playwright.sync_api import Page, expect

from tests.agent_support import FakeLlm, completion
from tests.e2e.test_agents import _provider, agents_url, api, llm, signed_in
from tests.helpers import build_pipeline, graph_url
from tests.test_assistant_session import tool_call

__all__ = ["agents_url", "api", "llm", "signed_in"]

ENTRY = "[data-panel-toggle='assistant']"
PANEL = "#assistant-panel"
INPUT = "[data-assistant-footer] textarea"
LOG = "[data-assistant-body] [role=log]"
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


def _configure(api: httpx.Client, llm: FakeLlm, tools: list[str], writes: bool = False) -> None:
    provider = _provider(api, llm)
    saved = api.put(
        SETTING,
        json={
            "provider_id": provider["id"],
            "model": "small",
            "enabled_tools": tools,
            "allow_writes": writes,
        },
    )
    assert saved.status_code == 200, saved.text


@pytest.fixture
def panel(signed_in: Page, api: httpx.Client, agents_url: str) -> Iterator[Page]:
    """A signed-in page; afterwards the sessions the test made are gone and the assistant is unset (so the next test's provider can go)."""
    page = signed_in
    api.put(SETTING, json=UNSET).raise_for_status()
    yield page
    for found in page.request.get(f"{agents_url}/api/assistant/sessions?limit=200").json():
        if found["status"] == "running":
            page.request.post(f"{agents_url}/api/assistant/sessions/{found['id']}/stop")
        page.request.delete(f"{agents_url}/api/assistant/sessions/{found['id']}")
    api.put(SETTING, json=UNSET).raise_for_status()


def _open(page: Page) -> None:
    expect(page.locator(f"{PANEL}[data-ready]")).to_be_attached()
    page.reload()
    expect(page.locator(f"{PANEL}[data-ready][data-chat=ready]")).to_be_attached()
    if page.locator(PANEL).is_hidden():
        page.locator(ENTRY).click()
    expect(page.locator(PANEL)).to_be_visible()


def _say(page: Page, text: str) -> None:
    field = page.locator(INPUT)
    field.fill(text)
    field.press("Enter")


def _executions(api: httpx.Client, task: dict[str, Any]) -> list[dict[str, Any]]:
    body = api.get(f"/api/tasks/{task['id']}/executions").json()
    return list(body["items"] if isinstance(body, dict) else body)


def test_a_question_is_answered_with_a_tool_line_and_the_conversation_survives_a_reload(
    panel: Page, api: httpx.Client, llm: FakeLlm
) -> None:
    _configure(api, llm, ["list_pipelines"])
    llm.script[:] = [
        (200, tool_call("list_pipelines", {})),
        (200, completion("There are **no** pipelines yet.")),
    ]
    page = panel
    _open(page)
    expect(page.locator(INPUT)).to_be_focused()  # the input has the focus on open
    send = page.get_by_role("button", name="Send")
    expect(send).to_be_disabled()  # nothing to send yet
    page.locator(INPUT).fill("What pipelines exist?")
    expect(send).to_be_enabled()
    page.locator(INPUT).press("Shift+Enter")  # a new line, no send
    page.locator(INPUT).type("Please")
    assert page.locator(INPUT).input_value() == "What pipelines exist?\nPlease"
    page.locator(INPUT).fill("What pipelines exist?")
    page.locator(INPUT).press("Enter")
    log = page.locator(LOG)
    expect(log).to_have_attribute("aria-live", "polite")
    expect(log.locator(".assistant-msg--user")).to_have_text("What pipelines exist?")
    expect(log.locator(".assistant-msg--assistant strong")).to_have_text("no", timeout=SLOW)
    expect(log.locator(".assistant-msg--assistant")).to_contain_text("There are no pipelines yet.")
    line = log.locator(".assistant-tool")
    expect(line).to_have_count(1)
    expect(line.locator(".assistant-tool__name")).to_have_text("list_pipelines")
    expect(line.locator(".assistant-tool__mark")).to_have_attribute("data-ok", "true")
    expect(page.locator(".assistant-chat__working")).to_be_hidden()  # calm when finished
    expect(page.locator(".assistant-chat__note")).to_be_hidden()
    assert (
        next(h["json"]["messages"][-1]["content"] for h in llm.completions())
        == "What pipelines exist?"
    )
    # the details are the cut arguments and the result, as text
    line.locator("summary").click()
    expect(line.locator(".assistant-tool__text").last).to_be_visible()
    # a reload keeps the conversation (the id is in sessionStorage), and "New conversation" clears it
    page.reload()
    expect(log.locator(".assistant-msg--user")).to_have_text("What pipelines exist?", timeout=SLOW)
    page.get_by_role("button", name="New conversation").click()
    expect(log.locator("li")).to_have_count(0)
    expect(page.locator(INPUT)).to_be_focused()
    page.reload()
    expect(page.locator(PANEL)).to_be_visible()
    expect(log.locator("li")).to_have_count(0)  # the tab holds no conversation any more


def test_stop_ends_a_slow_run_and_the_input_comes_back(
    panel: Page, api: httpx.Client, llm: FakeLlm
) -> None:
    _configure(api, llm, ["list_pipelines"])
    llm.script[:] = [(200, completion("too late"), None, 12)]
    page = panel
    _open(page)
    _say(page, "Think about it")
    footer = page.locator("[data-assistant-footer]")
    stop = footer.get_by_role("button", name="Stop")
    expect(stop).to_be_visible(timeout=SLOW)
    expect(page.locator(".assistant-chat__working")).to_be_visible()
    expect(footer.get_by_role("button", name="Send")).to_be_disabled()
    expect(page.get_by_role("button", name="New conversation")).to_be_disabled()
    stop.click()
    expect(page.locator(".assistant-chat__note")).to_have_text(
        "The assistant was stopped.", timeout=SLOW
    )
    expect(stop).to_be_hidden()
    expect(page.locator(".assistant-chat__working")).to_be_hidden()
    page.locator(INPUT).fill("again")
    expect(footer.get_by_role("button", name="Send")).to_be_enabled()


def test_a_second_conversation_meets_the_busy_state_and_keeps_its_text(
    panel: Page, api: httpx.Client, llm: FakeLlm, agents_url: str
) -> None:
    _configure(api, llm, ["list_pipelines"])
    llm.script[:] = [(200, completion("slow"), None, 12)]
    page = panel
    _open(page)
    # another conversation (another tab, here by the page's own session) runs
    started = page.request.post(f"{agents_url}/api/assistant/sessions", data={"message": "first"})
    assert started.status == 201, started.text()
    _say(page, "second")
    note = page.locator(".assistant-chat__note")
    expect(note).to_have_text(
        "The assistant is busy with another conversation. Try again in a moment.", timeout=SLOW
    )
    assert page.locator(INPUT).input_value() == "second"  # nothing was lost
    expect(page.locator(LOG).locator("li")).to_have_count(0)


def test_an_answer_with_markup_is_text_and_lists_and_code_are_drawn(
    panel: Page, api: httpx.Client, llm: FakeLlm
) -> None:
    _configure(api, llm, ["list_pipelines"])
    hostile = "\n".join(
        [
            "Result:",
            "",
            "<script>window.__pwned = 1</script>",
            '<img src=x onerror="window.__pwned = 2">',
            "[click](javascript:window.__pwned=3) and [fine](https://example.test/x)",
            "",
            "1. first",
            "2. second",
            "",
            "- one",
            "- `two`",
            "",
            "```sh",
            "echo '<b>not bold</b>'",
            "```",
            "*" * 3000,
        ]
    )
    llm.script[:] = [(200, tool_call("list_pipelines", {})), (200, completion(hostile))]
    page = panel
    _open(page)
    _say(page, "show me")
    answer = page.locator(LOG).locator(".assistant-msg--assistant .assistant-msg__body")
    expect(answer).to_contain_text("<script>window.__pwned = 1</script>", timeout=SLOW)
    expect(answer).to_contain_text('<img src=x onerror="window.__pwned = 2">')
    assert answer.locator("script, img, iframe").count() == 0
    assert page.locator("[data-assistant-body] script").count() == 0
    assert page.evaluate("window.__pwned") is None
    expect(answer.locator("a")).to_have_count(1)  # only the https link is one
    expect(answer.locator("a")).to_have_attribute("href", "https://example.test/x")
    expect(answer.locator("a")).to_have_attribute("rel", "noopener noreferrer nofollow")
    expect(answer.locator("ol li")).to_have_count(2)
    expect(answer.locator("ul li")).to_have_count(2)
    expect(answer.locator("ul li code")).to_have_text("two")
    expect(answer.locator("pre code")).to_have_text("echo '<b>not bold</b>'")
    assert page.evaluate("window.__pwned") is None


def test_a_start_happens_only_after_confirm_and_never_after_decline(
    panel: Page, api: httpx.Client, llm: FakeLlm
) -> None:
    _configure(api, llm, ["start_pipeline", "get_artifact"], writes=True)
    flow = build_pipeline(api, stages=1)
    published = api.post(f"{graph_url(flow)}/publish", json={"acknowledge": True})
    assert published.status_code == 200, published.text
    stage, action = flow["stages"][0]
    cards = [
        api.post(
            "/api/tasks",
            json={
                "title": f"Item {n}",
                "status": "backlog",
                "pipeline_id": flow["id"],
                "stage_id": stage["id"],
                "action_id": action["id"],
            },
        ).json()
        for n in (1, 2)
    ]
    page = panel
    _open(page)

    def ask(card: dict[str, Any]) -> None:
        arguments = {"artifact": str(card["number"]), "pipeline": "Flow"}
        llm.script[:] = [
            (200, tool_call("start_pipeline", arguments)),
            (200, completion("I need your confirmation to start it.")),
        ]
        _say(page, f"Start the pipeline on card {card['number']}")

    block = page.locator(".assistant-ask").first
    # the model asks: the block shows, nothing started
    ask(cards[0])
    expect(block).to_contain_text("The assistant wants to start a pipeline.", timeout=SLOW)
    expect(block).to_contain_text(f"Card: {cards[0]['number']}")
    expect(block).to_contain_text("Pipeline: Flow")
    expect(block.get_by_role("button", name="Confirm")).to_be_visible()
    expect(block.get_by_role("button", name="Decline")).to_be_visible()
    assert _executions(api, cards[0]) == []
    # Confirm: the next run holds the one-start token, so the model's second call starts exactly one execution
    llm.script[:] = [
        (200, tool_call("start_pipeline", {"artifact": str(cards[0]["number"])})),
        (200, tool_call("start_pipeline", {"artifact": str(cards[0]["number"])}, "c2")),
        (200, completion("Started.")),
    ]
    block.get_by_role("button", name="Confirm").click()
    expect(block).to_contain_text("Started: execution 1 of Flow.", timeout=SLOW)
    expect(block.get_by_role("button", name="Confirm")).to_have_count(0)
    expect(page.locator(".assistant-msg--assistant").last).to_contain_text("Started.")
    assert [e["number"] for e in _executions(api, cards[0])] == [
        1
    ]  # one confirmation, one execution
    # the second call of that run was refused (the token was spent): it is a new question, with its own buttons
    expect(page.locator(".assistant-ask")).to_have_count(2)
    expect(page.locator(".assistant-ask").last).to_have_attribute("data-state", "pending")
    sent = [h["json"]["messages"][-1]["content"] for h in llm.completions() if h["json"]]
    assert "Yes, start it." in sent
    # a new conversation, a second card: Decline starts nothing
    page.get_by_role("button", name="New conversation").click()
    ask(cards[1])
    block = page.locator(".assistant-ask").first
    expect(block.get_by_role("button", name="Decline")).to_be_visible(timeout=SLOW)
    llm.script[:] = [(200, completion("Understood, I did not start it."))]
    block.get_by_role("button", name="Decline").click()
    expect(block).to_contain_text("You declined the start.", timeout=SLOW)
    expect(page.locator(".assistant-msg--assistant").last).to_contain_text("did not start it")
    assert _executions(api, cards[1]) == []
    assert llm.completions()[-1]["json"]["messages"][-1]["content"] == "No, do not start it."


def test_without_a_provider_the_input_is_gone_and_the_notice_stays(panel: Page) -> None:
    page = panel
    _open(page)
    expect(page.locator("[data-assistant-notice]")).to_be_visible()
    expect(page.locator("[data-assistant-footer]")).to_be_hidden()
    expect(page.locator(INPUT)).to_be_hidden()


def test_a_deleted_conversation_in_the_tab_becomes_a_new_one_without_a_word(
    panel: Page, api: httpx.Client, llm: FakeLlm
) -> None:
    _configure(api, llm, ["list_pipelines"])
    page = panel
    page.evaluate("sessionStorage.setItem('oa.assistant.session', 'does-not-exist')")
    _open(page)
    expect(page.locator(INPUT)).to_be_visible()
    expect(page.locator(LOG).locator("li")).to_have_count(0)
    expect(page.locator(".assistant-chat__note")).to_be_hidden()
    page.wait_for_function(
        "() => sessionStorage.getItem('oa.assistant.session') === null"
    )  # the read said 404


def test_the_request_the_page_sends_is_a_plain_message_unless_the_user_confirms(
    panel: Page, api: httpx.Client, llm: FakeLlm
) -> None:
    _configure(api, llm, ["list_pipelines"])
    bodies: list[dict[str, Any]] = []
    page = panel
    page.on(
        "request",
        lambda r: (
            bodies.append(json.loads(r.post_data))
            if r.method == "POST" and "/api/assistant/sessions" in r.url and r.post_data
            else None
        ),
    )
    llm.script[:] = [(200, completion("one")), (200, completion("two"))]
    _open(page)
    _say(page, "first")
    expect(page.locator(".assistant-msg--assistant")).to_have_count(1, timeout=SLOW)
    # the answer is written while its run is still on, and the page sends nothing until the run has ended
    expect(page.locator(".assistant-chat__working")).to_be_hidden(timeout=SLOW)
    _say(page, "second")
    expect(page.locator(".assistant-msg--assistant")).to_have_count(2, timeout=SLOW)
    assert bodies == [{"message": "first"}, {"message": "second"}]  # no flag in a plain message


LONG = 14_531  # the length of the comment of card #264, which the old input cut at 4000 characters without a word


def _pasted(page: Page, text: str) -> None:
    """The text as a paste puts it in (an insert of the browser, which a ``maxlength`` of the field would cut), not a ``fill``."""
    expect(
        page.locator(f"{PANEL}[data-message-max]")
    ).to_be_attached()  # the limit is read from the options
    page.locator(INPUT).focus()
    page.keyboard.insert_text(text)


def test_a_long_pasted_text_is_sent_and_arrives_whole(
    panel: Page, api: httpx.Client, llm: FakeLlm
) -> None:
    _configure(api, llm, ["list_pipelines"])
    llm.script[:] = [(200, completion("Read it all."))]
    text = "".join(f"{n % 10}" for n in range(LONG - 3)) + "end"
    page = panel
    _open(page)
    _pasted(page, text)
    assert len(page.locator(INPUT).input_value()) == LONG  # nothing was cut on the way in
    expect(page.locator(".assistant-chat__over")).to_be_hidden()
    expect(page.get_by_role("button", name="Send")).to_be_enabled()
    page.locator(INPUT).press("Enter")
    expect(page.locator(f"{LOG} .assistant-msg--assistant")).to_contain_text(
        "Read it all.", timeout=SLOW
    )
    assert next(h["json"]["messages"][-1]["content"] for h in llm.completions()) == text


def test_a_text_over_the_limit_is_kept_with_a_short_hint_and_cannot_be_sent(
    panel: Page, api: httpx.Client, llm: FakeLlm
) -> None:
    _configure(api, llm, ["list_pipelines"])
    page = panel
    _open(page)
    limit = api.get(f"{SETTING}/options").json()["message_max"]
    _pasted(page, "x" * (limit + 1))
    assert len(page.locator(INPUT).input_value()) == limit + 1  # kept, not cut
    expect(page.locator(".assistant-chat__over")).to_be_visible()
    expect(page.locator(".assistant-chat__over")).to_contain_text("Message too long")
    expect(page.get_by_role("button", name="Send")).to_be_disabled()
    page.locator(INPUT).press("Enter")  # Enter does not send it either
    assert not llm.completions()
    page.locator(INPUT).press("Backspace")  # back at the limit: the hint goes, Send is on
    expect(page.locator(".assistant-chat__over")).to_be_hidden()
    expect(page.get_by_role("button", name="Send")).to_be_enabled()
