"""The Trace shows the content of the rounds (card #430): what the model wrote, each tool call with its arguments and its result (folded, as
data), the tries of a request, and the two prompts once at the top. While the agent works the rounds are read from the database; the page
that is opened in the middle of a run sees them as well."""

from __future__ import annotations

from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.agent_support import FakeLlm, completion
from tests.e2e.test_agent_rounds import SLEEPER
from tests.e2e.test_agent_tool_state import _asks, _flow, _run, _start
from tests.e2e.test_agents import agents_url, api, llm, signed_in

__all__ = ["agents_url", "api", "llm", "signed_in"]


def _says(text: str, *calls: tuple[str, str, dict[str, Any]]) -> dict[str, Any]:
    body = _asks(*calls)
    body["choices"][0]["message"]["content"] = text
    return body


def test_the_trace_shows_the_text_the_calls_with_their_data_and_the_prompts_of_a_running_and_a_finished_agent(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    pipeline = _flow(api, llm, [("code_tool", "Sleeper", SLEEPER)])
    llm.script = [
        (200, _says("I will wait a little first.", ("c1", "sleeper", {})), {}, 2.0),
        (200, completion("All rested."), {}, 6.0),
    ]
    task = _start(api, pipeline)
    run = _run(api, task, ("running", "done", "failed"))
    page = signed_in
    # the page is opened while the agent works: the round is read from the database, not only heard
    page.goto(f"{agents_url}/artifacts/{task['number']}/executions/{run['execution_id']}?visit=1")
    page.locator(".ge-node--agent").first.click()
    trace_tab = page.get_by_role("tab", name="Trace")
    expect(trace_tab).to_be_visible(timeout=20000)
    trace_tab.click()
    live = page.locator("[data-live-rounds]")
    expect(live).to_contain_text("I will wait a little first.", timeout=30000)
    expect(live.locator("[data-trace-live]")).to_be_visible()
    # the data of the call is folded and never rendered: its text is in a <pre>
    first = live.locator(".live-rounds__round[data-turn='1']")
    expect(first.locator(".trace__data[data-kind=result]")).to_have_count(1, timeout=30000)
    first.locator("summary.trace__head-row").click() if first.locator(
        "details.trace__details"
    ).get_attribute("open") is None else None
    result = first.locator(".trace__data[data-kind=result]")
    expect(result).to_be_visible()
    assert result.locator("details").first.get_attribute("open") is None
    assert result.locator("pre").count() == 1
    done = _run(api, task, ("done", "failed"))
    assert done["status"] == "done", done

    page.reload()
    page.locator(".ge-node--agent").first.click()
    finished = page.locator("[data-trace]")
    expect(finished).to_be_visible(timeout=20000)
    expect(page.locator("[data-trace-live]")).to_have_count(0)
    expect(finished).to_contain_text("I will wait a little first.")
    # the prompts once, above the rounds, folded
    prompts = finished.locator("[data-trace-prompts]")
    expect(prompts).to_have_count(1)
    assert prompts.get_attribute("open") is None
    prompts.locator("summary").first.click()
    prompts.locator("[data-prompt=user]").locator("summary").click()
    expect(prompts.locator("[data-prompt=user] pre")).to_contain_text("Analyse:")
    # the arguments and the result open on a click
    finished.locator(".live-rounds__round[data-turn='1'] summary.trace__head-row").click()
    call = finished.locator(".trace__data[data-kind=result]").first
    call.locator("summary").click()
    expect(call.locator("pre")).to_contain_text("rested")
    expect(finished.locator(".trace__data[data-kind=arguments]").first).to_have_count(1)
