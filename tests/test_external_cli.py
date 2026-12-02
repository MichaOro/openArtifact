"""``openartifact external status | install | ping`` (ADR-116): the commands of the operator, no UI.

They run inside the application's container and talk to the runner over its socket; here a stand-in runtime takes the jobs. The key
of a ping is read from the stored credentials by name, never from the command line.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact import cli, external_cli
from openartifact.agents.external.management import runner_reachable
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.runtime.base import Job
from openartifact.runtime.protocol import JobOutcome, StreamOutput

TRANSCRIPT = (Path(__file__).parent / "fixtures" / "claude_code_stream_json_s0.jsonl").read_text()
TOKEN = "external-cli-token-0123456789abcdef"
SECRET_KEY = "external-cli-secret-key-0123456789ab"
MODEL_KEY = "sk-ant-api03-SECRETSECRETSECRET"


class StandIn:
    name = "stand-in"

    def __init__(self, *outcomes: JobOutcome) -> None:
        self.outcomes = list(outcomes)
        self.jobs: list[Job] = []

    async def run(self, job: Job) -> JobOutcome:
        self.jobs.append(job)
        return self.outcomes.pop(0)


def _ok(stdout: str) -> JobOutcome:
    return JobOutcome(exit_code=0, stdout=StreamOutput(head=stdout, tail=stdout[-8192:]))


@pytest.fixture
def ext(migrated_settings: Settings) -> Settings:
    found = migrated_settings.model_copy(
        update={
            "api_token": TOKEN,
            "secret_key": SECRET_KEY,
            "external_agents_network_allowed": True,
        }
    )
    with TestClient(_create_app(found)) as client:
        put = client.put(
            "/api/secrets/MODEL_KEY",
            json={"value": MODEL_KEY},
            headers={"Authorization": f"Bearer {TOKEN}"},
        )
        assert put.status_code == 201, put.text
    return found


def _run(
    arguments: list[str], ext: Settings, runtime: StandIn, capsys: pytest.CaptureFixture[str]
) -> tuple[int, str, str]:
    code = external_cli.main(arguments, ext, runtime=runtime)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


# ── ping ─────────────────────────────────────────────────────────────


def test_ping_reads_the_key_from_the_stored_credentials_and_prints_the_result(
    ext: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = StandIn(_ok(TRANSCRIPT))
    code, out, err = _run(
        [
            "ping",
            "claude-code",
            "--secret",
            "MODEL_KEY",
            "--base-url",
            "http://oa-fnd-mock:8080",
            "--model",
            "claude-sonnet-4-5",
        ],
        ext,
        runtime,
        capsys,
    )
    assert code == 0, err
    assert "result: Done: I created hello.txt." in out
    assert "cli version: 2.1.332" in out and "is_error: false" in out
    [job] = runtime.jobs
    assert dict(job.env) == {
        "AGENT_MODEL_KEY": MODEL_KEY
    }  # the stored value, in the job's environment only
    order = json.loads(job.context_json or "")
    assert order["cli"]["stdin"] == "Reply with the single word pong"
    assert order["cli"]["env"]["ANTHROPIC_BASE_URL"] == "http://oa-fnd-mock:8080"
    assert (
        order["cli"]["argv"][-2:] == ["--model", "claude-sonnet-4-5"]
        or "claude-sonnet-4-5" in order["cli"]["argv"]
    )
    assert MODEL_KEY not in out + err


def test_the_key_is_never_taken_from_the_command_line(
    ext: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = StandIn()
    for arguments in (
        ["ping", "claude-code", "--key", MODEL_KEY],
        ["ping", "claude-code", "--secret", MODEL_KEY.lower()],
        ["ping", "claude-code"],
    ):
        code, _, err = _run(arguments, ext, runtime, capsys)
        assert code == 2 and MODEL_KEY not in err
    assert runtime.jobs == []


def test_a_secret_that_does_not_exist_is_named_and_nothing_runs(
    ext: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = StandIn()
    code, _, err = _run(["ping", "claude-code", "--secret", "NOPE"], ext, runtime, capsys)
    assert code == 1 and "NOPE" in err and runtime.jobs == []


def test_a_failed_ping_prints_why_and_exits_1(
    ext: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    gone = JobOutcome(error="The sandbox runner is not reachable", error_kind="unavailable")
    code, out, err = _run(
        ["ping", "claude-code", "--secret", "MODEL_KEY"], ext, StandIn(gone), capsys
    )
    assert code == 1 and "is_error: true" in out and "The sandbox runner is not reachable" in err


def test_a_ping_without_the_operators_permission_for_network_says_which_setting(
    ext: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    closed = ext.model_copy(update={"external_agents_network_allowed": False})
    runtime = StandIn()
    code, _, err = _run(["ping", "claude-code", "--secret", "MODEL_KEY"], closed, runtime, capsys)
    assert (
        code == 1 and "OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED" in err and runtime.jobs == []
    )


# ── install ──────────────────────────────────────────────────────────

STATUS = {
    "cli": "claude-code",
    "active": "2.1.326",
    "previous": "2.1.320",
    "installed": [{"version": "2.1.320"}, {"version": "2.1.326"}],
}


def test_install_uses_the_configured_fixed_version_unless_another_is_named(
    ext: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = StandIn(
        _ok("OA-INSTALL-RESULT " + json.dumps(STATUS) + "\n"),
        _ok("OA-INSTALL-RESULT " + json.dumps(STATUS) + "\n"),
    )
    code, out, _ = _run(["install", "claude-code"], ext, runtime, capsys)
    assert code == 0 and "active 2.1.326" in out and "previous 2.1.320" in out
    assert runtime.jobs[0].env["INSTALL_VERSION"] == ext.external_claude_code_version == "2.1.326"
    _run(["install", "claude-code", "--version", "2.1.300"], ext, runtime, capsys)
    assert runtime.jobs[1].env["INSTALL_VERSION"] == "2.1.300"


def test_a_channel_is_not_a_version(ext: Settings, capsys: pytest.CaptureFixture[str]) -> None:
    runtime = StandIn()
    code, _, err = _run(["install", "claude-code", "--version", "latest"], ext, runtime, capsys)
    assert code == 2 and "fixed version" in err and runtime.jobs == []


def test_a_refused_install_exits_1_with_the_reason(
    ext: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    failed = JobOutcome(
        exit_code=1,
        stderr=StreamOutput(head="Install error: The signature of the manifest is not valid\n"),
    )
    code, _, err = _run(["install", "claude-code"], ext, StandIn(failed), capsys)
    assert code == 1 and "signature of the manifest is not valid" in err


# ── status ───────────────────────────────────────────────────────────


def test_status_reports_the_runner_the_image_the_tools_and_the_active_version(
    ext: Settings, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(external_cli, "runner_reachable", lambda socket: _true())
    tools = {
        "mounted": True,
        "entries": ["claude-code"],
        "clis": {"claude-code": {"status": STATUS, "binary": "2.1.326 (Claude Code)"}},
    }
    code, out, _ = _run(
        ["status"], ext, StandIn(_ok("OA-TOOLS " + json.dumps(tools) + "\n")), capsys
    )
    assert code == 0
    for line in (
        "runner: reachable",
        "agent image: present",
        "tools volume: mounted",
        "claude-code: active 2.1.326",
        "binary says 2.1.326 (Claude Code)",
        "configured version: 2.1.326",
    ):
        assert line in out


def test_status_without_a_runner_says_so_and_exits_1(
    ext: Settings, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def no_runner(socket: Path) -> bool:
        return False

    monkeypatch.setattr(external_cli, "runner_reachable", no_runner)
    runtime = StandIn()
    code, out, _ = _run(["status"], ext, runtime, capsys)
    assert code == 1 and "runner: NOT reachable" in out and runtime.jobs == []


def test_status_without_the_agent_image_says_so(
    ext: Settings, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(external_cli, "runner_reachable", lambda socket: _true())
    gone = JobOutcome(
        error="The job's image openartifact-agent:test is not on this Docker host (the runner pulls nothing: compose has a service that does)",
        error_kind="unavailable",
    )
    code, out, _ = _run(["status"], ext, StandIn(gone), capsys)
    assert code == 1 and "agent image: MISSING" in out


async def _true() -> bool:
    return True


# ── the command of the application ───────────────────────────────────


def test_the_application_command_hands_external_to_this_module(
    monkeypatch: pytest.MonkeyPatch, migrated_settings: Settings
) -> None:
    ran: list[list[str]] = []

    def fake(arguments: list[str], ext: Settings, **_: Any) -> int:
        ran.append(arguments)
        return 0

    monkeypatch.setattr(cli, "get_settings", lambda: migrated_settings)
    monkeypatch.setattr(external_cli, "main", fake)
    monkeypatch.setattr(sys, "argv", ["openartifact", "external", "status"])
    with pytest.raises(SystemExit) as done:
        cli.main()
    assert (done.value.code, ran) == (0, [["status"]])


# ── OpenCode ─────────────────────────────────────────────────────────

OPENCODE_PONG = (Path(__file__).parent / "fixtures" / "opencode_run_json_pong.jsonl").read_text()
OPENCODE_STEP = 'OA-STEP {"step":"version","ok":true,"seconds":0.1,"version":"1.19.6"}\n'


def test_ping_opencode_needs_no_secret_and_prints_the_answer_the_version_and_is_error(
    ext: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = StandIn(_ok(OPENCODE_STEP + OPENCODE_PONG))
    code, out, err = _run(["ping", "opencode"], ext, runtime, capsys)
    assert code == 0, err
    assert "result: pong" in out and "cli version: 1.19.6" in out and "is_error: false" in out
    assert "model: opencode/deepseek-v4.1-flash-free" in out
    [job] = runtime.jobs
    assert dict(job.env) == {}  # a free model: no key goes into the job
    order = json.loads(job.context_json or "")
    assert order["cli"]["argv"][1:4] == ["run", "--format", "json"]
    assert order["cli"]["stdin"] == "Reply with the single word pong"


def test_ping_opencode_takes_a_model_and_a_stored_key_for_another_provider(
    ext: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = StandIn(_ok(OPENCODE_STEP + OPENCODE_PONG))
    code, out, err = _run(
        ["ping", "opencode", "--model", "openrouter/x/y", "--secret", "MODEL_KEY"],
        ext,
        runtime,
        capsys,
    )
    assert code == 0, err
    [job] = runtime.jobs
    assert dict(job.env) == {"AGENT_MODEL_KEY": MODEL_KEY}
    assert json.loads(job.context_json or "")["cli"]["key_env"] == "OPENROUTER_API_KEY"
    assert MODEL_KEY not in out + err


def test_ping_opencode_with_a_provider_that_needs_a_key_says_so_and_runs_nothing(
    ext: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = StandIn()
    code, _, err = _run(["ping", "opencode", "--model", "openrouter/x/y"], ext, runtime, capsys)
    assert code == 1 and "needs a model key" in err and runtime.jobs == []


def test_ping_opencode_that_fails_exits_1_with_the_cli_s_message(
    ext: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    offline = (Path(__file__).parent / "fixtures" / "opencode_run_json_error.jsonl").read_text()
    code, out, err = _run(["ping", "opencode"], ext, StandIn(_ok(offline)), capsys)
    assert code == 1 and "is_error: true" in out and "getaddrinfo EAI_AGAIN" in err


def test_ping_claude_code_still_needs_its_secret(
    ext: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = _run(["ping", "claude-code"], ext, StandIn(), capsys)
    assert code == 2 and "--secret" in err


def test_install_opencode_uses_its_own_configured_version(
    ext: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    status = {**STATUS, "cli": "opencode", "active": "1.19.6", "previous": None}
    runtime = StandIn(_ok("OA-INSTALL-RESULT " + json.dumps(status) + "\n"))
    code, out, _ = _run(["install", "opencode"], ext, runtime, capsys)
    assert code == 0 and "installed opencode: active 1.19.6" in out
    assert dict(runtime.jobs[0].env) == {
        "INSTALL_CLI": "opencode",
        "INSTALL_VERSION": ext.external_opencode_version,
        "INSTALL_ACTION": "install",
    }
    assert ext.external_opencode_version == "1.19.6"


def test_status_shows_both_clis(
    ext: Settings, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(external_cli, "runner_reachable", lambda socket: _true())
    tools = {
        "mounted": True,
        "entries": ["claude-code", "opencode"],
        "clis": {
            "claude-code": {"status": STATUS, "binary": "2.1.326 (Claude Code)"},
            "opencode": {"status": {**STATUS, "active": "1.19.6"}, "binary": "1.19.6"},
        },
    }
    code, out, _ = _run(
        ["status"], ext, StandIn(_ok("OA-TOOLS " + json.dumps(tools) + "\n")), capsys
    )
    assert code == 0
    assert "claude-code: active 2.1.326" in out and "opencode: active 1.19.6" in out
    assert "binary says 1.19.6" in out
    assert "configured version (opencode): 1.19.6" in out


def test_a_key_typed_in_the_wrong_place_is_never_repeated_in_the_usage_error(
    ext: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    runtime = StandIn()
    code, _, err = _run(["ping", "opencode", "--key", MODEL_KEY], ext, runtime, capsys)
    assert code == 2 and MODEL_KEY not in err and runtime.jobs == []


# ── the runner's socket and the other answers of status ──────────────


async def test_the_runner_is_reachable_when_something_listens_on_its_socket_and_not_otherwise(
    tmp_path: Path,
) -> None:
    import asyncio

    async def answer(_: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.close()

    socket = tmp_path / "runner.sock"
    assert await runner_reachable(socket) is False  # nothing there
    server = await asyncio.start_unix_server(answer, path=str(socket))
    try:
        assert await runner_reachable(socket) is True
    finally:
        server.close()
        await server.wait_closed()


def test_status_with_tools_that_cannot_be_read_names_the_reason_and_gives_no_pull_hint(
    ext: Settings, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(external_cli, "runner_reachable", lambda socket: _true())
    gone = JobOutcome(error="The runner has no external agents set up", error_kind="unavailable")
    code, out, _ = _run(["status"], ext, StandIn(gone), capsys)
    assert code == 1 and "agent image: unknown" in out
    assert "tools volume: not read (The runner has no external agents set up)" in out
    assert "Pull or build" not in out


def test_a_usage_error_that_is_not_about_unknown_arguments_is_said_as_it_is(
    ext: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = _run(["install"], ext, StandIn(), capsys)  # the CLI to install is missing
    assert code == 2 and err.startswith("openartifact external: ") and "required" in err
