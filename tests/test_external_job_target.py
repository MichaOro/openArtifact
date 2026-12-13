"""The job script of an external agent and the target of its branch (ADR-183, increment 3, package A: see the target).

With a target the clone has the whole history and the target is fetched into the working copy, so the agent can read ``git diff origin/TARGET...HEAD``
and the step says how the branch stands to it. Run for real against the smart-HTTP git server of the tests and the stand-in CLI. What every test pins
beside its own reason: the target is read and never written, on the server, in every path.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from openartifact.agents.external import job_script
from tests.external_support import GitServer
from tests.test_external_job_script import (
    NAMED,
    TOKEN,
    Calls,
    _after_the_cli,
    _commit_on,
    _fake,
    _git,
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
TARGET_MISSING = "The target integration does not exist in the repository: the run has nothing to compare with or to bring in"
PROTECTED = "The branch release is protected by the operator (OPENARTIFACT_EXTERNAL_AGENTS_PROTECTED_BRANCHES): a run never pushes to it"


def _with_target(server: GitServer, **changes: Any) -> dict[str, Any]:
    return _named(server, target=TARGET, **changes)


def _refs(server: GitServer) -> str:
    """Every reference of the server's repository with the commit it is at: what a test compares before and after a run."""
    return server.git("for-each-ref", "--format=%(refname) %(objectname)")


def _target_with_two_commits(server: GitServer) -> str:
    _commit_on(server, TARGET, "t1.txt", "the first change of the target\n")
    return _commit_on(server, TARGET, "t2.txt", "the second change of the target\n")


def _the_target_is_where_it_was(server: GitServer, tip: str) -> None:
    """The run read the target and changed nothing of it."""
    assert _tip(server, TARGET) == tip
    assert server.git("log", "--format=%s", TARGET).split("\n")[0] != "Agent change"


# ── the target is fetched with its history and the difference is readable ──


def test_the_difference_to_the_target_is_readable_and_the_target_is_never_written(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    """The review of the manual example: ``git diff origin/TARGET...HEAD`` shows what the working branch holds and the target does not, and only that."""
    target_tip = _target_with_two_commits(server)
    work_tip = _commit_on(server, NAMED, "feature.txt", "what the branch adds\n")
    order = _order(tmp_path, git=_with_target(server), env={"FAKE_DIFF": TARGET})
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    assert code == 0, out
    difference = _fake(tmp_path, "diff")
    assert "+++ b/feature.txt" in difference and "what the branch adds" in difference
    assert (
        "t1.txt" not in difference and "t2.txt" not in difference
    )  # the target's own work is not part of it
    assert (
        _fake(tmp_path, "shallow").strip() == "false"
    )  # the reason it works: the history is whole
    assert (
        _fake(tmp_path, "targetlog").split()[0] == target_tip
    )  # origin/TARGET is the fetched tip, in the working copy
    # the run pushed its own branch and nothing else
    assert _tip(server, NAMED) != work_tip and _git_data(out)["pushed"] is True
    _the_target_is_where_it_was(server, target_tip)
    [push] = _pushes(calls)
    assert push[-3:] == ["--", server.url, f"HEAD:refs/heads/{NAMED}"]
    assert not [a for a in push if TARGET in a]
    _nothing_is_forced(calls)


def test_the_target_is_fetched_by_the_explicit_address_with_the_token_in_that_process_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    _target_with_two_commits(server)
    code, out = _run(tmp_path, _order(tmp_path, git=_with_target(server)), monkeypatch, capfd)
    assert code == 0, out
    # the look at the remote, the clone, the fetch and the push talk to the server with the token, and no other process does
    assert [argv[1] for argv, env in calls.runs if env.get("GIT_TOKEN") == TOKEN] == [
        "ls-remote",
        "clone",
        "fetch",
        "push",
    ]
    [fetch] = [argv for argv, _ in calls.runs if argv[1:2] == ["fetch"]]
    assert (
        fetch[-3:]
        == [
            "--",
            server.url,
            f"refs/heads/{TARGET}:refs/remotes/origin/{TARGET}",
        ]
    )  # not "origin": what a repository could have written into its configuration cannot redirect it; and no "+"
    asked = next(argv for argv, _ in calls.runs if argv[1:2] == ["ls-remote"])
    assert f"refs/heads/{TARGET}" in asked and f"refs/heads/{NAMED}" in asked
    ((_, cli_env),) = [c for c in calls.cli if c[0][0].endswith("/claude")]
    assert TOKEN not in "".join(cli_env.values()) and "GIT_TOKEN" not in cli_env
    assert TOKEN not in out and TOKEN not in _fake(tmp_path, "env")
    _nothing_is_forced(calls)


def test_without_a_target_the_clone_is_shallow_and_a_cli_cannot_read_a_difference(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    """The control of the test above: depth 1 as before, the target is not fetched, there is nothing to diff against (ADR-183 3.8, decision 12)."""
    _target_with_two_commits(server)
    order = _order(tmp_path, git=_named(server), env={"FAKE_DIFF": TARGET})
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    assert code == 0, out
    [clone] = [argv for argv, _ in calls.runs if argv[1:2] == ["clone"]]
    assert clone[clone.index("--depth") + 1] == "1"
    assert not [argv for argv, _ in calls.runs if argv[1:2] == ["fetch"]]
    assert _fake(tmp_path, "shallow").strip() == "true"
    assert "unknown revision" in _fake(tmp_path, "diff")
    git = _git_data(out)
    assert not {"target", "target_head", "ahead", "behind", "target_contained", "merged"} & set(git)


def test_a_clone_with_a_target_has_no_depth_and_a_run_that_does_not_push_reads_the_difference_too(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    target_tip = _target_with_two_commits(server)
    work_tip = _commit_on(server, NAMED, "feature.txt", "what the branch adds\n")
    before = _refs(server)
    order = _order(
        tmp_path, git=_with_target(server, push=False, missing="fail"), env={"FAKE_DIFF": TARGET}
    )
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    assert code == 0, out
    [clone] = [argv for argv, _ in calls.runs if argv[1:2] == ["clone"]]
    assert "--depth" not in clone and "--single-branch" in clone
    assert "feature.txt" in _fake(tmp_path, "diff")
    assert _refs(server) == before  # a review leaves nothing
    assert not _pushes(calls)
    assert [argv[1] for argv, env in calls.runs if env.get("GIT_TOKEN") == TOKEN] == [
        "ls-remote",
        "clone",
        "fetch",
    ]
    git = _git_data(out)
    assert (git["pushed"], git["started_from"], git["target_head"]) == (False, work_tip, target_tip)


def test_a_branch_the_run_makes_from_the_base_can_have_the_base_as_its_target(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    """Example 3 of the ADR: the base branch and the target are one name; the clone has the target as a remote branch already and the fetch agrees."""
    main = _tip(server, "main")
    order = _order(tmp_path, git=_named(server, target="main"), env={"FAKE_DIFF": "main"})
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0, out
    assert (git["created"], git["pushed"], git["target"], git["target_head"]) == (
        True,
        True,
        "main",
        main,
    )
    assert (git["target_contained"], git["behind"], git["ahead"]) == (True, 0, 1)
    assert (
        _fake(tmp_path, "diff") == ""
    )  # readable (no error), and nothing committed yet when the CLI looks
    assert _fake(tmp_path, "targetlog").split() == [main]
    assert _tip(server, "main") == main


def test_a_run_without_a_name_of_the_user_may_have_a_target_too(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    target_tip = _target_with_two_commits(server)
    order = _order(tmp_path, git=_git(server, target=TARGET), env={"FAKE_DIFF": TARGET})
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0, out
    assert (git["branch"], git["created"], git["pushed"], git["target_head"]) == (
        "openartifact/run-1",
        True,
        True,
        target_tip,
    )
    assert (
        _fake(tmp_path, "diff") == ""
    )  # a fresh branch holds nothing the target lacks, and the target's own work is not shown as a change
    _the_target_is_where_it_was(server, target_tip)
    assert not [a for argv in _pushes(calls) for a in argv if TARGET in a]


# ── how the branch stands to the target ──────────────────────────────


def test_the_step_says_how_far_the_branch_is_ahead_of_and_behind_the_target_and_that_it_does_not_contain_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    target_tip = _target_with_two_commits(server)
    work_tip = _commit_on(server, NAMED, "feature.txt", "what the branch adds\n")
    code, out = _run(tmp_path, _order(tmp_path, git=_with_target(server)), monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0, out
    assert (git["target"], git["target_head"]) == (TARGET, target_tip)
    # behind: the two commits of the target; ahead: the commit that was there and the one the job made for the agent's file
    assert (git["behind"], git["ahead"], git["target_contained"]) == (2, 2, False)
    assert (git["merged"], "conflicts" in git) == (
        "not_asked",
        False,
    )  # the target is only seen, not brought in
    assert git["started_from"] == work_tip and git["head"] == _tip(server, NAMED)
    _the_target_is_where_it_was(server, target_tip)


def test_a_branch_that_holds_the_target_says_so_and_is_behind_it_by_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    _commit_on(server, TARGET, "t1.txt", "the change of the target\n")
    server.git("branch", NAMED, TARGET)
    _commit_on(server, NAMED, "feature.txt", "what the branch adds\n")
    code, out = _run(tmp_path, _order(tmp_path, git=_with_target(server)), monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0, out
    assert (git["behind"], git["ahead"], git["target_contained"]) == (0, 2, True)
    assert git["target_head"] == _tip(server, TARGET)


def test_a_branch_that_is_the_target_and_has_nothing_of_its_own_is_neither_ahead_nor_behind(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    server.git("branch", TARGET, "main")
    server.git("branch", NAMED, "main")
    order = _order(
        tmp_path, git=_with_target(server, push=False), env={"FAKE_NOCHANGE": "1", "FAKE_FILE": "x"}
    )
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0, out
    assert git["reason"] == "the agent changed nothing"
    assert (git["behind"], git["ahead"], git["target_contained"]) == (0, 0, True)


def test_a_target_that_moves_while_the_agent_works_does_not_change_what_the_step_says_it_contained(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    """The step describes the target as it was fetched. Somebody else moves it afterwards: it is still where he put it, and the step still says what the run held."""
    fetched = _commit_on(server, TARGET, "t1.txt", "the change of the target\n")
    server.git("branch", NAMED, TARGET)
    moved: list[str] = []
    _after_the_cli(
        monkeypatch, lambda: moved.append(_commit_on(server, TARGET, "late.txt", "too late\n"))
    )
    code, out = _run(tmp_path, _order(tmp_path, git=_with_target(server)), monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0, out
    assert git["target_head"] == fetched != moved[0]
    assert (git["target_contained"], git["behind"], git["ahead"]) == (True, 0, 1)
    assert _tip(server, TARGET) == moved[0]  # the run never touched it
    assert server.git("rev-parse", f"{TARGET}~1").strip() == fetched


def test_a_push_that_was_refused_says_what_the_branch_on_the_server_holds_not_what_the_copy_would_have(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    """Nothing was pushed, so the branch on the server is where the run found it: the facts are about that."""
    _commit_on(server, TARGET, "t1.txt", "the change of the target\n")
    server.git("branch", NAMED, "main")
    started = _tip(server, NAMED)
    _after_the_cli(monkeypatch, lambda: _commit_on(server, NAMED, "other.txt", "somebody else\n"))
    code, out = _run(tmp_path, _order(tmp_path, git=_with_target(server)), monkeypatch, capfd)
    git = _git_data(out)
    assert code == job_script.EXIT_BRANCH and git["pushed"] is False
    assert git["started_from"] == started
    assert (git["target_contained"], git["behind"], git["ahead"]) == (False, 1, 0)


def test_a_cli_that_did_not_end_cleanly_leaves_the_target_it_found_in_the_result_and_no_counts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    target_tip = _target_with_two_commits(server)
    order = _order(tmp_path, git=_with_target(server), env={"FAKE_EXIT": "1"})
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    git = _git_data(out)
    assert code == 0 and git["pushed"] is False and "status 1" in git["reason"]
    assert (git["target"], git["target_head"]) == (TARGET, target_tip)
    assert not {"ahead", "behind", "target_contained"} & set(
        git
    )  # no git command ran after a CLI that failed
    assert git["merged"] == "not_asked"
    assert NAMED not in server.git("branch", "--list")


# ── what stops the job ───────────────────────────────────────────────


def test_a_target_that_is_not_in_the_repository_stops_the_job_before_anything_is_cloned(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    before = _refs(server)
    for changes in ({}, {"push": False}, {"named": False}):
        order = _order(tmp_path, git=_with_target(server, **changes))
        code, out = _run(tmp_path, order, monkeypatch, capfd)
        assert code == job_script.EXIT_BRANCH, changes
        assert _git_data(out)["reason"] == TARGET_MISSING and TARGET_MISSING in out
        assert not (tmp_path / "fake.argv").exists()  # no tokens were spent
        assert not (tmp_path / "workspace" / "repo").exists()  # nothing was cloned
    assert _refs(server) == before
    assert [argv[1] for argv, _ in calls.runs if argv[0] == "git" and argv[1] == "clone"] == []


def test_a_target_that_vanishes_between_the_clone_and_the_fetch_stops_the_job_before_the_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    _target_with_two_commits(server)
    real = job_script.clone

    def clone(order: dict[str, Any], token: str, exists: bool = False) -> tuple[str, str]:
        done = real(order, token, exists)
        server.git("branch", "-D", TARGET)  # somebody deletes it now
        return done

    monkeypatch.setattr(job_script, "clone", clone)
    code, out = _run(tmp_path, _order(tmp_path, git=_with_target(server)), monkeypatch, capfd)
    assert code == job_script.EXIT_CLONE
    assert '"step":"fetch","ok":false' in out
    assert not (tmp_path / "fake.argv").exists()
    assert NAMED not in server.git("branch", "--list")


def test_a_target_that_is_the_branch_of_the_run_is_refused_before_the_server_is_asked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    code, out = _run(
        tmp_path, _order(tmp_path, git=_named(server, target=NAMED)), monkeypatch, capfd
    )
    assert code == job_script.EXIT_ORDER and "The run's target is never the run's own branch" in out
    assert server.requests == [] and not (tmp_path / "fake.argv").exists()


@pytest.mark.parametrize("name", ["-x", "a/../b", "x.lock", "x/", "a b", "x" * 102, "HEAD:main", 5])
def test_a_target_that_is_not_a_plain_branch_name_is_refused_before_the_server_is_asked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    name: Any,
) -> None:
    code, out = _run(
        tmp_path, _order(tmp_path, git=_named(server, target=name)), monkeypatch, capfd
    )
    assert code == job_script.EXIT_ORDER and "The target name is not usable" in out
    assert server.requests == [] and not (tmp_path / "fake.argv").exists()


# ── protected names (the operator's list) ────────────────────────────


@pytest.mark.parametrize("changes", [{}, {"push": False}, {"missing": "fail"}])
def test_a_protected_name_is_refused_as_the_working_branch_before_anything_is_cloned(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    changes: dict[str, Any],
) -> None:
    _commit_on(server, "release", "r.txt", "the release\n")
    before = _refs(server)
    git = _named(server, branch="release", protected=["staging", "release"], **changes)
    code, out = _run(tmp_path, _order(tmp_path, git=git), monkeypatch, capfd)
    assert code == job_script.EXIT_BRANCH, out
    assert _git_data(out)["reason"] == PROTECTED and PROTECTED in out
    assert not (tmp_path / "fake.argv").exists() and not (tmp_path / "workspace" / "repo").exists()
    assert _refs(server) == before


def test_a_protected_name_may_be_the_target_because_a_target_is_only_read(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    release = _commit_on(server, "release", "r.txt", "the release\n")
    git = _named(server, target="release", protected=["release"])
    code, out = _run(tmp_path, _order(tmp_path, git=git), monkeypatch, capfd)
    assert code == 0, out
    assert _git_data(out)["target_head"] == release and _tip(server, "release") == release
    assert not [a for argv in _pushes(calls) for a in argv if a.endswith("release")]


def test_a_name_that_is_not_protected_is_not_refused_by_the_list_and_a_bad_list_is_a_refused_order(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    code, out = _run(
        tmp_path, _order(tmp_path, git=_named(server, protected=["release"])), monkeypatch, capfd
    )
    assert code == 0 and _git_data(out)["pushed"] is True, out
    for bad in ("release", ["a b"], [5], [""]):
        again = tmp_path / "bad"
        again.mkdir(exist_ok=True)
        code, out = _run(
            again, _order(again, git=_named(server, protected=bad)), monkeypatch, capfd
        )
        assert code == job_script.EXIT_ORDER and "protected branch names are not usable" in out


# ── the configuration and the commands after the CLI ────────────────


def test_no_git_command_runs_after_the_cli_before_the_configuration_is_checked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
    calls: Calls,
) -> None:
    """Whatever the CLI wrote into ``.git/config`` (a program for a filter, a driver, a pager) is never run by the commands that read the target's state."""
    _target_with_two_commits(server)
    order = _order(
        tmp_path, git=_with_target(server), env={"FAKE_EVIL_CONFIG": "http://127.0.0.1:9/"}
    )
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    git = _git_data(out)
    assert git["pushed"] is False and "refused to push" in git["reason"]
    assert not {"ahead", "behind", "target_contained"} & {
        k for k, v in git.items() if v is not None
    }
    assert calls.cli_at is not None
    after = [argv for argv, _ in calls.runs[calls.cli_at :] if argv[0] == "git"]
    assert after and after[0][1:4] == ["config", "--local", "--list"]
    assert [argv[1] for argv in after] == [
        "config"
    ]  # nothing else ran: the configuration was not what a clone writes
    assert code == 0
    assert NAMED not in server.git("branch", "--list")


def test_a_hook_the_agent_leaves_does_not_run_in_the_commands_that_read_the_target(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    server: GitServer,
) -> None:
    _target_with_two_commits(server)
    order = _order(tmp_path, git=_with_target(server), env={"FAKE_EVIL_HOOK": "1"})
    code, out = _run(tmp_path, order, monkeypatch, capfd)
    assert code == 0, out
    assert not (tmp_path / "fake.hook_env").exists()
    assert _git_data(out)["behind"] == 2
