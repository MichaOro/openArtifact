"""An agent node whose runtime is a coding-agent CLI (ADR-116, addendum 2): the prompt and the references, the secrets and their masking,
the result and its data, every way it fails and what a dry run does. The runner is a stand-in (as in ``test_external_service.py``)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from openartifact.agents.resolve import freeze
from openartifact.agents.schemas import AgentConfig
from openartifact.credentials.store import SecretResolveError
from openartifact.engine.context import NodeIndex, RunContext, RunView
from openartifact.engine.executors import Limits, _agent
from openartifact.runtime.protocol import JobOutcome, StreamOutput
from tests.test_external_service import KEY, TOKEN, TRANSCRIPT, StandIn, _ok

GIT_LINE = 'OA-GIT {"branch":"openartifact/run-1","base":"main","pushed":true,"commit":"abc1234"}\n'
SECRETS = {"ANTHROPIC_KEY": KEY, "GITHUB_TOKEN": TOKEN}


async def _resolve(names: Sequence[str]) -> dict[str, str]:
    missing = [n for n in names if n not in SECRETS]
    if missing:
        raise SecretResolveError(f"The secret {missing[0]} is not stored")
    return {n: SECRETS[n] for n in names}


def _node(settings: dict[str, Any] | None = None, **node: Any) -> dict[str, Any]:
    config = AgentConfig(
        **{
            "runtime": "claude_code",
            "ext_provider": "anthropic",
            "ext_secret": "ANTHROPIC_KEY",
            "model": "sonnet",
            "user_prompt": "Fix: ${input.ticket}",
            "system_prompt_enabled": True,
            "system_prompt": "Be careful.",
            "inputs": [{"name": "ticket", "required": True}],
            "push": False,
            **(settings or {}),
        }
    ).model_dump()
    agent = {"id": "a1", "name": "Coder", "active": True, "version": 4, "config": config}
    node_config = {"agent_id": "a1", "inputs": "ticket = ${var.ticket}", **node}
    return {
        "id": "n1node",
        "name": "Code",
        "kind": "agent",
        "config": node_config,
        "agent": freeze(agent, node_config, {}),
    }


VIEW = RunView(
    RunContext(
        {
            "vars": {"ticket": "Login is broken"},
            "card": {"repository": "https://github.com/acme/site"},
        }
    ),
    NodeIndex(),
)


def _limits(runtime: StandIn, **extra: Any) -> Limits:
    return Limits(runtime=runtime, secrets=_resolve, external_agents_network_allowed=True, **extra)


async def test_a_pass_returns_the_answer_with_the_runtime_the_cli_version_and_the_resolved_prompt() -> (
    None
):
    runtime = StandIn(_ok(TRANSCRIPT))
    result = await _agent(_node(), _limits(runtime), VIEW)
    assert (result.outcome, result.output) == ("pass", "Done: I created hello.txt.")
    data = result.data or {}
    assert (data["runtime"], data["cli_version"], data["model"], data["agent_version"]) == (
        "claude_code",
        "2.1.332",
        "claude-sonnet-4-5",  # the model the CLI reports it ran, not the alias that was asked for
        4,
    )
    assert data["usage"]["turns"] is not None
    detail = result.detail or {}
    assert detail["runtime"] == "claude_code" and detail["cli_version"] == "2.1.332"
    assert (
        detail["system_prompt"] == "Be careful." and detail["user_prompt"] == "Fix: Login is broken"
    )
    [job] = runtime.jobs
    order = json.loads(job.context_json or "{}")
    assert (
        order["cli"]["stdin"] == "Be careful.\n\nFix: Login is broken"
    )  # the system prompt in front
    assert "--model" in order["cli"]["argv"] and "sonnet" in order["cli"]["argv"]
    assert "--bare" in order["cli"]["argv"]  # the default
    assert order["git"] is None
    assert dict(job.env) == {"AGENT_MODEL_KEY": KEY}


async def test_the_repository_may_be_a_reference_the_run_pushes_by_default_and_the_git_result_is_in_the_data() -> (
    None
):
    runtime = StandIn(_ok(TRANSCRIPT + GIT_LINE))
    node = _node(
        {
            "repo": "${card.repository}",
            "git_secret": "GITHUB_TOKEN",
            "base": "develop",
            "push": None,
        }
    )
    result = await _agent(node, _limits(runtime), VIEW)
    assert result.outcome == "pass", result.reason
    [job] = runtime.jobs
    git = json.loads(job.context_json or "{}")["git"]
    assert (git["url"], git["base"], git["push"]) == (
        "https://github.com/acme/site",
        "develop",
        True,
    )
    assert git["branch"].startswith("openartifact/run-")
    assert dict(job.env) == {"AGENT_MODEL_KEY": KEY, "AGENT_GIT_TOKEN": TOKEN}
    assert (result.data or {})["git"]["branch"] == "openartifact/run-1"
    assert (result.data or {})["git"]["commit"] == "abc1234" and (result.data or {})["git"][
        "pushed"
    ] is True


async def test_a_secret_that_comes_back_in_the_answer_is_masked_in_every_part_of_the_result() -> (
    None
):
    echoed = TRANSCRIPT.replace("Done: I created hello.txt.", f"Done with {KEY}")
    result = await _agent(_node(), _limits(StandIn(_ok(echoed))), VIEW)
    assert result.outcome == "pass"
    assert KEY not in result.output and "***" in result.output
    assert KEY not in json.dumps(result.data) + json.dumps(result.detail)


async def test_a_missing_secret_fails_as_credentials_missing_before_any_job_starts() -> None:
    runtime = StandIn()
    node = _node({"ext_secret": "NOT_STORED", "push": False})
    result = await _agent(node, _limits(runtime), VIEW)
    assert (result.outcome, result.error_kind) == ("fail", "credentials_missing")
    assert result.reason == "The secret NOT_STORED is not stored" and runtime.jobs == []


async def test_a_keyless_opencode_run_needs_no_secret_and_names_its_version() -> None:
    text = "".join(
        json.dumps(e) + "\n"
        for e in (
            {"type": "step_start", "part": {}},
            {"type": "text", "part": {"text": "pong"}},
            {
                "type": "step_finish",
                "part": {"reason": "stop", "tokens": {"input": 3, "output": 1}, "cost": 0},
            },
        )
    )
    runtime = StandIn(_ok('OA-STEP {"step":"version","version":"1.19.6","ok":true}\n' + text))
    node = _node(
        {
            "runtime": "opencode",
            "ext_provider": "opencode",
            "ext_secret": None,
            "model": "opencode/deepseek-v4.1-flash-free",
        }
    )
    result = await _agent(node, _limits(runtime), VIEW)
    assert (result.outcome, result.output) == ("pass", "pong"), result.reason
    assert (result.data or {})["cli_version"] == "1.19.6"
    assert (result.data or {})["runtime"] == "opencode"
    assert dict(runtime.jobs[0].env) == {}  # no key was sent


async def test_the_network_switch_off_fails_the_node_and_names_the_setting() -> None:
    runtime = StandIn()
    result = await _agent(_node(), Limits(runtime=runtime, secrets=_resolve), VIEW)
    assert (result.outcome, result.error_kind) == ("fail", "permission_denied")
    assert (
        result.reason is not None
        and "OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED" in result.reason
    )
    assert runtime.jobs == []


async def test_a_cli_that_is_not_installed_points_to_the_settings_page() -> None:
    step = 'OA-STEP {"step":"cli","ok":false,"error":"not_installed"}\n'
    result = await _agent(_node(), _limits(StandIn(_ok(step))), VIEW)
    assert result.outcome == "fail"
    assert (
        result.reason
        == "Claude Code is not installed yet. Install it in Settings, Run limits (Runtimes)"
    )
    assert (result.data or {})["runtime"] == "claude_code"


async def test_a_verdict_of_the_cli_that_says_error_and_a_timeout_have_their_error_kinds() -> None:
    failing = TRANSCRIPT.replace('"is_error":false', '"is_error":true')
    result = await _agent(_node(), _limits(StandIn(_ok(failing))), VIEW)
    assert (result.outcome, result.error_kind) == ("fail", "script_failed")
    late = JobOutcome(exit_code=None, timed_out=True, stdout=StreamOutput(), stderr=StreamOutput())
    result = await _agent(_node(), _limits(StandIn(late)), VIEW)
    assert (result.outcome, result.error_kind, result.reason) == (
        "fail",
        "timeout",
        "The run exceeded its time limit",
    )


async def test_a_runner_that_refuses_the_job_gives_its_reason_with_its_kind() -> None:
    gone = JobOutcome(error="The runner is not reachable", error_kind="unavailable")
    result = await _agent(_node(), _limits(StandIn(gone)), VIEW)
    assert (result.outcome, result.error_kind, result.reason) == (
        "fail",
        "unavailable",
        "The runner is not reachable",
    )


async def test_without_a_runner_the_node_fails_and_says_why() -> None:
    result = await _agent(
        _node(), Limits(secrets=_resolve, external_agents_network_allowed=True), VIEW
    )
    assert (result.outcome, result.error_kind) == ("fail", "unavailable")
    assert result.reason is not None and "OPENARTIFACT_CODE_RUNTIME=unsandboxed" in result.reason


async def test_an_unresolved_reference_in_the_repository_fails_the_node_with_the_reference() -> (
    None
):
    node = _node({"repo": "${card.nothing}", "git_secret": "GITHUB_TOKEN"})
    runtime = StandIn()
    result = await _agent(node, _limits(runtime), VIEW)
    assert result.outcome == "fail" and "${card.nothing}" in (result.reason or "")
    assert runtime.jobs == []


async def test_a_dry_run_does_not_clone_push_or_spend_tokens_and_says_what_it_would_have_done() -> (
    None
):
    runtime = StandIn()
    view = RunView(VIEW.context, VIEW.index, dry_run=True)
    node = _node(
        {"repo": "https://github.com/acme/site", "git_secret": "GITHUB_TOKEN", "push": None}
    )
    result = await _agent(node, _limits(runtime), view)
    assert result.outcome == "pass" and runtime.jobs == []
    assert (
        result.reason
        == "Dry run: would have run Claude Code on the repository https://github.com/acme/site and push a new branch"
    )
    assert (result.data or {})["dry_run"] is True
