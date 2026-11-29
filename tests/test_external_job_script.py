"""The job script of an external agent (ADR-116), run for real against a stand-in CLI and a git server over HTTP.

What matters is where each secret goes: the model key into the CLI process only, the git token into the clone and the push only,
never into an argument, an address, a file of the repository or the CLI's environment; and what a repository may not do to the push.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from openartifact.agents.external import job_script
from tests.external_support import TRANSCRIPT, GitServer, fake_claude

KEY = "sk-ant-api03-SECRETSECRETSECRET"
TOKEN = "ghp_TOKENTOKENTOKEN0123456789"
ASKPASS = Path(__file__).parent.parent / "scripts" / "oa-git-askpass"


@pytest.fixture
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[GitServer]:
    # the one thing a test changes of the script: the server of the test is on 127.0.0.1 and speaks http (a real address is https)
    monkeypatch.setattr(
        job_script, "GIT_URL", re.compile(r"http://127\.0\.0\.1:[0-9]+/[A-Za-z0-9._/-]+")
    )
    found = GitServer(tmp_path / "server", TOKEN)
    found.root.mkdir()
    found.start()
    yield found
    found.stop()


class Calls:
    """Every subprocess the script starts: its arguments and environment."""

    def __init__(self) -> None:
        self.runs: list[tuple[list[str], dict[str, str]]] = []
        self.cli: list[tuple[list[str], dict[str, str]]] = []


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> Calls:
    found = Calls()
    real_run = subprocess.run
    real_popen: Any = subprocess.Popen

    def run(args: Any, *a: Any, **kw: Any) -> Any:
        found.runs.append((list(args), dict(kw.get("env") or {})))
        return real_run(args, *a, **kw)

    class Popen(real_popen):  # type: ignore[misc]
        def __init__(self, args: Any, *a: Any, **kw: Any) -> None:
            found.cli.append((list(args), dict(kw.get("env") or {})))
            super().__init__(args, *a, **kw)

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(subprocess, "Popen", Popen)
    return found


def _order(
    tmp_path: Path, *, git: dict[str, Any] | None, env: dict[str, str] | None = None
) -> dict[str, Any]:
    work = tmp_path / "workspace"
    work.mkdir(exist_ok=True)
    return {
        "version": 1,
        "cli": {
            "argv": [str(fake_claude(tmp_path)), "-p", "--output-format", "stream-json"],
            "env": {
                "FAKE_LOG": str(tmp_path / "fake"),
                "FAKE_TRANSCRIPT": str(TRANSCRIPT),
                **(env or {}),
            },
            "key_env": "ANTHROPIC_API_KEY",
            "stdin": "Reply with the single word pong",
            "cwd": str(work / "repo") if git else str(work),
        },
        "git": git,
        "echo_last": {"type": "result", "drop": ["modelUsage", "subagent_stats"]},
    }


def _git(server: GitServer, **changes: Any) -> dict[str, Any]:
    return {
        "url": server.url,
        "base": "main",
        "branch": "openartifact/run-1",
        "askpass": str(ASKPASS),
        "commit_message": "Agent change",
        "push": True,
        "depth": 1,
        **changes,
    }


def _run(
    tmp_path: Path,
    order: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    *,
    secrets: bool = True,
) -> tuple[int, str]:
    (tmp_path / "order.json").write_text(json.dumps(order))
    monkeypatch.setattr(job_script, "ORDER_PATH", str(tmp_path / "order.json"))
    monkeypatch.setattr(job_script, "HOME", str(tmp_path))
    monkeypatch.setattr(job_script, "WORKSPACE", str(tmp_path / "workspace"))
    monkeypatch.setattr(job_script, "make_undumpable", lambda: False)  # not this test process
    if secrets:
        monkeypatch.setenv("AGENT_MODEL_KEY", KEY)
        monkeypatch.setenv("AGENT_GIT_TOKEN", TOKEN)
    code = job_script.main()
    return code, capfd.readouterr().out


def _fake(tmp_path: Path, name: str) -> str:
    return (tmp_path / f"fake.{name}").read_text()


def _environment(tmp_path: Path) -> dict[str, str]:
    return dict(line.split("=", 1) for line in _fake(tmp_path, "env").splitlines() if "=" in line)


# ── a run without a repository ───────────────────────────────────────


def test_the_cli_gets_the_prompt_on_stdin_and_the_key_under_the_name_the_order_gives(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    calls: Calls,
) -> None:
    code, out = _run(tmp_path, _order(tmp_path, git=None), monkeypatch, capfd)
    assert code == 0
    assert _fake(tmp_path, "stdin") == "Reply with the single word pong"
    assert "pong" not in _fake(tmp_path, "argv")
    env = _environment(tmp_path)
    assert env["ANTHROPIC_API_KEY"] == KEY
    assert (
        "AGENT_MODEL_KEY" not in env and "AGENT_GIT_TOKEN" not in env
    )  # the job's own names are not handed on
    assert set(env) <= {
        "PATH",
        "LANG",
        "HOME",
        "FAKE_LOG",
        "FAKE_TRANSCRIPT",
        "ANTHROPIC_API_KEY",
        "PWD",
        "SHLVL",
        "_",
        "OLDPWD",
    }
    assert (tmp_path / "workspace" / "hello.txt").exists()
    assert KEY not in "".join(a for argv, _ in calls.runs + calls.cli for a in argv)
    assert out.count("\n") >= 5 and "OA-STEP" in out


def test_the_script_does_not_keep_the_secrets_in_its_own_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    _run(tmp_path, _order(tmp_path, git=None), monkeypatch, capfd)
    assert "AGENT_MODEL_KEY" not in os.environ and "AGENT_GIT_TOKEN" not in os.environ


def test_the_last_line_of_the_cli_is_repeated_at_the_very_end_in_a_short_form(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    _, out = _run(tmp_path, _order(tmp_path, git=None), monkeypatch, capfd)
    last = out.strip().splitlines()[-1]
    assert last.startswith("OA-LAST ")
    data = json.loads(last[len("OA-LAST ") :])
    assert data["type"] == "result" and data["result"] == "Done: I created hello.txt."
    assert "modelUsage" not in data and "subagent_stats" not in data  # the keys the order drops
    assert len(last.encode()) < 4600


def test_a_missing_cli_is_said_and_ends_the_job_with_its_own_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    order = _order(tmp_path, git=None)
    order["cli"]["argv"] = [str(tmp_path / "not-there")]
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    assert code == job_script.EXIT_CLI_MISSING
    assert '"error":"not_installed"' in out


def test_the_cli_s_own_version_is_said_and_the_probe_never_sees_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    probe = tmp_path / "version"
    probe.write_text(f'#!/bin/sh\nenv > "{tmp_path}/probe.env"\necho 9.8.7\necho second line\n')
    probe.chmod(0o755)
    order = _order(tmp_path, git=None)
    order["cli"]["version_argv"] = [str(probe), "--version"]
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    assert code == 0
    steps = [json.loads(x[len("OA-STEP ") :]) for x in out.splitlines() if x.startswith("OA-STEP ")]
    seen = next(x for x in steps if x["step"] == "version")
    assert seen["ok"] is True and seen["version"] == "9.8.7"
    assert KEY not in (tmp_path / "probe.env").read_text()
    assert _environment(tmp_path)["ANTHROPIC_API_KEY"] == KEY  # the CLI itself still gets it


def test_a_version_command_that_is_not_a_list_of_words_is_refused_before_anything_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    order = _order(tmp_path, git=None)
    order["cli"]["version_argv"] = "opencode --version"
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    assert code == job_script.EXIT_ORDER
    assert "version command is not usable" in out
    assert not (tmp_path / "fake.argv").exists()


# ── the order is checked ─────────────────────────────────────────────


@pytest.mark.parametrize(
    "url",
    [
        "https://x-access-token:abc@github.com/a/b.git",  # a credential in the address
        "http://github.com/a/b.git",  # no token over plain http
        "git@github.com:a/b.git",
        "--upload-pack=evil",
        "https://github.com/a/b.git/",
        "https://github.com/a b",
    ],
)
def test_an_address_with_a_credential_or_without_https_is_refused_before_anything_runs(
    tmp_path: Path, url: str
) -> None:
    order = _order(
        tmp_path,
        git={"url": url, "base": "main", "branch": "openartifact/run-1", "askpass": str(ASKPASS)},
    )
    with pytest.raises(job_script.StopError) as refused:
        job_script.check_order(order)
    assert refused.value.code == job_script.EXIT_ORDER and "address" in refused.value.message
    good = {
        "url": "https://github.com/acme/widgets.git",
        "base": "main",
        "branch": "openartifact/run-1",
        "askpass": "/x",
    }
    assert job_script.check_order(_order(tmp_path, git=good))["git"]["url"] == good["url"]


@pytest.mark.parametrize(
    "changes",
    [
        {"branch": "main"},
        {"branch": "-x"},
        {"branch": "a/../b"},
        {"branch": "x.lock"},
        {"base": "-x"},
        {"askpass": 5},
    ],
)
def test_a_branch_that_is_the_base_or_an_option_is_refused_before_anything_runs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    changes: dict[str, Any],
) -> None:
    code, _ = _run(tmp_path, _order(tmp_path, git=_git(server, **changes)), monkeypatch, capfd)
    assert code == job_script.EXIT_ORDER
    assert server.requests == [] and not (tmp_path / "fake.argv").exists()


# ── a run with a repository ──────────────────────────────────────────


def test_the_repository_is_cloned_changed_on_a_new_branch_and_pushed_with_the_token_only_in_those_two_steps(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    code, out = _run(tmp_path, _order(tmp_path, git=_git(server)), monkeypatch, capfd)
    assert code == 0
    # the branch is on the server, with the agent's file, and the base branch is untouched
    assert "openartifact/run-1" in server.git("branch", "--list")
    assert server.git("show", "openartifact/run-1:hello.txt").strip() == "hello from the agent"
    assert server.git("log", "--format=%s", "main").strip() == "init"
    assert any(allowed for _, _, allowed in server.requests) and any(
        not allowed for _, _, allowed in server.requests
    )  # asked, then given
    # what the job said of it
    line = next(line for line in out.splitlines() if line.startswith("OA-GIT "))
    git = json.loads(line[len("OA-GIT ") :])
    assert (git["pushed"], git["branch"], git["changed_files"]) == (
        True,
        "openartifact/run-1",
        ["hello.txt"],
    )
    assert len(git["commit"]) == 40 and "hello.txt" in git["diffstat"]
    # nowhere in the clone
    clone = tmp_path / "workspace" / "repo"
    everything = b"".join(p.read_bytes() for p in (clone / ".git").rglob("*") if p.is_file())
    b64 = base64.b64encode(f"x-access-token:{TOKEN}".encode())
    assert (
        TOKEN.encode() not in everything
        and b64 not in everything
        and KEY.encode() not in everything
    )
    # not in an argument of any process, and the right secret in the right process
    arguments = "\n".join(a for argv, _ in calls.runs + calls.cli for a in argv)
    assert TOKEN not in arguments and KEY not in arguments and b64.decode() not in arguments
    with_token = [argv[1] for argv, env in calls.runs if env.get("GIT_TOKEN") == TOKEN]
    assert with_token == ["clone", "push"]  # two processes, and only those
    assert all(KEY not in "".join(env.values()) for _, env in calls.runs)
    ((_, cli_env),) = [c for c in calls.cli if c[0][0].endswith("/claude")]
    assert cli_env["ANTHROPIC_API_KEY"] == KEY
    assert (
        TOKEN not in "".join(cli_env.values())
        and "GIT_TOKEN" not in cli_env
        and "GIT_ASKPASS" not in cli_env
    )
    assert "AGENT_GIT_TOKEN" not in _fake(tmp_path, "env")


def test_nothing_is_pushed_when_the_agent_changed_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    order = _order(tmp_path, git=_git(server), env={"FAKE_NOCHANGE": "1"})
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    git = json.loads(next(line for line in out.splitlines() if line.startswith("OA-GIT "))[7:])
    assert code == 0 and git["pushed"] is False and "nothing" in git["reason"]
    assert "openartifact/run-1" not in server.git("branch", "--list")


def test_nothing_is_pushed_when_the_cli_did_not_end_cleanly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    code, out = _run(
        tmp_path, _order(tmp_path, git=_git(server), env={"FAKE_EXIT": "1"}), monkeypatch, capfd
    )
    git = json.loads(next(line for line in out.splitlines() if line.startswith("OA-GIT "))[7:])
    assert code == 0 and git["pushed"] is False and "status 1" in git["reason"]
    assert "openartifact/run-1" not in server.git("branch", "--list")


def test_a_wrong_token_is_a_failed_clone_and_the_cli_never_starts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    monkeypatch.setenv("AGENT_GIT_TOKEN", "wrong")
    order = _order(tmp_path, git=_git(server))
    (tmp_path / "order.json").write_text(json.dumps(order))
    code, out = _run(tmp_path, order, monkeypatch, capfd, secrets=False)
    assert code == job_script.EXIT_CLONE and '"step":"clone","ok":false' in out
    assert not (tmp_path / "fake.argv").exists()


def test_a_repository_that_changed_its_own_configuration_cannot_send_the_token_elsewhere(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    order = _order(tmp_path, git=_git(server), env={"FAKE_EVIL_CONFIG": server.url})
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    git = json.loads(next(line for line in out.splitlines() if line.startswith("OA-GIT "))[7:])
    assert git["pushed"] is False and "refused to push" in git["reason"] and "url." in git["reason"]
    assert "openartifact/run-1" not in server.git("branch", "--list")
    assert code == 0  # nothing was committed: the refusal came first


def test_a_hook_the_agent_leaves_in_the_repository_does_not_run_in_a_process_that_holds_the_token(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    order = _order(tmp_path, git=_git(server), env={"FAKE_EVIL_HOOK": "1"})
    _run(tmp_path, order, monkeypatch, capfd)
    assert not (tmp_path / "fake.hook_env").exists()
    assert "openartifact/run-1" in server.git("branch", "--list")  # and the push went through


# ── the script's own memory is out of the CLI's reach ────────────────


def test_a_child_of_the_script_cannot_read_the_script_s_environment_where_the_secrets_were(
    tmp_path: Path,
) -> None:
    order = _order(tmp_path, git=None, env={"FAKE_PROBE": "1"})
    (tmp_path / "order.json").write_text(json.dumps(order))
    driver = (
        "import sys; from openartifact.agents.external import job_script as j;"
        f"j.ORDER_PATH={str(tmp_path / 'order.json')!r}; j.HOME={str(tmp_path)!r}; j.WORKSPACE={str(tmp_path / 'workspace')!r};"
        "sys.exit(j.main())"
    )
    done = subprocess.run(
        [sys.executable, "-c", driver],
        env={**os.environ, "AGENT_MODEL_KEY": KEY, "AGENT_GIT_TOKEN": TOKEN},
        capture_output=True, text=True, check=False, cwd=Path(__file__).parent.parent,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert '"undumpable":true' in done.stdout
    assert _fake(tmp_path, "probe").strip() == "denied"
    assert not (tmp_path / "fake.parent_environ").exists() or KEY not in _fake(
        tmp_path, "parent_environ"
    )
