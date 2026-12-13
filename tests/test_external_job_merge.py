"""The job script of an external agent brings the target in (ADR-183, increment 3, package B).

With the setting Bring in the target first the job merges the target into the working branch before the CLI starts. A clean merge is committed by the
job. A conflicted merge is left in progress for the CLI, which resolves it as the user's prompt says (the application adds nothing to the prompt). After
the CLI the job checks that nothing is left in conflict; if something is, NOTHING is pushed and the step says which files. The push rules of the earlier
increments hold: an expected value, only a descendant of what the run started from, never forced; and the target is read, never written. Run for real
against the smart-HTTP git server of the tests and the stand-in CLI.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from openartifact.agents.external import job_script
from tests.external_support import GitServer
from tests.test_external_job_script import (
    CHANGED,
    NAMED,
    REWRITTEN,
    TOKEN,
    Calls,
    _after_the_cli,
    _commit_on,
    _fake,
    _git_data,
    _named,
    _nothing_is_forced,
    _order,
    _pushes,
    _run,
    _tip,
    calls,
    server,
)

__all__ = ["calls", "server"]  # the fixtures of the tests of the job script, used by name

TARGET = "integration"
SHARED = "shared.txt"
BASE_TEXT = "line 1\nline 2\nline 3\n"
FROM_TARGET = "line 1\nline 2 from the target\nline 3\n"
FROM_BRANCH = "line 1\nline 2 from the branch\nline 3\n"
PROMPT = (
    "Reply with the single word pong"  # what the stand-in order says; the job adds nothing to it
)


#: The branches other people wrote to while a job ran (``_put``): a test that lets somebody move a branch under the job's feet says so by using it.
OTHERS_WROTE: set[str] = set()


def _put(server: GitServer, branch: str, name: str, text: str) -> str:
    """What another person does, once more with the same file name: add a commit with the file ``name`` to ``branch`` of the server's repository."""
    shutil.rmtree(server.root / f"person-{name}", ignore_errors=True)
    OTHERS_WROTE.add(branch)
    return _commit_on(server, branch, name, text)


def _refs_of(server: GitServer) -> dict[str, str]:
    lines = server.git("for-each-ref", "--format=%(refname) %(objectname)").splitlines()
    return {ref: oid for ref, oid in (line.split(" ", 1) for line in lines)}


@pytest.fixture(autouse=True)
def the_job_writes_to_its_working_branch_and_to_nothing_else(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rule of the whole increment, checked after EVERY run of every test here and not in a test of its own: the run pushes only its working
    branch; the target (and every other reference of the remote) is where it was, except what somebody else changed while the job ran."""
    if "server" not in request.fixturenames:
        return
    server: GitServer = request.getfixturevalue("server")
    real = job_script.main

    def main() -> int:
        OTHERS_WROTE.clear()  # (what the test did to set the remote up is not what is looked for)
        before = _refs_of(server)
        code = real()
        after = _refs_of(server)
        changed = {ref for ref in before.keys() | after.keys() if before.get(ref) != after.get(ref)}
        allowed = {f"refs/heads/{NAMED}", *(f"refs/heads/{name}" for name in OTHERS_WROTE)}
        assert changed <= allowed, f"the run changed {sorted(changed - allowed)} on the remote"
        return code

    monkeypatch.setattr(job_script, "main", main)


def _bring_in(server: GitServer, **changes: Any) -> dict[str, Any]:
    return _named(server, target=TARGET, bring_in=True, **changes)


def _refs(server: GitServer) -> str:
    return server.git("for-each-ref", "--format=%(refname) %(objectname)")


def _parents(server: GitServer, ref: str) -> list[str]:
    """The parents of the commit ``ref`` is at."""
    return server.git("rev-list", "--parents", "-n", "1", ref).split()[1:]


def _diverged(server: GitServer) -> tuple[str, str]:
    """The target and the branch each have a commit of their own, in files that do not meet: a merge is clean. The two tips."""
    target = _put(server, TARGET, "from-target.txt", "what the target adds\n")
    work = _put(server, NAMED, "own.txt", "what the branch adds\n")
    return target, work


def _in_conflict(server: GitServer) -> tuple[str, str]:
    """The target and the branch both change line 2 of one file: a merge conflicts in ``shared.txt``. The two tips."""
    _put(server, "main", SHARED, BASE_TEXT)
    target = _put(server, TARGET, SHARED, FROM_TARGET)
    work = _put(server, NAMED, SHARED, FROM_BRANCH)
    return target, work


def _ran(calls: Calls, command: str) -> list[tuple[list[str], dict[str, str]]]:
    return [(argv, env) for argv, env in calls.runs if argv[0] == "git" and argv[1:2] == [command]]


# ── a clean merge ────────────────────────────────────────────────────


def test_a_clean_merge_is_committed_by_the_job_before_the_cli_and_pushed_and_the_target_is_not_touched(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    target_tip, work_tip = _diverged(server)
    others = _refs(server).replace(f"refs/heads/{NAMED} {work_tip}\n", "")
    order = _order(tmp_path, git=_bring_in(server), env={"FAKE_MERGE": "look"})
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0, out
    # before the CLI started: the target's file is in the working copy and nothing is in progress
    assert _fake(tmp_path, "merging").strip() == "no"
    assert _fake(tmp_path, "head_at_start").strip() != work_tip  # the merge commit is there already
    assert (git["merged"], git["pushed"], git["target_contained"], git["behind"]) == (
        "merged",
        True,
        True,
        0,
    )
    assert "conflicts" not in git
    # the pushed branch has the merge commit: the branch's own tip first, then the target's tip
    merge_commit = server.git("rev-list", "--merges", "-n", "1", NAMED).strip()
    assert _parents(server, merge_commit) == [work_tip, target_tip]
    assert _parents(server, NAMED) == [
        merge_commit
    ]  # on top of it, the job's commit of the agent's file
    assert server.git("show", f"{NAMED}:from-target.txt").strip() == "what the target adds"
    assert server.git("show", f"{NAMED}:hello.txt").strip() == "hello from the agent"
    assert git["head"] == _tip(server, NAMED) and git["started_from"] == work_tip
    # the target is read, never written, and nothing else moved
    assert _tip(server, TARGET) == target_tip
    assert _refs(server).replace(f"refs/heads/{NAMED} {_tip(server, NAMED)}\n", "") == others
    [push] = _pushes(calls)
    assert push[-3:] == ["--", server.url, f"HEAD:refs/heads/{NAMED}"]
    assert f"--force-with-lease=refs/heads/{NAMED}:{work_tip}" in push
    _nothing_is_forced(calls)


def test_the_merge_runs_before_the_cli_without_the_token_without_hooks_and_without_an_editor(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    _diverged(server)
    code, out = _run(tmp_path, _order(tmp_path, git=_bring_in(server)), monkeypatch, capfd)
    assert code == 0, out
    [(merge, env)] = _ran(calls, "merge")
    assert calls.cli_at is not None and calls.runs.index((merge, env)) < calls.cli_at
    # the token is in the look at the remote, the clone, the fetch and the push, and in no other process, the merge least of all
    assert [argv[1] for argv, e in calls.runs if e.get("GIT_TOKEN") == TOKEN] == [
        "ls-remote",
        "clone",
        "fetch",
        "push",
    ]
    assert not {"GIT_TOKEN", "GIT_ASKPASS", "GIT_USERNAME"} & set(env)
    assert TOKEN not in "".join(env.values()) and TOKEN not in " ".join(merge)
    # no hook of the repository, no system or user configuration, no editor, no merge driver or filter of a configuration the job did not write
    assert (env["GIT_CONFIG_NOSYSTEM"], env["GIT_CONFIG_GLOBAL"]) == ("1", "/dev/null")
    settings = {
        env[f"GIT_CONFIG_KEY_{n}"]: env[f"GIT_CONFIG_VALUE_{n}"]
        for n in range(int(env["GIT_CONFIG_COUNT"]))
    }
    assert settings["core.hooksPath"] == "/dev/null" and settings["core.fsmonitor"] == "false"
    assert settings["commit.gpgsign"] == "false" and settings["core.attributesFile"] == "/dev/null"
    assert (env["GIT_EDITOR"], env["GIT_MERGE_AUTOEDIT"], env["GIT_ATTR_NOSYSTEM"]) == (
        "true",
        "no",
        "1",
    )
    assert "--no-edit" in merge and "--no-verify" in merge and "--no-gpg-sign" in merge
    assert "--allow-unrelated-histories" not in merge and "--force" not in merge
    # what is merged is the commit the target was at when it was fetched, by its id and not by a name
    assert len(merge[-1]) == 40 and merge[-1] == _git_data(out)["target_head"]


def test_a_hook_in_the_working_copy_does_not_run_at_the_merge(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    """A repository cannot bring a hook with a clone; if one is there anyway (a template of the image), the merge does not run it."""
    target_tip, work_tip = _diverged(server)
    real = job_script.clone
    marker = tmp_path / "hook-ran"

    def clone(order: dict[str, Any], token: str, exists: bool = False) -> tuple[str, str]:
        done = real(order, token, exists)
        hooks = Path(done[0]) / ".git" / "hooks"
        hooks.mkdir(exist_ok=True)
        for name in (
            "pre-merge-commit",
            "commit-msg",
            "post-merge",
            "prepare-commit-msg",
            "post-commit",
        ):
            (hooks / name).write_text(f"#!/bin/sh\necho {name} >> {marker}\n")
            (hooks / name).chmod(0o755)
        return done

    monkeypatch.setattr(job_script, "clone", clone)
    code, out = _run(tmp_path, _order(tmp_path, git=_bring_in(server)), monkeypatch, capfd)
    assert code == 0, out
    assert _git_data(out)["merged"] == "merged" and not marker.exists()
    # the control: the same hooks, the same merge, with a git that is not told to leave them alone, do run (else the test above proves nothing)
    repo = tmp_path / "workspace" / "repo"
    plain = ["git", "-c", "user.name=t", "-c", "user.email=t@example.org"]
    subprocess.run([*plain, "reset", "-q", "--hard", work_tip], cwd=repo, check=True)
    subprocess.run([*plain, "merge", "-q", "--no-edit", target_tip], cwd=repo, check=True)
    assert marker.exists() and "pre-merge-commit" in marker.read_text()


@pytest.mark.parametrize(
    "section,key",
    [
        ('[merge "evil"]\n\tname = x\n\tdriver = touch {marker} %O %A %B\n', "merge.evil.name"),
        ("[core]\n\teditor = touch {marker}\n", "core.editor"),
        ("[core]\n\thooksPath = {hooks}\n", "core.hookspath"),
        (
            '[filter "evil"]\n\tclean = touch {marker}\n\tsmudge = touch {marker}\n',
            "filter.evil.clean",
        ),
        (
            "[merge]\n\tverifySignatures = true\n[gpg]\n\tprogram = touch {marker}\n",
            "merge.verifysignatures",
        ),
    ],
    ids=["a merge driver", "an editor", "a hooks path", "a filter", "a signature check"],
)
def test_a_program_the_configuration_names_is_never_run_because_the_configuration_is_not_a_clone_s(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
    section: str,
    key: str,
) -> None:
    """Whatever is in ``.git/config`` that a clone does not write (a merge driver and an attribute that names it, an editor, a hooks path, a filter, a
    program for signatures) stops the job before the merge starts: git is not started in a repository that could make it run a program."""
    _in_conflict(server)
    real = job_script.clone
    marker = tmp_path / "program-ran"
    hooks = tmp_path / "evil-hooks"
    hooks.mkdir()
    (hooks / "pre-merge-commit").write_text(f"#!/bin/sh\ntouch {marker}\n")
    (hooks / "pre-merge-commit").chmod(0o755)

    def clone(order: dict[str, Any], token: str, exists: bool = False) -> tuple[str, str]:
        done = real(order, token, exists)
        config = Path(done[0]) / ".git" / "config"
        config.write_text(config.read_text() + section.format(marker=marker, hooks=hooks))
        (Path(done[0]) / ".git" / "info").mkdir(exist_ok=True)
        (Path(done[0]) / ".git" / "info" / "attributes").write_text(
            f"{SHARED} merge=evil filter=evil\n"
        )
        return done

    monkeypatch.setattr(job_script, "clone", clone)
    before = _refs(server)
    code, out = _run(tmp_path, _order(tmp_path, git=_bring_in(server)), monkeypatch, capfd)
    assert code == job_script.EXIT_MERGE
    assert not marker.exists() and not _ran(calls, "merge")
    reason = _git_data(out)["reason"]
    assert (
        reason
        == f"The target {TARGET} could not be merged into the branch {NAMED}: the setting {key} is not one a clone makes"
    )
    assert not (tmp_path / "fake.argv").exists()  # the CLI never started
    assert _refs(server) == before and not _pushes(calls)


def test_an_attribute_that_names_a_driver_nobody_defined_starts_nothing_and_the_conflict_is_the_one_git_makes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    """A repository can carry ``.gitattributes`` that name a merge driver or a filter, but a program comes only from a configuration, which the repository
    cannot bring with a clone: git merges with its own text merge and the CLI finds the usual markers."""
    _put(server, "main", ".gitattributes", f"{SHARED} merge=evil filter=evil diff=evil\n")
    _in_conflict(server)
    order = _order(
        tmp_path, git=_bring_in(server), env={"FAKE_MERGE": "resolve", "FAKE_NOCHANGE": "1"}
    )
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    assert code == 0, out
    assert _git_data(out)["merged"] == "conflicts_resolved"
    assert "<<<<<<<" in _fake(tmp_path, "conflicted")


# ── a merge that is not needed ───────────────────────────────────────


def test_a_branch_that_holds_the_target_already_is_up_to_date_and_the_run_continues_as_it_would(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    _put(server, TARGET, "from-target.txt", "what the target adds\n")
    server.git("branch", NAMED, TARGET)
    work_tip = _put(server, NAMED, "own.txt", "what the branch adds\n")
    code, out = _run(tmp_path, _order(tmp_path, git=_bring_in(server)), monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0, out
    assert (git["merged"], git["target_contained"], git["behind"], git["pushed"]) == (
        "up_to_date",
        True,
        0,
        True,
    )
    assert _parents(server, NAMED) == [
        work_tip
    ]  # no merge commit: only the job's own commit of the agent's file
    assert "conflicts" not in git


def test_nothing_is_pushed_when_the_target_was_in_and_the_agent_changed_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    """A repeat of a merge that is already done (the delivery loop of the ADR): the run says so and pushes nothing."""
    _put(server, TARGET, "from-target.txt", "what the target adds\n")
    server.git("branch", NAMED, TARGET)
    before = _refs(server)
    order = _order(tmp_path, git=_bring_in(server), env={"FAKE_NOCHANGE": "1"})
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0, out
    assert (git["merged"], git["pushed"], git["reason"]) == (
        "up_to_date",
        False,
        "the agent changed nothing",
    )
    assert (git["target_contained"], git["behind"], git["ahead"]) == (True, 0, 0)
    assert _refs(server) == before and not _pushes(calls)


def test_a_branch_that_is_behind_the_target_and_has_nothing_of_its_own_is_moved_up_to_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    """The merge is a fast-forward: the branch takes the target's commits, with no merge commit, and that is pushed even if the agent changed nothing."""
    server.git("branch", NAMED, "main")
    target_tip = _put(server, TARGET, "from-target.txt", "what the target adds\n")
    order = _order(tmp_path, git=_bring_in(server), env={"FAKE_NOCHANGE": "1"})
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0, out
    assert (git["merged"], git["pushed"], git["target_contained"]) == ("merged", True, True)
    assert _tip(server, NAMED) == target_tip == git["head"] and _tip(server, TARGET) == target_tip


def test_a_branch_the_run_makes_from_the_base_can_bring_the_target_in_and_is_pushed_as_a_new_branch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    target_tip = _put(server, TARGET, "from-target.txt", "what the target adds\n")
    code, out = _run(tmp_path, _order(tmp_path, git=_bring_in(server)), monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0, out
    assert (git["created"], git["merged"], git["target_contained"]) == (True, "merged", True)
    assert server.git("show", f"{NAMED}:from-target.txt").strip() == "what the target adds"
    assert _tip(server, TARGET) == target_tip
    assert (
        f"--force-with-lease=refs/heads/{NAMED}:" in _pushes(calls)[0]
    )  # the branch was not there: an empty expected value


# ── a conflict the CLI resolves ──────────────────────────────────────


def test_a_conflict_is_left_in_progress_for_the_cli_which_resolves_it_and_the_job_commits_the_merge(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    target_tip, work_tip = _in_conflict(server)
    order = _order(
        tmp_path, git=_bring_in(server), env={"FAKE_MERGE": "resolve", "FAKE_NOCHANGE": "1"}
    )
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0, out
    # what the CLI found: a merge in progress, the file in conflict, with the markers git writes
    assert _fake(tmp_path, "merging").strip() == "yes" and _fake(tmp_path, "unmerged").split() == [
        SHARED
    ]
    assert _fake(tmp_path, "head_at_start").strip() == work_tip
    conflicted = _fake(tmp_path, "conflicted")
    assert (
        "<<<<<<<" in conflicted
        and "line 2 from the target" in conflicted
        and "line 2 from the branch" in conflicted
    )
    # the application added nothing to the prompt and nothing to the command of the CLI
    assert _fake(tmp_path, "stdin") == PROMPT
    assert (
        "merge" not in _fake(tmp_path, "argv").lower()
        and "conflict" not in _fake(tmp_path, "argv").lower()
    )
    # the merge was concluded by the job with the message git prepared, with both parents, and pushed
    assert (git["merged"], git["conflicts"], git["pushed"]) == (
        "conflicts_resolved",
        [SHARED],
        True,
    )
    assert (git["target_contained"], git["behind"]) == (True, 0)
    assert _parents(server, NAMED) == [work_tip, target_tip]
    assert (
        server.git("log", "-1", "--format=%s", NAMED).strip()
        == f"Merge branch '{TARGET}' into {NAMED}"
    )
    assert server.git("show", f"{NAMED}:{SHARED}") == "resolved by the cli\n"
    assert git["head"] == _tip(server, NAMED)
    # the target is where it was, and the push added to the branch only
    assert _tip(server, TARGET) == target_tip
    assert server.git("show", f"{TARGET}:{SHARED}") == FROM_TARGET
    [push] = _pushes(calls)
    assert f"--force-with-lease=refs/heads/{NAMED}:{work_tip}" in push
    _nothing_is_forced(calls)


def test_a_conflict_the_cli_resolves_and_commits_itself_is_pushed_as_it_made_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    target_tip, work_tip = _in_conflict(server)
    order = _order(
        tmp_path, git=_bring_in(server), env={"FAKE_MERGE": "resolve-commit", "FAKE_NOCHANGE": "1"}
    )
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0, out
    assert (git["merged"], git["conflicts"], git["pushed"], git["target_contained"]) == (
        "conflicts_resolved",
        [SHARED],
        True,
        True,
    )
    assert _parents(server, NAMED) == [work_tip, target_tip]
    assert (
        server.git("log", "-1", "--format=%an", NAMED).strip() == "cli"
    )  # its commit, not the job's
    assert server.git("show", f"{NAMED}:{SHARED}") == "resolved by the cli\n"


def test_a_conflict_resolved_by_keeping_the_branch_as_it_was_is_still_a_merge_that_is_concluded_and_pushed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    """The tree of the merge equals the branch's own: nothing differs, and the merge still has to be recorded or the target is not contained."""
    target_tip, work_tip = _in_conflict(server)
    order = _order(
        tmp_path, git=_bring_in(server), env={"FAKE_MERGE": "ours", "FAKE_NOCHANGE": "1"}
    )
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0, out
    assert (git["merged"], git["pushed"], git["target_contained"]) == (
        "conflicts_resolved",
        True,
        True,
    )
    assert _parents(server, NAMED) == [work_tip, target_tip]
    assert server.git("show", f"{NAMED}:{SHARED}") == FROM_BRANCH


# ── a conflict that is not resolved: nothing is pushed ───────────────


@pytest.mark.parametrize(
    "behaviour,left",
    [("look", "unmerged paths"), ("add", "markers")],
    ids=["the file is still unmerged", "the file is staged with its markers in it"],
)
def test_a_conflict_that_is_not_resolved_pushes_nothing_and_says_which_files_conflict(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
    behaviour: str,
    left: str,
) -> None:
    target_tip, work_tip = _in_conflict(server)
    before = _refs(server)
    order = _order(tmp_path, git=_bring_in(server), env={"FAKE_MERGE": behaviour})
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    git = _git_data(out)
    assert code == job_script.EXIT_MERGE, out
    assert (git["pushed"], git["merged"], git["conflicts"]) == (False, "conflicts_left", [SHARED])
    assert git["commit"] is None and git["head"] is None and git["started_from"] == work_tip
    assert SHARED in git["reason"] and "not resolved" in git["reason"]
    assert (git["target_contained"], git["behind"]) == (False, 1)
    # nothing left the job: no push at all, the branch and the target are what they were, nothing of the run is on the server
    assert not _pushes(calls)
    assert (
        _refs(server) == before
        and _tip(server, NAMED) == work_tip
        and _tip(server, TARGET) == target_tip
    )
    assert '"step":"merge","ok":false' in out and '"step":"push"' not in out
    assert TOKEN not in out


def test_a_conflict_that_is_resolved_in_one_file_and_not_in_another_names_only_the_one_that_is_left(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    _put(server, "main", SHARED, BASE_TEXT)
    _put(server, "main", "second.txt", BASE_TEXT)
    _put(server, TARGET, SHARED, FROM_TARGET)
    _put(server, TARGET, "second.txt", FROM_TARGET)
    _put(server, NAMED, SHARED, FROM_BRANCH)
    _put(server, NAMED, "second.txt", FROM_BRANCH)
    real = job_script.run_cli

    def run(order: dict[str, Any], key: str, cwd: str) -> tuple[int, str | None]:
        done = real(order, key, cwd)
        (Path(cwd) / SHARED).write_text(
            "resolved\n"
        )  # the CLI resolves one file and forgets the other
        subprocess.run(["git", "add", SHARED], cwd=cwd, check=True)
        return done

    monkeypatch.setattr(job_script, "run_cli", run)
    before = _refs(server)
    order = _order(tmp_path, git=_bring_in(server), env={"FAKE_MERGE": "look"})
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    git = _git_data(out)
    assert code == job_script.EXIT_MERGE, out
    assert git["conflicts"] == ["second.txt"] and git["merged"] == "conflicts_left"
    assert _refs(server) == before and not _pushes(calls)


def test_a_cli_that_ended_with_an_error_after_a_conflict_pushes_nothing_either(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    target_tip, _ = _in_conflict(server)
    before = _refs(server)
    order = _order(tmp_path, git=_bring_in(server), env={"FAKE_MERGE": "resolve", "FAKE_EXIT": "1"})
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0 and git["pushed"] is False and "status 1" in git["reason"]
    assert (git["target"], git["target_head"]) == (TARGET, target_tip)
    assert (git["merged"], git["conflicts"]) == (
        "conflicts_left",
        [SHARED],
    )  # what the job left for the CLI: nothing of it was concluded
    assert _refs(server) == before and not _pushes(calls)


# ── a CLI that aborts the merge ──────────────────────────────────────


def test_a_cli_that_aborts_the_merge_has_the_rest_of_its_work_pushed_without_the_target_and_says_so(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    target_tip, work_tip = _in_conflict(server)
    order = _order(tmp_path, git=_bring_in(server), env={"FAKE_MERGE": "abort"})
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0, out
    assert (git["merged"], git["pushed"], git["target_contained"]) == ("aborted", True, False)
    assert git["conflicts"] == [SHARED] and git["behind"] == 1
    assert _parents(server, NAMED) == [work_tip]  # one parent: the target is not in it
    assert server.git("show", f"{NAMED}:{SHARED}") == FROM_BRANCH
    assert server.git("show", f"{NAMED}:hello.txt").strip() == "hello from the agent"
    assert _tip(server, TARGET) == target_tip
    with pytest.raises(
        subprocess.CalledProcessError
    ):  # the target's tip is not in the branch on the server
        server.git("merge-base", "--is-ancestor", target_tip, NAMED)


def test_a_cli_that_aborts_the_merge_and_changes_nothing_pushes_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    _in_conflict(server)
    before = _refs(server)
    order = _order(
        tmp_path, git=_bring_in(server), env={"FAKE_MERGE": "abort", "FAKE_NOCHANGE": "1"}
    )
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0, out
    assert (git["merged"], git["pushed"], git["target_contained"]) == ("aborted", False, False)
    assert git["reason"] == "the agent changed nothing"
    assert _refs(server) == before and not _pushes(calls)


# ── what stops the job before the CLI ────────────────────────────────


def test_a_target_with_no_history_in_common_stops_the_job_before_the_cli_and_pushes_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    work = server.root / "orphan"
    server.git("clone", "-q", str(server.repository), str(work), cwd=server.root)
    server.git("checkout", "-q", "--orphan", TARGET, cwd=work)
    server.git("rm", "-rqf", ".", cwd=work)
    (work / "other.txt").write_text("another history\n")
    server.git("add", "other.txt", cwd=work)
    server.git("commit", "-qm", "another root", cwd=work)
    server.git("push", "-q", "origin", f"HEAD:refs/heads/{TARGET}", cwd=work)
    before = _refs(server)
    code, out = _run(tmp_path, _order(tmp_path, git=_bring_in(server)), monkeypatch, capfd)
    git = _git_data(out)
    assert code == job_script.EXIT_MERGE, out
    assert (
        git["pushed"] is False
        and "unrelated histories" in git["reason"]
        and git["reason"].startswith(
            f"The target {TARGET} could not be merged into the branch {NAMED}:"
        )
    )
    assert (
        git.get("merged") is None
    )  # the merge could not be tried: there is nothing to say of its result
    assert not (tmp_path / "fake.argv").exists() and not _pushes(calls)
    assert _refs(server) == before


# ── the push rules of the earlier increments hold ────────────────────


def test_a_branch_that_moved_while_the_agent_resolved_the_conflict_is_not_overwritten(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    target_tip, work_tip = _in_conflict(server)
    moved: list[str] = []
    _after_the_cli(
        monkeypatch, lambda: moved.append(_put(server, NAMED, "other.txt", "somebody else\n"))
    )
    order = _order(
        tmp_path, git=_bring_in(server), env={"FAKE_MERGE": "resolve", "FAKE_NOCHANGE": "1"}
    )
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    git = _git_data(out)
    assert code == job_script.EXIT_BRANCH, out
    assert (git["pushed"], git["reason"]) == (False, CHANGED)
    assert _tip(server, NAMED) == moved[0] and _tip(server, TARGET) == target_tip
    assert git["started_from"] == work_tip and git["commit"]
    _nothing_is_forced(calls)


def test_a_cli_that_takes_commits_of_the_branch_away_after_the_merge_has_nothing_pushed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    target_tip, work_tip = _diverged(server)
    # (an amend of the merge commit would keep the branch's own commit as its parent: it is the job's own commit, nobody has it yet; so the CLI goes back past it)
    order = _order(tmp_path, git=_bring_in(server), env={"FAKE_MERGE": "rewind"})
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    git = _git_data(out)
    assert code == job_script.EXIT_BRANCH, out
    assert (git["pushed"], git["reason"]) == (False, REWRITTEN)
    assert _tip(server, NAMED) == work_tip and _tip(server, TARGET) == target_tip
    assert not _pushes(calls)


def test_a_target_that_moves_while_the_agent_works_is_not_in_the_branch_and_the_step_says_what_it_did_contain(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    target_tip, _ = _diverged(server)
    moved: list[str] = []
    _after_the_cli(
        monkeypatch, lambda: moved.append(_put(server, TARGET, "late.txt", "too late\n"))
    )
    code, out = _run(tmp_path, _order(tmp_path, git=_bring_in(server)), monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0, out
    assert (git["target_head"], git["target_contained"], git["behind"]) == (target_tip, True, 0)
    assert (
        _tip(server, TARGET) == moved[0]
    )  # it is where the other person put it: the run neither pushed to it nor lost it
    assert "late.txt" not in server.git("ls-tree", "--name-only", NAMED).split()


# ── what is a conflict that is left ──────────────────────────────────


@pytest.mark.parametrize(
    "text,left",
    [
        (b"a\n<<<<<<< HEAD\nb\n=======\nc\n>>>>>>> integration\n", True),
        (b"a\n<<<<<<<\nb\n", True),
        (b"a\r\n<<<<<<<\r\nb\r\n", True),
        (b"a\n>>>>>>> integration\n", True),
        (
            b"a\n=======\nb\n",
            False,
        ),  # a line of equal signs alone is a heading in a text, not a conflict
        (b"a <<<<<<< b\n", False),  # a marker is at the start of a line
        (b"<<<<<< six\n>>>>>>>> eight\n", False),  # seven, not six or eight
        (b"resolved\n", False),
    ],
)
def test_a_conflict_marker_is_a_start_or_an_end_line_of_git_and_nothing_else(
    tmp_path: Path, text: bytes, left: bool
) -> None:
    (tmp_path / SHARED).write_bytes(text)
    assert job_script.has_markers(str(tmp_path), SHARED) is left


def test_a_file_that_is_gone_or_is_a_link_has_no_marker_and_a_link_is_not_followed(
    tmp_path: Path,
) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("<<<<<<< HEAD\n")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "link.txt").symlink_to(outside)
    assert not job_script.has_markers(str(repo), "link.txt")
    assert not job_script.has_markers(str(repo), "gone.txt")


def test_the_files_in_conflict_are_cut_at_fifty_and_say_so_and_the_message_names_five() -> None:
    names = [f"f{n:02}.txt" for n in range(60)]
    result: dict[str, Any] = {}
    job_script.put_conflicts(result, names)
    assert result["conflicts"] == names[:50] and result["conflicts_truncated"] is True
    short: dict[str, Any] = {}
    job_script.put_conflicts(short, names[:3])
    assert short == {"conflicts": names[:3]}
    assert job_script.unresolved_message("t", "b", names[:7]) == (
        "The merge of the target t into the branch b is not resolved (f00.txt, f01.txt, f02.txt, f03.txt, f04.txt and 2 more): "
        "nothing was pushed, so that no conflict is sent"
    )


# ── what an order may ask ────────────────────────────────────────────


@pytest.mark.parametrize(
    "changes",
    [
        {"target": None},  # no target: nothing to bring in
        {"target": ""},
        {"named": False},  # the branch has a name of the run's own: nothing to continue
        {"push": False},  # nothing would leave the job
        {"bring_in": "yes"},
    ],
)
def test_bring_in_needs_a_target_a_named_branch_and_a_push_and_is_refused_before_the_server_is_asked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    changes: dict[str, Any],
) -> None:
    git = {**_bring_in(server), **changes}
    code, out = _run(tmp_path, _order(tmp_path, git=git), monkeypatch, capfd)
    assert code == job_script.EXIT_ORDER
    assert "Bring in the target first" in out
    assert server.requests == [] and not (tmp_path / "fake.argv").exists()
