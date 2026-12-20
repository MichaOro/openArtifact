#!/usr/bin/env python3
"""Delete a branch of the repository only when its content is in ``main`` (ADR-187). Standard library only; calls ``git`` and ``gh``.

Rule of the owner: an automatic deletion must never lose data. A branch B whose head is X (X as the branch list of GitHub
reports it, used for every check and for the deletion) is deleted only when ALL of these hold:

1. B is not ``main``, not ``develop``, not a ``release-please--*`` branch, and GitHub does not report it as protected.
2. No open pull request has B as its head or as its base (a pull request from a fork with a head of that name counts too).
3. A merged pull request of this repository (not of a fork) had B as its head, and its head SHA equals X: the branch is
   exactly as it was merged. New commits after the merge, or a new branch with an old name, keep the branch.
4. X is an ancestor of the head of ``origin/main`` fetched in this run: ``git merge-base --is-ancestor X <main>`` exits with 0.
   Exit 1 keeps the branch; any other exit (a missing object, an error) keeps it and is an error of that branch.
5. The deletion is conditional on X: ``git push --force-with-lease=refs/heads/B:X origin :refs/heads/B``. A refused deletion is
   reported and is not an error of the run.

Fail closed: when the list of branches, the list of open pull requests or the head of ``main`` cannot be read completely, nothing
is deleted and the run fails with the reason. A dry run deletes nothing and reports what it would do. A live run happens only
from ``main`` (``GITHUB_REF`` is ``refs/heads/main``): a run on any other ref is a dry run whatever ``DRY_RUN`` says, so only the
reviewed copy of this script on ``main`` can delete. Every deletion is recorded the moment it happens (one line on standard
output, one appended line in ``$GITHUB_STEP_SUMMARY``, with the branch name and the full SHA), so a run that is cancelled or
times out after some deletions still leaves them. The report goes to ``$GITHUB_STEP_SUMMARY`` (and to standard output) at the
end: every branch looked at with its short SHA, the merged pull request it matched and what happened; a deleted branch is named
with its full SHA, so it can be restored.

Environment: ``GITHUB_REPOSITORY`` (owner/name), ``GITHUB_REF``, ``DRY_RUN`` (anything but the exact text ``false`` is a dry
run), ``GITHUB_STEP_SUMMARY`` (optional), ``GH_TOKEN`` (read by ``gh``). Run in a full checkout whose ``origin`` is the repository.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

MAIN = "main"
MAIN_REF = f"refs/heads/{MAIN}"
SHA_PATTERN = re.compile(r"[0-9a-f]{40}")
DEVELOP = "develop"
RELEASE_PLEASE_PREFIX = "release-please--"

DELETE = "delete"
KEEP = "keep"
ERROR = "error"


class ReadError(Exception):
    """Something that decides about a deletion could not be read completely: nothing is deleted."""


@dataclass(frozen=True)
class Branch:
    name: str
    sha: str
    protected: bool


@dataclass(frozen=True)
class PullRequest:
    number: int
    head_ref: str
    head_sha: str
    head_repo: str | None  # full name of the repository of the head; None when it was deleted
    base_ref: str
    merged: bool


@dataclass(frozen=True)
class Decision:
    action: str  # DELETE, KEEP or ERROR
    rule: str  # the rule that kept the branch, or "all rules hold"
    detail: str = ""
    pull_request: int | None = None


def decide(
    branch: Branch,
    repository: str,
    open_pull_requests: list[PullRequest],
    merged_pull_requests: Callable[[str], list[PullRequest]],
    ancestor_exit: Callable[[str], int],
) -> Decision:
    """Decide about one branch. No I/O of its own: the two callables are asked only when the rules before them hold."""
    name = branch.name
    # rule 1
    if name == MAIN:
        return Decision(KEEP, "1: main")
    if name == DEVELOP:
        return Decision(KEEP, "1: develop")
    if name.startswith(RELEASE_PLEASE_PREFIX):
        return Decision(KEEP, "1: release-please branch")
    if branch.protected:
        return Decision(KEEP, "1: protected")
    # rule 2
    for pull_request in open_pull_requests:
        if pull_request.head_ref == name:
            return Decision(
                KEEP, "2: head of an open pull request", pull_request=pull_request.number
            )
        if pull_request.base_ref == name:
            return Decision(
                KEEP, "2: base of an open pull request", pull_request=pull_request.number
            )
    # rule 3
    merged = [pr for pr in merged_pull_requests(name) if pr.merged and pr.head_ref == name]
    if not merged:
        return Decision(KEEP, "3: no merged pull request")
    own = [pr for pr in merged if pr.head_repo == repository]
    if not own:
        return Decision(KEEP, "3: merged pull request is of a fork", pull_request=merged[0].number)
    exact = [pr for pr in own if pr.head_sha == branch.sha]
    if not exact:
        return Decision(
            KEEP,
            "3: head differs from the merged pull request",
            f"merged head {own[0].head_sha[:12]}",
            own[0].number,
        )
    matched = exact[0].number
    # rule 4
    code = ancestor_exit(branch.sha)
    if code == 1:
        return Decision(KEEP, "4: not in main", pull_request=matched)
    if code != 0:
        return Decision(
            ERROR, "4: ancestor check failed", f"git exited with {code}", pull_request=matched
        )
    return Decision(DELETE, "all rules hold", pull_request=matched)


# ---------------------------------------------------------------------------------------------------------------------
# reading


def pull_request_from_json(item: dict[str, Any]) -> PullRequest:
    head = item["head"]
    repo = head.get("repo")
    return PullRequest(
        number=int(item["number"]),
        head_ref=str(head["ref"]),
        head_sha=str(head["sha"]),
        head_repo=repo["full_name"] if isinstance(repo, dict) else None,
        base_ref=str(item["base"]["ref"]),
        merged=item.get("merged_at") is not None,
    )


def _flatten(reply: Any) -> list[dict[str, Any]]:
    """``gh api --paginate --slurp`` answers with a list of pages; a flat list of objects is accepted too."""
    if not isinstance(reply, list):
        raise ReadError("the reply of GitHub is not a list")
    items: list[dict[str, Any]] = []
    for entry in reply:
        if isinstance(entry, list):
            items.extend(entry)
        else:
            items.append(entry)
    if not all(isinstance(item, dict) for item in items):
        raise ReadError("the reply of GitHub holds an entry that is not an object")
    return items


class Gh:
    def __init__(self, repository: str) -> None:
        self.repository = repository

    def list_pages(self, endpoint: str, **fields: str) -> list[dict[str, Any]]:
        command = ["gh", "api", "--method", "GET", "--paginate", "--slurp", endpoint]
        for key, value in {**fields, "per_page": "100"}.items():
            command += ["-f", f"{key}={value}"]
        try:
            result = subprocess.run(command, capture_output=True, text=True, check=False)
        except OSError as error:
            raise ReadError(f"gh cannot be run: {error}") from error
        if result.returncode != 0:
            raise ReadError(f"gh api {endpoint} failed: {result.stderr.strip()[:300]}")
        try:
            return _flatten(json.loads(result.stdout))
        except json.JSONDecodeError as error:
            raise ReadError(f"gh api {endpoint}: the reply is not JSON") from error

    def branches(self) -> list[Branch]:
        items = self.list_pages(f"repos/{self.repository}/branches")
        try:
            return [Branch(i["name"], i["commit"]["sha"], bool(i["protected"])) for i in items]
        except (KeyError, TypeError) as error:
            raise ReadError(f"the branch list lacks a field: {error}") from error

    def open_pull_requests(self) -> list[PullRequest]:
        items = self.list_pages(f"repos/{self.repository}/pulls", state="open")
        try:
            return [pull_request_from_json(item) for item in items]
        except (KeyError, TypeError) as error:
            raise ReadError(f"the pull request list lacks a field: {error}") from error

    def closed_pull_requests_of(self, branch: str) -> list[PullRequest]:
        owner = self.repository.split("/", 1)[0]
        items = self.list_pages(
            f"repos/{self.repository}/pulls", state="closed", head=f"{owner}:{branch}"
        )
        try:
            return [pull_request_from_json(item) for item in items]
        except (KeyError, TypeError) as error:
            raise ReadError(f"the pull request list lacks a field: {error}") from error


class Git:
    def __init__(self, cwd: str | None = None) -> None:
        self.cwd = cwd

    def run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args], cwd=self.cwd, capture_output=True, text=True, check=False
        )

    def fetch_all(self) -> None:
        result = self.run("fetch", "--no-tags", "origin", "+refs/heads/*:refs/remotes/origin/*")
        if result.returncode != 0:
            raise ReadError(f"git fetch failed: {result.stderr.strip()[:300]}")

    def main_head(self) -> str:
        result = self.run(
            "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{MAIN}^{{commit}}"
        )
        sha = result.stdout.strip()
        if result.returncode != 0 or not SHA_PATTERN.fullmatch(sha):
            raise ReadError("the head of origin/main cannot be read")
        return sha

    def ancestor_exit(self, sha: str, main_sha: str) -> int:
        return self.run("merge-base", "--is-ancestor", sha, main_sha).returncode

    def delete_remote_branch(self, name: str, sha: str) -> tuple[bool, str]:
        result = self.run(
            "push",
            f"--force-with-lease=refs/heads/{name}:{sha}",
            "origin",
            f":refs/heads/{name}",
        )
        return result.returncode == 0, (result.stderr.strip() or result.stdout.strip())[-300:]


# ---------------------------------------------------------------------------------------------------------------------
# the run


@dataclass
class Row:
    branch: Branch
    decision: Decision
    outcome: str  # "deleted", "would delete", "kept", "error", "deletion refused"
    note: str = ""


@dataclass
class Report:
    repository: str
    dry_run: bool
    main_sha: str
    rows: list[Row] = field(default_factory=list)
    failure: str | None = None
    dry_run_reason: str = ""  # why a run that was asked to delete is a dry run

    @property
    def errors(self) -> list[Row]:
        return [row for row in self.rows if row.outcome == "error"]


def run(
    repository: str,
    dry_run: bool,
    git: Git,
    gh: Gh,
    on_delete: Callable[[Branch], None] | None = None,
) -> Report:
    """Read everything first (any failure raises ReadError before a deletion), decide, then delete.

    ``on_delete`` is called with the branch right after each deletion, before the next one is tried.
    """
    git.fetch_all()
    main_sha = git.main_head()
    branches = gh.branches()
    if MAIN not in {branch.name for branch in branches}:
        raise ReadError("the branch list of GitHub does not hold main: it is not complete")
    open_prs = gh.open_pull_requests()
    report = Report(repository, dry_run, main_sha)

    decisions: list[tuple[Branch, Decision]] = []
    for branch in sorted(branches, key=lambda b: b.name):
        try:
            decision = decide(
                branch,
                repository,
                open_prs,
                gh.closed_pull_requests_of,
                lambda sha: git.ancestor_exit(sha, main_sha),
            )
        except ReadError as error:
            decision = Decision(ERROR, "3: merged pull requests cannot be read", str(error))
        decisions.append((branch, decision))

    for branch, decision in decisions:
        if decision.action == DELETE and dry_run:
            report.rows.append(Row(branch, decision, "would delete"))
        elif decision.action == DELETE:
            deleted, note = git.delete_remote_branch(branch.name, branch.sha)
            if deleted and on_delete is not None:
                on_delete(branch)
            report.rows.append(
                Row(
                    branch,
                    decision,
                    "deleted" if deleted else "deletion refused",
                    "" if deleted else note,
                )
            )
        elif decision.action == ERROR:
            report.rows.append(Row(branch, decision, "error", decision.detail))
        else:
            report.rows.append(Row(branch, decision, "kept"))
    return report


_SYNTAX = re.compile(r"[^\w/.:,;()' @=+#%-]|_")


def _escape(text: str) -> str:
    """Every character that markdown or HTML could read as syntax becomes a numeric character reference."""
    return "".join(f"&#{ord(c)};" if _SYNTAX.fullmatch(c) else c for c in text)


def _code(text: str) -> str:
    """A name (of a branch) as an HTML code element: nothing in it can end the element, the cell or the table."""
    return f"<code>{_escape(text)}</code>"


def _cell(text: str) -> str:
    return _escape(text.replace("\n", " "))


def render(report: Report) -> str:
    mode = "dry run: nothing is deleted" if report.dry_run else "live run"
    if report.dry_run and report.dry_run_reason:
        mode += f" ({_cell(report.dry_run_reason)})"
    lines = [
        "## Branches in main",
        "",
        f"Repository {report.repository}, {mode}. Head of origin/main: `{report.main_sha}`.",
        "",
    ]
    if report.failure:
        lines += [f"**Failed, nothing was deleted:** {_cell(report.failure)}", ""]
        return "\n".join(lines) + "\n"
    lines += ["| Branch | SHA | Merged pull request | Result |", "| --- | --- | --- | --- |"]
    for row in report.rows:
        pr = f"#{row.decision.pull_request}" if row.decision.pull_request else "-"
        if row.outcome in ("deleted", "would delete"):
            result = row.outcome
        elif row.outcome == "kept":
            result = f"kept: rule {row.decision.rule}"
        elif row.outcome == "deletion refused":
            result = f"kept: deletion refused ({row.note})"
        else:
            result = f"error, kept: rule {row.decision.rule} ({row.note})"
        lines.append(
            f"| {_code(row.branch.name)} | `{row.branch.sha[:7]}` | {pr} | {_cell(result)} |"
        )
    for title, outcome in (("Deleted", "deleted"), ("Would delete", "would delete")):
        picked = [row for row in report.rows if row.outcome == outcome]
        if picked:
            lines += ["", f"### {title}", ""]
            lines += [f"- {_code(row.branch.name)} was at `{row.branch.sha}`" for row in picked]
            if outcome == "deleted":
                lines += [
                    "",
                    "Restore: the button *Restore branch* of the merged pull request, or "
                    "`git push origin <full SHA>:refs/heads/<branch>`.",
                ]
    return "\n".join(lines) + "\n"


def emit(text: str) -> None:
    print(text)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(text)


def record_deletion(branch: Branch) -> None:
    """The moment a branch is deleted: a line on standard output and a line in the job summary."""
    print(f"deleted {branch.name} at {branch.sha}", flush=True)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"- deleted {_code(branch.name)} at `{branch.sha}`\n")


def main() -> int:
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    if repository.count("/") != 1:
        print("GITHUB_REPOSITORY is not owner/name", file=sys.stderr)
        return 1
    # only the exact text "false" makes a live run
    dry_run = os.environ.get("DRY_RUN", "true") != "false"
    reason = ""
    ref = os.environ.get("GITHUB_REF", "")
    # only the reviewed copy of this script on main may delete: a run on any other ref is a dry run
    if not dry_run and ref != MAIN_REF:
        dry_run = True
        reason = f"asked to delete, but the run is on ref {ref or 'unknown'}, not {MAIN_REF}"
    try:
        report = run(repository, dry_run, Git(), Gh(repository), record_deletion)
    except ReadError as error:
        emit(
            render(
                Report(repository, dry_run, "unknown", failure=str(error), dry_run_reason=reason)
            )
        )
        print(f"::error::{error}", file=sys.stderr)
        return 1
    report.dry_run_reason = reason
    emit(render(report))
    for row in report.errors:
        print(f"::error::{row.branch.name}: {row.decision.rule} {row.note}", file=sys.stderr)
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main())
