"""tools/prune_merged_branches.py: a branch is deleted only when its content is in main (ADR-187, rule of the owner: no data loss).

* the pure decision: one case per rule and per way to be kept, and the one case that is deleted;
* real git on local repositories (a bare repository as origin, no network): the leased deletion, a branch that moved after the
  check, a missing object, a dry run;
* the reading of the replies of ``gh`` and the failure of a run that cannot read everything.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

_PATH = Path(__file__).resolve().parents[1] / "tools" / "prune_merged_branches.py"
_SPEC = importlib.util.spec_from_file_location("prune_merged_branches", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
tool = importlib.util.module_from_spec(_SPEC)
sys.modules["prune_merged_branches"] = tool
_SPEC.loader.exec_module(tool)

REPO = "MichaOro/openArtifact"
X = "a" * 40
Y = "b" * 40


def pr(
    number: int = 7,
    head_ref: str = "feat/x",
    head_sha: str = X,
    head_repo: str | None = REPO,
    base_ref: str = "develop",
    merged: bool = True,
) -> Any:
    return tool.PullRequest(number, head_ref, head_sha, head_repo, base_ref, merged)


def branch(name: str = "feat/x", sha: str = X, protected: bool = False) -> Any:
    return tool.Branch(name, sha, protected)


def decide(
    b: Any = None,
    open_prs: list[Any] | None = None,
    merged: list[Any] | None = None,
    exit_code: int = 0,
) -> Any:
    b = b or branch()
    merged_list = [pr()] if merged is None else merged
    return tool.decide(b, REPO, open_prs or [], lambda _name: merged_list, lambda _sha: exit_code)


# ---- the pure decision -------------------------------------------------------------------------------------------


def test_a_branch_that_meets_every_rule_is_deleted() -> None:
    decision = decide()
    assert decision.action == tool.DELETE
    assert decision.pull_request == 7


@pytest.mark.parametrize(
    ("name", "rule"),
    [
        ("main", "1: main"),
        ("develop", "1: develop"),
        ("release-please--branches--main", "1: release-please branch"),
    ],
)
def test_rule_1_the_names_that_are_never_deleted(name: str, rule: str) -> None:
    decision = decide(branch(name), merged=[pr(head_ref=name)])
    assert (decision.action, decision.rule) == (tool.KEEP, rule)


def test_rule_1_a_protected_branch_is_kept() -> None:
    decision = decide(branch(protected=True))
    assert (decision.action, decision.rule) == (tool.KEEP, "1: protected")


def test_rule_2_the_head_of_an_open_pull_request_is_kept() -> None:
    decision = decide(open_prs=[pr(number=9, merged=False)])
    assert (decision.action, decision.rule) == (tool.KEEP, "2: head of an open pull request")
    assert decision.pull_request == 9


def test_rule_2_the_base_of_an_open_pull_request_is_kept() -> None:
    decision = decide(open_prs=[pr(number=9, head_ref="feat/y", base_ref="feat/x", merged=False)])
    assert (decision.action, decision.rule) == (tool.KEEP, "2: base of an open pull request")


def test_rule_2_an_open_pull_request_of_another_branch_does_not_keep_it() -> None:
    decision = decide(open_prs=[pr(number=9, head_ref="feat/y", base_ref="develop", merged=False)])
    assert decision.action == tool.DELETE


def test_rule_3_no_merged_pull_request_keeps_the_branch() -> None:
    assert decide(merged=[]).rule == "3: no merged pull request"
    # a pull request that was closed without a merge is no merged pull request
    assert decide(merged=[pr(merged=False)]).rule == "3: no merged pull request"


def test_rule_3_a_merged_pull_request_of_a_fork_keeps_the_branch() -> None:
    decision = decide(merged=[pr(head_repo="someone/openArtifact")])
    assert (decision.action, decision.rule) == (tool.KEEP, "3: merged pull request is of a fork")
    # a head repository that was deleted is no proof either
    assert decide(merged=[pr(head_repo=None)]).rule == "3: merged pull request is of a fork"


def test_rule_3_a_head_that_differs_from_the_merged_one_keeps_the_branch() -> None:
    decision = decide(merged=[pr(head_sha=Y)])
    assert (decision.action, decision.rule) == (
        tool.KEEP,
        "3: head differs from the merged pull request",
    )


def test_rule_3_one_matching_pull_request_among_others_is_enough() -> None:
    assert decide(merged=[pr(number=3, head_sha=Y), pr(number=4)]).pull_request == 4


def test_rule_4_exit_1_keeps_the_branch() -> None:
    decision = decide(exit_code=1)
    assert (decision.action, decision.rule) == (tool.KEEP, "4: not in main")


@pytest.mark.parametrize("code", [128, 2, 255, -9])
def test_rule_4_any_other_exit_keeps_the_branch_and_is_an_error(code: int) -> None:
    decision = decide(exit_code=code)
    assert (decision.action, decision.rule) == (tool.ERROR, "4: ancestor check failed")


def test_the_later_checks_are_not_asked_when_an_earlier_rule_keeps_the_branch() -> None:
    asked: list[str] = []

    def merged(name: str) -> list[Any]:
        asked.append("merged")
        return [pr()]

    def ancestor(sha: str) -> int:
        asked.append("ancestor")
        return 0

    tool.decide(branch(protected=True), REPO, [], merged, ancestor)
    tool.decide(branch(), REPO, [pr(merged=False)], merged, ancestor)
    tool.decide(branch(), REPO, [], lambda _n: [], ancestor)
    assert asked == []


# ---- real git -----------------------------------------------------------------------------------------------------


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def commit(cwd: Path, name: str) -> str:
    (cwd / name).write_text(name, encoding="utf-8")
    git(cwd, "add", name)
    git(cwd, "commit", "-q", "-m", name)
    return git(cwd, "rev-parse", "HEAD")


class FakeGh(tool.Gh):  # type: ignore[misc, name-defined]
    def __init__(self, branches: list[Any], open_prs: list[Any], closed: dict[str, list[Any]]):
        super().__init__(REPO)
        self._branches, self._open, self._closed = branches, open_prs, closed

    def branches(self) -> list[Any]:
        return self._branches

    def open_pull_requests(self) -> list[Any]:
        return self._open

    def closed_pull_requests_of(self, branch: str) -> list[Any]:
        return self._closed.get(branch, [])


class World:
    """A bare origin, a clone ``work`` that pushes, and a clone ``runner`` in which the tool runs."""

    def __init__(self, root: Path) -> None:
        self.origin = root / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True)
        self.work = root / "work"
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.work)], check=True)
        git(self.work, "checkout", "-q", "-b", "main")
        commit(self.work, "base")
        git(self.work, "push", "-q", "origin", "main")
        self.runner = root / "runner"
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.runner)], check=True)

    def merged_branch(self, name: str) -> str:
        git(self.work, "checkout", "-q", "-b", name, "main")
        sha = commit(self.work, name.replace("/", "_"))
        git(self.work, "push", "-q", "origin", name)
        git(self.work, "checkout", "-q", "main")
        git(self.work, "merge", "-q", "--no-ff", "-m", f"merge {name}", name)
        git(self.work, "push", "-q", "origin", "main")
        return sha

    def unmerged_branch(self, name: str) -> str:
        git(self.work, "checkout", "-q", "-b", name, "main")
        sha = commit(self.work, name.replace("/", "_"))
        git(self.work, "push", "-q", "origin", name)
        git(self.work, "checkout", "-q", "main")
        return sha

    def remote_branches(self) -> dict[str, str]:
        out = git(
            self.origin, "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads"
        )
        return {line.split()[0]: line.split()[1] for line in out.splitlines()}

    def gh(self, names: list[str], merged: dict[str, str]) -> FakeGh:
        heads = self.remote_branches()
        return FakeGh(
            [tool.Branch(n, heads[n], False) for n in sorted(heads)],
            [],
            {
                n: [pr(number=i + 1, head_ref=n, head_sha=sha)]
                for i, (n, sha) in enumerate(merged.items())
            },
        )


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def test_real_git_a_merged_branch_is_deleted_and_the_others_stay(world: World) -> None:
    sha = world.merged_branch("feat/done")
    world.unmerged_branch("feat/open-work")
    report = tool.run(REPO, False, tool.Git(str(world.runner)), world.gh([], {"feat/done": sha}))
    outcomes = {row.branch.name: row.outcome for row in report.rows}
    assert outcomes == {"feat/done": "deleted", "feat/open-work": "kept", "main": "kept"}
    assert set(world.remote_branches()) == {"main", "feat/open-work"}


def test_real_git_a_branch_with_a_commit_that_is_not_in_main_is_kept(world: World) -> None:
    sha = world.merged_branch("feat/more")
    git(world.work, "checkout", "-q", "feat/more")
    new = commit(world.work, "after-merge")
    git(world.work, "push", "-q", "origin", "feat/more")
    # GitHub lists the new head, the merged pull request has the old one (rule 3)
    report = tool.run(REPO, False, tool.Git(str(world.runner)), world.gh([], {"feat/more": sha}))
    row = next(r for r in report.rows if r.branch.name == "feat/more")
    assert row.outcome == "kept" and row.decision.rule.startswith("3:")
    assert world.remote_branches()["feat/more"] == new


def test_real_git_a_pull_request_that_claims_a_head_that_is_not_in_main_is_kept_by_rule_4(
    world: World,
) -> None:
    sha = world.unmerged_branch("feat/lie")
    report = tool.run(REPO, False, tool.Git(str(world.runner)), world.gh([], {"feat/lie": sha}))
    row = next(r for r in report.rows if r.branch.name == "feat/lie")
    assert (row.outcome, row.decision.rule) == ("kept", "4: not in main")
    assert "feat/lie" in world.remote_branches()


def test_real_git_a_branch_that_moved_after_the_check_is_not_deleted(world: World) -> None:
    sha = world.merged_branch("feat/race")

    class Moving(tool.Git):  # type: ignore[misc, name-defined]
        def ancestor_exit(self, sha: str, main_sha: str) -> int:
            code: int = super().ancestor_exit(sha, main_sha)
            git(
                world.work, "checkout", "-q", "feat/race"
            )  # somebody pushes between check and deletion
            commit(world.work, "late")
            git(world.work, "push", "-q", "origin", "feat/race")
            return code

    report = tool.run(REPO, False, Moving(str(world.runner)), world.gh([], {"feat/race": sha}))
    row = next(r for r in report.rows if r.branch.name == "feat/race")
    assert row.outcome == "deletion refused"
    assert report.errors == []  # a refused deletion is no error of the run
    heads = world.remote_branches()
    assert heads["feat/race"] != sha and git(world.work, "rev-parse", "HEAD") == heads["feat/race"]


def test_real_git_the_deletion_is_leased_on_the_head_the_branch_list_reported(
    world: World,
) -> None:
    sha = world.merged_branch("feat/stale")
    # the remote branch moved on before the run fetched, but the list of GitHub still shows the merged head: the fetched
    # tracking ref already holds the new head, so only a lease on the reported head (rule 5) refuses the deletion
    git(world.work, "checkout", "-q", "feat/stale")
    new = commit(world.work, "after-list")
    git(world.work, "push", "-q", "origin", "feat/stale")
    gh = FakeGh(
        [
            tool.Branch("main", world.remote_branches()["main"], False),
            tool.Branch("feat/stale", sha, False),
        ],
        [],
        {"feat/stale": [pr(head_ref="feat/stale", head_sha=sha)]},
    )
    report = tool.run(REPO, False, tool.Git(str(world.runner)), gh)
    row = next(r for r in report.rows if r.branch.name == "feat/stale")
    assert row.outcome == "deletion refused"
    assert world.remote_branches()["feat/stale"] == new


def test_real_git_an_object_that_is_missing_locally_keeps_the_branch(world: World) -> None:
    world.merged_branch("feat/ghost")
    ghost = "c" * 40  # the branch list names a head the clone does not have
    gh = FakeGh(
        [
            tool.Branch("main", world.remote_branches()["main"], False),
            tool.Branch("feat/ghost", ghost, False),
        ],
        [],
        {"feat/ghost": [pr(head_ref="feat/ghost", head_sha=ghost)]},
    )
    report = tool.run(REPO, False, tool.Git(str(world.runner)), gh)
    row = next(r for r in report.rows if r.branch.name == "feat/ghost")
    assert (row.outcome, row.decision.rule) == ("error", "4: ancestor check failed")
    assert "feat/ghost" in world.remote_branches()
    assert len(report.errors) == 1


def test_real_git_a_dry_run_changes_nothing(world: World) -> None:
    sha = world.merged_branch("feat/dry")
    before = world.remote_branches()
    report = tool.run(REPO, True, tool.Git(str(world.runner)), world.gh([], {"feat/dry": sha}))
    assert next(r for r in report.rows if r.branch.name == "feat/dry").outcome == "would delete"
    assert world.remote_branches() == before


def test_real_git_the_head_of_main_is_the_one_fetched_in_this_run(world: World) -> None:
    sha = world.merged_branch(
        "feat/fresh"
    )  # main moved after the clone of the runner: the run fetches first
    report = tool.run(REPO, False, tool.Git(str(world.runner)), world.gh([], {"feat/fresh": sha}))
    assert report.main_sha == world.remote_branches()["main"]


# ---- fail closed ---------------------------------------------------------------------------------------------------


def test_a_list_that_cannot_be_read_deletes_nothing(world: World) -> None:
    sha = world.merged_branch("feat/safe")

    class Broken(FakeGh):
        def open_pull_requests(self) -> list[Any]:
            raise tool.ReadError("page 2 is missing")

    gh = Broken(
        [tool.Branch("main", "d" * 40, False), tool.Branch("feat/safe", sha, False)], [], {}
    )
    with pytest.raises(tool.ReadError):
        tool.run(REPO, False, tool.Git(str(world.runner)), gh)
    assert "feat/safe" in world.remote_branches()


def test_a_branch_list_without_main_is_not_complete(world: World) -> None:
    sha = world.merged_branch("feat/part")
    gh = FakeGh([tool.Branch("feat/part", sha, False)], [], {})
    with pytest.raises(tool.ReadError, match="main"):
        tool.run(REPO, False, tool.Git(str(world.runner)), gh)
    assert "feat/part" in world.remote_branches()


def test_a_head_of_main_that_cannot_be_read_deletes_nothing(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    subprocess.run(["git", "init", "-q", str(empty)], check=True)
    git(empty, "remote", "add", "origin", str(tmp_path / "nowhere.git"))
    with pytest.raises(tool.ReadError):
        tool.run(REPO, False, tool.Git(str(empty)), FakeGh([], [], {}))


def test_a_failed_lookup_of_the_merged_pull_requests_keeps_that_branch_only(world: World) -> None:
    sha = world.merged_branch("feat/ok")
    world.merged_branch("feat/lookup")

    class Flaky(FakeGh):
        def closed_pull_requests_of(self, branch: str) -> list[Any]:
            if branch == "feat/lookup":
                raise tool.ReadError("rate limit")
            return super().closed_pull_requests_of(branch)

    heads = world.remote_branches()
    gh = Flaky(
        [tool.Branch(n, h, False) for n, h in heads.items()],
        [],
        {"feat/ok": [pr(head_ref="feat/ok", head_sha=sha)]},
    )
    report = tool.run(REPO, False, tool.Git(str(world.runner)), gh)
    outcomes = {r.branch.name: r.outcome for r in report.rows}
    assert outcomes["feat/ok"] == "deleted" and outcomes["feat/lookup"] == "error"
    assert "feat/lookup" in world.remote_branches()


# ---- reading and report -------------------------------------------------------------------------------------------


def test_pull_request_from_json_reads_the_fields_the_rules_need() -> None:
    item = {
        "number": 12,
        "merged_at": "2026-12-01T10:00:00Z",
        "head": {"ref": "feat/x", "sha": X, "repo": {"full_name": REPO}},
        "base": {"ref": "develop"},
    }
    assert tool.pull_request_from_json(item) == pr(number=12)
    item["merged_at"] = None
    item["head"]["repo"] = None  # type: ignore[index]
    parsed = tool.pull_request_from_json(item)
    assert parsed.merged is False and parsed.head_repo is None


def test_the_pages_of_gh_are_flattened_and_a_wrong_reply_is_an_error() -> None:
    assert tool._flatten([[{"a": 1}], [{"a": 2}]]) == [{"a": 1}, {"a": 2}]
    assert tool._flatten([{"a": 1}]) == [{"a": 1}]
    with pytest.raises(tool.ReadError):
        tool._flatten({"message": "Not Found"})
    with pytest.raises(tool.ReadError):
        tool._flatten([["text"]])


def test_the_report_names_every_branch_and_the_full_sha_of_a_deleted_one() -> None:
    report = tool.Report(REPO, False, "e" * 40)
    report.rows = [
        tool.Row(branch(), tool.Decision(tool.DELETE, "all rules hold", pull_request=7), "deleted"),
        tool.Row(branch("develop", Y), tool.Decision(tool.KEEP, "1: develop"), "kept"),
    ]
    text = tool.render(report)
    assert f"`{X}`" in text and "#7" in text and "kept: rule 1: develop" in text
    assert f"`{Y[:7]}`" in text and f"`{Y}`" not in text  # only a deleted branch needs its full SHA


# ---- the entry point -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "dry_run"),
    [(None, True), ("", True), ("true", True), ("True", True), ("0", True), ("false", False)],
)
def test_only_the_exact_text_false_makes_a_live_run(
    monkeypatch: pytest.MonkeyPatch, value: str | None, dry_run: bool
) -> None:
    seen: list[bool] = []

    def fake_run(repository: str, dry: bool, git_: Any, gh_: Any, *_rest: Any) -> Any:
        seen.append(dry)
        return tool.Report(repository, dry, "e" * 40)

    monkeypatch.setattr(tool, "run", fake_run)
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    if value is None:
        monkeypatch.delenv("DRY_RUN", raising=False)
    else:
        monkeypatch.setenv("DRY_RUN", value)
    assert tool.main() == 0
    assert seen == [dry_run]


def test_a_read_error_fails_the_run_and_the_summary_says_why(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def fake_run(*_args: Any) -> Any:
        raise tool.ReadError("page 3 of the branch list is missing")

    summary = tmp_path / "summary.md"
    monkeypatch.setattr(tool, "run", fake_run)
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("DRY_RUN", "false")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert tool.main() == 1
    assert "nothing was deleted" in summary.read_text(encoding="utf-8")


# ---- a live run only from main (ADR-187) -------------------------------------------------------------------------


def run_main(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, dry_run: str, ref: str | None
) -> tuple[list[bool], str]:
    seen: list[bool] = []

    def fake_run(repository: str, dry: bool, *_rest: Any) -> Any:
        seen.append(dry)
        return tool.Report(repository, dry, "e" * 40)

    summary = tmp_path / "summary.md"
    monkeypatch.setattr(tool, "run", fake_run)
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("DRY_RUN", dry_run)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    if ref is None:
        monkeypatch.delenv("GITHUB_REF", raising=False)
    else:
        monkeypatch.setenv("GITHUB_REF", ref)
    assert tool.main() == 0
    return seen, summary.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "ref",
    ["refs/heads/develop", "refs/heads/main-copy", "refs/pull/1/merge", "refs/tags/main", "", None],
)
def test_a_run_that_is_not_on_main_is_a_dry_run_whatever_its_input_says(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, ref: str | None
) -> None:
    seen, summary = run_main(monkeypatch, tmp_path, "false", ref)
    assert seen == [True]
    assert "dry run: nothing is deleted" in summary and "not refs/heads/main" in summary


def test_a_live_run_from_main_does_not_mention_a_reason(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen, summary = run_main(monkeypatch, tmp_path, "false", "refs/heads/main")
    assert seen == [False]
    assert "live run" in summary and "not refs/heads/main" not in summary


# ---- every deletion is recorded the moment it happens ------------------------------------------------------------


def test_real_git_each_deletion_is_recorded_before_the_next_one_is_tried(world: World) -> None:
    first = world.merged_branch("feat/a-first")
    second = world.merged_branch("feat/b-second")
    seen: list[tuple[str, str, set[str]]] = []

    def record(deleted: Any) -> None:
        seen.append((deleted.name, deleted.sha, set(world.remote_branches())))

    class Cancelled(tool.Git):  # type: ignore[misc, name-defined]
        def delete_remote_branch(self, name: str, sha: str) -> tuple[bool, str]:
            if name == "feat/b-second":
                raise KeyboardInterrupt  # the job is cancelled during the second deletion
            result: tuple[bool, str] = super().delete_remote_branch(name, sha)
            return result

    gh = world.gh([], {"feat/a-first": first, "feat/b-second": second})
    with pytest.raises(KeyboardInterrupt):
        tool.run(REPO, False, Cancelled(str(world.runner)), gh, record)
    assert seen == [("feat/a-first", first, {"main", "feat/b-second"})]


def test_the_entry_point_writes_a_line_for_each_deletion_to_stdout_and_the_summary(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    world: World,
    tmp_path: Path,
) -> None:
    sha = world.merged_branch("feat/gone")
    summary = tmp_path / "summary.md"
    monkeypatch.chdir(world.runner)
    monkeypatch.setattr(tool, "Gh", lambda _repository: world.gh([], {"feat/gone": sha}))
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    monkeypatch.setenv("DRY_RUN", "false")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert tool.main() == 0
    assert f"deleted feat/gone at {sha}\n" in capsys.readouterr().out
    text = summary.read_text(encoding="utf-8")
    line = f"- deleted <code>feat/gone</code> at `{sha}`\n"
    assert text.startswith(line)  # written before the report of the end of the run
    assert "## Branches in main" in text[len(line) :]
    assert "feat/gone" not in world.remote_branches()


# ---- pagination: a fake gh that serves pages only to --paginate ---------------------------------------------------

FAKE_GH = """#!PYTHON
import json, os, sys
args = sys.argv[1:]
data = json.load(open(os.environ["FAKE_GH_DATA"]))
paginate = "--paginate" in args
fields = {}
for i, a in enumerate(args):
    if a == "-f":
        k, v = args[i + 1].split("=", 1)
        fields[k] = v
endpoint = [a for a in args if a.startswith("repos/")][0]
if endpoint.endswith("/branches"):
    pages = [data["branches"]]
elif fields.get("state") == "open":
    pages = data["open"]
    if paginate and data.get("fail_page"):
        sys.stderr.write("HTTP 502: bad gateway on page %d" % data["fail_page"])
        sys.exit(1)
else:
    pages = [data["closed"].get(fields["head"].split(":", 1)[1], [])]
print(json.dumps(pages if paginate else pages[0]))
"""


def pull_json(number: int, head_ref: str, head_sha: str, merged: bool) -> dict[str, Any]:
    return {
        "number": number,
        "merged_at": "2026-12-01T10:00:00Z" if merged else None,
        "head": {"ref": head_ref, "sha": head_sha, "repo": {"full_name": REPO}},
        "base": {"ref": "develop"},
    }


def install_fake_gh(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, world: World, **data: Any
) -> None:
    heads = world.remote_branches()
    data["branches"] = [
        {"name": n, "commit": {"sha": h}, "protected": False} for n, h in sorted(heads.items())
    ]
    (tmp_path / "gh-data.json").write_text(json.dumps(data), encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "gh"
    fake.write_text(FAKE_GH.replace("PYTHON", sys.executable, 1), encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_GH_DATA", str(tmp_path / "gh-data.json"))


def test_a_pull_request_on_the_second_page_of_the_open_ones_keeps_its_branch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, world: World
) -> None:
    sha = world.merged_branch("feat/page2")
    other = world.merged_branch("feat/page1")
    install_fake_gh(
        monkeypatch,
        tmp_path,
        world,
        open=[
            [pull_json(1, "feat/elsewhere", Y, False)],
            [pull_json(2, "feat/page2", sha, False)],
        ],
        closed={
            "feat/page2": [pull_json(3, "feat/page2", sha, True)],
            "feat/page1": [pull_json(4, "feat/page1", other, True)],
        },
    )
    report = tool.run(REPO, False, tool.Git(str(world.runner)), tool.Gh(REPO))
    outcomes = {row.branch.name: row.outcome for row in report.rows}
    assert outcomes["feat/page2"] == "kept" and outcomes["feat/page1"] == "deleted"
    assert set(world.remote_branches()) == {"main", "feat/page2"}


def test_a_second_page_that_fails_deletes_nothing_and_fails_with_the_reason(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, world: World
) -> None:
    sha = world.merged_branch("feat/safe-page")
    install_fake_gh(
        monkeypatch,
        tmp_path,
        world,
        open=[[pull_json(1, "feat/elsewhere", Y, False)], []],
        fail_page=2,
        closed={"feat/safe-page": [pull_json(3, "feat/safe-page", sha, True)]},
    )
    with pytest.raises(tool.ReadError, match="HTTP 502"):
        tool.run(REPO, False, tool.Git(str(world.runner)), tool.Gh(REPO))
    assert "feat/safe-page" in world.remote_branches()


# ---- a name cannot change the markdown of the summary --------------------------------------------------------------

NASTY = "feat/a`b``c|d<e>f&g*h_i[j]"


def test_a_branch_name_with_markdown_syntax_stays_inside_its_table_cell() -> None:
    report = tool.Report(REPO, False, "e" * 40)
    report.rows = [
        tool.Row(
            branch(NASTY), tool.Decision(tool.DELETE, "all rules hold", pull_request=7), "deleted"
        ),
        tool.Row(branch("x", Y), tool.Decision(tool.ERROR, "4: x"), "error", f"failed on {NASTY}"),
    ]
    text = tool.render(report)
    for line in text.splitlines():
        if NASTY[:8] in line or "feat/a" in line:
            body = re.sub(r"`[0-9a-f]+`", "", line)  # the code spans of the SHAs
            assert "`" not in body and "<" not in body.replace("<code>", "").replace("</code>", "")
            assert "[" not in body and "*" not in body and "&g" not in body
    table = [line for line in text.splitlines() if line.startswith("| ")]
    assert all(len(re.findall(r"(?<!\\)\|", line)) == 5 for line in table)
    assert (
        "<code>feat/a&#96;b&#96;&#96;c&#124;d&#60;e&#62;f&#38;g&#42;h&#95;i&#91;j&#93;</code>"
        in text
    )


# ---- fail closed: git ----------------------------------------------------------------------------------------------


def test_a_git_fetch_that_fails_deletes_nothing_and_says_why(world: World, tmp_path: Path) -> None:
    sha = world.merged_branch("feat/no-fetch")
    git(world.runner, "remote", "set-url", "origin", str(tmp_path / "nowhere.git"))
    with pytest.raises(tool.ReadError, match="git fetch failed"):
        tool.run(REPO, False, tool.Git(str(world.runner)), world.gh([], {"feat/no-fetch": sha}))
    assert "feat/no-fetch" in world.remote_branches()


@pytest.mark.parametrize("head", ["g" * 40, "a" * 39, "a" * 41, "A" * 40, "a" * 64, ""])
def test_a_head_of_main_that_is_not_40_hexadecimal_characters_deletes_nothing(
    world: World, head: str
) -> None:
    sha = world.merged_branch("feat/odd-head")

    class OddHead(tool.Git):  # type: ignore[misc, name-defined]
        def run(self, *args: str) -> subprocess.CompletedProcess[str]:
            if args[0] == "rev-parse":
                return subprocess.CompletedProcess(args, 0, stdout=head + "\n", stderr="")
            completed: subprocess.CompletedProcess[str] = super().run(*args)
            return completed

    with pytest.raises(tool.ReadError, match="head of origin/main"):
        tool.run(REPO, False, OddHead(str(world.runner)), world.gh([], {"feat/odd-head": sha}))
    assert "feat/odd-head" in world.remote_branches()
