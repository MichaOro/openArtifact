"""The recipe ``docs/handbook/recipes-repository-agent.md``: the page is the configuration. The agent runs for real with the GitHub MCP tool; GitHub's MCP
server is a stand-in on the loopback address (its tools answer with recorded text) and the model is the fake of the agent tests, so nothing reaches a real
model or the network. The test builds the agent, the definition and the pipeline from the blocks of the page, runs it on a card and compares the tools the
model was offered, the calls it made and the comment with the page; the messages the page quotes are the ones of the application."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.agents import tools as tools_module
from openartifact.engine import external_runner
from tests.agent_support import FakeLlm, completion
from tests.github_support import FakeGithub, github
from tests.handbook_examples import Block
from tests.handbook_flow_example import Flow, check_flows, step_named
from tests.handbook_recipe_agents import (
    CALLS,
    READONLY,
    api,
    github_credential,
    github_mcp,
    llm,
    make_agent,
    provider,
    script,
)
from tests.handbook_recipe_support import (
    Spec,
    Stage,
    build_definition,
    build_recipe_pipeline,
    check_front,
    page,
    same,
    start_and_wait,
)
from tests.helpers import graph_url
from tests.test_agent_tools_run import tool_answer

__all__ = ["api", "github", "llm"]  # fixtures, used by name

STEM = "recipes-repository-agent"
PATH, TEXT, EXAMPLES = page(STEM)
ANSWER = EXAMPLES["look-answer"].code
CALL_ARGS = json.loads(EXAMPLES["look-calls"].code)
FAILED = '"Inspect" failed: '


def _block(name: str) -> Block:
    return Block("text", {}, EXAMPLES[name].code, EXAMPLES[name].line)


def _build(
    client: TestClient, model: FakeLlm, fake: FakeGithub, *, credential: bool = True
) -> tuple[Flow, dict[str, Any]]:
    provider(client, model)
    if credential:
        github_credential(client, fake)
    agent = make_agent(client, EXAMPLES["look"], "Scout")
    spec: Spec = {
        "Look": ("agent", {"agent_id": agent["id"]}),
        "Hub": ("github_tool", {}),
        "Note": ("artifact", {"resource": "Comment"}),
    }
    flow = build_definition(client, EXAMPLES["look"], spec, name="Inspect")
    pipeline = build_recipe_pipeline(client, EXAMPLES["look-pipeline"], [Stage("Survey", flow)], {})
    return flow, pipeline


def _calls(client: TestClient, made: Any) -> list[dict[str, Any]]:
    step = next(s for s in made.run["node_results"] if s["kind"] == "agent")
    url = f"/api/tasks/{made.task['id']}/executions/{made.run['execution_id']}/steps/{step['id']}"
    detail = client.get(url).json()["detail"]
    return [c for turn in detail["turns"] for c in turn["tool_calls"]]


def _model_script(model: FakeLlm) -> None:
    first = tool_answer(
        *[(f"c{n}", c["tool"], c["arguments"]) for n, c in enumerate(CALL_ARGS, start=1)]
    )
    script(model, (200, first), (200, completion(ANSWER)))


@pytest.fixture
def mcp(monkeypatch: pytest.MonkeyPatch) -> Any:
    with github_mcp() as url:
        monkeypatch.setattr(tools_module, "GITHUB_MCP_URL", url)
        yield url


def test_the_front_matter_follows_the_contract() -> None:
    check_front(STEM, 2370, "0.1.0")


def test_the_agent_reads_with_three_tools_and_the_summary_is_a_comment(
    api: TestClient, tmp_path: Path, llm: FakeLlm, github: FakeGithub, mcp: str
) -> None:
    _, pipeline = _build(api, llm, github)
    _model_script(llm)
    made = start_and_wait(api, tmp_path, pipeline, title="Tool")
    first = llm.completions()[0]["json"]
    offered = [t["function"]["name"] for t in first["tools"]]
    assert offered == json.loads(EXAMPLES["look-offered"].code)
    assert set(READONLY) == {"true"}, "the connection is held to reading"
    assert first["messages"][-1]["content"].startswith(
        "Look into the repository acme/tool. Read its README.md"
    )
    assert [(c["tool"], json.loads(c["arguments"])) for c in _calls(api, made)] == [
        (c["tool"], c["arguments"]) for c in CALL_ARGS
    ]
    assert [name for name, _ in CALLS] == ["get_file_contents", "list_commits", "list_issues"]
    same(_calls(api, made)[2]["result"], _block("look-issues"), "issues", PATH.name)
    assert check_flows(api, [Flow(EXAMPLES["look"], pipeline, {})], made) == 1
    assert step_named(made.run, "Look")["data"]["iterations"] == 2
    assert github.hits == [], "the agent reached GitHub only through the tool"


# ── the messages the page quotes ─────────────────────────────────────


def _patch(client: TestClient, flow: Flow, name: str, **config: Any) -> None:
    patched = client.patch(
        f"{graph_url(flow.action)}/nodes/{flow.nodes[name]['id']}", json={"config": config}
    )
    assert patched.status_code == 200, patched.text


def test_a_credential_that_is_not_stored_and_a_token_the_server_refuses(
    api: TestClient, tmp_path: Path, llm: FakeLlm, github: FakeGithub, mcp: str
) -> None:
    flow, pipeline = _build(api, llm, github, credential=False)
    made = start_and_wait(api, tmp_path, pipeline, title="Tool", status="failed")
    reason = "Secret GITHUB_TOKEN does not exist"
    assert made.run["note"] == FAILED + reason and f"`{reason}`" in TEXT
    assert llm.completions() == []
    wrong = api.post(
        "/api/credentials/external",
        json={
            "type": "github_pat",
            "name": "WRONG_TOKEN",
            "fields": {"value": "not-the-token", "base_url": github.url},
        },
    )
    assert wrong.status_code == 201, wrong.text
    _patch(api, flow, "Hub", secret="WRONG_TOKEN")
    made = start_and_wait(api, tmp_path, pipeline, title="Tool", status="failed")
    reason = "Tool Hub: The MCP server refused the token (HTTP 401)"
    assert made.run["note"] == FAILED + reason and f"`{reason}`" in TEXT


def test_a_tool_that_changes_something_is_not_offered_and_a_misspelled_name_is_noted(
    api: TestClient, tmp_path: Path, llm: FakeLlm, github: FakeGithub, mcp: str
) -> None:
    flow, pipeline = _build(api, llm, github)
    _patch(api, flow, "Hub", tool_names="get_file_contents\ncreate_issue")
    script(llm, (200, tool_answer(("c1", "create_issue", {"title": "x"}))), (200, completion("ok")))
    made = start_and_wait(api, tmp_path, pipeline, title="Tool")
    reason = (
        "Note: Tool Hub: create_issue not offered (it changes something and Allow writes is off)"
    )
    assert step_named(made.run, "Look")["reason"] == reason and f"`{reason}`" in TEXT
    (call,) = _calls(api, made)
    assert (call["result"], call["error"]) == ("Error: there is no tool named create_issue", True)
    assert "`Error: there is no tool named create_issue`" in TEXT
    assert [name for name, _ in CALLS] == [], "the server never got the call"
    _patch(api, flow, "Hub", tool_names="get_file_content")
    script(llm, (200, completion("ok")))
    made = start_and_wait(api, tmp_path, pipeline, title="Tool")
    reason = "Note: Tool Hub: the server has no tool named get_file_content"
    assert step_named(made.run, "Look")["reason"] == reason and f"`{reason}`" in TEXT


def test_the_limit_of_requests_is_the_one_the_page_says(
    api: TestClient, tmp_path: Path, llm: FakeLlm, github: FakeGithub, mcp: str
) -> None:
    _, pipeline = _build(api, llm, github)
    loop = tool_answer(("c1", "list_commits", {"owner": "acme", "repo": "tool"}))
    script(llm, *[(200, loop)] * 8, (200, completion(ANSWER)))
    made = start_and_wait(api, tmp_path, pipeline, title="Tool")
    look = step_named(made.run, "Look")
    reason = (
        "Note: the limit of 8 iterations was reached: this answer was written without tools "
        "from what the agent had found by then and may be incomplete"
    )
    assert (look["outcome"], look["reason"]) == ("pass", reason) and f"`{reason}`" in TEXT
    assert len(llm.completions()[-1]["json"].get("tools", [])) == 0, "the last request has no tools"


def test_an_instance_without_a_runner_cannot_run_an_external_agent() -> None:
    assert external_runner.NO_RUNNER in TEXT
