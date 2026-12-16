"""Running an external agent, installing its CLI and reading the tools volume through the runtime (ADR-116).

The runtime here is a stand-in that records the job it gets and answers with a prepared outcome: what the real runner and Docker do
with the job is tested in ``tests/test_runtime_agent.py`` and ``tests/sandbox``.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

from openartifact.agents.external.adapter import (
    CLI_OUTPUT_END_BYTES,
    AgentTask,
    GitTarget,
    cli_output_end,
)
from openartifact.agents.external.claude_code import ClaudeCodeAdapter
from openartifact.agents.external.opencode import OpenCodeAdapter
from openartifact.agents.external.service import ExternalAgents
from openartifact.runtime.base import Job
from openartifact.runtime.policy import OperatorLimits
from openartifact.runtime.protocol import JobOutcome, StreamOutput

TRANSCRIPT = (Path(__file__).parent / "fixtures" / "claude_code_stream_json_s0.jsonl").read_text()
KEY = "sk-ant-api03-SECRETSECRETSECRET"
TOKEN = "ghp_TOKENTOKENTOKEN0123456789"
OPEN = OperatorLimits(external_network_allowed=True)


class StandIn:
    """An ExecutionRuntime that records its jobs."""

    name = "stand-in"

    def __init__(self, *outcomes: JobOutcome) -> None:
        self.outcomes = list(outcomes)
        self.jobs: list[Job] = []

    async def run(self, job: Job) -> JobOutcome:
        self.jobs.append(job)
        return self.outcomes.pop(0)


def _ok(stdout: str, stderr: str = "") -> JobOutcome:
    return JobOutcome(
        exit_code=0,
        stdout=StreamOutput(head=stdout, tail=stdout[-8192:]),
        stderr=StreamOutput(head=stderr, tail=stderr),
    )


# ── a run ────────────────────────────────────────────────────────────


async def test_a_run_sends_the_adapters_job_with_the_secrets_as_environment_and_returns_the_result() -> (
    None
):
    runtime = StandIn(_ok(TRANSCRIPT))
    result = await ExternalAgents(runtime, OPEN).run(
        ClaudeCodeAdapter(), AgentTask("ping", timeout_seconds=120), model_key=KEY
    )
    [job] = runtime.jobs
    assert (job.policy.job_kind, job.policy.network, job.policy.limits.timeout_seconds) == (
        "agent",
        True,
        120,
    )
    assert dict(job.env) == {"AGENT_MODEL_KEY": KEY}
    assert KEY not in job.code and KEY not in (job.context_json or "")
    assert (result.text, result.is_error, result.cli_version) == (
        "Done: I created hello.txt.",
        False,
        "2.1.332",
    )


async def test_the_operators_network_switch_for_agents_decides_and_the_message_names_it() -> None:
    runtime = StandIn()
    result = await ExternalAgents(runtime, OperatorLimits(network_allowed=True)).run(
        ClaudeCodeAdapter(), AgentTask("ping"), model_key=KEY
    )
    assert result.is_error and result.error_kind == "permission_denied"
    assert (
        result.error is not None and "OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED" in result.error
    )
    assert runtime.jobs == []  # nothing was sent


async def test_a_task_the_adapter_refuses_is_an_error_result_and_sends_nothing() -> None:
    runtime = StandIn()
    result = await ExternalAgents(runtime, OPEN).run(
        ClaudeCodeAdapter(), AgentTask("ping", model="--evil"), model_key=KEY
    )
    assert (result.is_error, result.error_kind) == (True, "invalid_input") and runtime.jobs == []


async def test_a_secret_in_the_output_is_masked_before_anything_is_read_from_it() -> None:
    pair = base64.b64encode(f"oauth2:{TOKEN}".encode()).decode()
    echoed = TRANSCRIPT.replace(
        "Done: I created hello.txt.", f"key {KEY} header Authorization: Basic {pair} token {TOKEN}"
    )
    git = {"branch": "openartifact/run-1", "pushed": False, "reason": f"push failed for {TOKEN}"}
    runtime = StandIn(_ok(echoed + "OA-GIT " + json.dumps(git) + "\n", stderr=f"fatal: {KEY}"))
    task = AgentTask(
        "ping", git=GitTarget("https://github.com/a/b.git", branch="openartifact/run-1")
    )
    result = await ExternalAgents(runtime, OPEN).run(
        ClaudeCodeAdapter(), task, model_key=KEY, git_token=TOKEN
    )
    everything = repr(result)
    for secret in (KEY, TOKEN, pair):
        assert secret not in everything
    assert "***" in result.text and result.git is not None and "***" in (result.git.reason or "")


async def test_a_result_the_runner_could_not_produce_is_an_error_with_the_runners_reason() -> None:
    runtime = StandIn(
        JobOutcome(error="The sandbox runner is not reachable", error_kind="unavailable")
    )
    result = await ExternalAgents(runtime, OPEN).run(
        ClaudeCodeAdapter(), AgentTask("ping"), model_key=KEY
    )
    assert (result.is_error, result.error_kind) == (True, "unavailable")


# ── install ──────────────────────────────────────────────────────────

STATUS = {
    "cli": "claude-code",
    "active": "2.1.326",
    "previous": None,
    "installed": [
        {
            "version": "2.1.326",
            "sha256": "a" * 64,
            "size": 10,
            "installed_at": "2026-11-30T01:00:00Z",
        }
    ],
    "updated_at": "2026-11-30T01:00:00Z",
}


async def test_an_install_sends_the_orders_to_an_install_job_with_network_and_reads_its_status() -> (
    None
):
    runtime = StandIn(_ok("some output\nOA-INSTALL-RESULT " + json.dumps(STATUS) + "\n"))
    report = await ExternalAgents(runtime, OPEN).install("claude-code", "2.1.326")
    [job] = runtime.jobs
    assert job.policy.job_kind == "install" and job.policy.network is True
    assert dict(job.env) == {
        "INSTALL_CLI": "claude-code",
        "INSTALL_VERSION": "2.1.326",
        "INSTALL_ACTION": "install",
    }
    assert (report.ok, report.active, report.previous, report.versions) == (
        True,
        "2.1.326",
        None,
        ("2.1.326",),
    )


async def test_a_refused_install_says_why() -> None:
    failed = JobOutcome(
        exit_code=1,
        stderr=StreamOutput(
            head="Install error: The binary's SHA256 does not match the signed manifest\n"
        ),
    )
    report = await ExternalAgents(StandIn(failed), OPEN).install("claude-code", "2.1.326")
    assert report.ok is False and report.error is not None and "SHA256" in report.error


async def test_an_install_job_that_did_not_run_is_reported_with_the_runners_reason() -> None:
    gone = JobOutcome(
        error="The runner has no external agents set up (OPENARTIFACT_RUNNER_TOOLS_VOLUME)",
        error_kind="permission_denied",
    )
    report = await ExternalAgents(StandIn(gone), OPEN).install("claude-code", "2.1.326")
    assert report.ok is False and report.error is not None and "TOOLS_VOLUME" in report.error


async def test_a_rollback_is_an_install_job_with_the_other_order() -> None:
    runtime = StandIn(_ok("OA-INSTALL-RESULT " + json.dumps(STATUS) + "\n"))
    await ExternalAgents(runtime, OPEN).rollback("claude-code")
    assert dict(runtime.jobs[0].env) == {"INSTALL_CLI": "claude-code", "INSTALL_ACTION": "rollback"}


# ── the tools volume ─────────────────────────────────────────────────


async def test_the_tools_are_read_by_a_read_only_job_and_report_the_version_the_binary_says() -> (
    None
):
    tools = {
        "mounted": True,
        "entries": ["claude-code"],
        "clis": {"claude-code": {"status": STATUS, "binary": "2.1.326 (Claude Code)"}},
    }
    runtime = StandIn(_ok("OA-TOOLS " + json.dumps(tools) + "\n"))
    found = await ExternalAgents(runtime, OPEN).tools()
    [job] = runtime.jobs
    assert (
        job.policy.job_kind == "agent" and job.policy.network is False
    )  # reading needs neither the network nor the volume's write side
    assert found.error is None and found.mounted is True
    cli = found.clis["claude-code"]
    assert (cli.active, cli.previous, cli.versions, cli.binary_version) == (
        "2.1.326",
        None,
        ("2.1.326",),
        "2.1.326 (Claude Code)",
    )


async def test_tools_that_cannot_be_read_say_why() -> None:
    gone = JobOutcome(
        error="The job's image openartifact-agent:test is not on this Docker host",
        error_kind="unavailable",
    )
    found = await ExternalAgents(StandIn(gone), OPEN).tools()
    assert found.error is not None and "not on this Docker host" in found.error and found.clis == {}


# ── what an install or a tools job may answer instead ────────────────


async def test_an_install_that_ran_out_of_time_says_so() -> None:
    late = JobOutcome(exit_code=137, timed_out=True, stdout=StreamOutput(head="downloading\n"))
    report = await ExternalAgents(StandIn(late), OPEN).install("claude-code", "2.1.326")
    assert report.ok is False and report.error == "The install exceeded its time limit"


async def test_an_install_job_that_says_nothing_is_reported_with_its_status() -> None:
    silent = JobOutcome(exit_code=3)
    report = await ExternalAgents(StandIn(silent), OPEN).install("claude-code", "2.1.326")
    assert report.ok is False and report.error == "The install job ended with status 3"


async def test_a_status_line_that_is_no_json_object_is_no_status() -> None:
    for line in ("OA-INSTALL-RESULT {broken\n", "OA-INSTALL-RESULT [1, 2]\n"):
        report = await ExternalAgents(StandIn(_ok(line)), OPEN).install("claude-code", "2.1.326")
        assert report.ok is False and report.error == "The install job ended with status 0"


async def test_a_status_without_a_list_of_installed_versions_names_none() -> None:
    status = {**STATUS, "installed": "2.1.326"}
    runtime = StandIn(_ok("OA-INSTALL-RESULT " + json.dumps(status) + "\n"))
    report = await ExternalAgents(runtime, OPEN).install("claude-code", "2.1.326")
    assert report.ok is True and report.active == "2.1.326" and report.versions == ()


async def test_a_tools_job_without_its_line_says_with_which_status_it_ended() -> None:
    found = await ExternalAgents(StandIn(_ok("something else\n")), OPEN).tools()
    assert found.error == "The tools could not be read (the job ended with status 0)"
    assert found.clis == {}


# ── the end of the CLI's output of a failed run ─────────────────────

STDERR_LINES = [
    "error: provider returned 502",
    "retry 1 of 3",
    "retry 2 of 3",
    "Unexpected server error.",
]


def _failed(stdout: str, stderr: str, **more: object) -> JobOutcome:
    return JobOutcome(
        exit_code=1,
        stdout=StreamOutput(head=stdout, tail=stdout),
        stderr=StreamOutput(head=stderr, tail=stderr),
        **more,  # type: ignore[arg-type]
    )


async def test_a_failing_cli_of_each_adapter_keeps_the_lines_it_printed_before_its_last_line() -> (
    None
):
    stderr = "\n".join(STDERR_LINES) + "\n"
    step = 'OA-STEP {"step":"cli","ok":true,"exit_code":1}\n'
    for adapter in (ClaudeCodeAdapter(), OpenCodeAdapter()):
        runtime = StandIn(_failed(step + 'OA-GIT {"branch":"b","pushed":false}\n', stderr))
        result = await ExternalAgents(runtime, OPEN).run(adapter, AgentTask("x"), model_key=KEY)
        assert result.is_error and result.exit_code == 1, adapter.name
        assert result.cli_output_end == "\n".join(STDERR_LINES), adapter.name
        assert "OA-" not in result.cli_output_end, "the job script's own lines are not the CLI's"


async def test_plain_stdout_lines_come_before_stderr_and_an_event_is_one_short_line() -> None:
    stdout = 'plain line\n{"type":"assistant","message":"big event"}\n'
    result = await ExternalAgents(StandIn(_failed(stdout, "last words\n")), OPEN).run(
        OpenCodeAdapter(), AgentTask("x"), model_key=KEY
    )
    assert result.cli_output_end == "plain line\nassistant\nlast words"


async def test_a_successful_run_keeps_no_end_of_the_output_even_when_the_cli_wrote_to_stderr() -> (
    None
):
    result = await ExternalAgents(StandIn(_ok(TRANSCRIPT, stderr="a warning\n")), OPEN).run(
        ClaudeCodeAdapter(), AgentTask("ping"), model_key=KEY
    )
    assert not result.is_error and result.cli_output_end == ""


async def test_tokens_in_the_end_of_the_output_are_masked_by_value_and_by_form() -> None:
    relay = "oar_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0U1v"
    stderr = (
        f"auth failed with {relay}\n"
        f"clone https://x-access-token:{TOKEN}@github.com/a/b\n"
        "other token github_pat_11ABCDEFG0123456789_abcdefghijklmnopqrstuv\n"
        "other ghp_0123456789abcdefghijklmnopqrstuvwxyz and sk-proj-abcdefghijklmnop1234\n"
        "Authorization: Bearer abc.def.ghi\n"
        "curl -H 'authorization: Basic Zm9vOmJhcg=='\n"
    )
    task = AgentTask("x", git=GitTarget("https://github.com/a/b.git", branch="openartifact/run-1"))
    result = await ExternalAgents(StandIn(_failed("", stderr)), OPEN).run(
        OpenCodeAdapter(), task, model_key=relay, git_token=TOKEN
    )
    text = result.cli_output_end
    for secret in (
        relay,
        TOKEN,
        "github_pat_11",
        "ghp_0123",
        "sk-proj",
        "abc.def.ghi",
        "Zm9vOmJhcg",
    ):
        assert secret not in text
    assert text.count("***") >= 6 and "auth failed with ***" in text


async def test_the_end_is_cut_from_the_front_on_a_line_boundary_to_the_size_limit() -> None:
    lines = [f"line {n:04d} " + "x" * 40 for n in range(200)]
    outcome = _failed("", "\n".join(lines) + "\n")
    end = cli_output_end(outcome)
    assert len(end.encode()) <= CLI_OUTPUT_END_BYTES
    assert end.splitlines() == lines[-len(end.splitlines()) :], "whole lines only, the last ones"
    assert len(end.splitlines()) > 30 and lines[-1] in end and lines[0] not in end
    one = cli_output_end(_failed("", "y" * 5000 + "\n"), limit=100)
    assert one == "y" * 100, "a single line longer than the limit keeps its end"


async def test_terminal_codes_and_control_characters_are_removed_and_a_cut_stream_drops_its_partial_first_line() -> (
    None
):
    cut = JobOutcome(
        exit_code=1,
        stderr=StreamOutput(tail="rtial line\n\x1b[31mred\x1b[0m text\x00\r\n", cut=True),
    )
    assert cli_output_end(cut) == "red text"


def _events(*events: dict[str, object]) -> str:
    return "".join(json.dumps(e) + "\n" for e in events)


RELAY = "oar_" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4J3i2H1g0F"
OPENCODE_FAILURE = _events(
    {"type": "step_start", "part": {"type": "step-start"}},
    {"type": "text", "part": {"type": "text", "text": "I will run the tests now"}},
    {
        "type": "tool_use",
        "part": {
            "type": "tool",
            "tool": "bash",
            "state": {
                "status": "completed",
                "input": {"command": "pytest"},
                "output": "TOOL-OUTPUT-SECRET " * 50,
            },
        },
    },
    {
        "type": "error",
        "sessionID": "ses_1",
        "error": {
            "name": "APIError",
            "data": {
                "message": f"Unexpected server error. key {RELAY}",
                "statusCode": 500,
                "responseBody": "x" * 3000,
            },
        },
    },
)
CLAUDE_FAILURE = _events(
    {"type": "system", "subtype": "init", "tools": ["Bash"]},
    {"type": "assistant", "message": {"content": [{"type": "text", "text": "Writing the file"}]}},
    {
        "type": "assistant",
        "message": {
            "content": [
                {"type": "tool_use", "name": "Write", "input": {"content": "FILE-CONTENT-SECRET"}}
            ]
        },
    },
    {
        "type": "user",
        "message": {"content": [{"type": "tool_result", "content": "TOOL-OUTPUT-SECRET " * 50}]},
    },
    {
        "type": "result",
        "subtype": "error_during_execution",
        "is_error": True,
        "result": f"API Error: 529 overloaded, header Authorization: Bearer {RELAY}",
        "total_cost_usd": 0.5,
        "usage": {"input_tokens": 123456},
    },
)


async def test_the_error_event_of_a_failed_opencode_run_reaches_the_step_and_the_tool_output_does_not() -> (
    None
):
    runtime = StandIn(_failed(OPENCODE_FAILURE, ""))
    result = await ExternalAgents(runtime, OPEN).run(
        OpenCodeAdapter(), AgentTask("x"), model_key=RELAY
    )
    end = result.cli_output_end
    assert "Unexpected server error." in end and '"statusCode": 500' in end and "APIError" in end
    assert "bash; completed" in end and "text: I will run the tests now" in end
    assert "TOOL-OUTPUT-SECRET" not in end and "pytest" not in end, (
        "what a tool got and returned is not copied"
    )
    assert RELAY not in end and "***" in end, "a token inside an event is masked"
    assert len(end.encode()) <= CLI_OUTPUT_END_BYTES, "the 3000 character body is cut"
    assert end.index("text: I will") < end.index("error {"), (
        "chronological, the error where it came"
    )


async def test_the_result_event_of_a_failed_claude_code_run_reaches_the_step_without_tool_text_usage_or_tokens() -> (
    None
):
    result = await ExternalAgents(StandIn(_failed(CLAUDE_FAILURE, "")), OPEN).run(
        ClaudeCodeAdapter(), AgentTask("x"), model_key="sk-ant-api03-other"
    )
    end = result.cli_output_end
    assert "error_during_execution" in end and "API Error: 529 overloaded" in end
    assert "assistant: text Writing the file" in end and "assistant: tool Write" in end
    assert "user: tool_result" in end
    for never in ("TOOL-OUTPUT-SECRET", "FILE-CONTENT-SECRET", "123456", "total_cost_usd", "tools"):
        assert never not in end, never
    assert RELAY not in end and "Authorization: ***" in end


async def test_the_error_event_is_kept_when_the_events_before_it_do_not_fit() -> None:
    steps: list[dict[str, object]] = [
        {"type": "text", "part": {"text": f"step {n} " + "w" * 100}} for n in range(100)
    ]
    many = _events(*steps)
    stream = many + _events(
        {
            "type": "error",
            "error": {"name": "UnknownError", "data": {"message": "the model server is gone"}},
        }
    )
    end = cli_output_end(_failed(stream, "stderr tail\n"))
    assert len(end.encode()) <= CLI_OUTPUT_END_BYTES
    assert "the model server is gone" in end and end.endswith("stderr tail")
    assert "step 99" in end and "step 0 " not in end, "the events before it: the last ones that fit"
