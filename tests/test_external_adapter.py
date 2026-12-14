"""The Claude Code adapter (ADR-116): the job it builds, the result it reads.

Building is checked for what must never happen (the prompt or a secret in an argument, a URL or a file; a token in the CLI's reach);
parsing is checked against a real transcript of ``claude -p --output-format stream-json`` (S0, against a stand-in of the model server).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from openartifact.agents.external import claude_code, job_script, opencode
from openartifact.agents.external.adapter import (
    BRING_IN_RULE,
    GIT_TOKEN_ENV,
    MODEL_KEY_ENV,
    RELAY_PORT,
    RELAY_SOCKET,
    AdapterError,
    AgentTask,
    CliAdapter,
    GitTarget,
)
from openartifact.agents.external.claude_code import ClaudeCodeAdapter
from openartifact.agents.external.opencode import OpenCodeAdapter
from openartifact.runtime.policy import OperatorLimits, policy_for
from openartifact.runtime.protocol import JobOutcome, StreamOutput

TRANSCRIPT = Path(__file__).parent / "fixtures" / "claude_code_stream_json_s0.jsonl"
KEY = "sk-ant-api03-SECRETSECRETSECRET"
TOKEN = "ghp_TOKENTOKENTOKEN0123456789"
PROMPT = "Reply with the single word pong"


def _order(task: AgentTask, **secrets: str | None) -> tuple[dict[str, Any], Any]:
    spec = ClaudeCodeAdapter().build(task, model_key=KEY, git_token=secrets.get("git_token"))
    return json.loads(spec.context_json), spec


# ── building ─────────────────────────────────────────────────────────


def test_the_adapter_is_a_cli_adapter_with_the_name_of_its_tools_directory() -> None:
    adapter: CliAdapter = ClaudeCodeAdapter()
    assert adapter.name == "claude-code"


def test_the_command_is_headless_stream_json_without_permission_prompts_and_with_a_turn_limit() -> (
    None
):
    order, _ = _order(AgentTask(PROMPT, max_turns=7))
    argv = order["cli"]["argv"]
    assert argv[0] == "/tools/claude-code/current/claude"
    assert argv[1:] == [
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--max-turns",
        "7",
        "--dangerously-skip-permissions",
        "--no-session-persistence",
        "--bare",
    ]
    assert order["echo_last"]["type"] == "result"


def test_a_task_without_max_turns_starts_the_cli_without_a_limit_of_turns() -> None:
    task = AgentTask(PROMPT)
    assert task.max_turns is None  # no silent default: only the author of the agent sets a limit
    assert "--max-turns" not in _order(task)[0]["cli"]["argv"]


def test_bare_is_the_default_and_a_trusted_repository_may_turn_it_off() -> None:
    assert "--bare" in _order(AgentTask(PROMPT))[0]["cli"]["argv"]
    assert "--bare" not in _order(AgentTask(PROMPT, bare=False))[0]["cli"]["argv"]


def test_the_prompt_goes_to_the_standard_input_never_into_an_argument() -> None:
    task = AgentTask(
        "Fix the bug in $(rm -rf /) 'quoted' \"double\"\nsecond line", model="claude-sonnet-4-5"
    )
    order, spec = _order(task)
    assert order["cli"]["stdin"] == task.prompt
    assert not any(
        task.prompt[:12] in argument or "rm -rf" in argument for argument in order["cli"]["argv"]
    )
    assert "rm -rf" not in spec.code  # the program is a constant: nothing of the task is in it


def test_the_model_key_is_in_the_job_environment_only_under_its_own_name() -> None:
    order, spec = _order(AgentTask(PROMPT))
    assert dict(spec.env) == {MODEL_KEY_ENV: KEY}
    assert order["cli"]["key_env"] == "ANTHROPIC_API_KEY"
    for place in (spec.code, spec.context_json, json.dumps(dict(spec.config))):
        assert KEY not in place
    assert KEY not in json.dumps(order["cli"]["env"])


def test_the_cli_never_updates_itself_and_sends_no_optional_traffic() -> None:
    env = _order(AgentTask(PROMPT))[0]["cli"]["env"]
    assert env["DISABLE_AUTOUPDATER"] == "1"
    assert env["DISABLE_UPDATES"] == "1"
    assert env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] == "1"


def test_a_gateway_is_a_plain_address_and_a_bearer_key_is_the_other_variable() -> None:
    order, _ = _order(AgentTask(PROMPT, base_url="http://oa-fnd-mock:8080"))
    assert order["cli"]["env"]["ANTHROPIC_BASE_URL"] == "http://oa-fnd-mock:8080"
    bearer = ClaudeCodeAdapter(key_variable="ANTHROPIC_AUTH_TOKEN").build(
        AgentTask(PROMPT), model_key=KEY
    )
    assert json.loads(bearer.context_json)["cli"]["key_env"] == "ANTHROPIC_AUTH_TOKEN"
    with pytest.raises(AdapterError, match="key variable"):
        ClaudeCodeAdapter(key_variable="LD_PRELOAD")


# ── the form of the key at a gateway (ADR-116, update of 2026-12-13) ──
# Claude Code sends ANTHROPIC_API_KEY as the header x-api-key and ANTHROPIC_AUTH_TOKEN as Authorization: Bearer; which one a gateway reads is
# the gateway's own matter (https://code.claude.com/docs/en/llm-gateway-connect.md, "Set the credential variable").

LITELLM = "http://litellm:4000"
GATEWAY_MODEL = "ai-hub/deepseek-v4-flash-sovereign"


def test_the_provider_anthropic_sends_the_key_as_an_api_key_and_the_bearer_provider_as_a_token() -> (
    None
):
    api = _order(AgentTask(PROMPT, provider="anthropic", base_url=LITELLM))[0]
    assert api["cli"]["key_env"] == "ANTHROPIC_API_KEY"
    bearer, spec = _order(AgentTask(PROMPT, provider="anthropic-bearer", base_url=LITELLM))
    assert bearer["cli"]["key_env"] == "ANTHROPIC_AUTH_TOKEN"
    assert bearer["cli"]["env"]["ANTHROPIC_BASE_URL"] == LITELLM
    # either way the key is in the environment of the CLI under that one name and nowhere else
    assert dict(spec.env) == {MODEL_KEY_ENV: KEY}
    for place in (
        spec.code,
        spec.context_json,
        json.dumps(bearer["cli"]["env"]),
        json.dumps(bearer["cli"]["argv"]),
    ):
        assert KEY not in place
    assert (
        "ANTHROPIC_API_KEY" not in bearer["cli"]["env"]
        and "ANTHROPIC_AUTH_TOKEN" not in bearer["cli"]["env"]
    )


def test_no_provider_named_keeps_the_key_form_of_the_adapter() -> None:
    assert _order(AgentTask(PROMPT))[0]["cli"]["key_env"] == "ANTHROPIC_API_KEY"
    kept = ClaudeCodeAdapter(key_variable="ANTHROPIC_AUTH_TOKEN").build(
        AgentTask(PROMPT), model_key=KEY
    )
    assert json.loads(kept.context_json)["cli"]["key_env"] == "ANTHROPIC_AUTH_TOKEN"


def test_the_bearer_provider_needs_a_gateway_and_an_unknown_provider_is_refused() -> None:
    with pytest.raises(AdapterError, match="needs the address of the model server"):
        ClaudeCodeAdapter().build(AgentTask(PROMPT, provider="anthropic-bearer"), model_key=KEY)
    with pytest.raises(AdapterError, match="provider evil is not supported"):
        ClaudeCodeAdapter().build(
            AgentTask(PROMPT, provider="evil", base_url=LITELLM), model_key=KEY
        )


def test_the_model_of_a_gateway_is_free_text_with_slashes_and_is_passed_as_it_is() -> None:
    order, _ = _order(
        AgentTask(PROMPT, provider="anthropic-bearer", base_url=LITELLM, model=GATEWAY_MODEL)
    )
    argv = order["cli"]["argv"]
    assert argv[argv.index("--model") + 1] == GATEWAY_MODEL


@pytest.mark.parametrize(
    ("task", "message"),
    [
        (AgentTask(""), "prompt"),
        (AgentTask("x" * 200_001), "prompt"),
        (AgentTask(PROMPT, model="--evil"), "model"),
        (AgentTask(PROMPT, model="a b"), "model"),
        (AgentTask(PROMPT, max_turns=0), "turns"),
        (AgentTask(PROMPT, max_turns=1000), "turns"),
        (AgentTask(PROMPT, base_url="http://user:pw@host"), "address"),
        (AgentTask(PROMPT, base_url="file:///etc/passwd"), "address"),
        (AgentTask(PROMPT, timeout_seconds=0), "time"),
    ],
)
def test_a_task_that_would_put_something_else_on_the_command_line_is_refused(
    task: AgentTask, message: str
) -> None:
    with pytest.raises(AdapterError, match=message):
        ClaudeCodeAdapter().build(task, model_key=KEY)


def test_the_job_asks_for_what_it_needs_and_the_policy_decides_the_rest() -> None:
    _, spec = _order(AgentTask(PROMPT, timeout_seconds=120))
    assert dict(spec.config) == {"timeout_seconds": 120, "network": True}


# ── the relay (ADR-184): the job asks the runner for it and its order tells the job script to start the bridge ──

ADAPTERS = [ClaudeCodeAdapter, OpenCodeAdapter]


@pytest.mark.parametrize("adapter_class", ADAPTERS)
def test_a_run_that_uses_the_relay_asks_the_runner_for_it_and_its_order_has_the_block_the_job_script_takes(
    adapter_class: Any,
) -> None:
    spec = adapter_class().build(AgentTask(PROMPT, relay=True, timeout_seconds=120), model_key=KEY)
    order = json.loads(spec.context_json)
    assert dict(spec.config) == {"timeout_seconds": 120, "network": True, "relay": True}
    assert order["relay"] == {"port": RELAY_PORT, "socket": RELAY_SOCKET}
    job_script.check_order(order)  # the script that runs the order accepts the block
    # the policy turns the request into the runner's flag, and into nothing else
    policy = policy_for(
        "external_agent", spec.config, OperatorLimits(external_network_allowed=True)
    )
    assert (policy.relay, policy.network, policy.job_kind) == (True, True, "agent")
    # the block is a port and a place: no token, no key and no address of a model server travel in it
    assert set(order["relay"]) == {"port", "socket"}
    assert "oar_" not in spec.context_json and KEY not in spec.context_json


@pytest.mark.parametrize("adapter_class", ADAPTERS)
def test_a_run_that_does_not_use_the_relay_has_no_relay_in_its_order_or_its_settings(
    adapter_class: Any,
) -> None:
    spec = adapter_class().build(AgentTask(PROMPT, timeout_seconds=120), model_key=KEY)
    assert "relay" not in json.loads(spec.context_json)
    assert dict(spec.config) == {
        "timeout_seconds": 120,
        "network": True,
    }  # today's job to the letter
    assert (
        policy_for(
            "external_agent", spec.config, OperatorLimits(external_network_allowed=True)
        ).relay
        is False
    )


@pytest.mark.parametrize("adapter_class", ADAPTERS)
def test_the_relay_changes_nothing_else_of_the_order(adapter_class: Any) -> None:
    plain = json.loads(adapter_class().build(AgentTask(PROMPT), model_key=KEY).context_json)
    relayed = json.loads(
        adapter_class().build(AgentTask(PROMPT, relay=True), model_key=KEY).context_json
    )
    assert relayed.pop("relay") == {"port": RELAY_PORT, "socket": RELAY_SOCKET}
    assert relayed == plain


@pytest.mark.parametrize("adapter_class", ADAPTERS)
def test_a_job_that_could_not_reach_the_relay_is_an_error_that_says_so_and_the_cli_gave_no_verdict(
    adapter_class: Any,
) -> None:
    said = "The relay is not reachable: there is no socket at /relay/relay.sock: the relay's volume is not mounted, or the application's relay is not running"
    step = json.dumps({"step": "relay", "ok": False, "error": said})
    outcome = JobOutcome(
        exit_code=job_script.EXIT_RELAY,
        stdout=StreamOutput(head=f"OA-STEP {step}\n", tail=f"OA-STEP {step}\n"),
    )
    result = adapter_class().parse(outcome)
    assert (
        result.error == f"The relay step failed: {said}"[:300] and result.error_kind == "no_result"
    )
    assert result.exit_code == job_script.EXIT_RELAY and result.is_error is True


# ── Claude Code through a provider that is maintained in the application (ADR-184, 5.4, increment 5) ──
# What the real CLI did, tried on 2026-12-14 with Claude Code 2.1.346 against a stand-in of the Messages API on 127.0.0.1:18484 and with the environment of
# these tests: one POST /v1/messages?beta=true with stream true, the model of --model unchanged, the token as Authorization: Bearer and no x-api-key; with
# CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 no HEAD /api/hello; and a subagent that Claude started asked for the model "claude-haiku-5-5" unless the
# variables of MODEL_VARIABLES named the run's model, which the relay would have refused with a 400.

TOKEN_OF_RUN = "oar_" + "T" * 43
RELAY_TASK = {"provider": "anthropic-bearer", "relay": True, "model": GATEWAY_MODEL}


def _relayed(**changes: Any) -> tuple[dict[str, Any], Any]:
    spec = ClaudeCodeAdapter().build(
        AgentTask(PROMPT, **{**RELAY_TASK, **changes}), model_key=TOKEN_OF_RUN
    )
    return json.loads(spec.context_json), spec


def test_claude_code_through_the_relay_calls_the_bridge_without_a_path_and_holds_the_token_as_its_bearer_credential() -> (
    None
):
    order, spec = _relayed()
    cli = order["cli"]
    # the bridge in the job, no /v1 (Claude Code adds /v1/messages itself), no trailing slash
    assert cli["env"]["ANTHROPIC_BASE_URL"] == f"http://127.0.0.1:{RELAY_PORT}"
    # the token of the run is the bearer credential, and ANTHROPIC_API_KEY is neither the key variable nor in the environment (both at once is what the CLI's own
    # page warns about: it would send two credentials)
    assert cli["key_env"] == "ANTHROPIC_AUTH_TOKEN"
    assert "ANTHROPIC_API_KEY" not in cli["env"] and "ANTHROPIC_AUTH_TOKEN" not in cli["env"]
    assert dict(spec.env) == {
        MODEL_KEY_ENV: TOKEN_OF_RUN
    }  # the job's secret is the token and nothing else
    assert order["relay"] == {"port": RELAY_PORT, "socket": RELAY_SOCKET}
    assert dict(spec.config) == {"timeout_seconds": 900, "network": True, "relay": True}
    # the token, which the job holds, is in the environment of the job script only: not in an argument, the order, the config or the program
    for place in (
        spec.code,
        spec.context_json,
        json.dumps(dict(spec.config)),
        json.dumps(cli["argv"]),
    ):
        assert TOKEN_OF_RUN not in place


def test_claude_code_through_the_relay_gets_the_model_of_the_run_unchanged_and_the_slashes_of_a_gateways_alias_stay() -> (
    None
):
    argv = _relayed()[0]["cli"]["argv"]
    assert argv[argv.index("--model") + 1] == GATEWAY_MODEL
    assert [a for a in argv if a == "--model"] == ["--model"]


def test_every_variable_that_makes_claude_code_ask_for_another_model_names_the_model_of_the_run() -> (
    None
):
    """The relay refuses any other model name (ADR-184, 7). A subagent that Claude starts with the alias ``haiku`` asked a stand-in for ``claude-haiku-5-5`` when
    the variables were not set (Claude Code 2.1.346, 2026-12-14), and the same run asked for the model of the run when they were."""
    env = _relayed()[0]["cli"]["env"]
    assert set(claude_code.MODEL_VARIABLES) == {
        "ANTHROPIC_DEFAULT_FABLE_MODEL",
        "ANTHROPIC_DEFAULT_OPUS_MODEL",
        "ANTHROPIC_DEFAULT_SONNET_MODEL",
        "ANTHROPIC_DEFAULT_HAIKU_MODEL",  # the background work, and the alias haiku
        "ANTHROPIC_SMALL_FAST_MODEL",  # deprecated name of the background model
        "CLAUDE_CODE_SUBAGENT_MODEL",
    }
    assert {name: env[name] for name in claude_code.MODEL_VARIABLES} == dict.fromkeys(
        claude_code.MODEL_VARIABLES, GATEWAY_MODEL
    )
    # a subagent may not name a model of its own: not in its definition, and not when Claude starts it
    assert env["CLAUDE_CODE_SUBAGENT_MODEL_FORCE"] == "1"
    # and nothing else of the environment names a model or a server: the order has the same keys as an own connection and these
    plain = _order(AgentTask(PROMPT, provider="anthropic-bearer", base_url=LITELLM))[0]["cli"][
        "env"
    ]
    assert set(env) - set(plain) == {
        *claude_code.MODEL_VARIABLES,
        "CLAUDE_CODE_SUBAGENT_MODEL_FORCE",
    }


def test_an_own_connection_sets_no_model_variable_and_is_the_order_it_always_was() -> None:
    env = _order(AgentTask(PROMPT, provider="anthropic-bearer", base_url=LITELLM, model="sonnet"))[
        0
    ]["cli"]["env"]
    assert set(env) == {
        "DISABLE_AUTOUPDATER",
        "DISABLE_UPDATES",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
        "ANTHROPIC_BASE_URL",
    }
    assert env["ANTHROPIC_BASE_URL"] == LITELLM


def test_the_model_of_a_provider_may_have_what_the_providers_list_has_and_the_settings_accept() -> (
    None
):
    assert (
        claude_code.PROVIDER_MODEL.pattern == opencode.GATEWAY_MODEL.pattern
    )  # (one rule: what is saved is run)
    for name in ("claude-sonnet-4-5", "vertex_ai/claude-sonnet-4-5@20250929", "a/b/c:1.5+x"):
        assert _relayed(model=name)[0]["cli"]["env"]["ANTHROPIC_DEFAULT_HAIKU_MODEL"] == name
    for bad in ("--evil", "a b", "", "-x", "a\nb"):
        with pytest.raises(AdapterError, match="model"):
            _relayed(model=bad)


def test_a_run_through_the_relay_has_no_address_of_its_own_and_needs_its_model() -> None:
    with pytest.raises(AdapterError, match="no address of its own: the relay is the model server"):
        _relayed(base_url=LITELLM)
    with pytest.raises(AdapterError, match="needs the model of the run"):
        _relayed(model=None)


def test_the_relay_flag_alone_leaves_claude_code_an_own_connection_as_it_is() -> None:
    """The flag only asks for the bridge: what the CLI calls is told by the provider, as for OpenCode (``test_the_relay_changes_nothing_else_of_the_order``)."""
    own = _order(AgentTask(PROMPT, provider="anthropic", base_url=LITELLM, relay=True))[0]
    assert own["cli"]["key_env"] == "ANTHROPIC_API_KEY"
    assert own["cli"]["env"]["ANTHROPIC_BASE_URL"] == LITELLM and "relay" in own


def test_the_relay_is_the_provider_the_engine_names_for_claude_code() -> None:
    from openartifact.agents import runtimes

    assert runtimes.RELAY_PROVIDER["claude_code"] == "anthropic-bearer"
    assert runtimes.RELAY_PROVIDER["claude_code"] in claude_code.KEY_OF_PROVIDER
    assert (
        claude_code.KEY_OF_PROVIDER[runtimes.RELAY_PROVIDER["claude_code"]]
        == "ANTHROPIC_AUTH_TOKEN"
    )


# ── git ──────────────────────────────────────────────────────────────


def _git_task(**changes: Any) -> AgentTask:
    git = GitTarget(
        "https://github.com/acme/widgets.git",
        **{"base": "main", "branch": "openartifact/run-abc123", **changes},
    )
    return AgentTask(PROMPT, git=git)


def test_the_token_is_in_the_job_environment_only_and_the_order_names_the_helper_not_the_token() -> (
    None
):
    order, spec = _order(_git_task(), git_token=TOKEN)
    assert dict(spec.env) == {MODEL_KEY_ENV: KEY, GIT_TOKEN_ENV: TOKEN}
    for place in (spec.code, spec.context_json, json.dumps(dict(spec.config))):
        assert TOKEN not in place
    assert order["git"]["askpass"] == "/usr/local/bin/oa-git-askpass"
    assert (
        order["git"]["url"] == "https://github.com/acme/widgets.git"
    )  # no user name, no password in it
    assert order["cli"]["cwd"] == "/workspace/repo"
    assert "AGENT_GIT_TOKEN" not in json.dumps(
        order["cli"]
    )  # nothing tells the CLI that a token exists


def test_a_run_without_a_repository_works_in_the_workspace_and_takes_no_token() -> None:
    order, _ = _order(AgentTask(PROMPT))
    assert order["git"] is None and order["cli"]["cwd"] == "/workspace"
    with pytest.raises(AdapterError, match="token"):
        ClaudeCodeAdapter().build(AgentTask(PROMPT), model_key=KEY, git_token=TOKEN)


@pytest.mark.parametrize(
    "changes",
    [
        {"url": "https://x-access-token:abc@github.com/a/b.git"},  # a credential in the address
        {"url": "git@github.com:a/b.git"},
        {"url": "http://github.com/a/b.git"},  # no token over plain http
        {"url": "https://github.com/a/b.git/"},
        {"url": "-oProxyCommand=evil"},
        {"branch": "main"},  # the run's branch is a new one, never the base
        {"branch": "../x"},
        {"branch": "-D"},
        {"branch": ""},
    ],
)
def test_a_repository_or_branch_that_could_leak_the_token_or_touch_the_base_is_refused(
    changes: dict[str, str],
) -> None:
    base: dict[str, Any] = {
        "url": "https://github.com/acme/widgets.git",
        "base": "main",
        "branch": "openartifact/run-1",
    }
    task = AgentTask(PROMPT, git=GitTarget(**{**base, **changes}))
    with pytest.raises(AdapterError):
        ClaudeCodeAdapter().build(task, model_key=KEY, git_token=TOKEN)


def test_a_branch_the_user_named_is_in_the_order_as_named_and_a_generated_one_is_not() -> None:
    order, _ = _order(_git_task(named=True, branch="export-csv"), git_token=TOKEN)
    assert (order["git"]["branch"], order["git"]["named"]) == ("export-csv", True)
    order, _ = _order(_git_task(), git_token=TOKEN)
    assert order["git"]["named"] is False


@pytest.mark.parametrize("name", ["-D", "a/../b", "x.lock", "x/", "a b", "x" * 102, ""])
def test_a_named_branch_that_is_no_branch_name_is_refused_with_the_rule(name: str) -> None:
    with pytest.raises(
        AdapterError, match="The branch is a branch name such as export-csv: it starts"
    ):
        ClaudeCodeAdapter().build(
            _git_task(named=True, branch=name), model_key=KEY, git_token=TOKEN
        )


def test_a_named_branch_that_is_the_base_is_refused() -> None:
    with pytest.raises(AdapterError, match="The run's branch must not be the base branch"):
        ClaudeCodeAdapter().build(
            _git_task(named=True, branch="main"), model_key=KEY, git_token=TOKEN
        )


def test_what_to_do_with_a_branch_that_is_missing_is_in_the_order_and_create_is_the_default() -> (
    None
):
    order, _ = _order(_git_task(named=True, branch="export-csv"), git_token=TOKEN)
    assert order["git"]["missing"] == "create"
    order, _ = _order(_git_task(named=True, branch="export-csv", missing="fail"), git_token=TOKEN)
    assert order["git"]["missing"] == "fail"
    assert job_script.check_order(order) is order  # the job accepts what the adapter builds


@pytest.mark.parametrize("missing", ["maybe", "", "Fail"])
def test_a_choice_for_a_missing_branch_that_is_neither_create_nor_fail_is_refused(
    missing: str,
) -> None:
    with pytest.raises(AdapterError, match="If the branch does not exist is create or fail"):
        ClaudeCodeAdapter().build(
            _git_task(named=True, branch="export-csv", missing=missing),
            model_key=KEY,
            git_token=TOKEN,
        )


@pytest.mark.parametrize("name", ["export-csv", "work/50", "integration/export.v2", "A1_b"])
def test_the_names_of_the_job_are_accepted_for_a_named_branch(name: str) -> None:
    order, _ = _order(_git_task(named=True, branch=name), git_token=TOKEN)
    assert order["git"]["branch"] == name


def test_a_repository_run_needs_its_token() -> None:
    with pytest.raises(AdapterError, match="token"):
        ClaudeCodeAdapter().build(_git_task(), model_key=KEY, git_token=None)


# ── parsing ──────────────────────────────────────────────────────────


def _outcome(
    text: str,
    *,
    exit_code: int | None = 0,
    tail: str | None = None,
    cut: bool = False,
    **changes: Any,
) -> JobOutcome:
    return JobOutcome(
        exit_code=exit_code,
        stdout=StreamOutput(head=text, tail=tail if tail is not None else text[-8192:], cut=cut),
        **changes,
    )


def test_the_real_transcript_is_read_into_a_small_result() -> None:
    result = ClaudeCodeAdapter().parse(_outcome(TRANSCRIPT.read_text()))
    assert result.text == "Done: I created hello.txt."
    assert (result.is_error, result.subtype, result.num_turns) == (False, "success", 2)
    assert result.cost_usd == pytest.approx(0.0012)
    assert (
        result.cli_version == "2.1.332"
    )  # from system/init, so the version is in every run's result
    assert result.model == "claude-sonnet-4-5"
    assert result.permission_denials == () and result.error is None
    assert result.usage["input_tokens"] == 200 and result.usage["output_tokens"] == 40


def test_the_result_event_decides_not_the_exit_code() -> None:
    text = TRANSCRIPT.read_text()
    assert ClaudeCodeAdapter().parse(_outcome(text, exit_code=1)).is_error is False
    failed = text.replace('"is_error":false', '"is_error":true').replace(
        '"subtype":"success"', '"subtype":"error_max_turns"'
    )
    result = ClaudeCodeAdapter().parse(_outcome(failed, exit_code=0))
    assert (result.is_error, result.subtype) == (True, "error_max_turns")


def test_a_run_without_a_result_event_is_an_error_whatever_the_exit_code_says() -> None:
    init = TRANSCRIPT.read_text().splitlines()[0]
    result = ClaudeCodeAdapter().parse(_outcome(init + "\n", exit_code=0))
    assert result.is_error is True and result.error is not None and "result" in result.error
    assert result.cli_version == "2.1.332"


def test_a_job_killed_for_its_memory_says_so_and_names_where_the_limit_is_set() -> None:
    init = TRANSCRIPT.read_text().splitlines()[0]
    result = ClaudeCodeAdapter().parse(_outcome(init + "\n", exit_code=-9, out_of_memory=True))
    assert result.is_error is True and result.error_kind == "no_result"
    assert result.error is not None
    assert "ran out of memory" in result.error
    assert "OPENARTIFACT_CODE_MEMORY_LIMIT_MB" in result.error
    assert "OPENARTIFACT_RUNNER_MEMORY_MAX_MB" in result.error


def test_the_last_line_survives_a_cut_in_the_middle_of_a_long_run() -> None:
    lines = TRANSCRIPT.read_text().splitlines()
    result_line = json.loads(lines[-1])
    echoed = "OA-LAST " + json.dumps(
        {k: v for k, v in result_line.items() if k not in ("modelUsage", "subagent_stats")}
    )
    head = lines[0] + "\n" + lines[1] + "\npartial"
    tail = "ial line\n" + echoed + "\n"
    result = ClaudeCodeAdapter().parse(_outcome(head, tail=tail, cut=True))
    assert result.text == "Done: I created hello.txt." and result.is_error is False
    assert result.cli_version == "2.1.332"


def test_the_permission_denials_are_named_compactly() -> None:
    text = TRANSCRIPT.read_text().replace(
        '"permission_denials":[]',
        '"permission_denials":[{"tool_name":"Bash","tool_use_id":"t1","tool_input":{"command":"rm -rf /"}}]',
    )
    result = ClaudeCodeAdapter().parse(_outcome(text))
    assert result.permission_denials == (
        "Bash",
    )  # the tool, not its input: the input may hold anything


def test_lines_that_are_not_events_are_ignored() -> None:
    noise = "not json\n{broken\n" + '{"type":"unknown","x":1}\n' + '"just a string"\n' + "[1,2]\n"
    result = ClaudeCodeAdapter().parse(_outcome(noise + TRANSCRIPT.read_text()))
    assert result.is_error is False and result.text == "Done: I created hello.txt."


def test_what_the_job_says_of_git_is_read() -> None:
    git = {
        "branch": "openartifact/run-1",
        "base": "main",
        "pushed": True,
        "commit": "a" * 40,
        "changed_files": ["hello.txt"],
        "diffstat": " hello.txt | 1 +",
    }
    result = ClaudeCodeAdapter().parse(
        _outcome(TRANSCRIPT.read_text() + "OA-GIT " + json.dumps(git) + "\n")
    )
    assert result.git is not None
    assert (result.git.pushed, result.git.commit, result.git.changed_files) == (
        True,
        "a" * 40,
        ("hello.txt",),
    )
    assert result.git.branch == "openartifact/run-1"
    assert (result.git.created, result.git.head) == (
        False,
        None,
    )  # a job that does not say it, did not create


def test_what_the_job_says_of_a_branch_it_created_is_read() -> None:
    git = {
        "branch": "export-csv",
        "base": "main",
        "pushed": True,
        "created": True,
        "commit": "a" * 40,
        "head": "a" * 40,
        "started_from": "b" * 40,
    }
    result = ClaudeCodeAdapter().parse(
        _outcome(TRANSCRIPT.read_text() + "OA-GIT " + json.dumps(git) + "\n")
    )
    assert result.git is not None
    assert (result.git.branch, result.git.created, result.git.head, result.git.started_from) == (
        "export-csv",
        True,
        "a" * 40,
        "b" * 40,
    )
    refused = {
        "branch": "export-csv",
        "pushed": False,
        "created": "yes",
        "head": 5,
        "started_from": ["x"],
    }
    result = ClaudeCodeAdapter().parse(
        _outcome(TRANSCRIPT.read_text() + "OA-GIT " + json.dumps(refused) + "\n")
    )
    assert result.git is not None and (result.git.created, result.git.head) == (False, None)
    assert (
        result.git.started_from is None
    )  # a job that does not say it, or says it wrongly, has none


def test_a_job_that_did_not_run_a_timeout_and_a_missing_cli_are_errors_with_their_reason() -> None:
    refused = ClaudeCodeAdapter().parse(
        JobOutcome(error="The sandbox runner is not reachable", error_kind="unavailable")
    )
    assert (refused.is_error, refused.error, refused.error_kind) == (
        True,
        "The sandbox runner is not reachable",
        "unavailable",
    )
    slow = ClaudeCodeAdapter().parse(JobOutcome(timed_out=True, exit_code=137, duration=900.0))
    assert slow.is_error and slow.timed_out and slow.error is not None and "time" in slow.error
    missing = ClaudeCodeAdapter().parse(
        _outcome(
            'OA-STEP {"step":"cli","ok":false,"error":"not_installed","command":"/tools/claude-code/current/claude"}\n',
            exit_code=12,
        )
    )
    assert missing.is_error and missing.error is not None and "not installed" in missing.error
    cloned = ClaudeCodeAdapter().parse(
        _outcome(
            'OA-STEP {"step":"clone","ok":false,"error":"fatal: Authentication failed"}\n',
            exit_code=11,
        )
    )
    assert cloned.error is not None and "clone" in cloned.error


def test_the_target_and_the_operator_s_protected_names_are_in_the_order_and_a_bad_one_is_refused() -> (
    None
):
    order, _ = _order(
        _git_task(
            named=True, branch="export-csv", target="integration/export", protected=("release",)
        ),
        git_token=TOKEN,
    )
    assert (order["git"]["target"], order["git"]["protected"]) == (
        "integration/export",
        ["release"],
    )
    order, _ = _order(_git_task(), git_token=TOKEN)
    assert (order["git"]["target"], order["git"]["protected"]) == ("", [])
    for changes, rule in (
        ({"target": "a b"}, "The target is a branch name such as export-csv: it starts"),
        (
            {"target": "openartifact/run-abc123"},
            "The run's target must not be the run's own branch",
        ),
        ({"protected": ("a b",)}, "The operator's protected branch names are not usable"),
        ({"bring_in": True}, BRING_IN_RULE),  # no target
        ({"bring_in": True, "target": "integration"}, BRING_IN_RULE),  # no name of the user's
        ({"bring_in": True, "target": "integration", "named": True, "push": False}, BRING_IN_RULE),
    ):
        with pytest.raises(AdapterError, match=rule):
            ClaudeCodeAdapter().build(_git_task(**changes), model_key=KEY, git_token=TOKEN)


def test_bring_in_is_in_the_order_when_the_run_has_a_target_a_named_branch_and_pushes() -> None:
    task = _git_task(named=True, branch="export-csv", target="integration", bring_in=True)
    order, _ = _order(task, git_token=TOKEN)
    assert order["git"]["bring_in"] is True
    order, _ = _order(
        _git_task(named=True, branch="export-csv", target="integration"), git_token=TOKEN
    )
    assert order["git"]["bring_in"] is False


def test_what_the_job_says_of_the_merge_is_read_and_a_value_it_does_not_know_is_not_taken() -> None:
    git = 'OA-GIT {"branch":"b","pushed":false,"merged":"conflicts_left","conflicts":["a.py","dir/b.py"]}\n'
    said = ClaudeCodeAdapter().parse(_outcome(git)).git
    assert said is not None
    assert (said.merged, said.conflicts) == ("conflicts_left", ("a.py", "dir/b.py"))
    for merged in ('"later"', "5", "true", "null"):
        odd = f'OA-GIT {{"branch":"b","pushed":true,"merged":{merged},"conflicts":"a.py"}}\n'
        said = ClaudeCodeAdapter().parse(_outcome(odd)).git
        assert said is not None and (said.merged, said.conflicts) == (None, ())
    many = (
        'OA-GIT {"branch":"b","pushed":true,"conflicts":['
        + ",".join(f'"f{n}"' for n in range(80))
        + "]}\n"
    )
    said = ClaudeCodeAdapter().parse(_outcome(many)).git
    assert said is not None and len(said.conflicts) == 50


def test_what_the_job_says_of_the_target_is_read_and_a_value_of_a_wrong_kind_is_not_taken() -> None:
    git = (
        'OA-GIT {"branch":"b","pushed":true,"target":"integration","target_head":"0123abc",'
        '"target_contained":true,"ahead":2,"behind":0}\n'
    )
    said = ClaudeCodeAdapter().parse(_outcome(git)).git
    assert said is not None
    assert (said.target, said.target_head, said.target_contained) == (
        "integration",
        "0123abc",
        True,
    )
    assert (said.ahead, said.behind) == (2, 0)
    wrong = 'OA-GIT {"branch":"b","pushed":true,"target":5,"target_head":"","target_contained":"yes","ahead":true,"behind":-1}\n'
    said = ClaudeCodeAdapter().parse(_outcome(wrong)).git
    assert said is not None
    assert (said.target, said.target_head, said.target_contained) == (None, None, None)
    assert (said.ahead, said.behind) == (None, None)
