"""The recipe ``docs/handbook/recipes-code-check.md``: the page is the configuration. The GitHub node runs for real against the fake GitHub of its tests (with
a diff of the page's own), the agent against the fake model (a verdict from a script); nothing reaches a real model or the network. The test builds the agent,
the definition and the pipeline from the blocks of the page, runs it twice on a card (a broken rule, no broken rule) and compares the prompt, the comment sent
to GitHub and the steps with the page; the failures the page quotes are the messages of the application."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests import github_support
from tests.agent_support import FakeLlm
from tests.github_support import FakeGithub, github
from tests.handbook_examples import Block
from tests.handbook_flow_example import step_named
from tests.handbook_recipe_agents import (
    api,
    github_credential,
    llm,
    make_agent,
    provider,
    pull_comments,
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

__all__ = ["api", "github", "llm", "pull_comments"]  # fixtures, used by name

STEM = "recipes-code-check"
PATH, TEXT, EXAMPLES = page(STEM)
VERDICT = json.loads(EXAMPLES["check-verdict"].code)
FAILED = '"Inspect" failed: '


def _block(name: str) -> Block:
    return Block("text", {}, EXAMPLES[name].code, EXAMPLES[name].line)


@pytest.fixture(autouse=True)
def the_diff(monkeypatch: pytest.MonkeyPatch) -> None:
    """The fake GitHub answers a request for the diff of pull request 9 with the diff of the page."""
    monkeypatch.setattr(github_support, "DIFF", EXAMPLES["check-diff"].code + "\n")


def _build(client: TestClient, model: FakeLlm, fake: FakeGithub) -> tuple[Any, dict[str, Any]]:
    provider(client, model)
    github_credential(client, fake)
    agent = make_agent(client, EXAMPLES["check"], "Checker")
    spec: Spec = {
        "Diff": ("github", {}),
        "Judge": ("agent", {"agent_id": agent["id"]}),
        "Verdict": ("if", {}),
        "Clean": ("github", {}),
        "Problems": ("github", {}),
    }
    flow = build_definition(client, EXAMPLES["check"], spec, name="Inspect")
    pipeline = build_recipe_pipeline(
        client, EXAMPLES["check-pipeline"], [Stage("Examine", flow)], {}
    )
    return flow, pipeline


def _answer(model: FakeLlm, verdict: dict[str, Any]) -> None:
    script(model, (200, tool_answer(("v1", "report_result", verdict))))


def test_the_front_matter_follows_the_contract() -> None:
    check_front(STEM, 2390, "0.3.0")


def test_a_broken_rule_gives_a_comment_with_the_problems(
    api: TestClient, tmp_path: Path, llm: FakeLlm, github: FakeGithub, pull_comments: list[Any]
) -> None:
    _, pipeline = _build(api, llm, github)
    _answer(llm, VERDICT)
    made = start_and_wait(api, tmp_path, pipeline, title="Pull 9")
    (asked,) = llm.completions()
    messages = asked["json"]["messages"]
    assert (
        messages[0]["role"] == "system" and "Rule 1: no debugging output" in messages[0]["content"]
    )
    same(messages[-1]["content"], _block("check-prompt"), "prompt", PATH.name)
    assert [t["function"]["name"] for t in asked["json"]["tools"]] == ["report_result"]
    assert [(h.method, h.route) for h in github.hits] == [
        ("GET", "/repos/acme/tool/pulls/9"),
        ("POST", "/repos/acme/tool/issues/9/comments"),
    ]
    assert "diff" in github.hits[0].headers["Accept"]
    (sent,) = pull_comments
    same(sent["body"], _block("check-comment"), "comment", PATH.name)
    assert step_named(made.run, "Judge")["data"]["ok"] is False
    steps = [s["node_name"] for s in made.run["node_results"]]
    assert "Problems" in steps and "Clean" not in steps


def test_no_broken_rule_gives_the_short_comment(
    api: TestClient, tmp_path: Path, llm: FakeLlm, github: FakeGithub, pull_comments: list[Any]
) -> None:
    _, pipeline = _build(api, llm, github)
    _answer(llm, {"ok": True, "problems": []})
    made = start_and_wait(api, tmp_path, pipeline, title="Pull 9")
    assert pull_comments == [{"body": "The automatic check found no problem in the changes."}]
    assert "The automatic check found no problem in the changes." in TEXT
    steps = [s["node_name"] for s in made.run["node_results"]]
    assert "Clean" in steps and "Problems" not in steps


def test_nothing_is_merged_approved_or_closed(
    api: TestClient, tmp_path: Path, llm: FakeLlm, github: FakeGithub, pull_comments: list[Any]
) -> None:
    _, pipeline = _build(api, llm, github)
    _answer(llm, VERDICT)
    start_and_wait(api, tmp_path, pipeline, title="Pull 9")
    assert {h.method for h in github.hits} == {"GET", "POST"}
    assert {h.route for h in github.hits if h.method == "POST"} == {
        "/repos/acme/tool/issues/9/comments"
    }


def test_the_page_has_none_of_the_words_the_chapter_avoids() -> None:
    assert not re.search(r"\b(review|finding|audit|workflow)s?\b", TEXT, flags=re.IGNORECASE)


# ── the failures the page quotes ─────────────────────────────────────


def _patch(client: TestClient, flow: Any, name: str, **config: Any) -> None:
    patched = client.patch(
        f"{graph_url(flow.action)}/nodes/{flow.nodes[name]['id']}", json={"config": config}
    )
    assert patched.status_code == 200, patched.text


def test_a_switch_that_is_off_a_missing_pull_request_a_wrong_answer_and_an_open_branch(
    api: TestClient, tmp_path: Path, llm: FakeLlm, github: FakeGithub, pull_comments: list[Any]
) -> None:
    flow, pipeline = _build(api, llm, github)
    _patch(api, flow, "Problems", allow_comments=False)
    _answer(llm, VERDICT)
    made = start_and_wait(api, tmp_path, pipeline, title="Pull 9", status="failed")
    reason = "Create comment is off: turn on 'Allow comments' on the node"
    assert made.run["note"] == FAILED + reason and f"`{reason}`" in TEXT
    _patch(api, flow, "Problems", allow_comments=True)
    wrong = tool_answer(("v1", "report_result", {"ok": "maybe"}))
    script(llm, (200, wrong), (200, wrong))
    made = start_and_wait(api, tmp_path, pipeline, title="Pull 9", status="failed")
    reason = "The answer did not fit the answer format, also after one correction: 'ok' must be true or false"
    assert made.run["note"] == FAILED + reason and f"`{reason}`" in TEXT
    action = pipeline["stages"][0][1]
    api.patch(
        f"{graph_url(pipeline)}/nodes/{action['id']}",
        json={"config": {"input_values": {"number": "99"}}},
    )
    made = start_and_wait(api, tmp_path, pipeline, title="Pull 9", status="failed")
    reason = "Not found, or the token has no access: acme/tool"
    assert made.run["note"] == FAILED + reason and f"`{reason}`" in TEXT
    assert step_named(made.run, "Diff")["error_kind"] == "not_found"


def test_an_output_of_the_if_node_that_is_not_connected_fails_the_action(
    api: TestClient, tmp_path: Path, llm: FakeLlm, github: FakeGithub, pull_comments: list[Any]
) -> None:
    flow, pipeline = _build(api, llm, github)
    graph = api.get(graph_url(flow.action)).json()
    (edge,) = [
        e
        for e in graph["edges"]
        if e["source_id"] == flow.nodes["Verdict"]["id"] and e["source_port"] == "not_pass"
    ]
    assert api.delete(f"{graph_url(flow.action)}/edges/{edge['id']}").status_code in (200, 204)
    _answer(llm, VERDICT)
    made = start_and_wait(api, tmp_path, pipeline, title="Pull 9", status="failed")
    assert made.run["note"] == FAILED + "not_pass" and f"`{FAILED}not_pass`" in TEXT


def test_a_long_diff_reaches_the_agent_whole_through_data_and_through_output(
    api: TestClient,
    tmp_path: Path,
    llm: FakeLlm,
    github: FakeGithub,
    pull_comments: list[Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    long = EXAMPLES["check-diff"].code + "\n" + "+x = 1\n" * 1500
    monkeypatch.setattr(github_support, "DIFF", long)
    flow, pipeline = _build(api, llm, github)
    _answer(llm, VERDICT)
    made = start_and_wait(api, tmp_path, pipeline, title="Pull 9")
    assert llm.completions()[0]["json"]["messages"][-1]["content"].endswith(long)
    assert step_named(made.run, "Diff")["data"]["truncated"] is False
    _patch(api, flow, "Judge", inputs="diff = ${(Diff).output}")
    _answer(llm, VERDICT)
    start_and_wait(api, tmp_path, pipeline, title="Pull 9")
    cut = llm.completions()[1]["json"]["messages"][-1]["content"]
    body = cut.removeprefix("Here are the changes as a diff:\n\n")
    assert "[output truncated]" not in body and len(body) > 4096 + 100, (
        "the output is the whole diff"
    )
    assert len(body) >= len("+x = 1\n" * 1500) and body.rstrip().endswith("+x = 1")
    assert "`${(Diff).output}` would be worse" not in TEXT
    monkeypatch.setattr(github_support, "DIFF", "+y = 2\n" * 10000)
    _answer(llm, VERDICT)
    _patch(api, flow, "Judge", inputs="diff = ${(Diff).data.diff}")
    made = start_and_wait(api, tmp_path, pipeline, title="Pull 9")
    assert (
        step_named(made.run, "Diff")["data"]["truncated"] is False
    )  # ADR-142, second pass: it was cut at 48 KiB
    huge = llm.completions()[2]["json"]["messages"][-1]["content"]
    assert huge.removeprefix("Here are the changes as a diff:\n\n").rstrip("\n") == (
        "+y = 2\n" * 10000
    ).rstrip("\n")
