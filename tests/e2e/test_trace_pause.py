"""The Trace of a working agent: Paused freezes the picture, Live catches up (card #574). The pill is a switch (only its click goes back to
Live), any interaction with the Trace pauses it, paused nothing is drawn (the pill counts what came), and Live reads the stored rounds and
shows the newest at the top. The model is the local stand-in, slow on purpose, so the agent goes on while the Trace is paused."""

from __future__ import annotations

import re
from typing import Any

import httpx
import pytest
from playwright.sync_api import Locator, Page, expect

from tests.agent_support import FakeLlm, completion
from tests.e2e.test_agent_rounds import _limit_iterations
from tests.e2e.test_agent_tool_state import _flow, _run, _start
from tests.e2e.test_agents import agents_url, api, llm, signed_in
from tests.e2e.test_execution_trace import _asks_tokens, _open_agent
from tests.helpers import wait_until

__all__ = ["agents_url", "api", "llm", "signed_in"]

PAUSED_TITLE = (
    "Paused: the trace stays as it is. Click to go back to Live and see the newest round."
)
#: a tool whose result differs every time: the same call with the same result eight times in a row would end the agent as stalled
TICK = {
    "tool_name": "tick",
    "description": "Says the time",
    "language": "python",
    "code": "import time\nprint(time.time_ns())",
}
LIVE_TITLE = "Live: new rounds appear at the top as they happen. Click to pause."


def _slow_agent(
    api: httpx.Client, llm: FakeLlm, rounds: int
) -> tuple[dict[str, Any], dict[str, Any]]:
    """An agent that calls `tick` in ``rounds`` rounds, each answer two seconds late, then answers."""
    pipeline = _flow(api, llm, [("code_tool", "Ticker", TICK)])
    _limit_iterations(api, rounds + 4)
    llm.script = [
        (200, _asks_tokens(f"c{i}", "tick", 100 * i), {}, 2.0) for i in range(1, rounds + 1)
    ]
    llm.script.append((200, completion("Finished."), {}, 2.0))
    task = _start(api, pipeline)
    return task, _run(api, task, ("running", "done", "failed"))


def _turns(trace: Locator) -> list[int]:
    """The rounds drawn in the Trace, in the order of the page."""
    turns: list[int] = trace.evaluate(
        "el => [...el.querySelectorAll('.live-rounds__round')].map(li => Number(li.dataset.turn))"
    )
    return turns


def _rounds_said(trace: Locator) -> int:
    """The number of rounds the header of the Trace says."""
    found = re.search(r"(\d+) rounds?", trace.locator(".trace__facts").inner_text())
    assert found, trace.locator(".trace__facts").inner_text()
    return int(found.group(1))


def _scroll_top(page: Page) -> float:
    top: float = page.locator("[data-panel]").evaluate("el => el.scrollTop")
    return top


def _agent_goes_on(llm: FakeLlm, more: int = 1) -> None:
    """Wait until the model was asked ``more`` times again (each request starts a round): the agent works on while the Trace is paused."""
    asked = len(llm.completions())
    wait_until(lambda: len(llm.completions()), lambda n: n >= asked + more, timeout=30)


def _trace_tab(page: Page, agents_url: str, task: dict[str, Any], run: dict[str, Any]) -> Locator:
    _open_agent(page, agents_url, task, run)
    tab = page.get_by_role("tab", name="Trace")
    expect(tab).to_be_visible(timeout=20000)
    tab.click()
    trace = page.locator("[data-trace]")
    expect(trace.locator(".live-rounds__round[data-turn='2']")).to_be_visible(timeout=30000)
    expect(trace.locator("[data-trace-live]")).to_have_attribute("data-trace-live", "live")
    return trace


@pytest.mark.slow(
    reason="a slow scripted model has to go on for rounds while the Trace is paused, then end"
)
def test_the_pill_pauses_the_trace_which_then_stays_as_it_is_and_live_catches_up_with_the_newest_round_at_the_top(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    task, run = _slow_agent(api, llm, rounds=9)
    page = signed_in
    trace = _trace_tab(page, agents_url, task, run)
    # enough rounds to scroll the panel
    expect(trace.locator(".live-rounds__round[data-turn='3']")).to_be_visible(timeout=30000)
    pill = trace.locator("[data-trace-live]")
    expect(pill).to_have_attribute("aria-pressed", "true")
    expect(pill).to_have_attribute("title", LIVE_TITLE)

    # Live -> click -> Paused
    pill.click()
    expect(pill).to_have_attribute("data-trace-live", "paused")
    expect(pill).to_have_attribute("aria-pressed", "false")
    expect(pill).to_have_attribute("title", PAUSED_TITLE)
    frozen, said = _turns(trace), _rounds_said(trace)
    # the agent goes on (two more requests to the model), the events reach the page (the pill counts them), but nothing is drawn
    _agent_goes_on(llm, more=2)
    expect(pill).to_have_text(re.compile(r"Paused · [2-9] new rounds"), timeout=15000)
    assert _turns(trace) == frozen, "paused: no round was added or taken away"
    assert _rounds_said(trace) == said, "paused: the header does not count on"
    # the user reads further down; scrolling while paused changes nothing
    page.locator("[data-panel]").hover()
    page.mouse.wheel(0, 300)
    wait_until(lambda: _scroll_top(page), lambda top: top > 0)
    expect(pill).to_have_attribute("data-trace-live", "paused")

    # Paused -> click -> Live: the rounds of the pause are there, the newest on top, the view at the top
    pill.click()
    expect(pill).to_have_attribute("data-trace-live", "live")
    expect(pill).to_have_attribute("aria-pressed", "true")
    newest = _turns(trace)[0]
    assert newest >= max(frozen) + 2, (newest, frozen)
    assert _rounds_said(trace) == newest, "the header counts every round, the newest is on top"
    assert _scroll_top(page) == 0

    # the agent ends while the Trace is paused: the picture stays, the pill says so, the rest of the page goes on
    pill.click()
    expect(pill).to_have_attribute("data-trace-live", "paused")
    frozen = _turns(trace)
    done = _run(api, task, ("done", "failed"))
    assert done["status"] == "done", done
    expect(pill).to_have_text("Finished · resume to see the end", timeout=20000)
    expect(pill).to_have_attribute("data-trace-live", "finished")
    expect(page.locator("[data-panel-chips]")).not_to_contain_text("Running")
    assert _turns(trace) == frozen
    # a click shows the finished Trace: every round, the answer on top, no pill
    pill.click()
    expect(trace.locator("[data-trace-live]")).to_have_count(0)
    expect(trace.locator(".trace__facts")).to_contain_text("10 rounds")
    expect(trace.locator(".live-rounds__round").first).to_contain_text("Round 10")
    assert _scroll_top(page) == 0


@pytest.mark.slow(
    reason="a slow scripted model has to go on for a round after each of three pauses"
)
def test_scrolling_opening_a_round_and_the_search_pause_the_trace_and_only_the_pill_goes_back_to_live(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    task, run = _slow_agent(api, llm, rounds=16)
    page = signed_in
    trace = _trace_tab(page, agents_url, task, run)
    pill = trace.locator("[data-trace-live]")
    panel = page.locator("[data-panel]")

    # scrolling the panel pauses; scrolling back to the top does not go back to Live
    panel.hover()
    page.mouse.wheel(0, 150)
    expect(pill).to_have_attribute("data-trace-live", "paused")
    frozen = _turns(trace)
    page.mouse.wheel(0, -2000)
    wait_until(lambda: _scroll_top(page), lambda top: top == 0)
    _agent_goes_on(llm)
    expect(pill).to_have_text(re.compile(r"Paused · \d+ new rounds?"), timeout=15000)
    expect(pill).to_have_attribute("data-trace-live", "paused")
    assert _turns(trace) == frozen
    pill.click()
    expect(pill).to_have_attribute("data-trace-live", "live")

    # opening a round pauses, and the round stays open while the agent goes on
    first = trace.locator(".live-rounds__round[data-first]")
    expect(first.locator("details.trace__details")).not_to_have_attribute("open", "")
    first.locator("summary.trace__head-row").click()
    expect(pill).to_have_attribute("data-trace-live", "paused")
    frozen = _turns(trace)
    _agent_goes_on(llm)
    expect(pill).to_have_text(re.compile(r"Paused · \d+ new rounds?"), timeout=15000)
    assert _turns(trace) == frozen
    expect(first.locator("details.trace__details")).to_have_attribute("open", "")
    pill.click()
    expect(pill).to_have_attribute("data-trace-live", "live")

    # the search pauses; the frozen rounds are searched and the words stay
    search = trace.locator("[data-trace-search]")
    search.fill("tick")
    expect(pill).to_have_attribute("data-trace-live", "paused")
    frozen = _turns(trace)
    _agent_goes_on(llm)
    expect(pill).to_have_text(re.compile(r"Paused · \d+ new rounds?"), timeout=15000)
    assert _turns(trace) == frozen
    expect(search).to_have_value("tick")

    # the pause belongs to the agent node: another node selected and the agent again, the Trace is still the frozen one
    page.locator(".ge-node--trigger").first.click()
    expect(page.get_by_role("tab", name="Trace")).to_be_hidden()
    page.locator(".ge-node--agent").first.click()
    expect(trace.locator("[data-trace-live]")).to_have_attribute("data-trace-live", "paused")
    assert _turns(trace) == frozen
    expect(trace.locator("[data-trace-search]")).to_have_value("tick")

    trace.locator("[data-trace-live]").click()
    expect(trace.locator("[data-trace-live]")).to_have_attribute("data-trace-live", "live")
    # live again, the search still on: the next round shows once its call to `tick` is known (the frozen newest may have been the round
    # whose call was running when the user typed, and the next round may still be waiting for the model)
    newer = max(frozen) + 1
    expect(trace.locator(f".live-rounds__round[data-turn='{newer}']")).to_be_visible(timeout=20000)
    assert _turns(trace)[0] >= newer
    api.post(f"/api/tasks/{task['id']}/run/stop")


@pytest.mark.slow(
    reason="a slow scripted model has to draw the next round while the search has the focus"
)
def test_a_round_drawn_while_the_search_has_the_focus_leaves_it_there_so_what_is_typed_pauses_the_trace(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    """Browser: the focus stays in the search when an event draws the live Trace again, so the letters typed after it reach the search and
    pause the Trace (a drawing between the focus and the letters took them away)."""
    task, run = _slow_agent(api, llm, rounds=8)
    page = signed_in
    trace = _trace_tab(page, agents_url, task, run)
    pill = trace.locator("[data-trace-live]")
    search = trace.locator("[data-trace-search]")
    search.focus()  # the focus alone is no interaction: the Trace stays Live and is drawn again with every event
    newer = max(_turns(trace)) + 1
    expect(trace.locator(f".live-rounds__round[data-turn='{newer}']")).to_be_visible(timeout=20000)
    expect(pill).to_have_attribute("data-trace-live", "live")
    expect(search).to_be_focused()
    page.keyboard.type("tick")
    expect(pill).to_have_attribute("data-trace-live", "paused")
    expect(search).to_have_value("tick")
    api.post(f"/api/tasks/{task['id']}/run/stop")
