"""An agent node whose runtime is a coding-agent CLI (ADR-116, addendum 2): the prompt and the references, the secrets and their masking,
the result and its data, every way it fails and what a dry run does. The runner is a stand-in (as in ``test_external_service.py``)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from openartifact.agents import runtimes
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
    # `detail.turns` is the list of rounds the Trace draws: the count of the CLI must not take its name
    assert "turns" not in detail and isinstance(detail["num_turns"], int)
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


# ── the operator's own gateway (ADR-116, update of 2026-12-13) ──────

LITELLM_KEY = "sk-litellm-GATEWAYSECRETGATEWAYSECRET"
GATEWAY_MODEL = "ai-hub/deepseek-v4-flash-sovereign"
OPEN_PONG = "".join(
    json.dumps(e) + "\n"
    for e in (
        {"type": "step_start", "part": {}},
        {
            "type": "text",
            "part": {"text": f"pong {LITELLM_KEY}"},
        },  # an answer that repeats the key is masked
        {
            "type": "step_finish",
            "part": {"reason": "stop", "tokens": {"input": 3, "output": 1}, "cost": 0},
        },
    )
)


async def test_a_node_of_opencode_through_a_gateway_runs_the_custom_provider_and_keeps_the_key_in_the_environment() -> (
    None
):
    SECRETS["LITELLM_KEY"] = LITELLM_KEY
    try:
        runtime = StandIn(
            _ok('OA-STEP {"step":"version","version":"1.19.6","ok":true}\n' + OPEN_PONG)
        )
        node = _node(
            {
                "runtime": "opencode",
                "ext_provider": "openai-compatible",
                "ext_secret": "LITELLM_KEY",
                "ext_gateway": "http://litellm:4000/v1",
                "model": GATEWAY_MODEL,
            }
        )
        result = await _agent(node, _limits(runtime), VIEW)
    finally:
        del SECRETS["LITELLM_KEY"]
    assert result.outcome == "pass", result.reason
    assert LITELLM_KEY not in (result.output or "") and "pong" in (
        result.output or ""
    )  # masked in the answer
    [job] = runtime.jobs
    order = json.loads(job.context_json or "{}")
    assert order["cli"]["argv"][4:6] == ["-m", f"custom-gateway/{GATEWAY_MODEL}"]
    config = json.loads(order["cli"]["env"]["OPENCODE_CONFIG_CONTENT"])["provider"][
        "custom-gateway"
    ]
    assert config["options"] == {
        "baseURL": "http://litellm:4000/v1",
        "apiKey": "{env:OPENARTIFACT_GATEWAY_KEY}",
    }
    assert order["cli"]["key_env"] == "OPENARTIFACT_GATEWAY_KEY"
    assert dict(job.env) == {"AGENT_MODEL_KEY": LITELLM_KEY}
    assert LITELLM_KEY not in (job.context_json or "") and LITELLM_KEY not in job.code
    assert (result.data or {})[
        "model"
    ] == GATEWAY_MODEL  # what the user named, not the reference of the CLI
    assert LITELLM_KEY not in json.dumps(result.detail) and LITELLM_KEY not in json.dumps(
        result.data
    )


async def test_a_node_of_claude_code_with_a_bearer_provider_sends_the_key_as_the_token_to_the_gateway() -> (
    None
):
    SECRETS["LITELLM_KEY"] = LITELLM_KEY
    try:
        runtime = StandIn(_ok(TRANSCRIPT))
        node = _node(
            {
                "ext_provider": "anthropic-bearer",
                "ext_secret": "LITELLM_KEY",
                "ext_gateway": "http://litellm:4000",
                "model": GATEWAY_MODEL,
            }
        )
        result = await _agent(node, _limits(runtime), VIEW)
    finally:
        del SECRETS["LITELLM_KEY"]
    assert result.outcome == "pass", result.reason
    [job] = runtime.jobs
    order = json.loads(job.context_json or "{}")
    assert order["cli"]["key_env"] == "ANTHROPIC_AUTH_TOKEN"
    assert order["cli"]["env"]["ANTHROPIC_BASE_URL"] == "http://litellm:4000"
    assert order["cli"]["argv"][order["cli"]["argv"].index("--model") + 1] == GATEWAY_MODEL
    assert dict(job.env) == {"AGENT_MODEL_KEY": LITELLM_KEY}


async def test_a_run_of_a_provider_that_lacks_its_gateway_fails_before_any_job_with_the_reason() -> (
    None
):
    runtime = StandIn()
    node = _node({"ext_provider": "anthropic-bearer", "ext_gateway": None})
    result = await _agent(node, _limits(runtime), VIEW)
    assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
    assert "The provider anthropic-bearer needs the address of the model server" in (
        result.reason or ""
    )
    assert runtime.jobs == []


async def test_a_dry_run_names_the_gateway_and_never_a_secret() -> None:
    dry = RunView(VIEW.context, VIEW.index, dry_run=True)
    node = _node(
        {
            "runtime": "opencode",
            "ext_provider": "openai-compatible",
            "ext_gateway": "http://litellm:4000/v1",
            "model": GATEWAY_MODEL,
            "ext_secret": "ANTHROPIC_KEY",
        }
    )
    runtime = StandIn()
    result = await _agent(node, _limits(runtime), dry)
    assert result.outcome == "pass" and runtime.jobs == []
    assert (
        result.reason
        == f"Dry run: would have run OpenCode through the model server http://litellm:4000/v1 (model {GATEWAY_MODEL})"
    )  # (no repository: nothing is pushed)
    assert "ANTHROPIC_KEY" not in (result.reason or "") and KEY not in json.dumps(result.data)
    # an agent without a gateway says what it said before
    plain = await _agent(_node(), _limits(runtime), dry)
    assert plain.reason == "Dry run: would have run Claude Code"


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
        == "Claude Code is not installed yet. Install it in Settings, Personal (Runtimes)"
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


async def _argv_of(settings: dict[str, Any] | None) -> list[str]:
    runtime = StandIn(_ok(TRANSCRIPT))
    await _agent(_node(settings), _limits(runtime), VIEW)
    [job] = runtime.jobs
    argv: list[str] = json.loads(job.context_json or "{}")["cli"]["argv"]
    return argv


async def test_an_agent_without_max_turns_runs_without_a_limit_of_turns_and_a_set_one_is_passed() -> (
    None
):
    assert "--max-turns" not in await _argv_of(None)  # empty means no limit, not a hidden default
    argv = await _argv_of({"max_turns": 7})
    assert argv[argv.index("--max-turns") + 1] == "7"


async def test_a_run_that_hit_the_set_limit_of_turns_says_which_limit_it_was() -> None:
    *events, last = TRANSCRIPT.strip().splitlines()
    verdict = json.loads(last)
    assert verdict["type"] == "result"
    verdict.update(is_error=True, subtype="error_max_turns", result="")
    hit = "\n".join([*events, json.dumps(verdict)]) + "\n"
    result = await _agent(_node({"max_turns": 7}), _limits(StandIn(_ok(hit))), VIEW)
    assert (result.outcome, result.reason) == ("fail", "Claude Code reached its limit of 7 turns")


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


# ── a branch the user names (ADR-183, increments 1 and 2) ────────────

MISSING = "The branch export-csv does not exist in the repository, and the step is set to fail when it does not"
CHANGED = "The branch export-csv changed in the repository while the agent worked (a push or a deletion): nothing was pushed, so that nothing is overwritten"
NAMED_GIT_LINE = (
    'OA-GIT {"branch":"export-csv","base":"main","pushed":true,"created":true,'
    '"commit":"abc1234","head":"abc1234","started_from":"def5678"}\n'
)
PUSHING = {"repo": "${card.repository}", "git_secret": "GITHUB_TOKEN", "push": None}


def _view(card: dict[str, str] | None = None, ticket: str = "Login is broken") -> RunView:
    context = {
        "vars": {"ticket": ticket},
        "card": {"repository": "https://github.com/acme/site", **(card or {})},
    }
    return RunView(RunContext(context), NodeIndex())


async def _named_order(
    branch: str, view: RunView = VIEW, **settings: Any
) -> tuple[Any, dict[str, Any]]:
    runtime = StandIn(_ok(TRANSCRIPT + NAMED_GIT_LINE))
    result = await _agent(_node({**PUSHING, "branch": branch, **settings}), _limits(runtime), view)
    assert result.outcome == "pass", result.reason
    [job] = runtime.jobs
    return result, json.loads(job.context_json or "{}")["git"]


async def test_a_fixed_branch_is_the_name_of_the_run_s_branch_and_the_result_says_that_it_made_it() -> (
    None
):
    result, git = await _named_order("export-csv")
    assert (git["branch"], git["named"], git["base"], git["push"]) == (
        "export-csv",
        True,
        "main",
        True,
    )
    said = (result.data or {})["git"]
    assert (said["branch"], said["created"], said["head"], said["pushed"]) == (
        "export-csv",
        True,
        "abc1234",
        True,
    )
    assert said["started_from"] == "def5678"  # where the run started, as the job said it
    assert (said["commit"], said["base"], said["changed_files"]) == (
        "abc1234",
        "main",
        [],
    )  # the keys that were there stay
    assert (result.detail or {})["settings"]["branch"] == "export-csv"


async def test_the_branch_may_come_from_a_card_field_or_from_an_input_of_the_action() -> None:
    _, git = await _named_order("${card.slug}", _view({"slug": " export-csv "}))
    assert git["branch"] == "export-csv" and git["named"] is True
    _, git = await _named_order("fix/${input.ticket}", _view(ticket="T-41"))
    assert git["branch"] == "fix/T-41"


async def test_the_node_may_name_the_branch_for_itself_where_its_agent_names_none() -> None:
    runtime = StandIn(_ok(TRANSCRIPT + NAMED_GIT_LINE))
    node = _node(
        PUSHING, branch="export-csv"
    )  # a setting of the node's own is an override of the agent's
    result = await _agent(node, _limits(runtime), VIEW)
    assert result.outcome == "pass", result.reason
    assert json.loads(runtime.jobs[0].context_json or "{}")["git"]["branch"] == "export-csv"
    assert ((result.detail or {})["overrides"]) == {"branch": "export-csv"}


async def test_without_a_branch_or_with_a_field_that_is_empty_the_run_makes_its_own_name_as_before() -> (
    None
):
    for branch in (None, "${card.slug}"):
        runtime = StandIn(_ok(TRANSCRIPT + GIT_LINE))
        node = _node({**PUSHING, "branch": branch})
        result = await _agent(node, _limits(runtime), _view({"slug": "  "}))
        assert result.outcome == "pass", result.reason
        git = json.loads(runtime.jobs[0].context_json or "{}")["git"]
        assert git["branch"].startswith("openartifact/run-") and git["named"] is False
        assert (result.detail or {})["settings"]["branch"] is None
        said = (result.data or {})["git"]
        assert (said["created"], said["head"], said["started_from"]) == (
            False,
            None,
            None,
        )  # this job did not say that it made the branch, or where it started


async def test_a_branch_that_is_no_branch_name_fails_the_node_before_any_job_with_the_rule() -> (
    None
):
    for name in ("a b", "x.lock", "a/../b", "-x", "x/"):
        runtime = StandIn()
        node = _node({**PUSHING, "branch": "${card.slug}"})
        result = await _agent(node, _limits(runtime), _view({"slug": name}))
        assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
        assert result.reason is not None and result.reason.startswith(
            f"The branch {name} is not a branch name such as export-csv: it starts with a letter or digit"
        )
        assert runtime.jobs == []


async def test_a_branch_that_is_the_base_branch_fails_the_node_before_any_job_and_says_so() -> None:
    for base, branch in (("main", "main"), ("develop", "develop")):
        runtime = StandIn()
        node = _node({**PUSHING, "base": "${card.base}", "branch": "${card.slug}"})
        result = await _agent(node, _limits(runtime), _view({"base": base, "slug": branch}))
        assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
        assert (
            result.reason
            == f"The branch {branch} is the base branch: a run never pushes to it, so choose another name for its branch"
        )
        assert runtime.jobs == []
    runtime = StandIn()  # no base is main
    result = await _agent(
        _node({**PUSHING, "branch": "${card.slug}"}), _limits(runtime), _view({"slug": "main"})
    )
    assert result.outcome == "fail" and (result.reason or "").endswith(
        "so choose another name for its branch"
    )


async def test_a_branch_the_job_refuses_fails_the_step_with_the_plain_reason_before_and_after_the_agent_worked() -> (
    None
):
    git = json.dumps({"branch": "export-csv", "pushed": False, "reason": MISSING})
    # before: the job looked at the remote and stopped, the CLI never ran
    step = json.dumps({"step": "branch", "ok": False, "error": MISSING})
    early = f"OA-STEP {step}\nOA-GIT {git}\n"
    stopped = JobOutcome(
        exit_code=15, stdout=StreamOutput(head=early, tail=early), stderr=StreamOutput()
    )
    # after: the push expected the branch where the clone found it and was refused
    late = (
        TRANSCRIPT
        + "OA-GIT "
        + json.dumps(
            {
                "branch": "export-csv",
                "pushed": False,
                "commit": "abc1234",
                "started_from": "def5678",
                "reason": CHANGED,
            }
        )
        + "\n"
    )
    refused = JobOutcome(
        exit_code=15, stdout=StreamOutput(head=late, tail=late), stderr=StreamOutput()
    )
    for outcome, reason in ((stopped, MISSING), (refused, CHANGED)):
        result = await _agent(
            _node({**PUSHING, "branch": "export-csv"}), _limits(StandIn(outcome)), VIEW
        )
        assert (result.outcome, result.error_kind, result.reason) == ("fail", "refused", reason)
        said = (result.data or {})["git"]
        assert (said["branch"], said["pushed"], said["created"], said["head"]) == (
            "export-csv",
            False,
            False,
            None,
        )
    assert said["started_from"] == "def5678"


async def test_what_to_do_with_a_missing_branch_is_in_the_order_create_by_default() -> None:
    _, git = await _named_order("export-csv")
    assert git["missing"] == "create"
    _, git = await _named_order("export-csv", branch_missing="fail")
    assert git["missing"] == "fail" and git["named"] is True
    # a run that names no branch has nothing to be missing: the order says the default
    runtime = StandIn(_ok(TRANSCRIPT + GIT_LINE))
    result = await _agent(_node(PUSHING), _limits(runtime), VIEW)
    assert result.outcome == "pass", result.reason
    assert json.loads(runtime.jobs[0].context_json or "{}")["git"]["missing"] == "create"


async def test_the_node_may_choose_what_to_do_with_a_missing_branch_for_itself() -> None:
    runtime = StandIn(_ok(TRANSCRIPT + NAMED_GIT_LINE))
    node = _node({**PUSHING, "branch": "export-csv"}, branch_missing="fail")
    result = await _agent(node, _limits(runtime), VIEW)
    assert result.outcome == "pass", result.reason
    assert json.loads(runtime.jobs[0].context_json or "{}")["git"]["missing"] == "fail"
    assert (result.detail or {})["overrides"] == {"branch_missing": "fail"}
    assert (result.detail or {})["settings"]["branch_missing"] == "fail"


async def test_a_step_that_fails_when_the_branch_is_missing_needs_a_branch_before_any_job() -> None:
    reason = "The branch ${card.slug} resolved to an empty text: the card has no value for it, and the step fails when the branch does not exist"
    for empty in ({"slug": "  "}, {"slug": ""}):
        runtime = StandIn()
        node = _node({**PUSHING, "branch": "${card.slug}", "branch_missing": "fail"})
        result = await _agent(node, _limits(runtime), _view(empty))
        assert (result.outcome, result.error_kind, result.reason) == (
            "fail",
            "invalid_input",
            reason,
        )
        assert runtime.jobs == []
    runtime = StandIn()
    result = await _agent(
        _node({**PUSHING, "branch_missing": "fail"}), _limits(runtime), VIEW
    )  # no branch at all
    assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
    assert (
        result.reason
        == "The step fails when the branch does not exist, and no Branch is set: set the Branch"
    )
    assert runtime.jobs == []
    # a run without a repository has no branch to be missing
    runtime = StandIn(_ok(TRANSCRIPT))
    result = await _agent(_node({"branch_missing": "fail"}), _limits(runtime), VIEW)
    assert result.outcome == "pass", result.reason


async def test_a_push_that_failed_for_another_reason_does_not_become_a_refusal_of_the_branch() -> (
    None
):
    text = (
        TRANSCRIPT
        + 'OA-GIT {"branch":"export-csv","pushed":false,"commit":"abc1234","reason":"the push failed: boom"}\n'
    )
    outcome = JobOutcome(
        exit_code=14, stdout=StreamOutput(head=text, tail=text), stderr=StreamOutput()
    )
    result = await _agent(
        _node({**PUSHING, "branch": "export-csv"}), _limits(StandIn(outcome)), VIEW
    )
    assert (
        result.outcome == "pass" and (result.data or {})["git"]["reason"] == "the push failed: boom"
    )


async def test_a_dry_run_says_the_branch_and_what_happens_when_it_is_missing_and_a_run_without_a_name_says_as_before() -> (
    None
):
    dry = RunView(VIEW.context, VIEW.index, dry_run=True)
    runtime = StandIn()
    settings = {"repo": "https://github.com/acme/site", "git_secret": "GITHUB_TOKEN", "push": None}
    site = "Dry run: would have run Claude Code on the repository https://github.com/acme/site"
    for missing, how in (
        (None, "created from the base branch when it is missing"),
        ("create", "created from the base branch when it is missing"),
        ("fail", "the step fails when it is missing"),
    ):
        node = _node({**settings, "branch": "export-csv", "branch_missing": missing})
        result = await _agent(node, _limits(runtime), dry)
        assert result.outcome == "pass" and runtime.jobs == []
        assert result.reason == f"{site} and push the branch export-csv ({how})"
        assert (result.data or {})["would_have"].endswith(f"push the branch export-csv ({how})")
    result = await _agent(_node(settings), _limits(runtime), dry)
    assert result.reason == f"{site} and push a new branch"
    # a run that does not push creates nothing to say
    result = await _agent(
        _node({**settings, "push": False, "branch": "export-csv"}), _limits(runtime), dry
    )
    assert result.reason == site


# ── the target of the branch (ADR-183, increment 3) ──────────────────

TARGET_LINE = (
    'OA-GIT {"branch":"export-csv","base":"main","pushed":true,"created":false,"commit":"abc1234","head":"abc1234",'
    '"started_from":"def5678","target":"integration/export","target_head":"0123abc","target_contained":false,'
    '"ahead":2,"behind":3}\n'
)
TARGET_MISSING = "The target integration/export does not exist in the repository: the run has nothing to compare with or to bring in"
PROTECTED = "The branch release is protected by the operator (OPENARTIFACT_EXTERNAL_AGENTS_PROTECTED_BRANCHES): a run never pushes to it"


async def test_the_target_is_in_the_order_resolved_like_the_branch_and_the_result_says_how_the_branch_stands_to_it() -> (
    None
):
    runtime = StandIn(_ok(TRANSCRIPT + TARGET_LINE))
    node = _node({**PUSHING, "branch": "export-csv", "target": "${card.target}"})
    result = await _agent(node, _limits(runtime), _view({"target": " integration/export "}))
    assert result.outcome == "pass", result.reason
    git = json.loads(runtime.jobs[0].context_json or "{}")["git"]
    assert (git["branch"], git["target"]) == ("export-csv", "integration/export")
    said = (result.data or {})["git"]
    assert (said["target"], said["target_head"], said["target_contained"]) == (
        "integration/export",
        "0123abc",
        False,
    )
    assert (said["ahead"], said["behind"]) == (2, 3)
    assert (result.detail or {})["settings"]["target"] == "integration/export"
    assert (
        said["branch"] == "export-csv" and said["created"] is False
    )  # the keys that were there stay


async def test_the_target_may_be_fixed_or_from_an_input_and_the_node_may_set_it_for_itself() -> (
    None
):
    _, git = await _named_order("export-csv", target="integration")
    assert git["target"] == "integration"
    _, git = await _named_order("export-csv", _view(ticket="T-41"), target="work/${input.ticket}")
    assert git["target"] == "work/T-41"
    runtime = StandIn(_ok(TRANSCRIPT + NAMED_GIT_LINE))
    node = _node(
        {**PUSHING, "branch": "export-csv"}, target="integration"
    )  # an override of the node
    result = await _agent(node, _limits(runtime), VIEW)
    assert result.outcome == "pass", result.reason
    assert json.loads(runtime.jobs[0].context_json or "{}")["git"]["target"] == "integration"
    assert (result.detail or {})["overrides"] == {"target": "integration"}


async def test_without_a_target_or_with_a_field_that_is_empty_the_order_has_none_and_the_data_has_no_value() -> (
    None
):
    _, git = await _named_order("export-csv")
    assert git["target"] == ""
    for card in ({"target": ""}, {"target": "   "}):
        result, git = await _named_order("export-csv", _view(card), target="${card.target}")
        assert git["target"] == ""
        said = (result.data or {})["git"]
        assert (said["target"], said["target_head"], said["target_contained"]) == (None, None, None)
        assert (said["ahead"], said["behind"]) == (None, None)


async def test_a_target_that_is_no_branch_name_or_is_the_branch_itself_or_has_no_repository_fails_before_any_job() -> (
    None
):
    for name in ("a b", "x.lock", "a/../b", "-x", "x/"):
        runtime = StandIn()
        node = _node({**PUSHING, "branch": "export-csv", "target": "${card.t}"})
        result = await _agent(node, _limits(runtime), _view({"t": name}))
        assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
        assert result.reason is not None and result.reason.startswith(
            f"The target {name} is not a branch name such as export-csv: it starts with a letter or digit"
        )
        assert runtime.jobs == []
    runtime = StandIn()
    node = _node({**PUSHING, "branch": "${card.b}", "target": "${card.t}"})
    result = await _agent(node, _limits(runtime), _view({"b": "export-csv", "t": "export-csv"}))
    assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
    assert (
        result.reason
        == "The target export-csv is the branch of the run itself: choose another branch to compare with"
    )
    assert runtime.jobs == []
    result = await _agent(_node({"target": "integration"}), _limits(runtime), VIEW)  # no repository
    assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
    assert result.reason == "A target needs a repository: set the repository, or remove the target"
    assert runtime.jobs == []


async def test_a_target_the_job_does_not_find_fails_the_step_with_its_reason_as_a_refusal() -> None:
    git = json.dumps({"branch": "export-csv", "pushed": False, "reason": TARGET_MISSING})
    step = json.dumps({"step": "branch", "ok": False, "error": TARGET_MISSING})
    early = f"OA-STEP {step}\nOA-GIT {git}\n"
    stopped = JobOutcome(
        exit_code=15, stdout=StreamOutput(head=early, tail=early), stderr=StreamOutput()
    )
    node = _node({**PUSHING, "branch": "export-csv", "target": "integration/export"})
    result = await _agent(node, _limits(StandIn(stopped)), VIEW)
    assert (result.outcome, result.error_kind, result.reason) == ("fail", "refused", TARGET_MISSING)
    assert (result.data or {})["git"]["pushed"] is False


async def test_the_operator_s_protected_names_are_refused_as_the_branch_before_any_job_and_go_into_the_order() -> (
    None
):
    runtime = StandIn()
    node = _node({**PUSHING, "branch": "${card.b}"})
    result = await _agent(
        node, _limits(runtime, protected_branches=("staging", "release")), _view({"b": "release"})
    )
    assert (result.outcome, result.error_kind, result.reason) == ("fail", "refused", PROTECTED)
    assert runtime.jobs == []
    # another name goes through, and the job gets the list (it checks again, with the default branch of the remote)
    runtime = StandIn(_ok(TRANSCRIPT + NAMED_GIT_LINE))
    result = await _agent(
        node,
        _limits(runtime, protected_branches=("staging", "release")),
        _view({"b": "export-csv"}),
    )
    assert result.outcome == "pass", result.reason
    assert json.loads(runtime.jobs[0].context_json or "{}")["git"]["protected"] == [
        "staging",
        "release",
    ]
    # the target may be a protected name: it is only read
    runtime = StandIn(_ok(TRANSCRIPT + NAMED_GIT_LINE))
    node = _node({**PUSHING, "branch": "export-csv", "target": "release"})
    result = await _agent(node, _limits(runtime, protected_branches=("release",)), VIEW)
    assert result.outcome == "pass", result.reason
    assert json.loads(runtime.jobs[0].context_json or "{}")["git"]["target"] == "release"


async def test_a_dry_run_says_the_target_that_would_be_fetched() -> None:
    dry = RunView(VIEW.context, VIEW.index, dry_run=True)
    runtime = StandIn()
    settings = {"repo": "https://github.com/acme/site", "git_secret": "GITHUB_TOKEN", "push": None}
    site = "Dry run: would have run Claude Code on the repository https://github.com/acme/site"
    node = _node({**settings, "branch": "export-csv", "target": "integration/export"})
    result = await _agent(node, _limits(runtime), dry)
    assert result.outcome == "pass" and runtime.jobs == []
    assert result.reason == (
        f"{site} and push the branch export-csv (created from the base branch when it is missing), "
        "with the target integration/export fetched with its history"
    )
    result = await _agent(
        _node({**settings, "push": False, "target": "${card.t}"}), _limits(runtime), dry
    )
    assert result.reason == f"{site}, with the target ${{card.t}} fetched with its history"


# ── bring the target in (ADR-183, increment 3, package B) ────────────

MERGED_LINE = (
    'OA-GIT {"branch":"export-csv","base":"main","pushed":true,"created":false,"commit":"abc1234","head":"abc1234",'
    '"started_from":"def5678","target":"integration","target_head":"0123abc","target_contained":true,'
    '"ahead":2,"behind":0,"merged":"conflicts_resolved","conflicts":["export.py","docs/a.md"]}\n'
)
UNRESOLVED = "The merge of the target integration into the branch export-csv is not resolved (export.py): nothing was pushed, so that no conflict is sent"
UNRESOLVED_LINE = (
    'OA-GIT {"branch":"export-csv","pushed":false,"commit":null,"head":null,"started_from":"def5678","target":"integration",'
    '"target_head":"0123abc","target_contained":false,"ahead":1,"behind":1,"merged":"conflicts_left","conflicts":["export.py"],'
    f'"reason":"{UNRESOLVED}"' + "}\n"
)
BRING = {**PUSHING, "branch": "export-csv", "target": "integration", "bring_in": True}


async def test_bringing_the_target_in_is_in_the_order_the_settings_and_the_result_says_how_the_merge_ended() -> (
    None
):
    runtime = StandIn(_ok(TRANSCRIPT + MERGED_LINE))
    result = await _agent(_node(BRING), _limits(runtime), VIEW)
    assert result.outcome == "pass", result.reason
    git = json.loads(runtime.jobs[0].context_json or "{}")["git"]
    assert (git["bring_in"], git["target"], git["branch"], git["named"], git["push"]) == (
        True,
        "integration",
        "export-csv",
        True,
        True,
    )
    said = (result.data or {})["git"]
    assert (said["merged"], said["conflicts"]) == ("conflicts_resolved", ["export.py", "docs/a.md"])
    assert (said["target_contained"], said["pushed"]) == (True, True)
    assert (result.detail or {})["settings"]["bring_in"] is True
    # the control: without the setting the order says no, and the result of a job that did not merge says nothing of a merge
    runtime = StandIn(_ok(TRANSCRIPT + NAMED_GIT_LINE))
    result = await _agent(_node({**BRING, "bring_in": None}), _limits(runtime), VIEW)
    assert json.loads(runtime.jobs[0].context_json or "{}")["git"]["bring_in"] is False
    assert ((result.data or {})["git"]["merged"], (result.data or {})["git"]["conflicts"]) == (
        None,
        [],
    )


async def test_a_node_may_switch_bringing_the_target_in_on_for_itself() -> None:
    runtime = StandIn(_ok(TRANSCRIPT + MERGED_LINE))
    node = _node({**BRING, "bring_in": None}, bring_in=True)  # an override of the node
    result = await _agent(node, _limits(runtime), VIEW)
    assert result.outcome == "pass", result.reason
    assert json.loads(runtime.jobs[0].context_json or "{}")["git"]["bring_in"] is True
    assert (result.detail or {})["overrides"] == {"bring_in": True}


async def test_a_target_or_a_branch_that_a_card_field_leaves_empty_stops_a_merge_before_any_job() -> (
    None
):
    wording = "Bring in the target first needs a {what}"
    settings = {**PUSHING, "branch": "${card.b}", "target": "${card.t}", "bring_in": True}
    for card, what in (
        ({"b": "export-csv", "t": " "}, "Target to bring in: set the target, or switch it off"),
        (
            {"b": "", "t": "integration"},
            "Branch with a name, which the merge is made into and pushed",
        ),
    ):
        runtime = StandIn()
        result = await _agent(_node(settings), _limits(runtime), _view(card))
        assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
        assert result.reason is not None and result.reason.startswith(wording.format(what=what))
        assert "resolved to an empty text: the card has no value for it" in result.reason
        assert runtime.jobs == []


async def test_a_merge_that_is_not_pushed_is_refused_by_the_node_before_any_job() -> None:
    """The agent said push on; the node switches it off: the merge would be lost, so the step is refused with the same words as the editor."""
    runtime = StandIn()
    node = _node({**PUSHING, "branch": "export-csv", "target": "integration", "bring_in": True})
    node["agent"]["settings"]["push"] = (
        False  # (the frozen settings the engine runs; freezing would refuse it)
    )
    result = await _agent(node, _limits(runtime), VIEW)
    assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
    assert result.reason == runtimes.BRING_IN_NEEDS_PUSH
    assert runtime.jobs == []


async def test_a_merge_that_is_not_resolved_fails_the_step_as_a_script_failure_with_the_files_and_the_agent_s_words() -> (
    None
):
    early = f"OA-STEP {json.dumps({'step': 'merge', 'ok': False, 'error': 'the merge is not resolved'})}\n"
    text = TRANSCRIPT + early + UNRESOLVED_LINE
    stopped = JobOutcome(
        exit_code=16, stdout=StreamOutput(head=text, tail=text), stderr=StreamOutput()
    )
    result = await _agent(_node(BRING), _limits(StandIn(stopped)), VIEW)
    assert (result.outcome, result.error_kind, result.reason) == (
        "fail",
        "script_failed",
        UNRESOLVED,
    )
    said = (result.data or {})["git"]
    assert (said["merged"], said["conflicts"], said["pushed"]) == (
        "conflicts_left",
        ["export.py"],
        False,
    )
    assert said["head"] is None and said["commit"] is None
    assert (
        result.output == "Done: I created hello.txt."
    )  # what the agent said is kept for the reader


async def test_a_target_that_could_not_be_merged_at_all_fails_the_step_with_the_job_s_reason() -> (
    None
):
    why = "The target integration could not be merged into the branch export-csv: fatal: refusing to merge unrelated histories"
    line = json.dumps(
        {"branch": "export-csv", "pushed": False, "reason": why, "target": "integration"}
    )
    early = f"OA-STEP {json.dumps({'step': 'merge', 'ok': False, 'error': why})}\nOA-GIT {line}\n"
    stopped = JobOutcome(
        exit_code=16, stdout=StreamOutput(head=early, tail=early), stderr=StreamOutput()
    )
    result = await _agent(_node(BRING), _limits(StandIn(stopped)), VIEW)
    assert (result.outcome, result.error_kind, result.reason) == ("fail", "script_failed", why)
    assert (result.data or {})["git"]["merged"] is None


async def test_a_dry_run_says_that_the_target_would_be_brought_in_first() -> None:
    dry = RunView(VIEW.context, VIEW.index, dry_run=True)
    runtime = StandIn()
    result = await _agent(_node(BRING), _limits(runtime), dry)
    assert result.outcome == "pass" and runtime.jobs == []
    assert result.reason == (
        "Dry run: would have run Claude Code on the repository ${card.repository} and push the branch export-csv "
        "(created from the base branch when it is missing), with the target integration fetched with its history "
        "and merged into the branch first (a conflict is left for the agent)"
    )
    result = await _agent(_node({**BRING, "bring_in": None}), _limits(runtime), dry)
    assert result.reason is not None and not result.reason.endswith(
        "(a conflict is left for the agent)"
    )


def _from_run(settings: dict[str, Any], **node: Any) -> dict[str, Any]:
    """A node whose agent declares the input ``work_branch`` that the pipeline maps from the variable ``wb`` (what an earlier step made)."""
    inputs = [{"name": "ticket", "required": True}, {"name": "work_branch", "required": False}]
    return _node(
        {**PUSHING, "inputs": inputs, **settings},
        inputs="ticket = ${var.ticket}\nwork_branch = ${var.wb}",
        **node,
    )


def _view_with(wb: str) -> RunView:
    context = {
        "vars": {"ticket": "Login is broken", "wb": wb},
        "card": {"repository": "https://github.com/acme/site"},
    }
    return RunView(RunContext(context), NodeIndex())


async def test_a_branch_from_the_run_is_the_name_of_the_branch_the_step_works_on() -> None:
    runtime = StandIn(_ok(TRANSCRIPT + NAMED_GIT_LINE))
    node = _from_run({"branch": "${input.work_branch}"})
    result = await _agent(node, _limits(runtime), _view_with("feature/from-step"))
    assert result.outcome == "pass", result.reason
    git = json.loads(runtime.jobs[0].context_json or "{}")["git"]
    assert (git["branch"], git["named"]) == ("feature/from-step", True)
    assert (result.detail or {})["settings"]["branch"] == "feature/from-step"


async def test_a_base_branch_and_a_target_from_the_run_are_resolved_for_the_order() -> None:
    runtime = StandIn(_ok(TRANSCRIPT + NAMED_GIT_LINE))
    node = _from_run(
        {"branch": "export-csv", "base": "${input.work_branch}", "target": "${input.work_branch}"}
    )
    result = await _agent(node, _limits(runtime), _view_with("develop"))
    assert result.outcome == "pass", result.reason
    git = json.loads(runtime.jobs[0].context_json or "{}")["git"]
    assert (git["base"], git["target"]) == ("develop", "develop")


async def test_a_value_of_the_run_that_is_empty_or_no_branch_name_fails_the_step_before_any_job() -> (
    None
):
    for key, label in (("branch", "branch"), ("base", "base branch"), ("target", "target")):
        settings = {"branch": "export-csv", key: "${input.work_branch}"}
        runtime = StandIn()
        result = await _agent(_from_run(settings), _limits(runtime), _view_with("  "))
        assert (result.outcome, result.error_kind) == ("fail", "invalid_input"), key
        assert result.reason is not None
        assert (
            f"The {label} ${{input.work_branch}} resolved to an empty text: the input has no value"
            in result.reason
        ), (key, result.reason)
        assert runtime.jobs == [], key
    # a name that is no branch name is refused with its own words, never passed on (and the default branch is never used instead)
    for key, said in (
        ("branch", "The branch bad..name is not"),
        ("base", "The base branch bad name is not a branch name"),
        ("target", "The target bad..name is not"),
    ):
        settings = {"branch": "export-csv", key: "${input.work_branch}"}
        runtime = StandIn()
        bad = "bad name" if key == "base" else "bad..name"
        result = await _agent(_from_run(settings), _limits(runtime), _view_with(bad))
        assert (result.outcome, result.error_kind) == ("fail", "invalid_input"), key
        assert result.reason is not None and result.reason.startswith(said), (key, result.reason)
        assert runtime.jobs == [], key


async def test_a_node_that_overrides_the_settings_with_a_value_of_the_run_gets_the_same_resolution() -> (
    None
):
    """The agent sets none of them: the node's own override is what the order is made of, with the strict rule for an empty value."""
    runtime = StandIn(_ok(TRANSCRIPT + NAMED_GIT_LINE))
    node = _from_run({"repo": None}, repo="${input.work_branch}", branch="export-csv")
    result = await _agent(node, _limits(runtime), _view_with("https://github.com/acme/other"))
    assert result.outcome == "pass", result.reason
    assert (result.detail or {})["settings"]["repo"] == "https://github.com/acme/other"
    runtime = StandIn(_ok(TRANSCRIPT + NAMED_GIT_LINE))
    node = _from_run({}, branch="${input.work_branch}", target="${input.work_branch}")
    result = await _agent(node, _limits(runtime), _view_with("develop"))
    assert result.outcome == "fail" and result.reason is not None
    assert "develop" in result.reason, result.reason  # the value of the run is what is judged
    runtime = StandIn(_ok(TRANSCRIPT + NAMED_GIT_LINE))
    node = _from_run({"branch": "export-csv"}, base="${input.work_branch}")
    result = await _agent(node, _limits(runtime), _view_with("develop"))
    assert result.outcome == "pass", result.reason
    git = json.loads(runtime.jobs[0].context_json or "{}")["git"]
    assert (git["branch"], git["base"]) == ("export-csv", "develop")
    for key, label in (("branch", "branch"), ("base", "base branch"), ("target", "target")):
        empty = StandIn()
        result = await _agent(
            _from_run({"branch": "export-csv"}, **{key: "${input.work_branch}"}),
            _limits(empty),
            _view_with("  "),
        )
        assert (result.outcome, result.error_kind) == ("fail", "invalid_input"), key
        assert result.reason is not None and (
            f"The {label} ${{input.work_branch}} resolved to an empty text" in result.reason
        ), (key, result.reason)
        assert empty.jobs == [], key


async def test_a_branch_that_a_card_field_leaves_empty_still_gets_a_name_of_its_own() -> None:
    """Unchanged: only a value of the run is strict; an empty card field names no branch and the run makes its own."""
    runtime = StandIn(_ok(TRANSCRIPT + GIT_LINE))
    node = _node({**PUSHING, "branch": "${card.slug}"})
    result = await _agent(node, _limits(runtime), _view({"slug": ""}))
    assert result.outcome == "pass", result.reason
    assert json.loads(runtime.jobs[0].context_json or "{}")["git"]["named"] is False


async def test_a_failed_step_keeps_the_end_of_the_cli_output_in_its_data_and_a_pass_keeps_none() -> (
    None
):
    stderr = "boom: model server said 502\nretrying\nUnexpected server error. Check server logs\n"
    failing = JobOutcome(
        exit_code=1,
        stdout=StreamOutput(tail='OA-STEP {"step":"cli","ok":true,"exit_code":1}\n'),
        stderr=StreamOutput(tail=stderr),
    )
    result = await _agent(_node(), _limits(StandIn(failing)), VIEW)
    assert result.outcome == "fail"
    assert (result.data or {})["cli_output_end"] == stderr.strip()
    assert (result.reason or "").startswith("The CLI printed no result event (exit status 1)")
    assert len(result.reason or "") < 400, "the reason stays the adapter's short sentence"
    passed = await _agent(_node(), _limits(StandIn(_ok(TRANSCRIPT, stderr="a warning\n"))), VIEW)
    assert passed.outcome == "pass" and "cli_output_end" not in (passed.data or {})
