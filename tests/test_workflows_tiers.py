"""The structure of the workflows that run the tiers (card #465): what only the first real run on GitHub can prove is listed in
docs/guides/CI-CD.md; what a file can prove, these tests do.

* every ``uses`` of another repository is pinned to a commit, every ``needs`` names a job of the same file, the brackets of every
  expression are closed;
* ``ci.yml``: runs on a pull request and on a push to main only, the jobs that the rulesets require keep their names, the tier
  is ``core`` unless a caller says ``full``, the tests are chosen by tier, the 95 % bar is the full run's, a pull request has the
  coverage of its changed lines instead, and a push with an open pull request steps aside;
* ``release.yml`` runs the full tier; ``full.yml`` runs by ``schedule`` and by hand, only reads, plans first and calls ``ci.yml``
  for each branch.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
REQUIRED_NAMES = {
    "Ruff (lint + format)",
    "JavaScript syntax + Markdown links",
    "mypy (strict)",
    "pytest (Python 3.12)",
    "Browser tests (Playwright)",
    "Docker build, smoke test, sandbox boundaries",
}


def load(name: str) -> dict[str, Any]:
    data = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def triggers(doc: dict[str, Any]) -> dict[str, Any]:
    keys: dict[Any, Any] = doc
    on = keys.get("on", keys.get(True))  # YAML 1.1 reads the key `on` as true
    assert isinstance(on, dict)
    return on


def text(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def all_workflows() -> list[str]:
    return sorted(p.name for p in WORKFLOWS.glob("*.yml"))


@pytest.mark.parametrize("name", all_workflows())
def test_every_action_of_another_repository_is_pinned_to_a_commit(name: str) -> None:
    for number, line in enumerate(text(name).splitlines(), 1):
        match = re.match(r"\s*-?\s*uses:\s*(\S+)", line)
        if not match:
            continue
        target = match.group(1)
        if target.startswith("./"):
            continue
        assert re.fullmatch(r"[\w.\-]+/[\w.\-/]+@[0-9a-f]{40}", target), (
            f"{name}:{number} is not pinned: {target}"
        )


@pytest.mark.parametrize("name", all_workflows())
def test_every_need_names_a_job_of_the_file_and_every_expression_is_closed(name: str) -> None:
    doc = load(name)
    jobs = doc["jobs"]
    for job_id, job in jobs.items():
        needs = job.get("needs", [])
        for needed in [needs] if isinstance(needs, str) else needs:
            assert needed in jobs, f"{name}: {job_id} needs {needed}, which is no job"
    raw = text(name)
    # a `}}` of the shell (${VAR#x}}) is no expression; every opening has a closing
    assert len(re.findall(r"\$\{\{.*?\}\}", raw, flags=re.S)) == raw.count("${{"), (
        f"{name}: an expression is not closed"
    )
    for expression in re.findall(r"\$\{\{(.*?)\}\}", raw, flags=re.S):
        assert expression.count("(") == expression.count(")"), f"{name}: brackets in {expression!r}"


def test_ci_runs_for_a_pull_request_and_for_a_push_to_main_only_and_when_called() -> None:
    on = triggers(load("ci.yml"))
    assert set(on) == {"workflow_call", "push", "pull_request"}
    # a branch is tested by its pull request and by the nightly full run: a push to a branch starts nothing (owner's decision, card #473)
    assert on["push"]["branches"] == ["main"]
    assert "main" in on["pull_request"]["branches"]
    inputs = on["workflow_call"]["inputs"]
    assert inputs["tier"]["default"] == "core"  # a caller that says nothing runs the short tier
    assert {"tier", "ref", "suffix"} <= set(inputs)


def test_ci_keeps_the_names_the_rulesets_require() -> None:
    names = {job.get("name") for job in load("ci.yml")["jobs"].values()}
    assert names >= REQUIRED_NAMES


def test_ci_cancels_the_run_a_new_push_makes_stale_but_never_one_of_main_or_of_the_full_run() -> (
    None
):
    concurrency = load("ci.yml")["concurrency"]
    group = concurrency["group"]
    assert (
        "github.head_ref" in group and "github.event_name" in group
    )  # one group per branch and kind of event
    assert (
        "github.run_id" in group
    )  # a full run has a group of its own: calls of one night never cancel each other
    cancel = str(concurrency["cancel-in-progress"])
    assert "refs/heads/main" in cancel and "'full'" in cancel


def test_ci_chooses_the_tests_by_tier_and_the_tier_is_core_unless_the_caller_says_full() -> None:
    doc = load("ci.yml")
    assert doc["env"]["TIER"] == "${{ inputs.tier || 'core' }}"
    raw = text("ci.yml")
    assert 'tier_tests.py --select "$TIER" python' in raw
    assert 'tier_tests.py --select "$TIER" e2e' in raw
    assert (
        raw.count('tier_tests.py --tier "$TIER" --marker python') >= 3
    )  # the gate, the blocks, the sandbox tests
    assert 'tier_tests.py --tier "$TIER" --marker e2e' in raw
    assert "shard_tests.py --select python" not in raw  # the old way, which ran everything, is gone
    assert "extended" not in re.sub(
        r"#.*", "", raw
    )  # no step names the tier that a pull request never runs


def test_the_95_percent_bar_is_the_full_runs_and_a_pull_request_has_none_but_the_changed_lines() -> (
    None
):
    raw = text("ci.yml")
    assert '[ "$TIER" = full ]' in raw
    assert "--fail-under=0" in raw  # core: no global bar
    assert "tools/diff_coverage.py" in raw
    assert "DIFF_FAIL_UNDER" in raw and "vars.DIFF_FAIL_UNDER || '0'" in raw
    steps = load("ci.yml")["jobs"]["test"]["steps"]
    diff = next(s for s in steps if "diff_coverage" in s.get("run", ""))
    assert diff["if"] == "env.TIER != 'full'"
    assert "DIFF_FAIL_UNDER == '0'" in str(
        diff["continue-on-error"]
    )  # report only while the bar is 0


def test_a_push_with_an_open_pull_request_steps_aside_and_every_first_job_waits_for_the_decision() -> (
    None
):
    jobs = load("ci.yml")["jobs"]
    assert "trigger" in jobs
    for job_id in ("lint", "static", "type-check", "rules", "plan", "gate", "test", "e2e"):
        job = jobs[job_id]
        assert "trigger" in job["needs"], job_id
        assert "needs.trigger.outputs.skip != 'true'" in str(job["if"]), job_id
    for job_id in ("python-block", "e2e-block", "docker"):
        assert "gate" in jobs[job_id]["needs"]  # a skipped gate skips them


def test_ci_gives_every_called_instance_artifacts_of_its_own() -> None:
    raw = text("ci.yml")
    names = re.findall(
        r"^\s+name: (coverage-data-[^\n]*|coverage-report[^\n]*|junit-e2e-[^\n]*|playwright-traces-[^\n]*)$",
        raw,
        flags=re.M,
    )
    assert len(names) >= 5
    assert all("${{ inputs.suffix }}" in n for n in names), names
    assert (
        "ref: ${{ inputs.ref }}" in raw
    )  # every checkout takes the commit the caller names (empty: the default)
    # the job "trigger" takes the commit that started the run: its tool must exist even on a branch from before the tiers
    assert raw.count("uses: actions/checkout@") == raw.count("ref: ${{ inputs.ref }}") + 1


def test_ci_adds_no_permission_the_callers_would_have_to_grant() -> None:
    doc = load("ci.yml")
    assert doc["permissions"] == {"contents": "read"}
    for job_id, job in doc["jobs"].items():
        if "permissions" in job:
            assert job["permissions"] == {"contents": "read", "actions": "read"}, job_id


def test_release_runs_the_full_tier() -> None:
    ci = load("release.yml")["jobs"]["ci"]
    assert ci["uses"] == "./.github/workflows/ci.yml"
    assert ci["with"]["tier"] == "full"
    assert ci["permissions"] == {"contents": "read", "actions": "read"}


def test_the_nightly_run_has_one_cron_a_hand_start_and_only_reads() -> None:
    doc = load("full.yml")
    on = triggers(doc)
    assert set(on) == {"schedule", "workflow_dispatch"}
    assert len(on["schedule"]) == 1 and len(on["schedule"][0]["cron"].split()) == 5
    assert on["workflow_dispatch"]["inputs"]["ref"]["required"] is False
    assert doc["permissions"] == {"contents": "read", "actions": "read"}
    raw = text("full.yml")
    for forbidden in ("write", "issues", "secrets.", "pull-requests"):
        assert forbidden not in re.sub(r"#.*", "", raw), forbidden
    assert "--method" not in raw and "-X " not in raw  # gh api only reads


def test_the_nightly_run_plans_then_calls_ci_for_each_branch_then_reports() -> None:
    doc = load("full.yml")
    jobs = doc["jobs"]
    assert set(jobs) == {"plan", "run", "report"}
    run = jobs["run"]
    assert run["needs"] == "plan" or run["needs"] == ["plan"]
    assert run["uses"] == "./.github/workflows/ci.yml"
    assert run["with"] == {
        "tier": "full",
        "ref": "${{ matrix.ref }}",
        "suffix": "${{ matrix.suffix }}",
    }
    assert run["strategy"]["matrix"] == "${{ fromJSON(needs.plan.outputs.matrix) }}"
    assert run["strategy"]["fail-fast"] is False
    assert "needs.plan.outputs.count != '0'" in run["if"]
    assert run["name"].startswith(
        "Full run ${{ matrix.name }} @ "
    )  # tools/nightly_plan.py reads the history from this name
    assert run["permissions"] == {"contents": "read", "actions": "read"}
    report = jobs["report"]
    assert "always()" in report["if"] and set(report["needs"]) == {"plan", "run"}
    assert jobs["plan"]["outputs"].keys() >= {"count", "matrix", "plan"}


def test_the_job_name_of_the_nightly_run_is_the_one_the_planner_parses() -> None:
    import importlib.util
    import sys

    tools = Path(__file__).resolve().parents[1] / "tools" / "nightly_plan.py"
    spec = importlib.util.spec_from_file_location("nightly_plan_names", tools)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["nightly_plan_names"] = module
    spec.loader.exec_module(module)
    template = load("full.yml")["jobs"]["run"]["name"]
    rendered = template.replace("${{ matrix.name }}", "feat/x").replace(
        "${{ matrix.short }}", "0123456789ab"
    )
    assert module.parse_job_name(f"{rendered} / pytest (Python 3.12)") == (
        "feat/x",
        "0123456789ab",
        "pytest (Python 3.12)",
    )
