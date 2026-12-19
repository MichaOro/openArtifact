"""tools/nightly_plan.py: which branches the nightly full run tests, and the report of the night (card #465).

The rules (the owner's, card #465): ``main`` plus every other branch with a commit since its last completed full run; no
branches of bots (``dependabot/**``, ``release-please--*``) and no helper branches of agents (``worktree-agent-*``); at most N
other branches a night, the newest first, an excess is said in the report; the same commit as at the last completed full run is
skipped, also when that run was red (the report says since when); a cancelled or unfinished run does not count and is run again.
The history is read from the jobs of the earlier runs of ``full.yml`` (the plan is a pure function of the branches and that
history, so the tests need no GitHub). A ``gh`` call that fails is tried again (three attempts) and printed with GitHub's answer;
what still cannot be read does not stop the plan and is taken for the safe side, run rather than skip (the night of 2026-12-18 died
on one such call). Each rule has a test with small hand-made data.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

_PATH = Path(__file__).resolve().parents[1] / "tools" / "nightly_plan.py"
_SPEC = importlib.util.spec_from_file_location("nightly_plan", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
tool = importlib.util.module_from_spec(_SPEC)
sys.modules["nightly_plan"] = tool
_SPEC.loader.exec_module(tool)


def sha(n: int) -> str:
    return f"{n:012x}" + "a" * 28  # the first 12 digits differ, as they do for real commits


def branch(name: str, n: int, date: str = "2026-12-03T01:00:00+00:00") -> dict[str, str]:
    return {"name": name, "sha": sha(n), "date": date}


def job(name: str, conclusion: str | None, start: str, end: str) -> dict[str, Any]:
    return {
        "name": name,
        "status": "completed" if conclusion else "in_progress",
        "conclusion": conclusion,
        "started_at": start,
        "completed_at": end if conclusion else None,
    }


def run(
    run_id: int,
    day: int,
    *branches: tuple[str, int, str],
    status: str = "completed",
    conclusion: str = "success",
) -> dict[str, Any]:
    """A run of the night of 2026-12-<day> that tested branches (name, commit number, state of its jobs)."""
    jobs: list[dict[str, Any]] = []
    for name, n, state in branches:
        prefix = f"Full run {name} @ {sha(n)[:12]}"
        start, end = f"2026-12-{day:02d}T02:00:00Z", f"2026-12-{day:02d}T03:10:00Z"
        jobs.append(job(f"{prefix} / Ruff (lint + format)", "success", start, end))
        if state == "green":
            jobs.append(job(f"{prefix} / pytest (Python 3.12)", "success", start, end))
        elif state == "red":
            jobs.append(job(f"{prefix} / pytest (Python 3.12)", "failure", start, end))
        elif state == "cancelled":
            jobs.append(job(f"{prefix} / pytest (Python 3.12)", "cancelled", start, end))
        elif state == "running":
            jobs.append(job(f"{prefix} / pytest (Python 3.12)", None, start, end))
        else:
            raise AssertionError(state)
    return {
        "id": run_id,
        "status": status,
        "conclusion": conclusion,
        "completed_at": f"2026-12-{day:02d}T04:00:00Z",
        "jobs": jobs,
    }


def names(entries: list[dict[str, Any]]) -> list[str]:
    return [e["name"] for e in entries]


# ── the names ────────────────────────────────────────────────────────────────


def test_a_job_name_of_a_full_run_gives_the_branch_the_commit_and_the_job() -> None:
    parsed = tool.parse_job_name("Full run feat/a-b @ 0123456789ab / Browser tests (Playwright)")
    assert parsed == ("feat/a-b", "0123456789ab", "Browser tests (Playwright)")
    assert tool.parse_job_name("Plan of the nightly full run") is None
    assert tool.parse_job_name("Full run main @ XYZ / x") is None  # a commit is hexadecimal


def test_the_suffix_of_the_artifacts_has_no_character_an_artifact_name_forbids() -> None:
    suffix = tool.suffix("feat/a b:c*", sha(1))
    assert suffix == f"-feat-a-b-c-{sha(1)[:12]}"
    for forbidden in '"/\\:<>|*?\r\n ':
        assert forbidden not in suffix
    # two names that differ only in a forbidden character stay apart by their commit
    assert tool.suffix("a/b", sha(1)) != tool.suffix("a-b", sha(2))


# ── what counts as a completed full run ─────────────────────────────────────


def test_the_state_of_a_branch_in_a_run_is_green_red_or_incomplete() -> None:
    history = tool.history(
        [
            run(
                1,
                1,
                ("main", 1, "green"),
                ("feat/r", 2, "red"),
                ("feat/c", 3, "cancelled"),
                ("feat/p", 4, "running"),
            ),
        ]
    )
    assert history["main"][0].state == "success"
    assert history["feat/r"][0].state == "failure"
    assert history["feat/c"][0].state == "incomplete"  # a cancelled job: the run did not finish
    assert history["feat/p"][0].state == "incomplete"  # a job that is not completed
    assert history["main"][0].short == sha(1)[:12]


def test_skipped_jobs_alone_are_not_a_result_and_a_run_that_did_not_complete_is_left_out() -> None:
    only_skipped = run(1, 1, ("main", 1, "green"))
    for j in only_skipped["jobs"]:
        j["conclusion"] = "skipped"
    assert tool.history([only_skipped])["main"][0].state == "incomplete"
    assert tool.history([run(2, 1, ("main", 1, "green"), status="in_progress")]) == {}
    odd = run(3, 1, ("main", 1, "green"))
    odd["jobs"].append({"name": "Plan of the nightly full run", "conclusion": "success"})
    assert len(tool.history([odd])["main"]) == 1  # a job of no branch is not a branch


def test_the_runs_are_read_newest_first_whatever_the_order_of_the_input() -> None:
    history = tool.history(
        [
            run(1, 1, ("main", 1, "green")),
            run(2, 3, ("main", 2, "red")),
            run(3, 2, ("main", 3, "green")),
        ]
    )
    assert [e.run_id for e in history["main"]] == [2, 3, 1]


# ── the plan ─────────────────────────────────────────────────────────────────


def test_main_runs_when_its_commit_is_not_the_one_of_the_last_full_run_and_not_otherwise() -> None:
    changed = tool.plan([branch("main", 2)], [run(1, 1, ("main", 1, "green"))])
    assert names(changed["run"]) == ["main"] and changed["run"][0]["reason"] == "changed"
    same = tool.plan([branch("main", 1)], [run(1, 1, ("main", 1, "green"))])
    assert same["run"] == []
    assert same["skipped"][0]["name"] == "main" and same["skipped"][0]["state"] == "success"


def test_a_new_branch_without_any_full_run_runs_and_so_does_the_first_night_without_history() -> (
    None
):
    plan = tool.plan([branch("main", 1), branch("feat/new", 2)], [])
    assert names(plan["run"]) == ["main", "feat/new"]
    assert [e["reason"] for e in plan["run"]] == ["new", "new"]


def test_a_branch_whose_commit_is_unchanged_since_its_last_full_run_is_skipped() -> None:
    runs = [run(1, 1, ("main", 1, "green"), ("feat/a", 5, "green"))]
    plan = tool.plan([branch("main", 1), branch("feat/a", 5)], runs)
    assert plan["run"] == []
    assert names(plan["skipped"]) == ["main", "feat/a"]
    assert plan["skipped"][1]["reason"] == "unchanged, green since 01.12."


def test_an_unchanged_red_branch_is_skipped_too_and_the_report_says_since_when_it_is_red() -> None:
    runs = [
        run(1, 1, ("feat/a", 5, "red")),
        run(2, 2, ("feat/a", 5, "red")),  # the same commit red twice: since the first night
        run(3, 3, ("main", 1, "green")),
    ]
    plan = tool.plan([branch("main", 1), branch("feat/a", 5)], runs)
    assert plan["run"] == []
    red = next(s for s in plan["skipped"] if s["name"] == "feat/a")
    assert red["state"] == "failure"
    assert red["reason"] == "still red since 01.12."


def test_red_since_counts_only_the_unbroken_row_of_the_same_commit() -> None:
    runs = [
        run(1, 1, ("feat/a", 4, "green")),
        run(2, 2, ("feat/a", 5, "red")),
        run(3, 3, ("feat/a", 5, "red")),
    ]
    plan = tool.plan([branch("feat/a", 5)], runs)
    assert plan["skipped"][0]["reason"] == "still red since 02.12."


def test_a_new_commit_on_a_red_branch_runs_again() -> None:
    plan = tool.plan([branch("feat/a", 6)], [run(1, 1, ("feat/a", 5, "red"))])
    assert names(plan["run"]) == ["feat/a"] and plan["run"][0]["reason"] == "changed"


def test_a_cancelled_or_unfinished_run_does_not_count_and_the_branch_runs_again() -> None:
    for state in ("cancelled", "running"):
        plan = tool.plan([branch("feat/a", 5)], [run(1, 1, ("feat/a", 5, state))])
        assert names(plan["run"]) == ["feat/a"], state
    # an earlier complete run of the same commit still counts when the later one was cancelled
    runs = [run(1, 1, ("feat/a", 5, "green")), run(2, 2, ("feat/a", 5, "cancelled"))]
    assert tool.plan([branch("feat/a", 5)], runs)["run"] == []


def test_the_branches_of_bots_and_the_helper_branches_of_agents_never_run() -> None:
    branches = [
        branch("main", 1),
        branch("dependabot/pip/x-1.2", 2),
        branch("dependabot/github_actions/actions/checkout-7", 3),
        branch("release-please--branches--main", 4),
        branch("worktree-agent-a8c5cad26f6448b9b", 5),
        branch("feat/real", 6),
    ]
    plan = tool.plan(branches, [])
    assert names(plan["run"]) == ["main", "feat/real"]
    assert sorted(plan["excluded"]) == [
        "dependabot/github_actions/actions/checkout-7",
        "dependabot/pip/x-1.2",
        "release-please--branches--main",
        "worktree-agent-a8c5cad26f6448b9b",
    ]


def test_a_branch_named_like_a_bot_but_only_in_the_middle_is_not_excluded() -> None:
    plan = tool.plan([branch("feat/dependabot-notes", 1), branch("feat/worktree-agent-doc", 2)], [])
    assert sorted(names(plan["run"])) == ["feat/dependabot-notes", "feat/worktree-agent-doc"]


def test_seven_branches_at_the_limit_of_five_run_the_five_newest_and_the_rest_is_reported() -> None:
    branches = [branch("main", 1)] + [
        branch(f"feat/b{i}", 10 + i, f"2026-12-0{i}T12:00:00+00:00") for i in range(1, 8)
    ]
    plan = tool.plan(branches, [], max_branches=5)
    assert names(plan["run"]) == ["main", "feat/b7", "feat/b6", "feat/b5", "feat/b4", "feat/b3"]
    assert names(plan["over_limit"]) == ["feat/b2", "feat/b1"]  # the oldest wait for another night
    assert plan["max_branches"] == 5
    text = tool.render_plan(plan)
    assert "2 branches over the limit of 5" in text and "feat/b2" in text


def test_main_is_never_cut_by_the_limit_and_a_limit_of_zero_runs_only_main() -> None:
    branches = [branch("main", 1), branch("feat/a", 2), branch("feat/b", 3)]
    plan = tool.plan(branches, [], max_branches=0)
    assert names(plan["run"]) == ["main"]
    assert names(plan["over_limit"]) == ["feat/a", "feat/b"]  # the same date: by name


def test_the_same_date_is_ordered_by_name_so_every_night_chooses_the_same() -> None:
    same = "2026-12-03T12:00:00+00:00"
    branches = [branch("feat/b", 2, same), branch("feat/a", 3, same), branch("feat/c", 4, same)]
    assert names(tool.plan(branches, [], max_branches=2)["run"]) == ["feat/a", "feat/b"]


def test_a_branch_that_is_gone_from_the_repository_is_not_planned_and_main_may_be_missing() -> None:
    plan = tool.plan([branch("feat/a", 1)], [run(1, 1, ("feat/gone", 9, "green"))])
    assert names(plan["run"]) == [
        "feat/a"
    ]  # no main in this repository: nothing to add, nothing to fail


def test_the_matrix_has_one_entry_per_branch_with_its_commit_and_a_suffix_for_the_artifacts() -> (
    None
):
    plan = tool.plan([branch("main", 1), branch("feat/a", 2)], [])
    include = plan["matrix"]["include"]
    assert [e["name"] for e in include] == ["main", "feat/a"]
    assert include[1]["ref"] == sha(2) and include[1]["short"] == sha(2)[:12]
    assert include[1]["suffix"] == f"-feat-a-{sha(2)[:12]}"
    assert plan["count"] == 2
    assert json.loads(json.dumps(plan))["matrix"] == plan["matrix"]  # plain JSON for fromJSON


def test_a_plan_without_a_branch_to_run_has_an_empty_matrix_and_a_count_of_zero() -> None:
    plan = tool.plan([branch("main", 1)], [run(1, 1, ("main", 1, "green"))])
    assert plan["count"] == 0 and plan["matrix"] == {"include": []}


def test_an_explicit_ref_runs_whatever_the_history_says_and_names_itself() -> None:
    plan = tool.explicit("feat/x", sha(7), [run(1, 1, ("feat/x", 7, "green"))])
    assert names(plan["run"]) == ["feat/x"] and plan["run"][0]["reason"] == "asked for"
    assert plan["count"] == 1 and plan["matrix"]["include"][0]["ref"] == sha(7)


# ── the branches and the history from git and GitHub ────────────────────────


def test_the_branches_come_from_the_refs_of_git_without_the_head_pointer() -> None:
    text = (
        f"origin/HEAD {sha(1)} 2026-12-03T01:00:00+00:00\n"
        f"origin/main {sha(1)} 2026-12-03T01:00:00+00:00\n"
        f"origin/feat/a {sha(2)} 2026-12-02T01:00:00+00:00\n"
        "\n"
    )
    assert tool.branches_from_refs(text) == [
        {"name": "main", "sha": sha(1), "date": "2026-12-03T01:00:00+00:00"},
        {"name": "feat/a", "sha": sha(2), "date": "2026-12-02T01:00:00+00:00"},
    ]


def test_the_history_is_fetched_from_the_runs_and_the_jobs_of_the_workflow_and_only_reads() -> None:
    calls: list[list[str]] = []

    def gh(args: list[str]) -> str:
        calls.append(args)
        if "runs?" in args[-1] or args[-1].endswith("/runs"):
            return json.dumps(
                {
                    "workflow_runs": [
                        {
                            "id": 7,
                            "status": "completed",
                            "conclusion": "failure",
                            "updated_at": "2026-12-02T04:00:00Z",
                        }
                    ]
                }
            )
        return json.dumps(
            {
                "jobs": [
                    job(
                        "Full run main @ aaaaaaaaaaaa / x",
                        "success",
                        "2026-12-02T02:00:00Z",
                        "2026-12-02T03:00:00Z",
                    )
                ]
            }
        )

    runs = tool.fetch_runs("o/r", gh, limit=30)
    assert runs[0]["id"] == 7 and runs[0]["jobs"][0]["name"].startswith("Full run main")
    assert runs[0]["completed_at"] == "2026-12-02T04:00:00Z"
    assert all(c[0] == "api" for c in calls)  # gh api only: nothing is created, changed or started
    assert not any(
        m in " ".join(c)
        for c in calls
        for m in ("--method", "-X", "POST", "PUT", "PATCH", "DELETE")
    )
    assert any("actions/workflows/full.yml/runs" in c[-1] for c in calls)
    assert any("actions/runs/7/jobs" in c[-1] for c in calls)


def answer(code: int, out: str = "", err: str = "") -> subprocess.CompletedProcess[str]:
    """What ``subprocess.run`` gives back for one call of gh."""
    return subprocess.CompletedProcess(["gh"], code, out, err)


def test_a_gh_call_that_fails_is_tried_again_and_what_gh_wrote_to_stderr_is_printed(
    capsys: pytest.CaptureFixture[str],
) -> None:
    pauses: list[float] = []
    # a call that works at once: no pause, nothing printed
    works = tool.gh_cli(["api", "y"], run=lambda *a, **k: answer(0, "ok"), sleep=pauses.append)
    assert works == "ok" and pauses == [] and capsys.readouterr().err == ""
    answers = [answer(1, err="HTTP 502: Bad Gateway (https://api.github.com/x)\n"), answer(0, "{}")]
    calls: list[list[str]] = []

    def run(command: list[str], **options: Any) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        assert options["capture_output"] and options["text"] and not options["check"]
        return answers.pop(0)

    jobs = "repos/o/r/actions/runs/7/jobs"
    assert tool.gh_cli(["api", jobs], run=run, sleep=pauses.append) == "{}"
    assert calls == [["gh", "api", jobs]] * 2  # the same call once more
    assert pauses == [tool.GH_PAUSE]  # one pause before the second attempt, none after the success
    err = capsys.readouterr().err
    # the log says which call failed and what GitHub answered (before, check=True swallowed the answer)
    assert "actions/runs/7/jobs" in err and "attempt 1 of 3" in err
    assert "HTTP 502: Bad Gateway" in err


def test_a_gh_call_that_fails_every_time_stops_after_three_attempts_with_the_last_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[list[str]] = []
    pauses: list[float] = []

    def run(command: list[str], **options: Any) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        return answer(1, err=f"HTTP 502: Bad Gateway, try {len(calls)}\n")

    with pytest.raises(tool.GhError) as caught:
        tool.gh_cli(["api", "x"], run=run, sleep=pauses.append)

    assert len(calls) == tool.GH_ATTEMPTS == 3  # bounded: three attempts in all
    # a growing pause, none after the last attempt
    assert pauses == [tool.GH_PAUSE, 2 * tool.GH_PAUSE]
    error = str(caught.value)
    assert "exit code 1" in error and "HTTP 502: Bad Gateway, try 3" in error
    err = capsys.readouterr().err
    assert all(f"attempt {n} of 3" in err for n in (1, 2, 3))  # every failure is in the log


def test_a_run_whose_jobs_cannot_be_read_does_not_count_and_the_branches_it_may_have_tested_run() -> (
    None
):
    def gh(args: list[str]) -> str:
        if "actions/workflows/full.yml/runs" in args[-1]:
            return json.dumps(
                {
                    "workflow_runs": [
                        {"id": 8, "status": "completed", "updated_at": "2026-12-02T04:00:00Z"},
                        {"id": 7, "status": "completed", "updated_at": "2026-12-01T04:00:00Z"},
                    ]
                }
            )
        if "actions/runs/8/jobs" in args[-1]:
            raise tool.GhError("3 attempts failed, the last with exit code 1: HTTP 502")
        return json.dumps({"jobs": run(7, 1, ("main", 1, "green"), ("feat/a", 2, "red"))["jobs"]})

    # the plan goes on: one run that cannot be read is no reason to stop
    runs = tool.fetch_runs("o/r", gh)

    assert [r["id"] for r in runs] == [8, 7]
    assert runs[0]["jobs"] == [] and "HTTP 502" in runs[0]["unread"]
    assert "unread" not in runs[1]
    assert {e.run_id for entries in tool.history(runs).values() for e in entries} == {7}
    # a run read only in part (its first page, say, from a runs file) does not count either
    partly = {**run(9, 3, ("main", 1, "green")), "unread": "page 2: HTTP 502"}
    assert tool.history([partly]) == {}
    # run 8 may have tested feat/a at its new commit or feat/b: it does not count, as a cancelled run does not, so both
    # run; main has the same commit as at run 7, which still counts
    plan = tool.plan([branch("main", 1), branch("feat/a", 3), branch("feat/b", 4)], runs)
    assert sorted(names(plan["run"])) == ["feat/a", "feat/b"]
    assert names(plan["skipped"]) == ["main"]
    assert plan["unread"] == [{"run": 8, "error": runs[0]["unread"]}]
    text = tool.render_plan(plan)
    assert "the jobs of run 8 could not be read" in text and "HTTP 502" in text
    assert "does not count" in text


def test_without_the_list_of_runs_there_is_no_history_and_every_branch_runs_up_to_the_limit() -> (
    None
):
    def gh(args: list[str]) -> str:
        raise tool.GhError("3 attempts failed, the last with exit code 1: HTTP 503")

    runs = tool.fetch_runs("o/r", gh)

    assert tool.history(runs) == {}
    branches = [branch("main", 1), branch("feat/a", 2), branch("feat/b", 3)]
    plan = tool.plan(branches, runs, max_branches=1)
    # the safe side: run rather than skip, and the limit still holds
    assert names(plan["run"]) == ["main", "feat/a"]
    assert names(plan["over_limit"]) == ["feat/b"]
    assert plan["unread"] == [{"run": None, "error": runs[0]["unread"]}]
    text = tool.render_plan(plan)
    assert "the list of the full runs could not be read" in text and "HTTP 503" in text
    assert "every branch runs" in text


# ── the report ───────────────────────────────────────────────────────────────


def test_the_outcome_of_a_branch_in_this_night_is_its_state_its_duration_and_its_red_tests() -> (
    None
):
    jobs = run(1, 3, ("main", 1, "red"))["jobs"]
    out = tool.outcome(jobs)
    assert out.state == "failure"
    assert out.seconds == 70 * 60  # from the first start to the last end
    assert tool.duration_text(70 * 60) == "1 h 10 min"
    assert tool.duration_text(35 * 60 + 20) == "35 min"
    assert tool.duration_text(40) == "under 1 min"
    assert tool.duration_text(0) == "-"


def test_the_red_tests_are_read_from_the_junit_files() -> None:
    xml = """<testsuites><testsuite name="pytest">
      <testcase classname="tests.test_a" name="test_ok"/>
      <testcase classname="tests.test_a" name="test_bad"><failure message="x">boom</failure></testcase>
      <testcase classname="tests.e2e.test_b" name="test_err"><error message="y"/></testcase>
      <testcase classname="tests.test_a" name="test_skip"><skipped/></testcase>
    </testsuite></testsuites>"""
    assert tool.red_tests(xml) == ["tests.test_a::test_bad", "tests.e2e.test_b::test_err"]
    assert tool.red_tests("not xml") == []  # a broken file is no red test and no crash


def test_the_report_has_one_line_per_branch_and_says_what_was_skipped_and_what_waits() -> None:
    branches = [
        branch("main", 1),
        branch("feat/red", 2),
        branch("feat/same", 3),
        branch("feat/w1", 4, "2026-11-01T00:00:00+00:00"),
    ]
    runs = [run(1, 2, ("feat/same", 3, "red"))]
    plan = tool.plan(branches, runs, max_branches=1)
    outcomes = {
        "main": tool.Outcome(state="success", seconds=3720, red=[], coverage="96.1"),
        "feat/red": tool.Outcome(
            state="failure", seconds=600, red=["tests.test_a::test_bad"], coverage=None
        ),
    }
    text = tool.render_report(plan, outcomes, "2026-12-03")
    assert "# Nightly full run of 2026-12-03" in text
    rows = [line for line in text.splitlines() if line.startswith("| ") and "main" in line]
    assert any(sha(1)[:12] in r and "green" in r and "1 h 2 min" in r and "96.1" in r for r in rows)
    assert any("feat/red" in r and "red" in r and "1" in r for r in text.splitlines())
    assert "tests.test_a::test_bad" in text
    assert "feat/same" in text and "still red since 02.12." in text
    assert "1 branch over the limit of 1" in text and "feat/w1" in text


def test_a_branch_that_did_not_finish_is_named_incomplete_and_runs_again_the_next_night() -> None:
    plan = tool.plan([branch("main", 1)], [])
    text = tool.render_report(
        plan,
        {"main": tool.Outcome(state="incomplete", seconds=0, red=[], coverage=None)},
        "2026-12-03",
    )
    assert "incomplete" in text and "runs again" in text


def test_the_report_of_a_night_without_a_branch_to_run_says_so() -> None:
    plan = tool.plan([branch("main", 1)], [run(1, 1, ("main", 1, "green"))])
    assert "No branch has a new commit since its last full run" in tool.render_report(
        plan, {}, "2026-12-03"
    )


def test_the_report_says_what_of_the_history_could_not_be_read() -> None:
    unread = {"id": 8, "status": "completed", "jobs": [], "unread": "HTTP 502: Bad Gateway"}
    plan = tool.plan([branch("main", 1)], [unread])
    text = tool.render_report(plan, {}, "2026-12-03")
    assert "the jobs of run 8 could not be read (HTTP 502: Bad Gateway)" in text
    whole = tool.render_report(tool.plan([branch("main", 1)], []), {}, "2026-12-03")
    assert "could not be read" not in whole  # a history read in full says nothing of it


# ── the command line with a real git repository ─────────────────────────────


def test_the_command_line_plans_from_a_json_file_and_from_the_refs_of_a_real_repository(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args: str) -> str:
        done = subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
        )
        return done.stdout.strip()

    git("init", "-q", "-b", "main")
    (repo / "f").write_text("1", encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "one")
    git("branch", "feat/x")
    git("branch", "dependabot/pip/y")
    git("update-ref", "refs/remotes/origin/main", "main")
    git("update-ref", "refs/remotes/origin/feat/x", "feat/x")
    git("update-ref", "refs/remotes/origin/dependabot/pip/y", "dependabot/pip/y")
    monkeypatch.chdir(repo)
    history = tmp_path / "runs.json"
    history.write_text("[]", encoding="utf-8")

    code = tool.main(["plan", "--runs-file", str(history), "--max-branches", "5"])

    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert sorted(e["name"] for e in out["run"]) == ["feat/x", "main"]
    assert out["excluded"] == ["dependabot/pip/y"]
    assert out["matrix"]["include"][0]["name"] == "main"  # main first


def test_the_plan_of_the_command_line_goes_on_when_the_jobs_of_one_run_cannot_be_read(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # the night of 2026-12-18 (run 50201602926): the jobs of run 49583915781 could not be read, the plan stopped with a
    # traceback and no branch was tested that night; now that run does not count, the plan says so and the branches run
    def gh(args: list[str]) -> str:
        if "actions/workflows/full.yml/runs" in args[-1]:
            return json.dumps(
                {
                    "workflow_runs": [
                        {
                            "id": 49583915781,
                            "status": "completed",
                            "updated_at": "2026-12-15T20:03:09Z",
                        }
                    ]
                }
            )
        raise tool.GhError("3 attempts failed, the last with exit code 1: HTTP 502")

    monkeypatch.setattr(tool, "gh_cli", gh)
    monkeypatch.setattr(tool, "git_branches", lambda: [branch("main", 1), branch("feat/x", 2)])

    code = tool.main(["plan", "--repo", "MichaOro/openArtifact"])

    assert code == 0
    captured = capsys.readouterr()
    out = json.loads(captured.out)
    assert sorted(names(out["run"])) == ["feat/x", "main"] and out["count"] == 2
    # the report job reads the plan back, so the night's report can say it too
    assert [u["run"] for u in out["unread"]] == [49583915781]
    assert "HTTP 502" in out["unread"][0]["error"]
    assert "the jobs of run 49583915781 could not be read" in captured.err
    assert "HTTP 502" in captured.err


def test_the_output_for_github_has_the_matrix_the_count_and_a_one_line_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    plan = tool.plan([branch("main", 1), branch("feat/a", 2)], [])
    lines = tool.github_outputs(plan).splitlines()
    values = dict(line.split("=", 1) for line in lines)
    assert values["count"] == "2"
    assert json.loads(values["matrix"])["include"][0]["name"] == "main"
    assert all("\n" not in v for v in values.values())
    assert (
        json.loads(values["plan"])["run"][1]["name"] == "feat/a"
    )  # the report job reads the plan back from this


def test_the_outcomes_of_a_night_read_the_jobs_of_the_run_and_the_files_of_the_artifacts(
    tmp_path: Path,
) -> None:
    plan = tool.plan([branch("main", 1), branch("feat/a", 2)], [])
    jobs = run(9, 3, ("main", 1, "green"), ("feat/a", 2, "red"))["jobs"]
    a_suffix = plan["matrix"]["include"][1]["suffix"]
    m_suffix = plan["matrix"]["include"][0]["suffix"]
    bad = tmp_path / f"coverage-data-python-2{a_suffix}" / "junit"
    bad.mkdir(parents=True)
    (bad / "python-2.xml").write_text(
        '<testsuites><testsuite><testcase classname="tests.test_x" name="test_bad"><failure/></testcase></testsuite></testsuites>',
        encoding="utf-8",
    )
    e2e = tmp_path / f"junit-e2e-1{a_suffix}"
    e2e.mkdir()
    (e2e / "e2e-1.xml").write_text(
        '<testsuites><testsuite><testcase classname="tests.e2e.test_y" name="test_worse"><error/></testcase></testsuite></testsuites>',
        encoding="utf-8",
    )
    total = tmp_path / f"coverage-report{m_suffix}"
    total.mkdir()
    (total / "total.txt").write_text("96.4\n", encoding="utf-8")
    other = tmp_path / "coverage-data-python-1-unrelated-000000000000" / "junit"
    other.mkdir(parents=True)
    (other / "python-1.xml").write_text(
        '<testsuites><testsuite><testcase classname="tests.test_z" name="test_other"><failure/></testcase></testsuite></testsuites>',
        encoding="utf-8",
    )

    outcomes = tool.outcomes(plan, jobs, tmp_path)

    assert outcomes["main"].state == "success" and outcomes["main"].coverage == "96.4"
    assert outcomes["feat/a"].state == "failure"
    assert sorted(outcomes["feat/a"].red) == [
        "tests.e2e.test_y::test_worse",
        "tests.test_x::test_bad",
    ]
    assert outcomes["main"].red == []  # the files of another branch are not its tests
    assert (
        tool.outcomes(plan, [], tmp_path) == {}
    )  # a run that has no job of a branch has no outcome for it
