#!/usr/bin/env python3
"""Which branches the nightly full run tests, and the report of the night (card #465). Standard library only (``gh`` for reading).

The rules (the owner's): ``main`` plus every other branch that has a commit since its last *completed* full run; not the
branches of bots (``dependabot/**``, ``release-please--*``) and not the helper branches of agents (``worktree-agent-*``); at
most ``--max-branches`` other branches a night (default 5), the newest first, an excess is said in the report; the same commit as
at the last completed full run is skipped, also when that run was red (the report says "still red since DD.MM."); a cancelled or
unfinished run does not count and runs again.

The history is the jobs of the earlier runs of ``full.yml``: the job of a branch is called ``Full run <branch> @ <12 hex
digits of the commit> / <job>`` (the name of the calling job and of the job of ``ci.yml``), so one run holds many branches and each
carries its own commit and result. The plan is a pure function of the branches and of that history (``plan``); reading
GitHub is only ``gh api`` (no write, no other call).

A failed ``gh`` call is tried again (``GH_ATTEMPTS``, a growing pause between them) and each failure is printed with what gh wrote
to its standard error. What still cannot be read does not stop the plan, it is taken for the safe side and named in the plan: a run
whose jobs cannot be read does not count (as a cancelled run does not: the branches it tested run again), and without the list of
the runs there is no history (every branch runs, up to the limit).

    tools/nightly_plan.py plan [--repo OWNER/NAME | --runs-file FILE] [--max-branches 5] [--only REF] [--github-output FILE]
                                the plan as JSON on the standard output (and ``count``/``matrix`` for GITHUB_OUTPUT);
                                the branches are the remote branches of the checkout (``git for-each-ref refs/remotes/origin``)
    tools/nightly_plan.py report --plan FILE --repo OWNER/NAME --run-id ID [--artifacts DIR] [--date YYYY-MM-DD]
                                the report of the night (Markdown) from the jobs of this run and the artifacts of the branches
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

WORKFLOW = "full.yml"
MAIN = "main"
DEFAULT_MAX_BRANCHES = 5
# fnmatch patterns on the whole branch name (a star also crosses a slash)
DEFAULT_EXCLUDES = ("dependabot/*", "release-please--*", "worktree-agent-*")
JOB_NAME = re.compile(r"^Full run (?P<branch>\S+) @ (?P<short>[0-9a-f]{7,40}) / (?P<job>.+)$")
# conclusions that mean the job did not finish its work: the run does not count and the branch runs again
UNFINISHED = {"cancelled", "timed_out", "action_required", "neutral", "stale", "startup_failure"}
SHORT = 12
# a gh call is tried this often; the pause before attempt n + 1 is n times GH_PAUSE seconds (5 s, then 10 s)
GH_ATTEMPTS = 3
GH_PAUSE = 5.0


class GhError(RuntimeError):
    """A ``gh`` call that failed at every attempt; the message ends with what gh wrote to its standard error the last time."""


@dataclass
class Entry:
    """A branch in one completed run of the full workflow."""

    run_id: int
    short: str
    state: str  # success, failure or incomplete
    completed_at: str


@dataclass
class Outcome:
    state: str
    seconds: int
    red: list[str] = field(default_factory=list)
    coverage: str | None = None


# ── names ────────────────────────────────────────────────────────────────────


def parse_job_name(name: str) -> tuple[str, str, str] | None:
    match = JOB_NAME.match(name)
    return (match["branch"], match["short"], match["job"]) if match else None


def slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._]+", "-", name).strip("-")[:40] or "branch"


def suffix(name: str, sha: str) -> str:
    """The end of the names of the artifacts of a branch: no character an artifact name forbids, and the commit keeps two
    branches apart whose names differ only in such a character."""
    return f"-{slug(name)}-{sha[:SHORT]}"


def _time(text: str | None) -> datetime:
    if not text:
        return datetime.min.replace(tzinfo=UTC)
    value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _day(text: str) -> str:
    return _time(text).strftime("%d.%m.")


# ── the history ──────────────────────────────────────────────────────────────


def state_of(jobs: list[dict[str, Any]]) -> str:
    """success, failure or incomplete for the jobs of one branch in one run."""
    conclusions = [j.get("conclusion") for j in jobs]
    if any(c is None or c in UNFINISHED for c in conclusions):
        return "incomplete"
    if any(c == "failure" for c in conclusions):
        return "failure"
    if any(c == "success" for c in conclusions):
        return "success"
    return "incomplete"  # only skipped jobs: nothing was tested


def history(runs: list[dict[str, Any]]) -> dict[str, list[Entry]]:
    """Per branch the entries of the completed runs, the newest first. A run whose jobs could not be read (``unread``) does
    not count, as an unfinished one does not."""
    out: dict[str, list[Entry]] = {}
    for item in runs:
        if item.get("status") != "completed" or item.get("unread"):
            continue
        groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for j in item.get("jobs", []):
            parsed = parse_job_name(j.get("name", ""))
            if parsed:
                groups.setdefault((parsed[0], parsed[1]), []).append(j)
        for (name, short), jobs in groups.items():
            out.setdefault(name, []).append(
                Entry(
                    int(item["id"]),
                    short,
                    state_of(jobs),
                    str(item.get("completed_at") or item.get("updated_at") or ""),
                )
            )
    for entries in out.values():
        entries.sort(key=lambda e: (_time(e.completed_at), e.run_id), reverse=True)
    return out


# ── the plan ─────────────────────────────────────────────────────────────────


def _excluded(name: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatchcase(name, p) for p in patterns)


def _entry(name: str, sha: str, reason: str) -> dict[str, str]:
    return {
        "name": name,
        "sha": sha,
        "short": sha[:SHORT],
        "suffix": suffix(name, sha),
        "reason": reason,
    }


def _finish(
    run: list[dict[str, str]],
    skipped: list[dict[str, str]],
    over: list[dict[str, str]],
    excluded: list[str],
    max_branches: int,
    unread: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "run": run,
        "skipped": skipped,
        "over_limit": over,
        "excluded": sorted(excluded),
        "max_branches": max_branches,
        "unread": unread,
        "count": len(run),
        "matrix": {"include": [{**e, "ref": e["sha"]} for e in run]},
    }


def plan(
    branches: list[dict[str, str]],
    runs: list[dict[str, Any]],
    max_branches: int = DEFAULT_MAX_BRANCHES,
    main: str = MAIN,
    excludes: tuple[str, ...] = DEFAULT_EXCLUDES,
) -> dict[str, Any]:
    past = history(runs)
    due_main: list[dict[str, str]] = []
    due: list[tuple[dict[str, str], dict[str, str]]] = []
    skipped: list[dict[str, str]] = []
    excluded: list[str] = []
    for b in branches:
        name, sha = b["name"], b["sha"]
        if name != main and _excluded(name, excludes):
            excluded.append(name)
            continue
        complete = [e for e in past.get(name, []) if e.state != "incomplete"]
        last = complete[0] if complete else None
        if last is not None and last.short == sha[:SHORT]:
            # the same commit as at the last completed full run: skipped, red or green; since when it has been so
            since = last.completed_at
            for e in complete:
                if e.short != last.short or e.state != last.state:
                    break
                since = e.completed_at
            word = "still red" if last.state == "failure" else "unchanged, green"
            skipped.append(
                {
                    "name": name,
                    "sha": sha,
                    "short": sha[:SHORT],
                    "state": last.state,
                    "reason": f"{word} since {_day(since)}",
                }
            )
            continue
        item = _entry(name, sha, "new" if last is None else "changed")
        if name == main:
            due_main.append(item)
        else:
            due.append((b, item))
    due.sort(key=lambda pair: (-_time(pair[0].get("date")).timestamp(), pair[0]["name"]))
    chosen = [item for _, item in due[: max(max_branches, 0)]]
    over = [item for _, item in due[max(max_branches, 0) :]]
    # what of the history could not be read: the run (None: the list of the runs) and the error, for the plan and the report
    unread = [{"run": r.get("id"), "error": r["unread"]} for r in runs if r.get("unread")]
    return _finish(due_main + chosen, skipped, over, excluded, max_branches, unread)


def explicit(name: str, sha: str, runs: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """One branch or commit asked for (workflow_dispatch): it runs whatever the history says."""
    return _finish([_entry(name, sha, "asked for")], [], [], [], 1, [])


def _unread_lines(p: dict[str, Any]) -> list[str]:
    """What of the history could not be read and what follows from it: the branch runs rather than being skipped."""
    lines = []
    for u in p.get("unread", []):
        if u["run"] is None:
            lines.append(
                f"the list of the full runs could not be read ({u['error']}): there is no history, "
                "so every branch runs (up to the limit)"
            )
        else:
            lines.append(
                f"the jobs of run {u['run']} could not be read ({u['error']}): that run does not count, "
                "as a cancelled one does not, so the branches it tested run again"
            )
    return lines


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def render_plan(p: dict[str, Any]) -> str:
    lines = [f"- history: {text}" for text in _unread_lines(p)]
    for e in p["run"]:
        lines.append(f"- run: {e['name']} @ {e['short']} ({e['reason']})")
    for s in p["skipped"]:
        lines.append(f"- skipped: {s['name']} @ {s['short']}: {s['reason']}")
    if p["over_limit"]:
        names = ", ".join(e["name"] for e in p["over_limit"])
        lines.append(
            f"- {_plural(len(p['over_limit']), 'branch', 'branches')} over the limit of {p['max_branches']} "
            f"(the newest run first, these wait for another night): {names}"
        )
    if p["excluded"]:
        lines.append(
            f"- not tested (bots and helper branches of agents): {', '.join(p['excluded'])}"
        )
    return "\n".join(lines)


# ── branches and history from git and GitHub ────────────────────────────────


def branches_from_refs(text: str) -> list[dict[str, str]]:
    """``<ref> <commit> <ISO date>`` per line (git for-each-ref) as branches; the HEAD pointer is not a branch."""
    out: list[dict[str, str]] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        ref, commit, date = line.rsplit(" ", 2)
        for prefix in ("refs/remotes/origin/", "origin/"):
            if ref.startswith(prefix):
                ref = ref[len(prefix) :]
                break
        if ref == "HEAD":
            continue
        out.append({"name": ref, "sha": commit, "date": date})
    return out


def git_branches() -> list[dict[str, str]]:
    done = subprocess.run(
        [
            "git",
            "for-each-ref",
            "--format=%(refname) %(objectname) %(committerdate:iso-strict)",
            "refs/remotes/origin",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return branches_from_refs(done.stdout)


def gh_cli(
    args: list[str],
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """The standard output of ``gh <args>``. A failed call is printed with what gh wrote to its standard error (GitHub's answer)
    and tried again, ``GH_ATTEMPTS`` times in all; after the last failure ``GhError``."""
    command = " ".join(args)
    error = ""
    for attempt in range(1, GH_ATTEMPTS + 1):
        done = run(["gh", *args], capture_output=True, text=True, check=False)
        if done.returncode == 0:
            return done.stdout
        said = " ".join((done.stderr or "").split()) or "no message"  # one line for the summary
        error = f"exit code {done.returncode}: {said}"
        print(f"gh {command}: attempt {attempt} of {GH_ATTEMPTS} failed, {error}", file=sys.stderr)
        if attempt < GH_ATTEMPTS:
            sleep(GH_PAUSE * attempt)
    raise GhError(f"{GH_ATTEMPTS} attempts failed, the last with {error}")


def fetch_jobs(repo: str, run_id: int, gh: Callable[[list[str]], str]) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = []
    page = 1
    while True:
        data = json.loads(
            gh(["api", f"repos/{repo}/actions/runs/{run_id}/jobs?per_page=100&page={page}"])
        )
        batch = data.get("jobs", [])
        jobs += [
            {k: j.get(k) for k in ("name", "status", "conclusion", "started_at", "completed_at")}
            for j in batch
        ]
        if len(batch) < 100:
            return jobs
        page += 1


def fetch_runs(repo: str, gh: Callable[[list[str]], str], limit: int = 30) -> list[dict[str, Any]]:
    """The last completed runs of the full workflow with their jobs (``gh api`` GET only). What cannot be read is kept with
    ``unread`` (the error) and no jobs, and does not count: the jobs of one run, or the list of the runs (``id`` None)."""
    try:
        data = json.loads(
            gh(
                [
                    "api",
                    f"repos/{repo}/actions/workflows/{WORKFLOW}/runs?status=completed&per_page={limit}",
                ]
            )
        )
    except GhError as error:
        return [{"id": None, "jobs": [], "unread": str(error)}]
    runs = []
    for item in data.get("workflow_runs", [])[:limit]:
        entry: dict[str, Any] = {
            "id": item["id"],
            "status": item.get("status"),
            "conclusion": item.get("conclusion"),
            "completed_at": item.get("updated_at"),
        }
        try:
            entry["jobs"] = fetch_jobs(repo, item["id"], gh)
        except GhError as error:
            entry["jobs"], entry["unread"] = [], str(error)
        runs.append(entry)
    return runs


# ── the outcome and the report of a night ───────────────────────────────────


def duration_text(seconds: int) -> str:
    if seconds <= 0:
        return "-"
    if seconds < 60:
        return "under 1 min"
    minutes = seconds // 60
    return f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 else f"{minutes} min"


def red_tests(xml_text: str) -> list[str]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    out = []
    for case in root.iter("testcase"):
        if case.find("failure") is not None or case.find("error") is not None:
            out.append(f"{case.get('classname', '')}::{case.get('name', '')}")
    return out


def outcome(jobs: list[dict[str, Any]]) -> Outcome:
    starts = [_time(j["started_at"]) for j in jobs if j.get("started_at")]
    ends = [_time(j["completed_at"]) for j in jobs if j.get("completed_at")]
    seconds = int((max(ends) - min(starts)).total_seconds()) if starts and ends else 0
    return Outcome(state=state_of(jobs), seconds=max(seconds, 0))


def outcomes(p: dict[str, Any], jobs: list[dict[str, Any]], artifacts: Path) -> dict[str, Outcome]:
    """The outcome of every planned branch that has jobs in this run, with its red tests and coverage from the artifacts."""
    by_branch: dict[str, list[dict[str, Any]]] = {}
    for j in jobs:
        parsed = parse_job_name(j.get("name", ""))
        if parsed:
            by_branch.setdefault(parsed[0], []).append(j)
    out: dict[str, Outcome] = {}
    for e in p["run"]:
        mine = by_branch.get(e["name"])
        if not mine:
            continue
        result = outcome(mine)
        end = e["suffix"]
        red: list[str] = []
        if artifacts.is_dir():
            for folder in sorted(artifacts.iterdir()):
                if not folder.is_dir() or not folder.name.endswith(end):
                    continue
                for xml in sorted(folder.rglob("*.xml")):
                    if xml.name.startswith(("python-", "e2e-", "rules")):
                        red += red_tests(xml.read_text(encoding="utf-8", errors="replace"))
                total = folder / "total.txt"
                if total.is_file():
                    result.coverage = total.read_text(encoding="utf-8").strip() or None
        result.red = red
        out[e["name"]] = result
    return out


def render_report(p: dict[str, Any], results: dict[str, Outcome], date: str) -> str:
    lines = [f"# Nightly full run of {date}", ""]
    if not p["run"]:
        lines.append(
            "No branch has a new commit since its last full run: nothing was tested tonight."
        )
    else:
        lines += [
            "| Branch | Commit | Result | Duration | Red tests | Coverage |",
            "|---|---|---|---|---|---|",
        ]
        for e in p["run"]:
            r = results.get(e["name"])
            if r is None or r.state == "incomplete":
                result, duration, red, cov = (
                    "incomplete (cancelled or unfinished: it runs again)",
                    "-",
                    "-",
                    "-",
                )
                if r is not None:
                    duration = duration_text(r.seconds)
            else:
                result = "green" if r.state == "success" else "red"
                duration, red, cov = duration_text(r.seconds), str(len(r.red)), r.coverage or "-"
            lines.append(
                f"| {e['name']} | `{e['short']}` | {result} | {duration} | {red} | {cov} |"
            )
    reds = [
        (e["name"], results[e["name"]].red)
        for e in p["run"]
        if e["name"] in results and results[e["name"]].red
    ]
    for name, tests in reds:
        lines += ["", f"## Red tests of {name}", ""]
        lines += [f"- `{t}`" for t in tests[:100]]
        if len(tests) > 100:
            lines.append(f"- and {len(tests) - 100} more (see the artifacts of the run)")
    unread = _unread_lines(p)
    if unread:
        lines += ["", "## History not read", ""]
        lines += [f"- {text}" for text in unread]
    if p["skipped"]:
        lines += ["", "## Not run (the same commit as at the last full run)", ""]
        lines += [f"- {s['name']} @ `{s['short']}`: {s['reason']}" for s in p["skipped"]]
    if p["over_limit"]:
        lines += ["", "## Over the limit", ""]
        lines.append(
            f"{_plural(len(p['over_limit']), 'branch', 'branches')} over the limit of {p['max_branches']} "
            "(the newest run first; these wait for another night): "
            + ", ".join(f"{e['name']} @ `{e['short']}`" for e in p["over_limit"])
        )
    if p["excluded"]:
        lines += ["", f"Not tested (bots, helper branches of agents): {', '.join(p['excluded'])}"]
    return "\n".join(lines) + "\n"


def github_outputs(p: dict[str, Any]) -> str:
    matrix = json.dumps(p["matrix"], separators=(",", ":"))
    whole = json.dumps(p, separators=(",", ":"))
    return f"count={p['count']}\nmatrix={matrix}\nplan={whole}\n"


# ── command line ─────────────────────────────────────────────────────────────


def _resolve(ref: str) -> tuple[str, str]:
    for candidate in (f"origin/{ref}", ref):
        done = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", f"{candidate}^{{commit}}"],
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode == 0:
            return ref, done.stdout.strip()
    raise SystemExit(f"error: {ref} is neither a branch nor a commit of this checkout")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p_plan = sub.add_parser("plan")
    p_plan.add_argument("--repo", help="OWNER/NAME: read the runs of full.yml with gh api")
    p_plan.add_argument("--runs-file", help="the runs with their jobs as JSON (instead of GitHub)")
    p_plan.add_argument(
        "--max-branches",
        type=int,
        default=int(os.environ.get("NIGHTLY_MAX_BRANCHES") or DEFAULT_MAX_BRANCHES),
    )
    p_plan.add_argument("--main", default=MAIN)
    p_plan.add_argument(
        "--only", help="one branch or commit (workflow_dispatch): run it whatever the history says"
    )
    p_plan.add_argument(
        "--github-output", help="append count and matrix to this file ($GITHUB_OUTPUT)"
    )
    p_rep = sub.add_parser("report")
    p_rep.add_argument("--plan", required=True)
    p_rep.add_argument("--repo", required=True)
    p_rep.add_argument("--run-id", type=int, required=True)
    p_rep.add_argument("--artifacts", default="artifacts")
    p_rep.add_argument("--date", default=datetime.now(UTC).strftime("%Y-%m-%d"))
    args = parser.parse_args(argv)
    if args.command == "plan":
        if args.only:
            name, sha = _resolve(args.only)
            result = explicit(name, sha)
        else:
            if args.runs_file:
                runs = json.loads(Path(args.runs_file).read_text(encoding="utf-8"))
            elif args.repo:
                runs = fetch_runs(args.repo, gh_cli)
            else:
                parser.error("--repo or --runs-file is needed (or --only)")
            result = plan(git_branches(), runs, max_branches=args.max_branches, main=args.main)
        print(json.dumps(result, indent=2))
        print(render_plan(result), file=sys.stderr)
        if args.github_output:
            with open(args.github_output, "a", encoding="utf-8") as handle:
                handle.write(github_outputs(result))
        return 0
    chosen = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    jobs = fetch_jobs(args.repo, args.run_id, gh_cli)
    print(render_report(chosen, outcomes(chosen, jobs, Path(args.artifacts)), args.date))
    return 0


if __name__ == "__main__":
    sys.exit(main())
