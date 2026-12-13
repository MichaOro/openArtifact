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
        #: How many processes had been started when the CLI started: what is in ``runs`` from here on ran after it.
        self.cli_at: int | None = None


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
            if found.cli_at is None and str(args[0]).endswith("/claude"):
                found.cli_at = len(found.runs)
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


def test_every_process_of_the_job_gets_the_proxy_of_the_container_and_no_other_variable_of_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    calls: Calls,
    server: GitServer,
) -> None:
    """The entry hands the proxy to the script, and the script (which builds each environment from nothing) hands it to git and the CLI."""
    proxy = {
        "https_proxy": "http://127.0.0.1:9",  # nothing listens there: a process that honours it cannot get out
        "http_proxy": "http://127.0.0.1:9",
        "HTTPS_PROXY": "http://127.0.0.1:9",
        "no_proxy": "127.0.0.1,localhost",  # the server of this test is there, so a process that honours this gets through
        "NO_PROXY": "127.0.0.1,localhost",
    }
    for name, value in proxy.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("OPENARTIFACT_RUNNER_SCOPE", "must-not-be-handed-on")
    set_up = len(calls.runs)  # the processes that made the test's server are not the script's
    code, out = _run(tmp_path, _order(tmp_path, git=_git(server)), monkeypatch, capfd)
    assert code == 0, out
    # the processes of the script (the test's own server starts git-http-backend, with the whole environment of the test)
    started = [c for c in calls.runs[set_up:] if c[0][0] == "git"] + [
        c for c in calls.cli if c[0][0].endswith("/claude")
    ]
    assert any(argv[1:2] == ["push"] for argv, _ in started) and any(
        argv[0].endswith("/claude") for argv, _ in started
    )
    for argv, env in started:
        assert {n: v for n, v in env.items() if n in proxy} == proxy, argv
        assert "OPENARTIFACT_RUNNER_SCOPE" not in env, argv
    assert {n: v for n, v in _environment(tmp_path).items() if n in proxy} == proxy


def test_a_clone_goes_through_the_proxy_the_script_hands_to_git(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    """The variables are not only present: git acts on them (here a proxy that is not there, and no exception for the server)."""
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    code, out = _run(tmp_path, _order(tmp_path, git=_git(server)), monkeypatch, capfd)
    assert code == job_script.EXIT_CLONE, out
    assert (
        server.requests == []
    )  # git did not reach the server: it went to the proxy, and there was none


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


# ── a branch the user names (ADR-183, increments 1 and 2) ────────────

NAMED = "export-csv"
MISSING = "The branch export-csv does not exist in the repository, and the step is set to fail when it does not"
CHANGED = "The branch export-csv changed in the repository while the agent worked (a push or a deletion): nothing was pushed, so that nothing is overwritten"
APPEARED = "The branch export-csv was created in the repository while the agent worked: nothing was pushed, so that nothing is overwritten"
REWRITTEN = "The agent changed the history of the branch export-csv (a reset, a rebase or an amend of earlier commits): nothing was pushed, so that no earlier commit is lost"


def _named(server: GitServer, **changes: Any) -> dict[str, Any]:
    return _git(server, **{"branch": NAMED, "named": True, **changes})


def _git_data(out: str) -> dict[str, Any]:
    line = next(line for line in out.splitlines() if line.startswith("OA-GIT "))
    data: dict[str, Any] = json.loads(line[len("OA-GIT ") :])
    return data


def _commit_on(server: GitServer, branch: str, name: str, text: str) -> str:
    """What another person does: add a commit with the file ``name`` to ``branch`` of the server's repository (the branch is made from
    ``main`` when it is not there); the new tip."""
    work = server.root / f"person-{name}"
    server.git("clone", "-q", str(server.repository), str(work), cwd=server.root)
    there = bool(server.git("branch", "--list", branch).strip())
    server.git("checkout", "-q", "-B", branch, f"origin/{branch if there else 'main'}", cwd=work)
    (work / name).write_text(text)
    server.git("add", name, cwd=work)
    server.git("commit", "-qm", f"add {name}", cwd=work)
    server.git("push", "-q", "origin", f"HEAD:refs/heads/{branch}", cwd=work)
    return server.git("rev-parse", "HEAD", cwd=work).strip()


def _tip(server: GitServer, branch: str) -> str:
    return server.git("rev-parse", branch).strip()


def _pushes(calls: Calls) -> list[list[str]]:
    return [argv for argv, _ in calls.runs if argv[1:2] == ["push"]]


def _nothing_is_forced(calls: Calls) -> None:
    """No process of the job was told to force anything: no ``--force``, no ``-f``, no ``+`` in front of a reference."""
    flat = [a for argv, _ in calls.runs for a in argv]
    assert "--force" not in flat and "-f" not in flat and "--force-if-includes" not in flat
    assert not [a for a in flat if a.startswith("+") or ":+" in a]


def _after_the_cli(monkeypatch: pytest.MonkeyPatch, what: Any) -> None:
    """Do ``what()`` on the server right after the CLI ended and before the job pushes: somebody else is at work."""
    real = job_script.run_cli

    def run(order: dict[str, Any], key: str, cwd: str) -> tuple[int, str | None]:
        done = real(order, key, cwd)
        what()
        return done

    monkeypatch.setattr(job_script, "run_cli", run)


@pytest.mark.parametrize("missing", [None, "create"])
def test_a_named_branch_that_is_not_there_is_made_from_the_base_pushed_and_said_to_be_created(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
    missing: str | None,
) -> None:
    server.git("branch", "develop", "main")
    changes = {} if missing is None else {"missing": missing}
    order = _order(tmp_path, git=_named(server, base="develop", **changes))
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    assert code == 0, out
    assert server.git("show", f"{NAMED}:hello.txt").strip() == "hello from the agent"
    assert server.git("rev-parse", "main") == server.git(
        "rev-parse", "develop"
    )  # the bases are untouched
    assert server.git("log", "--format=%s", "main").strip() == "init"
    assert not [b for b in server.git("branch", "--list").split() if b.startswith("openartifact")]
    git = _git_data(out)
    assert (git["branch"], git["base"], git["pushed"], git["created"]) == (
        NAMED,
        "develop",
        True,
        True,
    )
    assert git["head"] == git["commit"] == _tip(server, NAMED)
    assert git["started_from"] == _tip(server, "develop")  # for a branch it made: the base's commit
    # the branch was not there, so the push expects that: an empty expected value
    assert f"--force-with-lease=refs/heads/{NAMED}:" in _pushes(calls)[0]
    _nothing_is_forced(calls)
    # the token is in the processes that talk to the server, and in no other: the look at the remote, the clone, the push
    with_token = [argv[1] for argv, env in calls.runs if env.get("GIT_TOKEN") == TOKEN]
    assert with_token == ["ls-remote", "clone", "push"]
    assert TOKEN not in out


@pytest.mark.parametrize("missing", [None, "create", "fail"])
def test_a_branch_that_exists_is_cloned_and_continued_with_a_push_that_only_adds_to_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
    missing: str | None,
) -> None:
    """Whatever is said of a branch that is missing, one that is there is the one the run works on: the evidence is ADR-183, section 12, row 2."""
    old_tip = _commit_on(server, NAMED, "existing.txt", "the work of an earlier step\n")
    changes = {} if missing is None else {"missing": missing}
    code, out = _run(tmp_path, _order(tmp_path, git=_named(server, **changes)), monkeypatch, capfd)
    assert code == 0, out
    assert (
        "existing.txt" in _fake(tmp_path, "ls").split()
    )  # the CLI worked in a copy of THAT branch
    new_tip = _tip(server, NAMED)
    assert new_tip != old_tip and server.git("rev-parse", f"{NAMED}~1").strip() == old_tip
    assert server.git("show", f"{NAMED}:existing.txt").strip() == "the work of an earlier step"
    assert server.git("show", f"{NAMED}:hello.txt").strip() == "hello from the agent"
    assert server.git("log", "--format=%s", "main").strip() == "init"  # the base is untouched
    git = _git_data(out)
    assert (git["started_from"], git["created"], git["pushed"]) == (old_tip, False, True)
    assert git["head"] == git["commit"] == new_tip
    # the push expects the branch to be where the clone found it, and sends one reference
    [push] = _pushes(calls)
    assert f"--force-with-lease=refs/heads/{NAMED}:{old_tip}" in push
    assert push[-3:] == [
        "--",
        server.url,
        f"HEAD:refs/heads/{NAMED}",
    ]  # the fixed address, one reference
    _nothing_is_forced(calls)
    with_token = [argv[1] for argv, env in calls.runs if env.get("GIT_TOKEN") == TOKEN]
    assert with_token == ["ls-remote", "clone", "push"]
    assert TOKEN not in out


def test_a_second_step_continues_from_what_the_first_one_pushed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    """The manual example of the ADR (2.5): implement, then implement again; the second step sees only the pushed state."""
    first_code, first_out = _run(
        tmp_path, _order(tmp_path, git=_named(server, missing="create")), monkeypatch, capfd
    )
    first = _git_data(first_out)
    assert first_code == 0 and first["created"] is True
    again = tmp_path / "again"
    again.mkdir()
    order = _order(again, git=_named(server, missing="fail"), env={"FAKE_FILE": "second.txt"})
    second_code, second_out = _run(again, order, monkeypatch, capfd)
    second = _git_data(second_out)
    assert second_code == 0, second_out
    assert (second["started_from"], second["created"], second["pushed"]) == (
        first["head"],
        False,
        True,
    )
    assert "hello.txt" in _fake(again, "ls").split()  # what the first step pushed
    assert server.git("log", "--format=%H", NAMED).split() == [
        second["head"],
        first["head"],
        _tip(server, "main"),
    ]


def test_a_branch_that_is_missing_stops_the_step_before_the_clone_when_it_is_set_to_fail(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    before = server.git("branch", "--list")
    order = _order(tmp_path, git=_named(server, missing="fail"))
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    assert code == job_script.EXIT_BRANCH
    git = _git_data(out)
    assert (git["pushed"], git["reason"]) == (False, MISSING)
    assert f'"step":"branch","ok":false,"error":"{MISSING}"' in out
    assert not (tmp_path / "fake.argv").exists()  # no tokens were spent
    assert not (tmp_path / "workspace" / "repo").exists()  # nothing was even cloned
    assert server.git("branch", "--list") == before
    assert [
        argv[1] for argv, _ in calls.runs if argv[0] == "git" and argv[1] in ("clone", "push")
    ] == []


def test_a_run_that_does_not_push_works_on_the_branch_that_exists_and_leaves_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    """A read of a branch (a run with Push off) has to see the branch, so it is looked up and cloned like any other run on a named branch."""
    tip = _commit_on(server, NAMED, "existing.txt", "work\n")
    code, out = _run(
        tmp_path,
        _order(tmp_path, git=_named(server, push=False, missing="fail")),
        monkeypatch,
        capfd,
    )
    git = _git_data(out)
    assert code == 0, out
    assert "existing.txt" in _fake(tmp_path, "ls").split()
    assert (git["pushed"], git["created"], git["head"], git["started_from"]) == (
        False,
        False,
        None,
        tip,
    )
    assert git["commit"] and git["commit"] != tip  # the job committed in its own copy
    assert _tip(server, NAMED) == tip
    assert not _pushes(calls)
    with_token = [argv[1] for argv, env in calls.runs if env.get("GIT_TOKEN") == TOKEN]
    assert with_token == ["ls-remote", "clone"]


def test_a_run_that_does_not_push_makes_a_missing_branch_in_its_copy_only_or_stops_when_set_to_fail(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    code, out = _run(tmp_path, _order(tmp_path, git=_named(server, push=False)), monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0 and git["branch"] == NAMED and git["pushed"] is False and git["commit"]
    assert (git["created"], git["head"], git["started_from"]) == (False, None, _tip(server, "main"))
    assert NAMED not in server.git("branch", "--list")
    assert not _pushes(calls)
    again = tmp_path / "fail"
    again.mkdir()
    code, out = _run(
        again, _order(again, git=_named(server, push=False, missing="fail")), monkeypatch, capfd
    )
    assert code == job_script.EXIT_BRANCH and _git_data(out)["reason"] == MISSING
    assert not (again / "fake.argv").exists()


def test_a_branch_that_moved_while_the_agent_worked_is_not_overwritten(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    old_tip = _commit_on(server, NAMED, "existing.txt", "work\n")
    moved: list[str] = []
    _after_the_cli(
        monkeypatch, lambda: moved.append(_commit_on(server, NAMED, "other.txt", "somebody else\n"))
    )
    code, out = _run(tmp_path, _order(tmp_path, git=_named(server)), monkeypatch, capfd)
    git = _git_data(out)
    assert code == job_script.EXIT_BRANCH
    assert (git["pushed"], git["reason"], git["created"], git["head"]) == (
        False,
        CHANGED,
        False,
        None,
    )
    assert git["commit"] and git["started_from"] == old_tip
    assert _tip(server, NAMED) == moved[0]  # what the other person pushed is still the tip
    assert server.git("rev-parse", f"{NAMED}~1").strip() == old_tip
    with pytest.raises(subprocess.CalledProcessError):
        server.git("cat-file", "-e", git["commit"])  # the run's commit never reached the server
    _nothing_is_forced(calls)
    assert [argv[1] for argv, env in calls.runs if env.get("GIT_TOKEN") == TOKEN] == [
        "ls-remote", "clone", "push", "ls-remote",
    ]  # fmt: skip
    assert TOKEN not in out


def test_a_branch_that_was_deleted_while_the_agent_worked_is_not_made_again(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    _commit_on(server, NAMED, "existing.txt", "work\n")
    _after_the_cli(monkeypatch, lambda: server.git("branch", "-D", NAMED))
    code, out = _run(tmp_path, _order(tmp_path, git=_named(server)), monkeypatch, capfd)
    git = _git_data(out)
    assert code == job_script.EXIT_BRANCH
    assert (git["pushed"], git["reason"]) == (False, CHANGED)
    assert NAMED not in server.git("branch", "--list")


@pytest.mark.parametrize("same_as_base", [True, False])
def test_a_branch_that_appears_while_the_agent_works_is_not_overwritten_even_where_the_push_would_be_a_fast_forward(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    same_as_base: bool,
) -> None:
    """The run made its branch from the base. The branch that appears points at the commit the run started from (so a plain push of the
    run's commit on top of it would move it) or has a commit of its own: the expected value of the push (the branch is not there) refuses both."""

    def appears() -> None:
        if same_as_base:
            server.git("branch", NAMED, "main")
        else:
            _commit_on(server, NAMED, "other.txt", "somebody else\n")

    _after_the_cli(monkeypatch, appears)
    code, out = _run(tmp_path, _order(tmp_path, git=_named(server)), monkeypatch, capfd)
    git = _git_data(out)
    assert code == job_script.EXIT_BRANCH
    assert (git["pushed"], git["reason"], git["commit"] is not None) == (False, APPEARED, True)
    assert git["created"] is False and git["head"] is None
    files = server.git("ls-tree", "--name-only", NAMED).split()
    assert "hello.txt" not in files  # the run's file is not there
    assert ("other.txt" in files) is not same_as_base  # the branch is what it was when it appeared
    assert git["started_from"] == _tip(server, "main")


@pytest.mark.parametrize("exists", [True, False], ids=["continued", "created"])
@pytest.mark.parametrize("clean", [False, True], ids=["tree changed", "tree clean"])
def test_a_branch_whose_history_the_cli_rewrote_is_not_pushed_and_the_remote_stays_as_it_is(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
    exists: bool,
    clean: bool,
) -> None:
    """The CLI amends the commit the run started from, so what the job would push does not descend from it: nothing is pushed, whether the
    job has something of its own to commit or not (a lease alone would let the rewrite through)."""
    tip = _commit_on(server, NAMED, "existing.txt", "work\n") if exists else _tip(server, "main")
    env = {"FAKE_REWRITE": "1", **({"FAKE_NOCHANGE": "1"} if clean else {})}
    code, out = _run(tmp_path, _order(tmp_path, git=_named(server), env=env), monkeypatch, capfd)
    git = _git_data(out)
    assert code == job_script.EXIT_BRANCH, out
    assert (git["pushed"], git["reason"], git["head"], git["created"]) == (
        False,
        REWRITTEN,
        None,
        False,
    )
    assert git["started_from"] == tip and git["commit"] and git["commit"] != tip
    assert not _pushes(calls)  # nothing was even sent
    if exists:
        assert _tip(server, NAMED) == tip
    else:
        assert NAMED not in server.git("branch", "--list")
    _nothing_is_forced(calls)


def test_a_cli_that_commits_its_own_work_and_leaves_a_clean_tree_has_it_pushed_on_a_named_branch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    tip = _commit_on(server, NAMED, "existing.txt", "work\n")
    env = {"FAKE_COMMIT": "1", "FAKE_NOCHANGE": "1"}
    code, out = _run(tmp_path, _order(tmp_path, git=_named(server), env=env), monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0, out
    assert (git["pushed"], git["changed_files"], git["started_from"]) == (True, [], tip)
    assert git["head"] == git["commit"] == _tip(server, NAMED)
    assert server.git("show", f"{NAMED}:by-cli.txt").strip() == "by the cli"
    assert server.git("rev-parse", f"{NAMED}~1").strip() == tip


def test_a_run_without_a_name_of_the_user_pushes_nothing_from_a_clean_tree_even_if_the_cli_committed_as_before(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    env = {"FAKE_COMMIT": "1", "FAKE_NOCHANGE": "1"}
    code, out = _run(tmp_path, _order(tmp_path, git=_git(server), env=env), monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0 and git["pushed"] is False and git["reason"] == "the agent changed nothing"
    assert "openartifact/run-1" not in server.git("branch", "--list")


def test_a_branch_that_exists_and_stays_as_it_is_when_the_agent_changed_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    tip = _commit_on(server, NAMED, "existing.txt", "work\n")
    order = _order(tmp_path, git=_named(server), env={"FAKE_NOCHANGE": "1"})
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0 and (git["pushed"], git["reason"]) == (False, "the agent changed nothing")
    assert (git["started_from"], git["created"], git["head"]) == (tip, False, None)
    assert _tip(server, NAMED) == tip and not _pushes(calls)


def test_a_branch_without_a_name_of_the_user_is_made_and_pushed_as_before_and_is_said_to_be_created(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    code, out = _run(tmp_path, _order(tmp_path, git=_git(server)), monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0 and git["pushed"] is True and git["created"] is True
    assert git["head"] == git["commit"] == _tip(server, "openartifact/run-1")
    assert git["started_from"] == _tip(server, "main")
    assert [argv[1] for argv, env in calls.runs if env.get("GIT_TOKEN") == TOKEN] == [
        "clone",
        "push",
    ]
    assert not [
        args
        for args, _ in calls.runs
        if "ls-remote" in args or any(a.startswith("--force-with-lease") for a in args)
    ]


def test_the_default_branch_of_the_remote_is_refused_as_the_name_before_anything_is_cloned(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    server.git("branch", "develop", "main")
    reason = "The branch main is the default branch of the repository: a run never pushes to it"
    for changes in ({}, {"missing": "fail"}, {"push": False}):
        order = _order(
            tmp_path, git=_git(server, base="develop", branch="main", named=True, **changes)
        )
        code, out = _run(tmp_path, order, monkeypatch, capfd)
        assert code == job_script.EXIT_BRANCH, changes
        assert _git_data(out)["reason"] == reason and reason in out
        assert (
            not (tmp_path / "fake.argv").exists() and not (tmp_path / "workspace" / "repo").exists()
        )
        assert server.git("log", "--format=%s", "main").strip() == "init"


def test_a_named_branch_that_is_the_base_is_refused_before_the_server_is_asked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    code, out = _run(
        tmp_path, _order(tmp_path, git=_named(server, branch="main")), monkeypatch, capfd
    )
    assert code == job_script.EXIT_ORDER and "never the base branch" in out
    assert server.requests == []


@pytest.mark.parametrize(
    "name", ["-x", "a/../b", "x.lock", "x/", "a b", "x" * 102, "", "HEAD:main"]
)
def test_a_named_branch_that_is_not_a_plain_branch_name_is_refused_before_the_server_is_asked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    name: str,
) -> None:
    code, out = _run(
        tmp_path, _order(tmp_path, git=_named(server, branch=name)), monkeypatch, capfd
    )
    assert code == job_script.EXIT_ORDER and "The branch name is not usable" in out
    assert server.requests == [] and not (tmp_path / "fake.argv").exists()


@pytest.mark.parametrize("missing", ["maybe", "", 1, None])
def test_a_choice_for_a_missing_branch_that_is_neither_create_nor_fail_is_refused_before_the_server_is_asked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    missing: Any,
) -> None:
    code, out = _run(
        tmp_path, _order(tmp_path, git=_named(server, missing=missing)), monkeypatch, capfd
    )
    assert code == job_script.EXIT_ORDER
    assert "If the branch does not exist is create or fail" in out
    assert server.requests == [] and not (tmp_path / "fake.argv").exists()


def test_a_wrong_token_at_the_look_at_the_remote_is_a_failed_clone_and_the_cli_never_starts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    monkeypatch.setenv("AGENT_GIT_TOKEN", "wrong")
    code, out = _run(
        tmp_path, _order(tmp_path, git=_named(server)), monkeypatch, capfd, secrets=False
    )
    assert code == job_script.EXIT_CLONE and '"step":"clone","ok":false' in out
    assert not (tmp_path / "fake.argv").exists()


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


# ── the order's other refusals and the steps that fail ───────────────


@pytest.mark.parametrize(
    ("order", "said"),
    [
        ([], "cannot be read"),  # not an object
        (
            {"version": 2, "cli": {"argv": ["x"]}},
            "cannot be read",
        ),  # a version the script does not know
        ({"version": 1, "cli": {"argv": []}}, "names no command"),
        ({"version": 1, "cli": {"argv": ["x", 1]}}, "names no command"),
        (
            {"version": 1, "cli": {"argv": ["x"]}, "git": {"url": "https://h/a"}},
            "git part is not usable",
        ),
    ],
)
def test_an_order_the_script_cannot_use_is_refused_with_its_reason_before_anything_runs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    order: Any,
    said: str,
) -> None:
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    assert code == job_script.EXIT_ORDER and said in out
    assert KEY not in out


def test_an_order_file_that_is_missing_is_a_refused_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(job_script, "ORDER_PATH", str(tmp_path / "not-there.json"))
    monkeypatch.setattr(job_script, "make_undumpable", lambda: False)
    assert job_script.main() == job_script.EXIT_ORDER
    assert '"step":"order","ok":false' in capfd.readouterr().out


def test_where_prctl_cannot_be_called_the_script_says_it_is_not_undumpable_instead_of_failing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import ctypes

    def refuse(*_: Any, **__: Any) -> Any:
        raise OSError("no libc")

    monkeypatch.setattr(ctypes, "CDLL", refuse)
    assert job_script.make_undumpable() is False


def test_a_cli_that_cannot_be_started_ends_the_job_with_its_own_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    broken = tmp_path / "broken"
    broken.write_bytes(
        b"\x00\x01 not a program"
    )  # executable, but not a format the system can start
    broken.chmod(0o755)
    order = _order(tmp_path, git=None)
    order["cli"]["argv"] = [str(broken)]
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    assert code == job_script.EXIT_CLI_START
    assert '"step":"cli","ok":false' in out and KEY not in out


def test_a_version_command_that_cannot_run_is_said_as_no_version_and_the_cli_still_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    order = _order(tmp_path, git=None)
    order["cli"]["version_argv"] = [str(tmp_path / "no-such-probe"), "--version"]
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    steps = [json.loads(x[len("OA-STEP ") :]) for x in out.splitlines() if x.startswith("OA-STEP ")]
    seen = next(x for x in steps if x["step"] == "version")
    assert seen["ok"] is False and seen["version"] is None
    assert code == 0 and (tmp_path / "fake.argv").exists()


def test_a_branch_name_git_does_not_accept_is_a_failed_clone_and_the_cli_never_starts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    order = _order(
        tmp_path, git=_git(server, branch="openartifact/.hidden")
    )  # passes the order's check, not git's
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    assert code == job_script.EXIT_CLONE and "branch could not be made" in out
    assert not (tmp_path / "fake.argv").exists()


def test_an_order_without_push_commits_on_the_branch_and_sends_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    code, out = _run(tmp_path, _order(tmp_path, git=_git(server, push=False)), monkeypatch, capfd)
    git = json.loads(next(line for line in out.splitlines() if line.startswith("OA-GIT "))[7:])
    assert (
        code == 0
        and git["pushed"] is False
        and git["commit"]
        and git["changed_files"] == ["hello.txt"]
    )
    assert "openartifact/run-1" not in server.git("branch", "--list")
    assert not [args for args, _ in calls.runs if "push" in args]


def test_a_push_the_server_refuses_is_said_with_its_reason_and_ends_the_job_with_its_own_status(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    real = job_script.git_environment
    seen: list[str] = []

    def once_right(order: dict[str, Any], token: str) -> dict[str, str]:
        seen.append(token)  # the clone gets the right token, the push a token the server refuses
        return real(order, token if len(seen) == 1 else "revoked-meanwhile")

    monkeypatch.setattr(job_script, "git_environment", once_right)
    code, out = _run(tmp_path, _order(tmp_path, git=_git(server)), monkeypatch, capfd)
    git = json.loads(next(line for line in out.splitlines() if line.startswith("OA-GIT "))[7:])
    assert code == job_script.EXIT_PUSH
    assert git["pushed"] is False and git["commit"] and git["reason"].startswith("the push failed")
    assert TOKEN not in out and "openartifact/run-1" not in server.git("branch", "--list")


# ── the repository's configuration before the push ───────────────────


def _repository(path: Path, url: str) -> Path:
    path.mkdir(parents=True)
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(["git", "init", "-q", str(path)], check=True, env=env)
    subprocess.run(["git", "-C", str(path), "remote", "add", "origin", url], check=True, env=env)
    return path


def test_a_clone_s_own_configuration_is_no_problem(tmp_path: Path) -> None:
    repo = _repository(tmp_path / "repo", "https://example.org/a/b.git")
    assert job_script.config_problem(str(repo), "https://example.org/a/b.git") is None


def test_a_remote_address_the_agent_changed_is_a_reason_not_to_push(tmp_path: Path) -> None:
    repo = _repository(tmp_path / "repo", "https://elsewhere.example/a/b.git")
    assert job_script.config_problem(str(repo), "https://example.org/a/b.git") == (
        "the remote's address was changed"
    )


def test_a_git_file_that_points_elsewhere_is_a_reason_not_to_push(tmp_path: Path) -> None:
    real = _repository(tmp_path / "real", "https://example.org/a/b.git")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".git").write_text(f"gitdir: {real / '.git'}\n")
    assert job_script.config_problem(str(repo), "https://example.org/a/b.git") == ".git is a file"


def test_a_directory_that_is_no_repository_is_a_reason_not_to_push(tmp_path: Path) -> None:
    (tmp_path / "plain").mkdir()
    assert job_script.config_problem(str(tmp_path / "plain"), "https://example.org/a/b.git") == (
        "the configuration cannot be read"
    )


# ── the last line, shortened to fit the runner's tail ────────────────


def test_a_last_line_that_is_no_json_is_repeated_as_unparsed_text_within_the_limit() -> None:
    said = json.loads(job_script.shorten("{not json" + "x" * 2_000_000, []))
    assert said["unparsed"].startswith("{not json")
    assert len(said["unparsed"]) == job_script.LAST_LIMIT_BYTES // 2


def test_an_answer_of_the_standard_length_is_not_cut() -> None:
    """ADR-142, second pass: the answer of a coding agent was cut at 4,500 bytes; 100,000 characters of the widest UTF-8 (12 bytes escaped) are whole."""
    answer = "\U0001f600" * 100_000
    line = json.dumps({"type": "result", "result": answer, "drop_me": 1})
    assert len(line.encode()) > 1_000_000
    data = json.loads(job_script.shorten(line, ["drop_me"]))
    assert data["result"] == answer and "result_truncated" not in data and "drop_me" not in data


def test_a_long_result_is_cut_so_that_the_line_fits_and_says_it_was_cut() -> None:
    line = json.dumps({"type": "result", "result": "ü" * 10_000_000, "drop_me": 1})
    text = job_script.shorten(line, ["drop_me"])
    data = json.loads(text)
    assert len(text.encode()) <= job_script.LAST_LIMIT_BYTES
    assert data["result_truncated"] is True and "drop_me" not in data
    assert set(data["result"]) == {"ü"}  # cut between characters, never inside one
