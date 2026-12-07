"""The tool connectors of an agent in the flow of an execution move only while that agent runs. When the agent is over and a later node of the same
action works, the bubbles run along the connectors of the node that works and the dashed lines under the agent are at rest, with the counts of the
calls as they ended; a call whose end the page never heard does not keep a tool busy. A finished execution opened again shows no movement at all."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx
from playwright.sync_api import Page, expect

from tests.agent_support import FakeLlm, completion
from tests.e2e.test_agent_tool_state import _asks, _flow, _run, _start
from tests.e2e.test_agents import agents_url, api, llm, signed_in
from tests.helpers import connect, graph_url, node

__all__ = ["agents_url", "api", "llm", "signed_in"]  # the fixtures of the agent tests, used by name

#: Makes the page's event streams reachable, so a test can deliver an event the way the server does.
SOURCES = """
(() => {
  const Native = window.EventSource;
  window.__sources = [];
  window.EventSource = class extends Native { constructor(...a) { super(...a); window.__sources.push(this); } };
})();
"""
TOOL_LINE = ".ge-edge--attachment"
FLOW_LINE = ".ge-edge:not(.ge-edge--attachment)"


def _asking_then_waiting(
    api: httpx.Client, llm: FakeLlm, seconds: int
) -> tuple[dict[str, Any], dict[str, Any]]:
    """An action: trigger -> Ask (agent, with the tool Fetch below it) -> Wait (a Code node that rests ``seconds``) -> output. Returns the pipeline and the tool node."""
    tool = {
        "tool_name": "fetch",
        "description": "Fetches",
        "language": "python",
        "code": "print('ok')",
    }
    pipeline = _flow(api, llm, [("code_tool", "Fetch", tool)])
    placed = next(n for n in api.get(graph_url(pipeline)).json()["nodes"] if n["kind"] == "action")
    action = {"id": placed["definition_id"], "kind": "action"}
    graph = api.get(graph_url(action)).json()
    by_kind = {n["kind"]: n for n in graph["nodes"] if n["kind"] in ("agent", "output")}
    ask, output = by_kind["agent"], by_kind["output"]
    for edge in graph["edges"]:
        if edge["source_id"] == ask["id"] and edge["source_port"] == "pass":
            api.delete(f"{graph_url(action)}/edges/{edge['id']}").raise_for_status()
    wait = node(
        api,
        action,
        "code",
        name="Wait",
        config={"language": "python", "code": f"import time\ntime.sleep({seconds})"},
        x=400,
        y=40,
    )
    connect(api, action, ask, "pass", wait, "in")
    connect(api, action, wait, "pass", output, "pass")
    fetch = next(n for n in graph["nodes"] if n["kind"] == "code_tool")
    llm.script = [(200, _asks(("c1", "fetch", {})), {}, 3.0), (200, completion("Fetched."))]
    return pipeline, {"tool": fetch, "wait": wait}


def test_the_tool_lines_of_an_agent_that_is_over_are_at_rest_while_the_next_node_works(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    pipeline, nodes = _asking_then_waiting(api, llm, seconds=40)
    task = _start(api, pipeline)
    run = _run(api, task, ("running", "done", "failed"))
    page = signed_in
    page.add_init_script(SOURCES)
    page.goto(f"{agents_url}/artifacts/{task['number']}/executions/{run['execution_id']}?visit=1")
    tool = page.locator(".ge-node", has_text="Fetch")
    expect(tool).to_have_class(
        re.compile(r"ef-state-pass"), timeout=20000
    )  # the agent is over, the call came to something
    expect(page.locator(".ge-node", has_text="Wait")).to_have_class(
        re.compile(r"ef-state-running"), timeout=15000
    )
    # a call whose end was not heard: the page believes the tool is still asked
    event = json.dumps(
        {
            "task_id": task["id"],
            "execution_id": run["execution_id"],
            "tool_node_id": nodes["tool"]["id"],
            "tool_node_name": "Fetch",
            "tool": "fetch",
            "state": "started",
        }
    )
    page.evaluate(
        "data => window.__sources.forEach((s) => s.dispatchEvent(new MessageEvent('agent.tool_call', { data })))",
        event,
    )
    page.wait_for_timeout(500)
    expect(page.locator(f"{FLOW_LINE} .ef-bubbles")).not_to_have_count(
        0
    )  # the node that works moves
    expect(page.locator(f"{TOOL_LINE} .ef-bubbles")).to_have_count(0)
    expect(page.locator(f"{TOOL_LINE}.is-tool-running")).to_have_count(0)
    expect(tool).not_to_have_class(re.compile(r"ef-state-running"))
    expect(tool).to_have_attribute("title", "1 call")  # the count stays as it ended


def test_a_finished_execution_opened_again_shows_no_movement(
    signed_in: Page, agents_url: str, api: httpx.Client, llm: FakeLlm
) -> None:
    pipeline, _ = _asking_then_waiting(api, llm, seconds=1)
    task = _start(api, pipeline)
    run = _run(api, task, ("done", "failed"))
    assert run["status"] == "done", run
    page = signed_in
    page.goto(f"{agents_url}/artifacts/{task['number']}/executions/{run['execution_id']}?visit=1")
    expect(page.locator(".ge-node", has_text="Fetch")).to_have_class(re.compile(r"ef-state-pass"))
    expect(page.locator(".ge-edge")).not_to_have_count(0)
    expect(page.locator(".ef-bubbles")).to_have_count(0)
    expect(page.locator(f"{TOOL_LINE}.is-tool-running")).to_have_count(0)
