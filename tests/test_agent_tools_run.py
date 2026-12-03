"""Agents with tools in a run: what the snapshot keeps, the loop, the tools (ADR-040)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Generator, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.agents.schemas import ITERATIONS_DEFAULT, AgentConfig
from openartifact.app import _create_app
from openartifact.config import Settings
from tests.agent_support import (
    HEADERS,
    SECURE,
    FakeLlm,
    completion,
    fake_llm,
    make_agent,
    make_provider,
    put_secret,
)
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    kind_of,
    link,
    make_task,
    node,
    post,
    wait_for_run,
)
from tests.mcp_support import CALLS as MCP_CALLS
from tests.mcp_support import TOKEN as MCP_TOKEN
from tests.mcp_support import mcp_server
from tests.test_http_runner import server

__all__ = ["server"]  # the fixture of the HTTP node tests, used by name


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    with TestClient(_create_app(migrated_settings.model_copy(update=SECURE))) as client:
        client.headers.update(HEADERS)
        yield client


@pytest.fixture
def llm() -> Iterator[FakeLlm]:
    with fake_llm() as server:
        yield server


def tool_flow(
    client: TestClient,
    agent: dict[str, Any],
    tools: list[tuple[str, str, dict[str, Any]]],
    **config: Any,
) -> dict[str, Any]:
    """A pipeline whose action is trigger -> agent node "Ask" -> Output, with ``tools`` attached to Ask."""
    action = post(client, "/api/actions", name="Answer")
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    client.patch(f"{graph_url(action)}/nodes/{output['id']}", json={"fail_enabled": True})
    ask = node(
        client,
        action,
        "agent",
        name="Ask",
        config={"agent_id": agent["id"], "inputs": "ticket = T-1", **config},
    )
    connect(client, action, trigger, "out", ask, "in")
    connect(client, action, ask, "pass", output, "pass")
    connect(client, action, ask, "fail", output, "fail")
    made: list[dict[str, Any]] = []
    for kind, name, tool_config in tools:
        tool = node(
            client, action, kind, name=name, config=tool_config, x=100 + 220 * len(made), y=300
        )
        connect(client, action, tool, "tool", ask, "tools")
        made.append(tool)
    pipeline = build_pipeline(client, stages=1)
    link(client, pipeline, pipeline["stages"][0][1], action)
    pipeline["action"], pipeline["ask"], pipeline["tools"] = action, ask, made
    return pipeline


def snapshot_agent(client: TestClient, task: dict[str, Any]) -> dict[str, Any]:
    settings = client.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        (text,) = db.execute(
            "SELECT snapshot FROM pipeline_runs WHERE task_id = ?", (task["id"],)
        ).fetchone()
    (definition,) = json.loads(text)["definitions"].values()
    return next(n for n in definition["nodes"] if n["kind"] == "agent")["agent"]  # type: ignore[no-any-return]


# ── the snapshot ─────────────────────────────────────────────────────


def test_max_iterations_is_an_agent_setting_from_1_to_500() -> None:
    """A loose safety net (card #104): 100 unless set, up to 500 (it was 10 and 1 to 50: a review makes many more calls)."""
    assert AgentConfig().max_iterations is None and ITERATIONS_DEFAULT == 100
    assert AgentConfig(max_iterations=500).max_iterations == 500
    for wrong in (0, 501):
        with pytest.raises(ValueError):
            AgentConfig(max_iterations=wrong)


def test_the_snapshot_keeps_the_attached_tools_in_their_order(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    agent = make_agent(api)
    tools: list[tuple[str, str, dict[str, Any]]] = [
        (
            "mcp_tool",
            "GitHub",
            {
                "url": "https://api.githubcopilot.com/mcp/",
                "secret": "GITHUB_TOKEN",
                "tools_mode": "selected",
                "tool_names": "get_issue",
            },
        ),
        (
            "http_tool",
            "Weather lookup",
            {"tool_name": "weather", "description": "Reads a page", "max_chars": 2000},
        ),
    ]
    pipeline = tool_flow(api, agent, tools, max_iterations=3)
    task = make_task(api)
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    # the snapshot is written when the execution starts; how the run ends does not matter here
    frozen = snapshot_agent(api, task)
    assert [(t["name"], t["kind"], t["tool_name"]) for t in frozen["tools"]] == [
        ("GitHub", "mcp_tool", "GitHub"),
        ("Weather lookup", "http_tool", "weather"),
    ]
    assert frozen["tools"][0]["node_id"] == pipeline["tools"][0]["id"]
    assert frozen["tools"][0]["config"]["tool_names"] == "get_issue"
    assert frozen["tools"][1]["config"]["max_chars"] == 2000
    assert frozen["settings"]["max_iterations"] == 3 and frozen["overrides"]["max_iterations"] == 3


def test_an_agent_without_tools_has_an_empty_list(api: TestClient, llm: FakeLlm) -> None:
    make_provider(api, llm)
    agent = make_agent(api)
    pipeline = tool_flow(api, agent, [])
    task = make_task(api)
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(api, task, "done")
    frozen = snapshot_agent(api, task)
    assert (
        frozen["tools"] == [] and frozen["settings"]["max_iterations"] is None
    )  # the runtime applies 10


# ── a run with an MCP tool ───────────────────────────────────────────


def tool_answer(*calls: tuple[str, str, dict[str, Any]]) -> dict[str, Any]:
    """A completion body that calls tools: ``(id, name, arguments)``."""
    message = {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {"id": i, "type": "function", "function": {"name": n, "arguments": json.dumps(a)}}
            for i, n, a in calls
        ],
    }
    usage = {"prompt_tokens": 20, "completion_tokens": 5, "total_tokens": 25}
    return {
        "id": "t",
        "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls"}],
        "usage": usage,
    }


def run_and_step(
    client: TestClient, pipeline: dict[str, Any], status: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(client, task, status, timeout=30)
    step = next(r for r in run["node_results"] if r["kind"] == "agent")
    url = f"/api/tasks/{task['id']}/executions/{run['execution_id']}/steps/{step['id']}"
    return step, client.get(url).json()


@pytest.fixture
def github() -> Iterator[str]:
    with mcp_server() as url:
        yield url


def _github_tool(url: str, **more: Any) -> tuple[str, str, dict[str, Any]]:
    config = {
        "url": url,
        "secret": "GITHUB_TOKEN",
        "allow_private": True,
        "tools_mode": "selected",
        "tool_names": "get_issue",
        **more,
    }
    return ("mcp_tool", "GitHub", config)


def test_the_agent_calls_a_tool_of_the_mcp_server_and_answers_with_its_result(
    api: TestClient, llm: FakeLlm, github: str
) -> None:
    make_provider(api, llm)
    put_secret(api, "GITHUB_TOKEN", MCP_TOKEN)
    agent = make_agent(api)
    pipeline = tool_flow(api, agent, [_github_tool(github)])
    llm.script = [
        (200, tool_answer(("c1", "get_issue", {"number": 7}))),
        (200, completion("Issue 7: the login is broken")),
    ]
    step, read = run_and_step(api, pipeline, "done")
    assert step["output"] == "Issue 7: the login is broken"
    first, second = llm.completions()
    assert [t["function"]["name"] for t in first["json"]["tools"]] == [
        "get_issue"
    ]  # only the selected tool
    assert second["json"]["messages"][-1] == {
        "role": "tool",
        "tool_call_id": "c1",
        "content": "Issue #7: Login is broken",
    }
    assert ("get_issue", {"number": 7}) in MCP_CALLS
    (call,) = read["detail"]["turns"][0]["tool_calls"]
    assert (call["tool"], call["result"], call["error"]) == (
        "get_issue",
        "Issue #7: Login is broken",
        False,
    )
    assert step["data"]["usage"]["total_tokens"] == 25 + 18 and step["data"]["iterations"] == 2
    assert MCP_TOKEN not in json.dumps(read)


def test_a_refused_token_fails_the_node_before_the_model_is_asked(
    api: TestClient, llm: FakeLlm, github: str
) -> None:
    make_provider(api, llm)
    put_secret(api, "GITHUB_TOKEN", "wrong-token-value")
    agent = make_agent(api)
    pipeline = tool_flow(api, agent, [_github_tool(github)])
    step, _ = run_and_step(api, pipeline, "failed")
    assert step["reason"] == "Tool GitHub: The MCP server refused the token (HTTP 401)"
    assert llm.completions() == []


def test_a_tool_on_a_private_address_needs_its_own_switch(
    api: TestClient, llm: FakeLlm, github: str
) -> None:
    make_provider(api, llm)
    put_secret(api, "GITHUB_TOKEN", MCP_TOKEN)
    agent = make_agent(api)
    pipeline = tool_flow(api, agent, [_github_tool(github, allow_private=False)])
    step, _ = run_and_step(api, pipeline, "failed")
    assert step["reason"] == "Tool GitHub: The address is not allowed (private network address)"


# ── a run with an HTTP Request Tool ──────────────────────────────────


def test_an_http_tool_stored_with_settings_of_the_first_kind_is_refused_at_the_run_and_kept(
    api: TestClient, llm: FakeLlm
) -> None:
    """ADR-117: an agent's HTTP tool only reads. One stored before (an address, a POST with a body and a secret) is not changed and not
    deleted, it is refused with a clear message before the model is asked, and the check of the pipeline says the same."""
    make_provider(api, llm)
    put_secret(api, "SERVICE_KEY", "svc-very-secret-value")
    agent = make_agent(api)
    pipeline = tool_flow(api, agent, [("http_tool", "Echo", {"tool_name": "echo"})])
    settings = api.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        db.execute(
            "UPDATE graph_nodes SET config = json_set(config, '$.method', 'POST', '$.body', ?, '$.url', ?, "
            "'$.parameters', 'text: What to say', '$.allow_private', json('true')) WHERE id = ?",
            (
                "key=${secret:SERVICE_KEY} said={text}",
                "http://127.0.0.1:9/echo",
                pipeline["tools"][0]["id"],
            ),
        )
    step, _ = run_and_step(api, pipeline, "failed")
    assert step["reason"].startswith(
        "Tool Echo: This HTTP Request tool still has settings it no longer has "
        "(URL, Parameters, Body, Method POST, Private network). "
    )
    assert llm.completions() == []
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        (config,) = db.execute(
            "SELECT config FROM graph_nodes WHERE id = ?", (pipeline["tools"][0]["id"],)
        ).fetchone()
    kept = json.loads(config)
    assert (
        kept["method"] == "POST" and kept["url"] == "http://127.0.0.1:9/echo"
    )  # neither changed nor deleted


def test_the_run_tells_the_event_bus_which_tool_node_works_and_the_step_and_flow_keep_its_state(
    api: TestClient, llm: FakeLlm, github: str
) -> None:
    """``agent.tool_call`` (started, finished) names the tool node, never the arguments or the answer; the step keeps a summary per
    tool node (``data.tools``), and the flow of the execution carries it, so the page can show the node as used (green or red)."""
    make_provider(api, llm)
    put_secret(api, "GITHUB_TOKEN", MCP_TOKEN)
    agent = make_agent(api)
    pipeline = tool_flow(api, agent, [_github_tool(github)])
    llm.script = [
        (200, tool_answer(("c1", "get_issue", {"number": 7}))),
        (200, completion("Issue 7: the login is broken")),
    ]
    bus = api.app.state.event_bus  # type: ignore[attr-defined]
    queue = bus.subscribe()
    task = make_task(api)
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(api, task, "done", timeout=30)
    step = next(r for r in run["node_results"] if r["kind"] == "agent")
    base = f"/api/tasks/{task['id']}/executions/{run['execution_id']}"
    read = api.get(f"{base}/steps/{step['id']}").json()
    events = []
    while not queue.empty():
        event = queue.get_nowait()
        if getattr(event, "type", "") == "agent.tool_call":
            events.append(event.data)
    tool_node = pipeline["tools"][0]["id"]
    assert [(e["state"], e["tool_node_id"], e["tool"]) for e in events] == [
        ("started", tool_node, "get_issue"),
        ("finished", tool_node, "get_issue"),
    ]
    assert events[0]["agent_node_id"] == pipeline["ask"]["id"]
    assert events[0]["execution_id"] == run["execution_id"] and events[0]["task_id"] == task["id"]
    assert events[1]["ok"] is True
    assert "number" not in json.dumps(events) and "Login is broken" not in json.dumps(events)
    expected = [{"node": tool_node, "name": "GitHub", "calls": 1, "errors": 0}]
    assert step["data"]["tools"] == expected
    (call,) = read["detail"]["turns"][0]["tool_calls"]
    assert (call["node_id"], call["node_name"]) == (tool_node, "GitHub")
    flow = api.get(f"{base}/flow").json()
    (flow_step,) = [s for s in flow["steps"] if s["kind"] == "agent"]
    assert flow_step["data"]["tools"] == expected


def test_the_run_tells_the_event_bus_every_round_of_the_agent_and_the_calls_know_their_round(
    api: TestClient, llm: FakeLlm, github: str
) -> None:
    """``agent.turn`` (started, finished) carries the number of the round, the start of the answer and the tokens; ``agent.tool_call``
    carries the round it belongs to. Nothing of the arguments or the tool's answer is in them."""
    make_provider(api, llm)
    put_secret(api, "GITHUB_TOKEN", MCP_TOKEN)
    agent = make_agent(api)
    pipeline = tool_flow(api, agent, [_github_tool(github)])
    llm.script = [
        (200, tool_answer(("c1", "get_issue", {"number": 7}))),
        (200, completion("Issue 7: the login is broken")),
    ]
    bus = api.app.state.event_bus  # type: ignore[attr-defined]
    queue = bus.subscribe()
    task = make_task(api)
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(api, task, "done", timeout=30)
    seen = []
    while not queue.empty():
        event = queue.get_nowait()
        if getattr(event, "type", "") in ("agent.turn", "agent.tool_call"):
            seen.append((event.type, event.data))
    kinds = [(t, d["state"], d["turn"]) for t, d in seen]
    assert kinds == [
        ("agent.turn", "started", 1),
        ("agent.turn", "finished", 1),
        ("agent.tool_call", "started", 1),
        ("agent.tool_call", "finished", 1),
        ("agent.turn", "started", 2),
        ("agent.turn", "finished", 2),
    ]
    assert all(d["agent_node_id"] == pipeline["ask"]["id"] for _, d in seen)
    assert seen[-1][1]["text"] == "Issue 7: the login is broken" and seen[-1][1]["tool_calls"] == 0
    assert "number" not in json.dumps([d for t, d in seen if t == "agent.tool_call"])


# ── Keenable Search: the acceptance prompt, search then read, with the service answering in its documented shape ──


def test_a_keenable_run_searches_with_a_time_window_reads_a_result_and_never_shows_the_key(
    api: TestClient, llm: FakeLlm, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from openartifact.engine import http_runner

    key = "keen_SECRET_KEY_VALUE"
    sent: list[dict[str, Any]] = []
    real = http_runner._exchange

    async def exchange(method: str, url: str, scheme: str, host: str, *rest: Any) -> Any:
        if host != "api.keenable.ai":  # the fake model is reached for real
            return await real(method, url, scheme, host, *rest)
        headers, body = rest[1], rest[2]
        sent.append({"url": url, "headers": dict(headers), "body": json.loads(body)})
        if url.endswith("/search"):
            data: dict[str, Any] = {
                "query": "q",
                "mode": "pro",
                "results": [
                    {
                        "title": "AI news",
                        "url": "https://news.example.org/ai",
                        "snippet": "text",
                        "published_at": "2026-11-30T16:47:07Z",
                    }
                ],
            }
        else:
            data = {
                "results": [
                    {
                        "url": "https://news.example.org/ai/",
                        "title": "AI news",
                        "content": "full page",
                    }
                ]
            }
        return SimpleNamespace(status=200, text=json.dumps(data), headers={}, truncated=False)

    monkeypatch.setattr(http_runner, "_exchange", exchange)

    real_vetted = http_runner.vetted_addresses

    async def vetted(host: str, port: int, allow_private: bool) -> list[Any]:
        if host != "api.keenable.ai":
            return await real_vetted(host, port, allow_private)
        import ipaddress

        return [ipaddress.ip_address("93.184.216.34")]  # no real name lookup in the test

    monkeypatch.setattr(http_runner, "vetted_addresses", vetted)
    make_provider(api, llm)
    put_secret(api, "KEENABLE_KEY", key)
    pipeline = tool_flow(
        api,
        make_agent(api),
        [
            (
                "keenable_search",
                "Keenable Search",
                {"secret": "KEENABLE_KEY", "parameters": "", "timeout_seconds": 5},
            )
        ],
    )
    llm.script = [
        (
            200,
            tool_answer(
                ("c1", "Keenable_Search", {"mode": "search", "query": "AI news", "recency": "week"})
            ),
        ),
        (
            200,
            tool_answer(
                ("c2", "Keenable_Search", {"mode": "read", "url": "https://news.example.org/ai"})
            ),
        ),
        (200, completion("Top story: AI news (2026-11-30)")),
    ]
    step, read = run_and_step(api, pipeline, "done")
    assert step["output"] == "Top story: AI news (2026-11-30)"
    assert sent[0]["body"]["query"] == "AI news" and sent[0]["body"]["published_after"] == "7d"
    assert sent[1]["url"].endswith("/v1/fetch") and sent[1]["body"]["urls"] == [
        "https://news.example.org/ai"
    ]
    assert sent[0]["headers"]["X-API-Key"] == key
    calls = [c for t in read["detail"]["turns"] for c in t["tool_calls"]]
    assert [c["error"] for c in calls] == [False, False]
    assert (
        "Published: 2026-11-30T16:47:07Z" in calls[0]["result"]
        and "full page" in calls[1]["result"]
    )
    assert key not in json.dumps(read) and key not in json.dumps(step)
    assert key not in json.dumps(llm.completions())  # the model never saw it either
