"""The OpenCode adapter (ADR-116): the job it builds, the result it reads.

Parsing is checked against two **real** outputs of ``opencode run --format json`` (OpenCode 1.19.6, 2026-11-30): a ping with a free
model, and a run that could not reach the network. The rest of the cases change those lines, never invent a format.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from openartifact.agents.external import job_script
from openartifact.agents.external.adapter import (
    GIT_TOKEN_ENV,
    MODEL_KEY_ENV,
    RELAY_PORT,
    RELAY_SOCKET,
    AdapterError,
    AgentTask,
    CliAdapter,
    GitTarget,
)
from openartifact.agents.external.opencode import DEFAULT_MODEL, OpenCodeAdapter
from openartifact.runtime.policy import PROFILES
from openartifact.runtime.protocol import JobOutcome, StreamOutput

FIXTURES = Path(__file__).parent / "fixtures"
PONG = (FIXTURES / "opencode_run_json_pong.jsonl").read_text()
OFFLINE = (FIXTURES / "opencode_run_json_error.jsonl").read_text()
KEY = "sk-or-v1-SECRETSECRETSECRET"
TOKEN = "ghp_TOKENTOKENTOKEN0123456789"
PROMPT = "Reply with the single word pong"
VERSION_STEP = 'OA-STEP {"step":"version","ok":true,"seconds":0.1,"version":"1.19.6"}\n'


def _order(task: AgentTask, **kw: Any) -> tuple[dict[str, Any], Any]:
    spec = OpenCodeAdapter().build(task, model_key=kw.pop("model_key", ""), **kw)
    return json.loads(spec.context_json), spec


def _outcome(text: str, *, exit_code: int | None = 0, **changes: Any) -> JobOutcome:
    return JobOutcome(
        exit_code=exit_code,
        stdout=StreamOutput(head=text, tail=text[-8192:], cut=False),
        **changes,
    )


# ── building ─────────────────────────────────────────────────────────


def test_the_adapter_is_a_cli_adapter_with_the_name_of_its_tools_directory() -> None:
    adapter: CliAdapter = OpenCodeAdapter()
    assert adapter.name == "opencode"


def test_the_command_is_headless_json_with_the_free_model_by_default() -> None:
    order, _ = _order(AgentTask(PROMPT))
    assert order["cli"]["argv"] == [
        "/tools/opencode/current/opencode",
        "run",
        "--format",
        "json",
        "-m",
        DEFAULT_MODEL,
        "--auto",
    ]
    assert order["cli"]["version_argv"] == ["/tools/opencode/current/opencode", "--version"]
    assert DEFAULT_MODEL.startswith("opencode/") and DEFAULT_MODEL.endswith("-free")
    assert order["echo_last"]["type"] == "step_finish"


def test_the_model_is_a_parameter() -> None:
    order, _ = _order(AgentTask(PROMPT, model="opencode/big-pickle"))
    assert order["cli"]["argv"][5] == "opencode/big-pickle"


def test_the_prompt_goes_to_the_standard_input_never_into_an_argument_or_the_environment() -> None:
    prompt = "Change README.md to say hello, then stop"
    order, spec = _order(AgentTask(prompt))
    assert order["cli"]["stdin"] == prompt
    assert prompt not in " ".join(order["cli"]["argv"] + order["cli"]["version_argv"])
    assert prompt not in json.dumps(order["cli"]["env"]) and prompt not in json.dumps(spec.env)


def test_a_free_model_runs_without_any_key() -> None:
    _, spec = _order(AgentTask(PROMPT))
    assert dict(spec.env) == {}  # no key and no token: nothing secret goes into the job


def test_a_key_is_in_the_job_environment_only_under_the_name_of_its_provider() -> None:
    order, spec = _order(
        AgentTask(PROMPT, model="openrouter/anthropic/claude-sonnet-4.5"), model_key=KEY
    )
    assert dict(spec.env) == {MODEL_KEY_ENV: KEY}
    assert order["cli"]["key_env"] == "OPENROUTER_API_KEY"
    assert KEY not in spec.context_json and KEY not in spec.code
    assert KEY not in json.dumps(order["cli"]["argv"]) and "//" not in " ".join(
        order["cli"]["argv"]
    )
    other, _ = _order(AgentTask(PROMPT, model="anthropic/claude-sonnet-4-5"), model_key=KEY)
    assert other["cli"]["key_env"] == "ANTHROPIC_API_KEY"


def test_a_provider_other_than_opencode_needs_a_key_and_an_unknown_provider_is_refused() -> None:
    with pytest.raises(AdapterError, match="needs a model key"):
        OpenCodeAdapter().build(AgentTask(PROMPT, model="openrouter/x/y"), model_key="")
    with pytest.raises(AdapterError, match="not supported"):
        OpenCodeAdapter().build(AgentTask(PROMPT, model="evil/x"), model_key=KEY)


def test_the_cli_never_updates_itself_and_never_shares() -> None:
    order, _ = _order(AgentTask(PROMPT))
    env = order["cli"]["env"]
    assert env["OPENCODE_DISABLE_AUTOUPDATE"] == "1"
    assert json.loads(env["OPENCODE_CONFIG_CONTENT"]) == {"share": "disabled", "autoupdate": False}


def test_the_cli_is_told_how_much_memory_it_may_use_at_most_half_of_what_the_job_gets() -> None:
    # OpenCode is a Bun program: it sizes its heap by the host's memory and not by the limit of the job, and in some runs
    # (an unreachable model server) it grew until the sandbox killed it. Half of the smallest limit of an agent job holds it.
    order, _ = _order(AgentTask(PROMPT))
    assert int(order["cli"]["env"]["BUN_JSC_forceRAMSize"]) <= (
        PROFILES["external_agent"].floor_memory_mb * 1024 * 1024 // 2
    )
    assert int(order["cli"]["env"]["BUN_JSC_forceRAMSize"]) >= 512 * 1024 * 1024


def test_a_gateway_is_the_base_url_of_the_provider_of_the_model_and_a_plain_address() -> None:
    order, _ = _order(
        AgentTask(
            PROMPT, model="anthropic/claude-sonnet-5-5", base_url="http://oa-oc-mock:8080/v1"
        ),
        model_key=KEY,
    )
    config = json.loads(order["cli"]["env"]["OPENCODE_CONFIG_CONTENT"])
    assert config["provider"] == {
        "anthropic": {"options": {"baseURL": "http://oa-oc-mock:8080/v1"}}
    }
    assert config["share"] == "disabled"


# ── a gateway of the operator that speaks the OpenAI interface (ADR-116, update of 2026-12-13) ──

GATEWAY = "http://litellm:4000/v1"
GATEWAY_MODEL = (
    "ai-hub/deepseek-v4-flash-sovereign"  # the name at the gateway: it has a slash of its own
)
GATEWAY_KEY = "sk-litellm-SECRETSECRETSECRET"


def _gateway(**changes: Any) -> tuple[dict[str, Any], Any]:
    task = AgentTask(
        PROMPT,
        **{"provider": "openai-compatible", "model": GATEWAY_MODEL, "base_url": GATEWAY} | changes,
    )
    return _order(task, model_key=GATEWAY_KEY)


def test_the_compatible_provider_is_a_custom_provider_in_the_config_the_job_passes() -> None:
    order, _ = _gateway()
    config = json.loads(order["cli"]["env"]["OPENCODE_CONFIG_CONTENT"])
    # the shape of the OpenCode docs for a custom provider (https://opencode.ai/v1/docs/providers/, "Custom provider"; V2 reads it, too)
    assert config["provider"] == {
        "custom-gateway": {
            "npm": "@ai-sdk/openai-compatible",
            "name": "Gateway",
            "options": {"baseURL": GATEWAY, "apiKey": "{env:OPENARTIFACT_GATEWAY_KEY}"},
            "models": {GATEWAY_MODEL: {"name": GATEWAY_MODEL}},
        }
    }
    assert (
        config["share"] == "disabled" and config["autoupdate"] is False
    )  # what every run says stays


def test_the_model_of_a_gateway_may_have_a_slash_and_is_addressed_under_the_id_of_the_provider() -> (
    None
):
    order, _ = _gateway()
    assert order["cli"]["argv"][4:6] == ["-m", f"custom-gateway/{GATEWAY_MODEL}"]
    # the part after the first slash is the name in the models map: OpenCode splits the reference there, the gateway gets GATEWAY_MODEL
    flat, _ = _gateway(model="deepseek-v4")
    assert flat["cli"]["argv"][5] == "custom-gateway/deepseek-v4"
    assert list(
        json.loads(flat["cli"]["env"]["OPENCODE_CONFIG_CONTENT"])["provider"]["custom-gateway"][
            "models"
        ]
    ) == ["deepseek-v4"]


def test_the_key_of_the_gateway_is_in_the_environment_of_the_cli_and_never_in_the_config_or_the_arguments() -> (
    None
):
    order, spec = _gateway()
    assert (
        order["cli"]["key_env"] == "OPENARTIFACT_GATEWAY_KEY"
    )  # the job script puts the key there, for the CLI process only
    assert dict(spec.env) == {MODEL_KEY_ENV: GATEWAY_KEY}
    config_text = order["cli"]["env"]["OPENCODE_CONFIG_CONTENT"]
    assert (
        "{env:OPENARTIFACT_GATEWAY_KEY}" in config_text
    )  # a reference by name, which OpenCode resolves from its environment
    for place in (
        config_text,
        spec.context_json,
        spec.code,
        json.dumps(order["cli"]["argv"]),
        json.dumps(order["cli"]["env"]),
        json.dumps(dict(spec.config)),
    ):
        assert GATEWAY_KEY not in place


def test_the_compatible_provider_needs_the_address_the_model_and_the_key_and_says_which_is_missing() -> (
    None
):
    build = OpenCodeAdapter().build
    task = AgentTask(PROMPT, provider="openai-compatible", model=GATEWAY_MODEL, base_url=GATEWAY)
    with pytest.raises(AdapterError, match="needs the address of the model server"):
        build(replace(task, base_url=None), model_key=GATEWAY_KEY)
    with pytest.raises(AdapterError, match="needs the name of the model at the gateway"):
        build(replace(task, model=None), model_key=GATEWAY_KEY)
    with pytest.raises(AdapterError, match="needs a model key"):
        build(task, model_key="")


# ── a run through the relay (ADR-184, 5.4): the custom provider with the bridge as its address and the token of the run as its key ──

TOKEN_OF_THE_RUN = "oar_TOKENOFTHERUNTOKENOFTHERUN0123456789012345"


def _relayed(**changes: Any) -> tuple[dict[str, Any], Any]:
    values: dict[str, Any] = {
        "provider": "openai-compatible",
        "model": GATEWAY_MODEL,
        "relay": True,
    }
    task = AgentTask(PROMPT, **(values | changes))
    return _order(task, model_key=TOKEN_OF_THE_RUN)


def test_a_run_through_the_relay_has_the_bridge_as_its_address_and_the_model_of_the_provider_unchanged() -> (
    None
):
    order, spec = _relayed()
    config = json.loads(order["cli"]["env"]["OPENCODE_CONFIG_CONTENT"])
    assert config["provider"] == {
        "custom-gateway": {
            "npm": "@ai-sdk/openai-compatible",
            "name": "Gateway",
            "options": {
                "baseURL": f"http://127.0.0.1:{RELAY_PORT}/v1",
                "apiKey": "{env:OPENARTIFACT_GATEWAY_KEY}",
            },
            "models": {
                GATEWAY_MODEL: {"name": GATEWAY_MODEL}
            },  # the id of the provider, slashes and all
        }
    }
    assert order["cli"]["argv"][4:6] == ["-m", f"custom-gateway/{GATEWAY_MODEL}"]
    assert order["relay"] == {"port": RELAY_PORT, "socket": RELAY_SOCKET}
    assert dict(spec.config)["relay"] is True


def test_the_small_model_of_a_run_through_the_relay_is_the_same_model_so_that_the_relay_never_sees_a_second_name() -> (
    None
):
    """OpenCode's config has ``small_model`` for lightweight work such as titles (https://opencode.ai/v1/docs/config/, read 2026-12-14); left to its default it
    may pick a cheaper model of the provider, and the relay refuses every model name but the run's (ADR-184, 7)."""
    order, _ = _relayed()
    config = json.loads(order["cli"]["env"]["OPENCODE_CONFIG_CONTENT"])
    assert config["small_model"] == f"custom-gateway/{GATEWAY_MODEL}"
    assert (
        order["cli"]["argv"][5] == config["small_model"]
    )  # the same reference as the main model's
    # the own connection of card #663 says nothing of a small model: today's run to the letter
    plain, _ = _gateway()
    assert "small_model" not in json.loads(plain["cli"]["env"]["OPENCODE_CONFIG_CONTENT"])


def test_the_token_of_the_run_is_the_key_of_the_cli_and_is_in_no_argument_no_config_and_no_order() -> (
    None
):
    order, spec = _relayed()
    assert order["cli"]["key_env"] == "OPENARTIFACT_GATEWAY_KEY"
    assert dict(spec.env) == {
        MODEL_KEY_ENV: TOKEN_OF_THE_RUN
    }  # stdin of the job, then the environment of the CLI only
    for place in (
        order["cli"]["env"]["OPENCODE_CONFIG_CONTENT"],
        spec.context_json,
        spec.code,
        json.dumps(order["cli"]["argv"]),
        json.dumps(order["cli"]["env"]),
        json.dumps(dict(spec.config)),
    ):
        assert TOKEN_OF_THE_RUN not in place


def test_a_run_through_the_relay_has_no_address_of_its_own_and_needs_the_token() -> None:
    with pytest.raises(
        AdapterError, match="has no address of its own: the relay is the model server"
    ):
        _relayed(base_url=GATEWAY)
    with pytest.raises(AdapterError, match="needs the token of the run"):
        OpenCodeAdapter().build(
            AgentTask(PROMPT, provider="openai-compatible", model=GATEWAY_MODEL, relay=True),
            model_key="",
        )
    with pytest.raises(AdapterError, match="needs the name of the model at the gateway"):
        _relayed(model=None)
    with pytest.raises(AdapterError, match="The name of the model at the gateway is"):
        _relayed(model="a b")


@pytest.mark.parametrize(
    ("task", "message"),
    [
        (dict(base_url="https://user:pw@litellm:4000/v1"), "model server"),
        (dict(base_url="file:///etc/passwd"), "model server"),
        (dict(model="a b"), "name of the model"),
        (dict(model="--auto"), "name of the model"),
        (dict(model="x{env:HOME}"), "name of the model"),
    ],
)
def test_a_gateway_or_model_that_would_change_the_command_or_the_config_is_refused(
    task: dict[str, Any], message: str
) -> None:
    with pytest.raises(AdapterError, match=message):
        _gateway(**task)


def test_a_provider_the_adapter_does_not_know_is_refused() -> None:
    with pytest.raises(AdapterError, match="not supported"):
        OpenCodeAdapter().build(
            AgentTask(PROMPT, provider="evil", model="evil/x", base_url=GATEWAY), model_key=KEY
        )


def test_the_fixed_providers_and_their_gateway_are_what_they_were_with_a_provider_named() -> None:
    order, spec = _order(
        AgentTask(
            PROMPT,
            provider="anthropic",
            model="anthropic/claude-sonnet-5-5",
            base_url="http://oa-oc-mock:8080/v1",
        ),
        model_key=KEY,
    )
    config = json.loads(order["cli"]["env"]["OPENCODE_CONFIG_CONTENT"])
    assert config["provider"] == {
        "anthropic": {"options": {"baseURL": "http://oa-oc-mock:8080/v1"}}
    }
    assert order["cli"]["key_env"] == "ANTHROPIC_API_KEY" and dict(spec.env) == {MODEL_KEY_ENV: KEY}


def test_bare_is_the_default_and_a_trusted_repository_may_turn_it_off() -> None:
    bare = _order(AgentTask(PROMPT))[0]["cli"]["env"]
    assert bare["OPENCODE_DISABLE_PROJECT_CONFIG"] == "1" and bare["OPENCODE_PURE"] == "1"
    trusted = _order(AgentTask(PROMPT, bare=False))[0]["cli"]["env"]
    assert "OPENCODE_DISABLE_PROJECT_CONFIG" not in trusted and "OPENCODE_PURE" not in trusted
    assert trusted["OPENCODE_DISABLE_AUTOUPDATE"] == "1"


@pytest.mark.parametrize(
    ("task", "message"),
    [
        (AgentTask(""), "prompt"),
        (AgentTask(PROMPT, model="--auto"), "provider/name"),
        (AgentTask(PROMPT, model="opencode/big pickle"), "provider/name"),
        (AgentTask(PROMPT, model="big-pickle"), "provider/name"),
        (AgentTask(PROMPT, base_url="https://user:pw@gateway.example.org"), "model server"),
        (AgentTask(PROMPT, timeout_seconds=0), "time"),
    ],
)
def test_a_task_that_would_put_something_else_on_the_command_line_is_refused(
    task: AgentTask, message: str
) -> None:
    with pytest.raises(AdapterError, match=message):
        OpenCodeAdapter().build(task, model_key="")


def test_the_job_asks_for_the_network_and_the_policy_decides_the_rest() -> None:
    _, spec = _order(AgentTask(PROMPT, timeout_seconds=120))
    assert dict(spec.config) == {"timeout_seconds": 120, "network": True}


def test_the_order_is_one_the_job_script_accepts() -> None:
    order, _ = _order(AgentTask(PROMPT))
    assert job_script.check_order(order) is order
    bad = json.loads(json.dumps(order))
    bad["cli"]["version_argv"] = "opencode --version"
    with pytest.raises(job_script.StopError):
        job_script.check_order(bad)


def test_the_git_token_is_in_the_job_environment_only() -> None:
    git = GitTarget("https://github.com/acme/widgets.git", branch="openartifact/run-abc123")
    order, spec = _order(AgentTask(PROMPT, git=git), git_token=TOKEN)
    assert dict(spec.env) == {GIT_TOKEN_ENV: TOKEN}
    assert TOKEN not in spec.context_json and TOKEN not in json.dumps(order["cli"])
    assert order["cli"]["cwd"] == "/workspace/repo"
    with pytest.raises(AdapterError, match="needs a git token"):
        OpenCodeAdapter().build(AgentTask(PROMPT, git=git), model_key="")
    with pytest.raises(AdapterError, match="without a repository"):
        OpenCodeAdapter().build(AgentTask(PROMPT), model_key="", git_token=TOKEN)


def test_a_branch_the_user_named_is_in_the_order_for_the_job_script_and_a_bad_name_is_refused() -> (
    None
):
    git = GitTarget("https://github.com/acme/widgets.git", branch="export-csv", named=True)
    order, _ = _order(AgentTask(PROMPT, git=git), git_token=TOKEN)
    assert (order["git"]["branch"], order["git"]["named"], order["git"]["missing"]) == (
        "export-csv",
        True,
        "create",
    )
    assert job_script.check_order(order) is order  # the job accepts what the adapter builds
    failing, _ = _order(
        AgentTask(PROMPT, git=GitTarget(git.url, branch="export-csv", named=True, missing="fail")),
        git_token=TOKEN,
    )
    assert failing["git"]["missing"] == "fail"
    with pytest.raises(AdapterError, match="If the branch does not exist is create or fail"):
        OpenCodeAdapter().build(
            AgentTask(PROMPT, git=GitTarget(git.url, branch="export-csv", named=True, missing="x")),
            model_key="",
            git_token=TOKEN,
        )
    with pytest.raises(AdapterError, match="The branch is a branch name such as export-csv"):
        OpenCodeAdapter().build(
            AgentTask(PROMPT, git=GitTarget(git.url, branch="a b", named=True)),
            model_key="",
            git_token=TOKEN,
        )


# ── parsing ──────────────────────────────────────────────────────────


def test_the_real_output_is_read_into_a_small_result() -> None:
    result = OpenCodeAdapter().parse(_outcome(VERSION_STEP + PONG))
    assert result.text == "pong"
    assert (result.is_error, result.subtype, result.num_turns) == (False, "stop", 1)
    assert result.cli_version == "1.19.6"
    assert result.usage["input"] == 6010 and result.usage["output"] == 4
    assert result.cost_usd == 0.0 and result.error is None


def test_without_the_version_step_the_version_is_unknown_but_the_answer_is_read() -> None:
    result = OpenCodeAdapter().parse(_outcome(PONG))
    assert (result.text, result.is_error, result.cli_version) == ("pong", False, None)


def test_the_events_decide_not_the_exit_code() -> None:
    assert OpenCodeAdapter().parse(_outcome(PONG, exit_code=1)).is_error is False
    cut_short = PONG.replace('"reason":"stop"', '"reason":"length"')
    result = OpenCodeAdapter().parse(_outcome(cut_short, exit_code=0))
    assert (result.is_error, result.subtype) == (True, "length")


def test_a_real_error_event_is_an_error_with_its_message() -> None:
    result = OpenCodeAdapter().parse(_outcome(VERSION_STEP + OFFLINE, exit_code=1))
    assert result.is_error is True
    assert result.subtype == "UnknownError" and result.error_kind == "cli_error"
    assert result.error is not None and "getaddrinfo EAI_AGAIN opencode.ai" in result.error
    assert result.cli_version == "1.19.6"


def test_an_error_event_wins_over_an_earlier_good_step() -> None:
    result = OpenCodeAdapter().parse(_outcome(PONG + OFFLINE, exit_code=0))
    assert result.is_error is True and result.error is not None


def test_the_answer_is_the_text_of_the_last_step_not_of_the_steps_before() -> None:
    lines = PONG.splitlines()
    first = [
        line.replace('"text":"pong"', '"text":"I will look at the file"').replace(
            '"reason":"stop"', '"reason":"tool-calls"'
        )
        for line in lines
    ]
    result = OpenCodeAdapter().parse(_outcome("\n".join(first + lines) + "\n"))
    assert result.text == "pong" and result.num_turns == 2 and result.is_error is False
    assert result.usage["input"] == 2 * 6010


def test_a_run_without_a_step_finish_is_an_error_whatever_the_exit_code_says() -> None:
    result = OpenCodeAdapter().parse(_outcome(PONG.splitlines()[0] + "\n", exit_code=0))
    assert result.is_error is True and result.error is not None and "step_finish" in result.error


def test_a_job_killed_for_its_memory_says_so_and_names_where_the_limit_is_set() -> None:
    steps = VERSION_STEP + 'OA-STEP {"step":"cli","ok":true,"seconds":72.95,"exit_code":-9}\n'
    result = OpenCodeAdapter().parse(_outcome(steps, exit_code=-9, out_of_memory=True))
    assert result.is_error is True and result.error_kind == "no_result"
    assert result.error is not None
    assert "ran out of memory" in result.error
    assert "OPENARTIFACT_CODE_MEMORY_LIMIT_MB" in result.error  # what the operator can do
    assert "OPENARTIFACT_RUNNER_MEMORY_MAX_MB" in result.error


def test_the_last_step_survives_a_cut_in_the_middle_of_a_long_run() -> None:
    lines = PONG.splitlines()
    head = lines[0] + "\npartial"
    tail = "ial line\n" + lines[1] + "\n" + lines[2] + "\nOA-LAST " + lines[2] + "\n"
    result = OpenCodeAdapter().parse(
        JobOutcome(exit_code=0, stdout=StreamOutput(head=head, tail=tail, cut=True))
    )
    assert result.text == "pong" and result.is_error is False and result.num_turns == 1


def test_lines_that_are_not_events_are_ignored() -> None:
    noisy = "not json\n{broken\n[1,2]\n" + PONG
    assert OpenCodeAdapter().parse(_outcome(noisy)).text == "pong"


def test_a_job_that_did_not_run_a_timeout_and_a_missing_cli_are_errors_with_their_reason() -> None:
    adapter = OpenCodeAdapter()
    refused = adapter.parse(JobOutcome(error="Image not found", error_kind="unavailable"))
    assert refused.is_error and refused.error == "Image not found"
    timed_out = adapter.parse(_outcome(PONG.splitlines()[0] + "\n", exit_code=None, timed_out=True))
    assert timed_out.timed_out and timed_out.error_kind == "timeout"
    missing = adapter.parse(
        _outcome('OA-STEP {"step":"cli","ok":false,"error":"not_installed"}\n', exit_code=12)
    )
    assert missing.error is not None and "install opencode" in missing.error
