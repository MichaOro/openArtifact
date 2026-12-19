"""The structure of the workflows that run the tiers (card #465): what only the first real run on GitHub can prove is listed in
docs/guides/CI-CD.md; what a file can prove, these tests do.

* every ``uses`` of another repository is pinned to a commit, every ``needs`` names a job of the same file, the brackets of every
  expression are closed;
* ``ci.yml``: runs on a pull request and on a push to main or develop only (ADR-187), the jobs that the rulesets require keep their names, the tier
  is ``core`` unless a caller says ``full``, the tests are chosen by tier, the 95 % bar is the full run's, a pull request has the
  coverage of its changed lines instead, and a push with an open pull request steps aside;
* ``release.yml`` runs the full tier; ``full.yml`` runs by ``schedule`` and by hand, only reads, plans first and calls ``ci.yml``
  for each branch;
* caches: a run that tests a passed ref (the nightly run) restores caches and writes none, and the image that is published is built
  without any cache;
* ``codeql.yml`` analyses the workflows, the JavaScript and the Python for every pull request, every push to ``main`` or ``develop`` and weekly,
  and leaves out the tests and the documentation and nothing else.
"""

from __future__ import annotations

import os
import re
import subprocess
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


def test_ci_runs_for_a_pull_request_and_for_a_push_to_main_or_develop_only_and_when_called() -> (
    None
):
    on = triggers(load("ci.yml"))
    assert set(on) == {"workflow_call", "push", "pull_request"}
    # a branch is tested by its pull request and by the nightly full run: a push to a branch starts nothing (owner's decision, card #473)
    # main and develop are the two long-lived branches (ADR-187); every other branch starts nothing
    assert on["push"]["branches"] == ["main", "develop"]
    assert on["pull_request"]["branches"] == ["main", "develop"]
    inputs = on["workflow_call"]["inputs"]
    assert inputs["tier"]["default"] == "core"  # a caller that says nothing runs the short tier
    assert {"tier", "ref", "suffix"} <= set(inputs)


def test_ci_keeps_the_names_the_rulesets_require() -> None:
    names = {job.get("name") for job in load("ci.yml")["jobs"].values()}
    assert names >= REQUIRED_NAMES


def test_ci_cancels_the_run_a_new_push_makes_stale_but_never_one_of_main_develop_or_of_the_full_run() -> (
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
    assert "refs/heads/main" in cancel and "refs/heads/develop" in cancel and "'full'" in cancel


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


# --- caches: a run that tests a passed ref reads them and writes none; the published image is built without any ---------------

NO_CACHE_WRITE_FOR_A_PASSED_REF = "${{ inputs.ref == '' }}"


def steps_of(name: str) -> list[tuple[str, dict[str, Any]]]:
    """Every step of a workflow file as (job id, step)."""
    return [
        (job_id, step)
        for job_id, job in load(name)["jobs"].items()
        for step in job.get("steps", [])
    ]


def steps_using(name: str, action: str) -> list[dict[str, Any]]:
    return [
        step for _, step in steps_of(name) if str(step.get("uses", "")).startswith(f"{action}@")
    ]


def test_a_run_that_tests_a_passed_ref_restores_the_uv_cache_but_saves_none() -> None:
    steps = steps_using("ci.yml", "astral-sh/setup-uv")
    # counted in the text too: a step that the loader does not see as such must not slip past
    in_text = re.findall(r"^\s*(?:-\s+)?uses:\s*astral-sh/setup-uv@", text("ci.yml"), flags=re.M)
    assert len(steps) == len(in_text) >= 1
    for step in steps:
        assert step.get("with", {}).get("save-cache") == NO_CACHE_WRITE_FOR_A_PASSED_REF, step


def test_a_run_that_tests_a_passed_ref_exports_no_layer_cache_of_the_docker_builds() -> None:
    steps = steps_using("ci.yml", "docker/build-push-action")
    in_text = re.findall(
        r"^\s*(?:-\s+)?uses:\s*docker/build-push-action@", text("ci.yml"), flags=re.M
    )
    assert len(steps) == len(in_text) >= 2  # the image and the agent image
    for step in steps:
        inputs = step["with"]
        # reading stays: a nightly run is fast because it restores what main wrote
        assert str(inputs.get("cache-from", "")).startswith("type=gha"), step["name"]
        export = inputs.get("cache-to")
        if export is None:
            continue
        # the export is the cache of the source of the build and is written only when no ref was passed (empty: no export)
        match = re.fullmatch(r"\$\{\{ inputs\.ref == '' && '(type=gha[^']*)' \|\| '' \}\}", export)
        assert match, f"{step['name']}: the cache is exported unconditionally: {export!r}"
        read_scope = re.search(r"scope=[\w\-]+", inputs["cache-from"])
        write_scope = re.search(r"scope=[\w\-]+", match.group(1))
        assert (read_scope and read_scope.group(0)) == (write_scope and write_scope.group(0)), (
            f"{step['name']}: reads another scope than it writes"
        )


def test_the_image_that_is_published_is_built_without_any_cache() -> None:
    builds = steps_using("release.yml", "docker/build-push-action")
    pushes = [s for s in builds if s["with"].get("push") is True]
    assert len(pushes) == 1  # the one step that publishes the image
    for step in builds:
        assert "cache-from" not in step["with"], step["name"]
        assert "cache-to" not in step["with"], step["name"]
    assert "cache-from" not in text("release.yml") and "cache-to" not in text("release.yml")


def test_ci_checks_out_the_ref_it_is_given_in_every_job_that_runs_that_code() -> None:
    # the reason of the rules above: ci.yml runs the code of the commit that a caller names (the nightly run names
    # branches), so what a branch can write to a cache must not be read by a release
    checkouts = [
        (job_id, step)
        for job_id, step in steps_of("ci.yml")
        if "actions/checkout@" in step.get("uses", "")
    ]
    assert checkouts
    without_ref = {
        job_id
        for job_id, step in checkouts
        if step.get("with", {}).get("ref") != "${{ inputs.ref }}"
    }
    # the job "trigger" decides from the commit that started the run and runs a tool of it, not of a passed ref
    assert without_ref == {"trigger"}


def test_the_nightly_run_is_the_only_workflow_that_passes_a_ref_to_ci() -> None:
    callers: dict[str, set[str]] = {}
    for name in all_workflows():
        for job in load(name)["jobs"].values():
            if job.get("uses") == "./.github/workflows/ci.yml":
                callers.setdefault(name, set()).update(job.get("with", {}))
    assert "full.yml" in callers and "ref" in callers["full.yml"]
    assert {name for name, passed in callers.items() if "ref" in passed} == {"full.yml"}
    assert (
        "release.yml" in callers
    )  # the release calls ci.yml too, and passes no ref: its caches are main's


# ── code scanning ──────────────────────────────────────────────────────────────

CODEQL_CONFIG = WORKFLOWS.parent / "codeql" / "codeql-config.yml"


def test_code_scanning_runs_for_every_pull_request_every_push_to_main_or_develop_and_weekly() -> (
    None
):
    on = triggers(load("codeql.yml"))
    assert set(on) == {"push", "pull_request", "schedule"}
    assert on["push"] == {"branches": ["main", "develop"]}
    # no path filter: a pull request that changes nothing scanned still gets the result of the check
    assert on["pull_request"] == {"branches": ["main", "develop"]}
    assert len(on["schedule"]) == 1


def test_code_scanning_analyses_the_workflows_the_javascript_and_the_python() -> None:
    job = load("codeql.yml")["jobs"]["analyze"]
    assert job["strategy"]["matrix"]["language"] == ["actions", "javascript-typescript", "python"]
    assert job["strategy"]["fail-fast"] is False
    steps = {step.get("name"): step for step in job["steps"]}
    assert steps["Initialize CodeQL"]["with"]["languages"] == "${{ matrix.language }}"
    assert steps["Analyze"]["with"]["category"] == "/language:${{ matrix.language }}"


def test_code_scanning_may_write_its_results_and_nothing_else() -> None:
    doc = load("codeql.yml")
    assert doc["permissions"] == {"contents": "read"}
    assert doc["jobs"]["analyze"]["permissions"] == {
        "contents": "read",
        "actions": "read",
        "security-events": "write",
    }
    assert "secrets." not in text("codeql.yml")


def test_code_scanning_leaves_out_the_tests_and_the_documentation_and_nothing_else() -> None:
    steps = load("codeql.yml")["jobs"]["analyze"]["steps"]
    named = [step["with"]["config-file"] for step in steps if "config-file" in step.get("with", {})]
    assert named == ["./.github/codeql/codeql-config.yml"]
    config = yaml.safe_load(CODEQL_CONFIG.read_text(encoding="utf-8"))
    assert config["paths-ignore"] == ["tests/**", "docs/**"]
    # no list of paths to analyse: everything that is not left out is analysed, also a package that is added later
    assert "paths" not in config
    # the queries are the default ones: the bar of the analysis is not lowered in the configuration
    assert (
        "queries" not in config
        and "query-filters" not in config
        and "disable-default-queries" not in config
    )


# --- values that a person controls never become part of a shell script ---------------------------------------------------------

# An expression in a `run` script is replaced by its value before the shell reads the script: a tag name with shell characters
# would then run as commands in a job that may write contents and packages. A value reaches a script through `env:` and is read
# there as a quoted variable. The allowlist holds the expressions that no outsider can shape; every entry says why it is safe.
SAFE_EXPRESSIONS_IN_SCRIPTS: dict[str, str] = {}


def run_scripts() -> list[tuple[str, str, str]]:
    """(file, step, script) of every `run` of every workflow, and the `script` of a github-script step."""
    found: list[tuple[str, str, str]] = []
    for name in all_workflows():
        for job_id, job in load(name)["jobs"].items():
            for number, step in enumerate(job.get("steps", []) or []):
                label = f"{name}:{job_id}:{step.get('name', number)}"
                if "run" in step:
                    found.append((name, label, step["run"]))
                script = (step.get("with") or {}).get("script")
                if isinstance(script, str):
                    found.append((name, label, script))
    return found


def test_no_script_of_a_workflow_holds_an_expression_of_a_tag_a_version_or_an_event() -> None:
    scripts = run_scripts()
    assert any(name == "release.yml" for name, _, _ in scripts)  # the scan sees the release
    for _, label, script in scripts:
        for expression in re.findall(r"\$\{\{(.*?)\}\}", script, flags=re.S):
            assert expression.strip() in SAFE_EXPRESSIONS_IN_SCRIPTS, (
                f"{label}: `${{{{{expression}}}}}` in a script; pass it through `env:` and read the variable quoted"
            )


def release_step(name: str) -> dict[str, Any]:
    steps = load("release.yml")["jobs"]["release"]["steps"]
    return next(step for step in steps if step.get("name") == name)


def run_step(
    step: dict[str, Any], tmp_path: Path, env: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    """Runs the `run` of a step as GitHub does (bash -e) with only the variables given and the step's own `env` names."""
    output = tmp_path / "github_output"
    output.touch()
    script = tmp_path / "step.sh"
    script.write_text(step["run"], encoding="utf-8")
    base = {
        "PATH": os.environ["PATH"],
        "GITHUB_OUTPUT": str(output),
        "GITHUB_SHA": "0123456789abcdef",
    }
    return subprocess.run(
        ["bash", "-e", str(script)],
        cwd=tmp_path,
        env={**base, **env},
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    "tag",
    [
        'v1.0.0"; touch injected; "',
        "v1.0.0$(touch injected)",
        "v1.0.0`touch injected`",
        "v1.0.0\nv2.0.0",
        "v1.0",
        "v1.0.0-rc1",
        "1.0.0",
    ],
)
def test_the_release_refuses_a_tag_that_is_not_a_plain_version(tag: str, tmp_path: Path) -> None:
    step = release_step("Extract version from tag")
    for env in ({"INPUT_TAG": tag}, {"GITHUB_REF": f"refs/tags/{tag}"}):
        result = run_step(step, tmp_path, {**env, "GITHUB_REPOSITORY": "Owner/Repo"})
        assert result.returncode != 0, f"{tag!r} was accepted from {sorted(env)}"
        assert not (tmp_path / "injected").exists()


def test_the_release_takes_a_plain_version_tag_from_the_input_or_from_the_pushed_ref(
    tmp_path: Path,
) -> None:
    step = release_step("Extract version from tag")
    for env in ({"INPUT_TAG": "v12.3.45"}, {"GITHUB_REF": "refs/tags/v12.3.45"}):
        result = run_step(step, tmp_path, {**env, "GITHUB_REPOSITORY": "Owner/Repo"})
        assert result.returncode == 0, result.stderr
        written = (tmp_path / "github_output").read_text(encoding="utf-8")
        assert "tag=v12.3.45\n" in written and "version=12.3.45\n" in written
        assert "image=ghcr.io/owner/repo\n" in written  # lower case, as an image reference must be


def test_the_comparison_with_the_application_version_reads_the_values_as_variables(
    tmp_path: Path,
) -> None:
    step = release_step("Tag must equal the application version")
    (tmp_path / "openartifact").mkdir()
    (tmp_path / "openartifact" / "version.py").write_text(
        '__version__ = "1.2.3"\n', encoding="utf-8"
    )
    same = run_step(step, tmp_path, {"RELEASE_VERSION": "1.2.3", "RELEASE_TAG": "v1.2.3"})
    assert same.returncode == 0, same.stderr
    hostile = 'v9"; touch injected; "'
    different = run_step(step, tmp_path, {"RELEASE_VERSION": hostile[1:], "RELEASE_TAG": hostile})
    assert different.returncode != 0
    assert not (tmp_path / "injected").exists()


def test_one_uv_release_is_pinned_in_the_image_the_ci_and_the_audit() -> None:
    """The three places cannot read one value; this test is what keeps them equal. The Dockerfile is the one that ships and the
    one that Dependabot bumps (docker): a bump of the image fails here until the other two follow."""
    root = WORKFLOWS.parents[1]
    image = re.search(
        r"^FROM ghcr\.io/astral-sh/uv:(\d+\.\d+\.\d+)@sha256:[0-9a-f]{64}\b",
        (root / "Dockerfile").read_text(encoding="utf-8"),
        flags=re.M,
    )
    assert image, "the uv image of the Dockerfile is not pinned by release and digest"
    ci = load("ci.yml")["env"]["UV_VERSION"]
    audit = [
        (step.get("with") or {}).get("version")
        for step in load("audit.yml")["jobs"]["pip-audit"]["steps"]
        if str(step.get("uses", "")).startswith("astral-sh/setup-uv@")
    ]
    assert audit, "audit.yml does not set up uv"
    assert {image.group(1), ci, *audit} == {image.group(1)}, (
        f"uv: Dockerfile {image.group(1)}, ci.yml {ci}, audit.yml {audit}"
    )


# --- the image of a release is scanned and signed before the release is published --------------------------------------------

ROOT = WORKFLOWS.parents[1]
FULL_SHA_COMMENT = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")


def release_jobs() -> dict[str, Any]:
    jobs: dict[str, Any] = load("release.yml")["jobs"]
    return jobs


def step_index(job: dict[str, Any], action: str) -> int:
    found = [
        i for i, s in enumerate(job["steps"]) if str(s.get("uses", "")).startswith(f"{action}@")
    ]
    assert len(found) == 1, f"{action}: expected one step, found {len(found)}"
    return found[0]


def needs_of(job: dict[str, Any]) -> set[str]:
    needs = job.get("needs", [])
    return {needs} if isinstance(needs, str) else set(needs)


def job_of(action: str) -> str:
    owners = [
        job_id
        for job_id, job in release_jobs().items()
        if any(str(s.get("uses", "")).startswith(f"{action}@") for s in job.get("steps", []))
    ]
    assert len(owners) == 1, f"{action}: used by {owners}"
    return owners[0]


def needed_before(job_id: str) -> set[str]:
    """Every job that has to be done before the job runs (the transitive `needs`)."""
    jobs = release_jobs()
    seen: set[str] = set()
    todo = list(needs_of(jobs[job_id]))
    while todo:
        current = todo.pop()
        if current not in seen:
            seen.add(current)
            todo.extend(needs_of(jobs[current]))
    return seen


def test_the_release_scans_the_pushed_image_right_after_it_is_built() -> None:
    build_job = job_of("docker/build-push-action")
    assert job_of("aquasecurity/trivy-action") == build_job
    steps = release_jobs()[build_job]["steps"]
    build = step_index(release_jobs()[build_job], "docker/build-push-action")
    scan = step_index(release_jobs()[build_job], "aquasecurity/trivy-action")
    assert build < scan
    assert steps[build].get("id") == "build"  # the scan reads the digest of this step
    settings = steps[scan]["with"]
    # the image that was pushed, by its digest: a tag can move between the push and the scan
    assert "steps.build.outputs.digest" in settings["image-ref"]
    assert "@" in settings["image-ref"]
    # critical findings, and high ones only when a fix exists (an unfixable one cannot hold a release back)
    assert settings["severity"] == "CRITICAL,HIGH"
    assert settings["ignore-unfixed"] is True
    assert settings["exit-code"] == "1"
    assert settings["trivyignores"] == ".trivyignore"
    # no cache of the scanner is restored or saved in the job that publishes the image
    assert settings["cache"] is False


def test_the_scan_result_is_written_to_the_job_summary() -> None:
    build_job = job_of("docker/build-push-action")
    steps = release_jobs()[build_job]["steps"]
    scan = step_index(release_jobs()[build_job], "aquasecurity/trivy-action")
    output = steps[scan]["with"]["output"]
    after = steps[scan + 1 :]
    summary = [s for s in after if "GITHUB_STEP_SUMMARY" in str(s.get("run", ""))]
    assert summary, "no step writes the scan result to the job summary"
    assert output in summary[0]["run"] or "SCAN_RESULT" in summary[0]["run"]
    assert summary[0].get("if") == "always()"  # also when the scan found something


def test_the_scan_and_the_signature_do_not_stop_a_release_until_they_have_run_once() -> None:
    build_job = job_of("docker/build-push-action")
    scan = release_jobs()[build_job]["steps"][
        step_index(release_jobs()[build_job], "aquasecurity/trivy-action")
    ]
    assert scan.get("continue-on-error") is True
    sign_job = release_jobs()[job_of("sigstore/cosign-installer")]
    assert sign_job.get("continue-on-error") is True
    source = text("release.yml")
    # the comment says when this turns blocking, once, for both
    assert source.count("blocking after one clean release") >= 2


def test_the_release_page_waits_for_the_build_and_not_for_the_result_of_a_job_that_may_fail() -> (
    None
):
    publish = release_jobs()[job_of("softprops/action-gh-release")]
    condition = str(publish.get("if", ""))
    # an unconditional "needs" would depend on how the platform reports a failed job with continue-on-error
    assert "needs.release.result == 'success'" in condition
    assert "!cancelled()" in condition
    assert "needs.sign.result" not in condition  # until the signature turns blocking


def test_the_image_is_signed_by_its_digest_after_the_scan_and_before_the_release_is_published() -> (
    None
):
    jobs = release_jobs()
    build_job = job_of("docker/build-push-action")
    sign_job = job_of("sigstore/cosign-installer")
    assert sign_job != build_job
    assert build_job in needs_of(jobs[sign_job])
    publish_job = job_of("softprops/action-gh-release")
    assert {build_job, sign_job} <= needed_before(publish_job)
    assert publish_job not in (build_job, sign_job)
    # the digest is handed over by the job that built the image
    assert "digest" in jobs[build_job]["outputs"]
    steps = jobs[sign_job]["steps"]
    sign = [s for s in steps if "cosign sign" in str(s.get("run", ""))]
    assert len(sign) == 1
    assert step_index(jobs[sign_job], "sigstore/cosign-installer") < steps.index(sign[0])
    assert "--yes" in sign[0]["run"]
    # the signed reference is the digest, read from variables of the step's env (a tag can move)
    assert re.search(r'cosign sign --yes "\$\{?IMAGE\}?@\$\{?DIGEST\}?"', sign[0]["run"])
    assert "needs.release.outputs.digest" in sign[0]["env"]["DIGEST"]


def test_only_the_job_that_signs_may_ask_for_an_identity_token() -> None:
    source = load("release.yml")
    assert "id-token" not in (source.get("permissions") or {})
    sign_job = job_of("sigstore/cosign-installer")
    for job_id, job in source["jobs"].items():
        granted = job.get("permissions") or {}
        if job_id == sign_job:
            assert granted.get("id-token") == "write"
            # it pushes the signature next to the image, and reads nothing else
            assert granted.get("packages") == "write"
            assert granted.get("contents", "none") in ("none", "read")
        else:
            assert "id-token" not in granted, job_id
    # the called workflows do not get the token either
    assert "id-token" not in text("ci.yml") and "id-token" not in text("audit.yml")


def test_the_job_that_publishes_the_release_has_what_it_needs_and_no_token_of_identity() -> None:
    publish_job = job_of("softprops/action-gh-release")
    granted = release_jobs()[publish_job]["permissions"]
    assert granted == {"contents": "write"}


def test_the_release_page_is_made_for_the_tag_the_workflow_is_given_and_not_for_its_own_ref() -> (
    None
):
    # release-please calls this workflow with the ref of main and the tag as an input: without an explicit tag the action
    # looks at the ref, is not on a tag and stops with "GitHub Releases requires a tag"
    job = release_jobs()[job_of("softprops/action-gh-release")]
    step = job["steps"][step_index(job, "softprops/action-gh-release")]
    assert step["with"]["tag_name"] == "${{ needs.release.outputs.tag }}"


def test_the_actions_of_the_scan_and_the_signature_are_pinned_to_a_commit() -> None:
    for action in ("aquasecurity/trivy-action", "sigstore/cosign-installer"):
        job = release_jobs()[job_of(action)]
        uses = job["steps"][step_index(job, action)]["uses"]
        assert FULL_SHA_COMMENT.match(uses), uses
    # the comment names the release, as it does for every other action of this file
    for line in re.findall(r"^\s*uses:\s*(?:aquasecurity|sigstore)/.*$", text("release.yml"), re.M):
        assert re.search(r"# v\d+(\.\d+)*$", line), line


def test_the_documented_exceptions_of_the_scan_exist_and_say_how_one_is_added() -> None:
    ignore = (ROOT / ".trivyignore").read_text(encoding="utf-8")
    entries = [ln for ln in ignore.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    assert entries == []  # nothing is excepted today
    header = ignore.lower()
    for needed in ("cve", "reason", "exp:"):
        assert needed in header, f"the header does not explain {needed!r}"


def test_the_guide_explains_how_to_verify_the_signature_of_the_image() -> None:
    guide = (ROOT / "docs" / "guides" / "CI-CD.md").read_text(encoding="utf-8")
    command = re.search(r"cosign verify .*?(?=\n```)", guide, flags=re.S)
    assert command, "no cosign verify command in the guide"
    verify = command.group(0)
    assert "--certificate-identity" in verify
    assert "https://token.actions.githubusercontent.com" in verify  # the issuer
    # the identity is a pattern (the dots are escaped): this repository's release workflow and no other
    assert (
        "michaoro/openartifact/.github/workflows/release.yml@" in verify.replace("\\", "").lower()
    )


def test_the_compose_file_recommends_a_fixed_version_and_keeps_its_default() -> None:
    compose = (ROOT / "deploy" / "docker-compose.yml").read_text(encoding="utf-8")
    # existing installations keep what they get today: the default tag is not changed
    assert compose.count("${OPENARTIFACT_TAG:-latest}") >= 3
    assert re.search(r"^#.*OPENARTIFACT_TAG=\d+\.\d+\.\d+", compose, flags=re.M)
    readme = (ROOT / "deploy" / "README.md").read_text(encoding="utf-8")
    assert re.search(r"OPENARTIFACT_TAG.*fixed version|fixed version.*OPENARTIFACT_TAG", readme)


def test_the_workflow_that_calls_the_release_grants_every_permission_a_job_of_the_release_asks_for() -> (
    None
):
    # a called workflow cannot have more permissions than its caller gives: when a job of release.yml asks for more than the calling job
    # grants, the run of the caller does not start at all ("startup_failure", no job is shown)
    levels = {"none": 0, "read": 1, "write": 2}
    asked: dict[str, int] = {}
    for job in load("release.yml")["jobs"].values():
        for scope, level in (job.get("permissions") or {}).items():
            asked[scope] = max(asked.get(scope, 0), levels[level])
    caller = load("release-please.yml")["jobs"]["release"]
    granted = {scope: levels[level] for scope, level in caller["permissions"].items()}
    missing = {scope for scope, level in asked.items() if granted.get(scope, 0) < level}
    assert not missing, f"the calling job does not grant {sorted(missing)}"


def test_release_please_cuts_the_release_from_main_and_not_from_the_default_branch() -> None:
    """The action takes the default branch of the repository when it is not told, and that is develop (ADR-187): it would open the
    release pull request against develop. The releases are cut from main."""
    steps = load("release-please.yml")["jobs"]["release-please"]["steps"]
    action = next(s for s in steps if "release-please-action" in str(s.get("uses")))
    assert action["with"]["target-branch"] == "main"
