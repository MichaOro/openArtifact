"""The reads of the resource Branch of the GitHub node (ADR-183 sections 2.4 and 6.4, increment 5; the update of 2026-12-13 of ADR-104):
*Get branch*, *List branches* and *Compare branches*, against the fake GitHub, which serves them from the same git database as the writes.

They need no switch (a read never does), they send nothing but ``GET`` to the documented addresses of the branches and of the comparison
(https://docs.github.com/en/rest/branches/branches and https://docs.github.com/en/rest/commits/commits#compare-two-commits, read on
2026-12-13), and their result is what a user needs to decide before an *Update branch*: where a branch is, whether it is the default branch or one
the operator protects, and whether a commit contains another (a fast-forward)."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx
import pytest

from openartifact.engine.context import NodeIndex, RunContext, RunView
from openartifact.engine.github_runner import BRANCH_READS, WRITE_SWITCHES, run_github
from openartifact.engine.results import NodeResult
from openartifact.graph.node_types import NODE_TYPES
from openartifact.models.enums import NodeKind
from tests.github_support import (
    AHEAD_SHA,
    COMPARE_FILES_LIMIT,
    MAIN_SHA,
    OLD_SHA,
    SIDE_SHA,
    TOKEN,
    FakeGithub,
    changed_file,
    github,
)

__all__ = ["github"]  # a fixture, used by name


def _view() -> RunView:
    context = RunContext()
    context.set_vars({"target": "integration/export", "tip": "work/41", "bad": "work/41?x=1"})
    return RunView(context, NodeIndex())


async def _run(
    github: FakeGithub, operation: str, *, limit_bytes: int = 1024 * 1024, **config: Any
) -> NodeResult:
    """Run the node against the fake; ``protected`` (not a setting) is the operator's list of branch names."""
    protected: tuple[str, ...] = config.pop("protected", ())
    config = {
        "operation": operation,
        "repository": "acme/tool",
        "api_url": github.url,
        "timeout_seconds": 5,
        **config,
    }
    return await run_github(
        config,
        token=TOKEN,
        view=_view(),
        operator_allows_private=True,
        response_limit_bytes=limit_bytes,
        protected_branches=protected,
    )


def _sent(github: FakeGithub) -> list[tuple[str, str]]:
    return [(h.method, h.path) for h in github.hits]


#: What the reads of the branches send: nothing but these, each one a GET.
READ_ADDRESSES = [
    re.compile(r"/repos/acme/tool"),
    re.compile(r"/repos/acme/tool/branches(\?per_page=\d+)?"),
    re.compile(r"/repos/acme/tool/branches/[^?]+"),
    re.compile(r"/repos/acme/tool/compare/[^?]+\.\.\.[^?]+"),
]

# ── the fake itself answers as GitHub's two pages say ───────────────


def _call(github: FakeGithub, path: str) -> httpx.Response:
    return httpx.get(
        f"{github.url}/repos/acme/tool{path}", headers={"Authorization": f"Bearer {TOKEN}"}
    )


def test_the_fake_follows_the_reference_of_the_branches_and_of_the_comparison(
    github: FakeGithub,
) -> None:
    """https://docs.github.com/en/rest/branches/branches (list 200, get 200 or 404, per_page 30 by default, 100 at most, ``protected`` is the host's
    flag) and https://docs.github.com/en/rest/commits/commits (compare ``BASE...HEAD``: 200 or 404; ahead_by, behind_by, status; files at most 300)."""
    everything = _call(github, "/branches").json()
    assert [b["name"] for b in everything] == sorted(github.branches)
    assert everything[0]["commit"]["sha"] in github.commits and "protected" in everything[0]
    assert [b["name"] for b in _call(github, "/branches?per_page=2").json()] == sorted(
        github.branches
    )[:2]
    assert [b["name"] for b in _call(github, "/branches?per_page=2&page=3").json()] == sorted(
        github.branches
    )[4:]
    one = _call(github, "/branches/integration/export")
    assert one.status_code == 200 and one.json()["commit"]["sha"] == MAIN_SHA
    assert _call(github, "/branches/main").json()["protected"] is True  # the host's flag
    assert _call(github, "/branches/nothing").status_code == 404
    ahead = _call(github, "/compare/integration/export...work/41").json()
    assert (ahead["status"], ahead["ahead_by"], ahead["behind_by"]) == ("ahead", 1, 0)
    assert ahead["merge_base_commit"]["sha"] == MAIN_SHA
    assert [f["filename"] for f in ahead["files"]] == ["docs/guide.md", "src/new.py"]
    assert _call(github, f"/compare/{OLD_SHA}...{SIDE_SHA}").json()["ahead_by"] == 1  # shas too
    assert _call(github, "/compare/integration/export...nothing").status_code == 404
    github.commit_files[AHEAD_SHA] = [changed_file(f"f{n}", "added", 1, 0) for n in range(400)]
    capped = _call(github, "/compare/integration/export...work/41").json()
    assert len(capped["files"]) == COMPARE_FILES_LIMIT == 300


# ── Get branch ──────────────────────────────────────────────────────


async def test_a_branch_is_read_with_its_commit_and_whether_it_is_the_default_branch(
    github: FakeGithub,
) -> None:
    result = await _run(github, "Get branch", branch="work/41")
    assert result.outcome == "pass", result.reason
    assert result.data == {
        "name": "work/41",
        "sha": AHEAD_SHA,
        "protected": False,
        "is_default": False,
    }, "the facts of the branch, not GitHub's large object"
    assert json.loads(result.output) == result.data
    # the repository is read for its default branch, then the branch; both are plain reads, and the token goes with them
    assert _sent(github) == [
        ("GET", "/repos/acme/tool"),
        ("GET", "/repos/acme/tool/branches/work/41"),
    ]
    assert {h.headers.get("Authorization") for h in github.hits} == {f"Bearer {TOKEN}"}
    assert all(not h.body for h in github.hits)


async def test_the_default_branch_is_marked_and_the_hosts_own_flag_is_not_the_operators_list(
    github: FakeGithub,
) -> None:
    """GitHub flags ``main`` as protected (a branch protection of the host); ``protected`` of the node says whether the operator's list names it."""
    assert "main" in github.host_protected
    result = await _run(github, "Get branch", branch="main")
    assert result.data == {"name": "main", "sha": MAIN_SHA, "protected": False, "is_default": True}


async def test_the_default_branch_is_the_one_github_says_not_the_one_called_main(
    github: FakeGithub,
) -> None:
    github.default_branch = "trunk"
    github.branches["trunk"] = MAIN_SHA
    trunk = await _run(github, "Get branch", branch="trunk")
    main = await _run(github, "Get branch", branch="main")
    assert (trunk.data or {})["is_default"] is True
    assert (main.data or {})["is_default"] is False


async def test_a_name_on_the_operators_list_is_read_as_protected(github: FakeGithub) -> None:
    listed = await _run(
        github,
        "Get branch",
        branch="integration/export",
        protected=("staging", "integration/export"),
    )
    other = await _run(
        github, "Get branch", branch="work/41", protected=("staging", "integration/export")
    )
    assert (listed.data or {})["protected"] is True and (listed.data or {})["is_default"] is False
    assert (other.data or {})["protected"] is False
    # a name is matched whole: a longer or a shorter name is another branch
    near = await _run(github, "Get branch", branch="work/41", protected=("work/4", "work/41/x"))
    assert (near.data or {})["protected"] is False


async def test_a_branch_that_is_not_there_is_not_found_and_not_a_crash(github: FakeGithub) -> None:
    result = await _run(github, "Get branch", branch="nope")
    assert (result.outcome, result.error_kind) == ("fail", "not_found")
    assert result.reason == "The branch 'nope' does not exist in acme/tool"
    assert _sent(github)[-1] == ("GET", "/repos/acme/tool/branches/nope")


async def test_a_repository_that_is_not_there_is_told_apart_from_a_missing_branch(
    github: FakeGithub,
) -> None:
    result = await _run(github, "Get branch", repository="acme/missing", branch="main")
    assert (result.outcome, result.error_kind) == ("fail", "not_found")
    assert result.reason == "Not found, or the token has no access: acme/missing"
    assert len(github.hits) == 1, "the branch was not asked for"


async def test_the_name_of_a_branch_is_encoded_segment_by_segment(github: FakeGithub) -> None:
    await _run(github, "Get branch", branch="fix/50%#1")
    assert github.hits[1].path == "/repos/acme/tool/branches/fix/50%25%231"


async def test_a_branch_may_come_from_an_earlier_result(github: FakeGithub) -> None:
    result = await _run(github, "Get branch", branch="${var.tip}")
    assert (result.data or {})["name"] == "work/41"


# ── List branches ───────────────────────────────────────────────────


async def test_branches_are_listed_with_their_commits_and_the_default_marked(
    github: FakeGithub,
) -> None:
    result = await _run(github, "List branches")
    assert result.outcome == "pass", result.reason
    assert result.data is not None and sorted(result.data) == ["count", "items", "truncated"]
    assert result.data["items"] == [
        {"name": "integration/export", "sha": MAIN_SHA, "protected": False, "is_default": False},
        {"name": "main", "sha": MAIN_SHA, "protected": False, "is_default": True},
        {"name": "old", "sha": OLD_SHA, "protected": False, "is_default": False},
        {"name": "work/41", "sha": AHEAD_SHA, "protected": False, "is_default": False},
        {"name": "work/52", "sha": SIDE_SHA, "protected": False, "is_default": False},
    ]
    assert (result.data["count"], result.data["truncated"]) == (5, False)
    assert json.loads(result.output) == result.data["items"]
    assert _sent(github) == [
        ("GET", "/repos/acme/tool"),
        ("GET", "/repos/acme/tool/branches?per_page=30"),
    ]


async def test_a_list_of_branches_is_one_page_the_size_of_limit(github: FakeGithub) -> None:
    """The convention of the node's lists: **Limit** (1 to 100, 30 by default) is ``per_page``, one page and no more."""
    result = await _run(github, "List branches", limit=2)
    assert result.data is not None
    assert [i["name"] for i in result.data["items"]] == ["integration/export", "main"]
    assert result.data["count"] == 2
    assert github.hits[-1].query == {"per_page": "2"}
    assert [h.query.get("page") for h in github.hits] == [None, None], "no second page is read"


async def test_the_operators_list_marks_the_items_of_a_list_too(github: FakeGithub) -> None:
    result = await _run(github, "List branches", protected=("old",))
    assert result.data is not None
    assert {i["name"]: i["protected"] for i in result.data["items"]} == {
        "integration/export": False,
        "main": False,
        "old": True,
        "work/41": False,
        "work/52": False,
    }


@pytest.mark.parametrize("operation", ["Get branch", "List branches"])
async def test_an_answer_that_does_not_say_the_default_branch_fails_instead_of_guessing(
    github: FakeGithub, operation: str
) -> None:
    """``is_default`` is a fact the node reads from the repository: when GitHub does not say, no branch is marked false by default."""
    github.default_branch = ""
    result = await _run(github, operation, **READ_CONFIGS[operation])
    assert (result.outcome, result.error_kind) == ("fail", "unavailable")
    assert result.reason == "GitHub did not say which branch is the default one"
    assert len(github.hits) == 1, "only the repository was read"


# ── Compare branches ────────────────────────────────────────────────

#: The four ways two commits can stand to each other, as ``(target, new tip, status, ahead_by, behind_by, merge base, the files)``: the target is the
#: base of the comparison and the new tip its head.
COMPARISONS = [
    pytest.param(
        "integration/export",
        "work/41",
        "ahead",
        1,
        0,
        MAIN_SHA,
        ["docs/guide.md", "src/new.py"],
        id="ahead",
    ),
    pytest.param("integration/export", "main", "identical", 0, 0, MAIN_SHA, [], id="identical"),
    pytest.param("work/41", "integration/export", "behind", 0, 1, MAIN_SHA, [], id="behind"),
    pytest.param(
        "integration/export",
        "work/52",
        "diverged",
        1,
        1,
        OLD_SHA,
        ["src/side.py"],
        id="diverged",
    ),
]


@pytest.mark.parametrize(
    ("base", "head", "status", "ahead", "behind", "merge_base", "files"), COMPARISONS
)
async def test_two_branches_are_compared_how_far_ahead_and_behind(
    github: FakeGithub,
    base: str,
    head: str,
    status: str,
    ahead: int,
    behind: int,
    merge_base: str,
    files: list[str],
) -> None:
    result = await _run(github, "Compare branches", base=base, head=head)
    assert result.outcome == "pass", result.reason
    assert result.data is not None
    assert sorted(result.data) == [
        "ahead_by",
        "behind_by",
        "files",
        "merge_base",
        "status",
        "truncated",
    ]
    assert (result.data["status"], result.data["ahead_by"], result.data["behind_by"]) == (
        status,
        ahead,
        behind,
    )
    assert result.data["merge_base"] == merge_base
    assert [f["filename"] for f in result.data["files"]] == files
    assert result.data["truncated"] is False
    assert json.loads(result.output) == result.data
    # one request, the address GitHub documents, no paging parameter (a paged call lists the files on the first page only)
    assert _sent(github) == [("GET", f"/repos/acme/tool/compare/{base}...{head}")]


@pytest.mark.parametrize(
    ("target", "tip", "status"),
    [
        ("integration/export", "work/41", "ahead"),
        ("integration/export", "main", "identical"),
        ("work/41", "integration/export", "behind"),
        ("integration/export", "work/52", "diverged"),
    ],
)
async def test_the_status_of_a_comparison_says_whether_update_branch_would_be_a_fast_forward(
    github: FakeGithub, target: str, tip: str, status: str
) -> None:
    """Compare the target (base) with the new tip (head): ``ahead`` and ``identical`` are the cases in which *Update branch* moves the target; ``behind`` and
    ``diverged`` are the ones GitHub refuses as no fast-forward. This is what the page tells a user to read before he moves a branch."""
    seen = await _run(github, "Compare branches", base=target, head=tip)
    assert (seen.data or {})["status"] == status
    moved = await _run(github, "Update branch", branch=target, commit=tip, allow_branches=True)
    if status in ("ahead", "identical"):
        assert moved.outcome == "pass", moved.reason
    else:
        assert (moved.outcome, moved.error_kind) == ("fail", "refused")
        assert "not a fast-forward" in (moved.reason or "")


async def test_a_branch_and_a_commit_are_compared_and_the_files_are_those_of_the_head_side(
    github: FakeGithub,
) -> None:
    result = await _run(github, "Compare branches", base=OLD_SHA, head="work/41")
    assert result.data is not None
    assert (result.data["status"], result.data["ahead_by"], result.data["behind_by"]) == (
        "ahead",
        2,
        0,
    )
    assert result.data["merge_base"] == OLD_SHA
    assert [f["filename"] for f in result.data["files"]] == [
        "src/main.py",
        "docs/guide.md",
        "src/new.py",
    ]
    assert github.hits[0].path == f"/repos/acme/tool/compare/{OLD_SHA}...work/41"


async def test_a_changed_file_is_kept_as_its_useful_facts_without_the_patch(
    github: FakeGithub,
) -> None:
    """The list of the changed files of a comparison names each file and says what happened to it; the text of the patch (the node's *Get pull
    request diff* has it) is left out so that 300 files do not fill what a run keeps whole."""
    result = await _run(github, "Compare branches", base="integration/export", head="work/41")
    assert result.data is not None
    assert result.data["files"][0] == {
        "filename": "docs/guide.md",
        "status": "modified",
        "additions": 3,
        "deletions": 1,
        "changes": 4,
    }
    assert "patch" not in json.dumps(result.data) and "https://" not in json.dumps(result.data)


async def test_the_names_of_a_comparison_are_encoded_and_may_come_from_earlier_results(
    github: FakeGithub,
) -> None:
    result = await _run(github, "Compare branches", base="${var.target}", head="${var.tip}")
    assert (result.data or {})["status"] == "ahead"
    assert github.hits[0].path == "/repos/acme/tool/compare/integration/export...work/41"
    await _run(github, "Compare branches", base="fix/50%#1", head="work/41")
    assert github.hits[1].path == "/repos/acme/tool/compare/fix/50%25%231...work/41"


async def test_a_branch_that_is_not_there_cannot_be_compared_and_the_node_says_which_were_asked(
    github: FakeGithub,
) -> None:
    result = await _run(github, "Compare branches", base="integration/export", head="nope")
    assert (result.outcome, result.error_kind) == ("fail", "not_found")
    assert (
        result.reason
        == "Not found, or the token has no access: 'integration/export' or 'nope' in acme/tool"
    )


async def test_more_changed_files_than_a_run_keeps_whole_are_cut_and_the_node_says_so(
    github: FakeGithub,
) -> None:
    """GitHub lists at most 300 files; each is kept whole, and when they are more than a run keeps whole (the size of a value, ADR-178) the last ones
    are left out, ``truncated`` is true and the note says how many (the convention of the node's lists). The counts of the commits stay."""
    github.commit_files[AHEAD_SHA] = [
        changed_file(f"src/{n:03d}_" + "x" * 4000 + ".py", "added", 1, 0) for n in range(400)
    ]
    result = await _run(
        github,
        "Compare branches",
        base="integration/export",
        head="work/41",
        limit_bytes=8 * 1024 * 1024,
    )
    assert result.outcome == "pass" and result.data is not None
    kept = len(result.data["files"])
    assert result.data["truncated"] is True and 200 < kept < COMPARE_FILES_LIMIT
    assert [f["filename"][:8] for f in result.data["files"][:2]] == ["src/000_", "src/001_"]
    assert (result.data["ahead_by"], result.data["status"]) == (1, "ahead")
    assert result.reason is not None and f"{300 - kept} of 300 files are left out" in result.reason


# ── no switch, nothing but reads, no token in an answer ─────────────

READ_CONFIGS: dict[str, dict[str, Any]] = {
    "Get branch": {"branch": "work/41"},
    "List branches": {"limit": 10},
    "Compare branches": {"base": "integration/export", "head": "work/41"},
}


def test_the_three_reads_are_the_branch_reads_and_none_of_them_writes() -> None:
    assert tuple(READ_CONFIGS) == BRANCH_READS
    assert not set(BRANCH_READS) & set(WRITE_SWITCHES), "a read needs no switch"


@pytest.mark.parametrize("operation", BRANCH_READS)
async def test_a_read_of_the_branches_works_with_every_switch_off(
    github: FakeGithub, operation: str
) -> None:
    for switches in ({}, {key: False for key, _ in WRITE_SWITCHES.values()}):
        result = await _run(github, operation, **READ_CONFIGS[operation], **switches)
        assert result.outcome == "pass", (switches, result.reason)
    assert github.hits and {h.method for h in github.hits} == {"GET"}


@pytest.mark.parametrize("operation", BRANCH_READS)
async def test_a_read_sends_only_gets_to_the_documented_addresses_whatever_is_set(
    github: FakeGithub, operation: str
) -> None:
    """Every switch on and every setting filled in, also a commit, a title and ``force``: the read still sends only what the table says, and no
    ``/git/`` address, no ``/merge``, no protection or rename address of a branch."""
    everything: dict[str, Any] = {
        "branch": "work/41",
        "commit": "main",
        "base": "integration/export",
        "head": "work/41",
        "title": "T",
        "body": "B",
        "force": True,
        **{key: True for key, _ in WRITE_SWITCHES.values()},
    }
    result = await _run(github, operation, **everything)
    assert result.outcome == "pass", result.reason
    for hit in github.hits:
        assert hit.method == "GET" and not hit.body, (hit.method, hit.path)
        assert any(shape.fullmatch(hit.path) for shape in READ_ADDRESSES), hit.path
        assert "/git/" not in hit.path and "/merge" not in hit.path
        for word in ("/protection", "/rename", "/sync", "/merge-upstream"):
            assert word not in hit.path, hit.path


async def test_no_read_of_the_branches_leaves_the_token_in_a_result_or_a_reason(
    github: FakeGithub,
) -> None:
    seen = [await _run(github, operation, **config) for operation, config in READ_CONFIGS.items()]
    seen.append(await _run(github, "Get branch", branch="nope"))
    seen.append(await _run(github, "Compare branches", base="nope", head="main"))
    seen.append(await _run(github, "List branches", repository="acme/limited"))
    assert [r.outcome for r in seen] == ["pass", "pass", "pass", "fail", "fail", "fail"]
    assert TOKEN not in json.dumps([(r.reason, r.output, r.data) for r in seen])
    assert {h.headers.get("Authorization") for h in github.hits} == {f"Bearer {TOKEN}"}


# ── values that are not sent ─────────────────────────────────────────

BAD_NAMES = [
    ("my branch", "The branch 'my branch' is not a usable git name"),
    ("a..b", "The branch 'a..b' is not a usable git name"),
    ("trail/", "The branch 'trail/' is not a usable git name"),
    ("name.lock", "The branch 'name.lock' is not a usable git name"),
    ("a:b", "The branch 'a:b' is not a usable git name"),
    ("refs/heads/work", "A branch is written without refs/heads/: 'refs/heads/work'"),
    ("${var.bad}", "The branch 'work/41?x=1' is not a usable git name"),
]


@pytest.mark.parametrize(("name", "message"), [("", "The branch is not set"), *BAD_NAMES])
async def test_a_branch_to_read_that_git_does_not_allow_is_not_sent(
    github: FakeGithub, name: str, message: str
) -> None:
    result = await _run(github, "Get branch", branch=name)
    assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
    assert message in (result.reason or "")
    assert github.hits == [], "not even the read of the repository"


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({"base": "", "head": "work/41"}, "The base is not set"),
        ({"base": "main", "head": ""}, "The head is not set"),
        (
            {"base": "my branch", "head": "main"},
            "The base 'my branch' is neither a full sha nor a usable branch name",
        ),
        (
            {"base": "main", "head": "a..b"},
            "The head 'a..b' is neither a full sha nor a usable branch name",
        ),
        # a branch of a fork (owner:branch) is a comparison across repositories: not offered
        (
            {"base": "main", "head": "octo:feature"},
            "The head 'octo:feature' is neither a full sha nor a usable branch name",
        ),
        (
            {"base": "refs/heads/main", "head": "main"},
            "A branch is written without refs/heads/: 'refs/heads/main'",
        ),
        (
            {"base": "main", "head": "${var.bad}"},
            "The head 'work/41?x=1' is neither a full sha nor a usable branch name",
        ),
    ],
)
async def test_values_of_a_comparison_that_name_no_branch_or_commit_are_not_sent(
    github: FakeGithub, config: dict[str, Any], message: str
) -> None:
    result = await _run(github, "Compare branches", **config)
    assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
    assert message in (result.reason or "")
    assert github.hits == []


@pytest.mark.parametrize("operation", BRANCH_READS)
async def test_a_read_without_a_repository_or_with_a_wrong_one_is_not_sent(
    github: FakeGithub, operation: str
) -> None:
    for repository, message in (
        ("", "The repository is not set"),
        ("acme", "A repository is written owner/name"),
        ("acme/../x", "A repository is written owner/name"),
    ):
        result = await _run(github, operation, repository=repository, **READ_CONFIGS[operation])
        assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
        assert message in (result.reason or "")
    assert github.hits == []


async def test_a_reference_that_cannot_be_resolved_names_itself_and_sends_nothing(
    github: FakeGithub,
) -> None:
    result = await _run(github, "Compare branches", base="main", head="${var.nothing}")
    assert result.outcome == "fail" and "${var.nothing}" in (result.reason or "")
    assert github.hits == []


# ── what the editor offers for them ──────────────────────────────────


def test_the_editor_draws_for_each_read_the_settings_it_uses_and_no_switch() -> None:
    settings = {s.key: s for s in NODE_TYPES[NodeKind.GITHUB].settings}

    def drawn(key: str) -> list[str]:
        return [o for o in settings[key].shown_when["values"] if o in BRANCH_READS]  # type: ignore[index]

    assert drawn("repository") == list(BRANCH_READS)
    assert drawn("branch") == ["Get branch"]
    assert drawn("limit") == ["List branches"]
    assert drawn("base") == drawn("head") == ["Compare branches"]
    assert drawn("commit") == [], "a read starts nothing at a commit"
    assert drawn("allow_branches") == [], "a read has no switch"
    by = settings["operation"].options_by
    assert by is not None
    assert by["map"]["Branch"] == [*BRANCH_READS, "Create branch", "Update branch", "Delete branch"]
    assert "branch" in NODE_TYPES[NodeKind.GITHUB].reference_keys
    assert {"base", "head"} <= set(NODE_TYPES[NodeKind.GITHUB].reference_keys)
