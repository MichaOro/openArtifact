"""The safety properties of .github/workflows/prune-branches.yml (it deletes branches, so a change must not widen it by accident)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

PATH = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "prune-branches.yml"
RAW = PATH.read_text(encoding="utf-8")
DOC: dict[Any, Any] = yaml.safe_load(RAW)
# YAML 1.1 reads the key `on` as True
TRIGGERS: dict[str, Any] = DOC["on"] if "on" in DOC else DOC[True]
JOB: dict[str, Any] = DOC["jobs"]["prune"]


def test_the_triggers_are_a_push_to_main_and_a_manual_run_only() -> None:
    assert set(TRIGGERS) == {"push", "workflow_dispatch"}
    assert TRIGGERS["push"] == {"branches": ["main"]}
    for forbidden in ("pull_request", "pull_request_target", "schedule", "workflow_run"):
        assert forbidden not in RAW.replace("pull-requests", "")


def test_the_manual_run_has_a_boolean_dry_run_that_defaults_to_true() -> None:
    dry_run = TRIGGERS["workflow_dispatch"]["inputs"]["dry_run"]
    assert dry_run["type"] == "boolean" and dry_run["default"] is True
    assert set(TRIGGERS["workflow_dispatch"]["inputs"]) == {"dry_run"}


def test_the_top_level_permissions_are_empty_and_the_job_has_exactly_two() -> None:
    assert DOC["permissions"] == {}
    assert JOB["permissions"] == {"contents": "write", "pull-requests": "read"}
    assert len(DOC["jobs"]) == 1


def test_the_job_runs_only_in_this_repository_and_one_run_at_a_time() -> None:
    assert JOB["if"] == "github.repository == 'MichaOro/openArtifact'"
    assert DOC["concurrency"]["cancel-in-progress"] is False
    assert DOC["concurrency"]["group"]
    assert isinstance(JOB["timeout-minutes"], int) and JOB["timeout-minutes"] > 0


def test_every_action_is_pinned_by_a_full_sha_and_is_a_known_one() -> None:
    uses = [step["uses"] for step in JOB["steps"] if "uses" in step]
    assert uses, "the job checks out the repository"
    for target in uses:
        assert re.fullmatch(r"[\w.\-]+/[\w.\-/]+@[0-9a-f]{40}", target), target
    assert {target.split("@")[0] for target in uses} == {"actions/checkout"}
    checkout = next(
        step for step in JOB["steps"] if str(step.get("uses", "")).startswith("actions/checkout")
    )
    assert checkout["with"]["fetch-depth"] == 0


def test_no_expression_is_inside_a_run_line() -> None:
    runs = [step["run"] for step in JOB["steps"] if "run" in step]
    assert runs
    for script in runs:
        assert "${{" not in script, script
    # the values that matter reach the script through env
    env = next(step["env"] for step in JOB["steps"] if "env" in step)
    assert set(env) >= {"GH_TOKEN", "GITHUB_REPOSITORY", "DRY_RUN"}
    assert "inputs.dry_run" in env["DRY_RUN"]


def test_the_job_runs_the_tool_and_nothing_deletes_outside_it() -> None:
    assert any("tools/prune_merged_branches.py" in step.get("run", "") for step in JOB["steps"])
    assert not re.search(r"git push|--delete|gh api[^\n]*DELETE", RAW)
