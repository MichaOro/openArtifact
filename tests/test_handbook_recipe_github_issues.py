"""The recipe ``docs/handbook/recipes-github-issues.md``: the page is the configuration. The GitHub node runs for real against the fake GitHub of its tests,
the agent against the fake model (an answer from a script); nothing reaches a real model or the network. The test builds the agent, the definition and
the pipeline from the blocks of the page, runs it on a card and compares the prompt, the comment sent to GitHub and the steps with the page; the
failures the page quotes are the messages of the application."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from tests.agent_support import FakeLlm, completion
from tests.github_support import FakeGithub, github
from tests.handbook_examples import Block
from tests.handbook_flow_example import Flow, check_flows, step_named
from tests.handbook_recipe_agents import (
    api,
    github_credential,
    issues,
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

__all__ = ["api", "github", "issues", "llm"]  # fixtures, used by name

STEM = "recipes-github-issues"
PATH, TEXT, EXAMPLES = page(STEM)
ANSWER = EXAMPLES["issues-answer"].code


def _block(name: str) -> Block:
    return Block("text", {}, EXAMPLES[name].code, EXAMPLES[name].line)


def _spec(agent: dict[str, Any]) -> Spec:
    return {
        "Read": ("github", {}),
        "Analyse": ("agent", {"agent_id": agent["id"]}),
        "Reply": ("github", {}),
    }


def _build(
    client: TestClient, model: FakeLlm, fake: FakeGithub, *, credential: bool = True
) -> tuple[Flow, dict[str, Any]]:
    provider(client, model)
    if credential:
        github_credential(client, fake)
    agent = make_agent(client, EXAMPLES["issues"], "Analyst")
    flow = build_definition(client, EXAMPLES["issues"], _spec(agent), name="Answer")
    pipeline = build_recipe_pipeline(
        client, EXAMPLES["issues-pipeline"], [Stage("Triage", flow)], {}
    )
    return flow, pipeline


def test_the_front_matter_follows_the_contract() -> None:
    check_front(STEM, 2360, "0.1.0")


def test_the_issue_is_read_the_agent_answers_and_the_comment_is_written(
    api: TestClient, tmp_path: Path, llm: FakeLlm, github: FakeGithub, issues: None
) -> None:
    _, pipeline = _build(api, llm, github)
    script(llm, (200, completion(ANSWER)))
    made = start_and_wait(api, tmp_path, pipeline, title="Issue 7")
    (asked,) = llm.completions()
    same(asked["json"]["messages"][-1]["content"], _block("issues-prompt"), "prompt", PATH.name)
    assert asked["json"]["messages"][0]["role"] == "system"
    assert [(h.method, h.route) for h in github.hits] == [
        ("GET", "/repos/acme/tool/issues/7"),
        ("POST", "/repos/acme/tool/issues/7/comments"),
    ]
    same(github.hits[1].json()["body"], _block("issues-sent"), "comment", PATH.name)
    assert check_flows(api, [Flow(EXAMPLES["issues"], pipeline, {})], made) == 1
    assert all(github.hits[i].headers["Authorization"].startswith("Bearer ") for i in (0, 1))
    for name in ("Read", "Analyse", "Reply"):
        assert step_named(made.run, name)["outcome"] == "pass"


# ── the failures the page quotes ─────────────────────────────────────

FAILED = '"Answer" failed: '


def _patch(client: TestClient, flow: Flow, name: str, **config: Any) -> None:
    patched = client.patch(
        f"{graph_url(flow.action)}/nodes/{flow.nodes[name]['id']}", json={"config": config}
    )
    assert patched.status_code == 200, patched.text


def _fails(
    client: TestClient, tmp_path: Path, pipeline: dict[str, Any], reason: str
) -> dict[str, Any]:
    made = start_and_wait(client, tmp_path, pipeline, title="Issue 7", status="failed")
    assert made.run["note"] == FAILED + reason
    assert f"`{reason}`" in TEXT
    return made.run


def test_the_switch_of_the_comment_decides_and_nothing_is_sent_without_it(
    api: TestClient, tmp_path: Path, llm: FakeLlm, github: FakeGithub, issues: None
) -> None:
    flow, pipeline = _build(api, llm, github)
    _patch(api, flow, "Reply", allow_comments=False)
    script(llm, (200, completion(ANSWER)))
    run = _fails(
        api, tmp_path, pipeline, "Create comment is off: turn on 'Allow comments' on the node"
    )
    assert step_named(run, "Reply")["error_kind"] == "permission_denied"
    assert [h.method for h in github.hits] == ["GET"]


def test_a_credential_that_is_not_stored_and_a_token_github_refuses(
    api: TestClient, tmp_path: Path, llm: FakeLlm, github: FakeGithub, issues: None
) -> None:
    flow, pipeline = _build(api, llm, github, credential=False)
    run = _fails(api, tmp_path, pipeline, "Secret GITHUB_TOKEN does not exist")
    assert step_named(run, "Read")["error_kind"] == "credentials_missing"
    assert github.hits == []
    _patch(api, flow, "Read", secret="WRONG_TOKEN")
    _patch(api, flow, "Reply", secret="WRONG_TOKEN")
    wrong = api.post(
        "/api/credentials/external",
        json={
            "type": "github_pat",
            "name": "WRONG_TOKEN",
            "fields": {"value": "not-the-token", "base_url": github.url},
        },
    )
    assert wrong.status_code == 201, wrong.text
    run = _fails(api, tmp_path, pipeline, "GitHub refused the token (HTTP 401)")
    assert step_named(run, "Read")["error_kind"] == "permission_denied"


def test_an_issue_that_does_not_exist_and_a_number_that_is_missing(
    api: TestClient, tmp_path: Path, llm: FakeLlm, github: FakeGithub, issues: None
) -> None:
    flow, pipeline = _build(api, llm, github)
    _patch(api, flow, "Read", repository="acme/nothing")
    run = _fails(api, tmp_path, pipeline, "Not found, or the token has no access: acme/nothing")
    assert step_named(run, "Read")["error_kind"] == "not_found"
    _patch(api, flow, "Read", repository="acme/tool")
    action = pipeline["stages"][0][1]
    api.patch(f"{graph_url(pipeline)}/nodes/{action['id']}", json={"config": {"input_values": {}}})
    _fails(api, tmp_path, pipeline, "Answer: input 'number' is required and has no value")


def test_a_model_that_refuses_its_key_fails_the_agent_and_nothing_is_written(
    api: TestClient, tmp_path: Path, llm: FakeLlm, github: FakeGithub, issues: None
) -> None:
    _, pipeline = _build(api, llm, github)
    script(llm, (401, {"error": {"message": "Invalid API key", "code": 401}}))
    made = start_and_wait(api, tmp_path, pipeline, title="Issue 7", status="failed")
    reason = "HTTP 401: the provider did not accept the API key: Invalid API key"
    assert made.run["note"] == FAILED + reason and f"`{reason}`" in TEXT
    assert step_named(made.run, "Analyse")["error_kind"] == "permission_denied"
    assert [h.method for h in github.hits] == ["GET"]


# ── the other way: fixed nodes instead of the agent ──────────────────


def test_fixed_nodes_write_the_comment_without_a_model(
    api: TestClient, tmp_path: Path, llm: FakeLlm, github: FakeGithub, issues: None
) -> None:
    github_credential(api, github)
    base = EXAMPLES["issues"].settings()
    own = EXAMPLES["issues-fixed"]
    merged = replace(
        own,
        _settings={
            **{k: v for k, v in base.items() if k.startswith(("Read.", "Reply.", "Trigger."))},
            **own.settings(),
        },
    )
    spec: Spec = {"Read": ("github", {}), "Words": ("set", {}), "Reply": ("github", {})}
    flow = build_definition(api, merged, spec, name="Answer")
    pipeline = build_recipe_pipeline(api, EXAMPLES["issues-pipeline"], [Stage("Triage", flow)], {})
    start_and_wait(api, tmp_path, pipeline, title="Issue 7")
    assert llm.hits == []
    same(github.hits[-1].json()["body"], _block("issues-fixed-sent"), "comment", PATH.name)


def test_a_credential_needs_an_instance_with_a_token_and_a_secret_key(client: TestClient) -> None:
    refused = client.post(
        "/api/credentials/external",
        json={"type": "github_pat", "name": "GITHUB_TOKEN", "fields": {"value": "x"}},
    )
    assert refused.status_code == 409
    assert (
        refused.json()["detail"] == "Set OPENARTIFACT_API_TOKEN and OPENARTIFACT_SECRET_KEY first"
    )
    assert "`Set OPENARTIFACT_API_TOKEN and OPENARTIFACT_SECRET_KEY first`" in TEXT
