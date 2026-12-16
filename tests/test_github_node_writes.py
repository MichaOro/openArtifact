"""The GitHub node beyond ADR-041 (card #159, ADR-104): the further reads, and the writes, each group behind its own
switch, against a fake GitHub. Nothing merges or closes a pull request; a branch is created, moved forward or deleted only
by the resource Branch behind its own switch, never forced, never the default branch or a protected name (ADR-104, update
of 2026-12-13)."""

from __future__ import annotations

import base64
import inspect
import json
from typing import Any

import httpx
import pytest

from openartifact.engine import github_runner
from openartifact.engine.context import NodeIndex, RunContext, RunView
from openartifact.engine.dry_run import would_have
from openartifact.engine.github_runner import WRITE_SWITCHES, run_github
from openartifact.engine.results import NodeResult
from openartifact.graph.node_types import NODE_TYPES, SettingError
from openartifact.models.enums import NodeKind
from tests.github_support import (
    AHEAD_SHA,
    LICENSE_TEXT,
    MAIN_SHA,
    OLD_SHA,
    README,
    ROOT_SHA,
    SIDE_SHA,
    TOKEN,
    FakeGithub,
    github,
    sha_of,
)

__all__ = ["github"]  # a fixture, used by name


def _view() -> RunView:
    """A run in which an earlier node *Draft* returned a title and a text, as a model or a script would."""
    context = RunContext()
    context.set_vars({"branch": "feature"})
    draft = NodeResult(
        "pass", output="ignored", data={"title": 'Fix "login"', "text": "Line 1\nLine 2"}
    )
    context.record({"name": "Draft", "kind": "code"}, draft, "pass")
    graph = {"name": "A", "nodes": [{"id": "Draft", "kind": "code", "name": "Draft"}]}
    return RunView(context, NodeIndex.of_graphs([graph]))


#: Every switch on: what the operation itself does, not whether it is allowed.
ALL_ON = {key: True for key, _ in WRITE_SWITCHES.values()}


async def _run(github: FakeGithub, operation: str, **config: Any) -> NodeResult:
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
        response_limit_bytes=1024 * 1024,
        protected_branches=protected,
    )


def _sent(github: FakeGithub) -> list[tuple[str, str, Any]]:
    return [(h.method, h.route, h.json() if h.body else None) for h in github.hits]


# ── stage 1: the further reads ───────────────────────────────────────


async def test_an_id_as_long_as_githubs_real_ones_is_taken(github: FakeGithub) -> None:
    """A real review ID has 10 digits (6098590816, the first live run on 2026-11-28 refused it); IDs are 64-bit."""
    await _run(github, "Get review", number="9", review_id="6098590816")
    await _run(github, "Get release", release_id="9223372036854775807")
    assert [h.route for h in github.hits] == [
        "/repos/acme/tool/pulls/9/reviews/6098590816",
        "/repos/acme/tool/releases/9223372036854775807",
    ]


async def test_the_license_is_its_text_with_its_facts(github: FakeGithub) -> None:
    result = await _run(github, "Get license")
    assert github.hits[0].route == "/repos/acme/tool/license"
    assert result.outcome == "pass" and result.output == LICENSE_TEXT
    assert result.data == {
        "name": "Apache License 2.0",
        "spdx_id": "Apache-2.0",
        "path": "LICENSE",
        "html_url": "https://github.example/acme/tool/blob/main/LICENSE",
        "content": LICENSE_TEXT,
        "truncated": False,
    }


async def test_the_community_profile_names_the_files_that_are_there(github: FakeGithub) -> None:
    result = await _run(github, "Get profile")
    assert github.hits[0].route == "/repos/acme/tool/community/profile"
    assert result.data == {
        "health_percentage": 71,
        "description": "A tool",
        "documentation": None,
        "files": ["license", "readme"],  # contributing and code of conduct are missing
        "updated_at": "2026-11-05T00:00:00Z",
    }
    assert json.loads(result.output) == result.data


async def test_the_traffic_lists_are_lists(github: FakeGithub) -> None:
    paths = await _run(github, "List popular paths")
    referrers = await _run(github, "List referrers")
    assert [h.route for h in github.hits] == [
        "/repos/acme/tool/traffic/popular/paths",
        "/repos/acme/tool/traffic/popular/referrers",
    ]
    assert paths.data is not None and paths.data["items"] == [
        {"path": "/acme/tool", "title": "acme/tool", "count": 30, "uniques": 9}
    ]
    assert referrers.data is not None and referrers.data["items"] == [
        {"referrer": "Google", "count": 4, "uniques": 3}
    ]


@pytest.mark.parametrize(
    ("operation", "account", "route", "query"),
    [
        ("List organization repositories", "acme", "/orgs/acme/repos", {"per_page": "1"}),
        (
            "List user repositories",
            "octo",
            "/users/octo/repos",
            {"per_page": "1", "sort": "updated"},
        ),
    ],
)
async def test_the_repositories_of_an_account_need_no_repository(
    github: FakeGithub, operation: str, account: str, route: str, query: dict[str, str]
) -> None:
    result = await _run(github, operation, repository="", account=account, limit=1)
    assert result.outcome == "pass", result.reason
    (hit,) = github.hits
    assert (hit.route, hit.query) == (route, query)
    assert result.data is not None
    assert [r["full_name"] for r in result.data["items"]] == ["acme/tool"]
    assert result.data["items"][0]["stars"] == 99  # the same facts as Get repository


@pytest.mark.parametrize(
    ("account", "message"),
    [
        ("", "The organization or user is not set"),
        ("acme/tool", "GitHub name"),
        ("../repos", "GitHub name"),
        ("-acme", "GitHub name"),
    ],
)
async def test_an_account_that_would_change_the_address_is_refused(
    github: FakeGithub, account: str, message: str
) -> None:
    result = await _run(github, "List organization repositories", account=account)
    assert result.outcome == "fail" and message in (result.reason or "")
    assert github.hits == []


async def test_releases_are_listed_and_read_by_id_or_as_the_latest(github: FakeGithub) -> None:
    listed = await _run(github, "List releases", limit=1)
    assert listed.data is not None and [r["id"] for r in listed.data["items"]] == [5]
    one = await _run(github, "Get release", release_id="5")
    latest = await _run(github, "Get release", release_id="latest")
    assert [h.route for h in github.hits[1:]] == [
        "/repos/acme/tool/releases/5",
        "/repos/acme/tool/releases/latest",
    ]
    assert (
        one.data
        == latest.data
        == {
            "id": 5,
            "tag": "v1.5.0",
            "name": "Release 5",
            "draft": False,
            "prerelease": False,
            "author": "octo",
            "target": "main",
            "created_at": "2026-11-06T10:00:00Z",
            "published_at": "2026-11-06T11:00:00Z",
            "html_url": "https://github.example/acme/tool/releases/tag/v1.5.0",
            "body": "Notes of 5",
        }
    )


async def test_reviews_are_listed_and_read(github: FakeGithub) -> None:
    listed = await _run(github, "List reviews", number="9")
    one = await _run(github, "Get review", number="9", review_id="77")
    assert [h.route for h in github.hits] == [
        "/repos/acme/tool/pulls/9/reviews",
        "/repos/acme/tool/pulls/9/reviews/77",
    ]
    assert listed.data is not None
    assert [(r["id"], r["state"]) for r in listed.data["items"]] == [
        (77, "COMMENTED"),
        (78, "APPROVED"),
    ]
    assert one.data == {
        "id": 77,
        "author": "octo",
        "state": "COMMENTED",
        "body": "Review 77",
        "commit_id": "abc123",
        "submitted_at": "2026-11-07T10:00:00Z",
        "html_url": "https://github.example/acme/tool/pull/9#pullrequestreview-77",
    }


@pytest.mark.parametrize(
    ("operation", "config", "message"),
    [
        ("Get release", {"release_id": ""}, "The release ID is not set"),
        ("Get release", {"release_id": "5/../../x"}, "whole number"),
        ("Get review", {"number": "9", "review_id": "77?x"}, "whole number"),
        ("Get review", {"number": "9", "review_id": "1" * 20}, "whole number"),
        ("List reviews", {"number": ""}, "The number is not set"),
    ],
)
async def test_an_id_that_would_change_the_address_is_refused(
    github: FakeGithub, operation: str, config: dict[str, Any], message: str
) -> None:
    result = await _run(github, operation, **config)
    assert result.outcome == "fail" and message in (result.reason or "")
    assert github.hits == []


# ── the switches ─────────────────────────────────────────────────────

#: For each write, a config that would be sent if its switch were on.
WRITE_CONFIGS: dict[str, dict[str, Any]] = {
    "Create comment": {"number": "7", "comment": "Hi"},
    "Create issue": {"title": "T"},
    "Edit issue": {"number": "7", "title": "T"},
    "Lock issue": {"number": "7"},
    "Create pull request": {"title": "T", "head": "feature", "base": "main"},
    "Update pull request": {"number": "9", "title": "T"},
    "Create review": {"number": "9", "body": "Looks fine"},
    "Update review": {"number": "9", "review_id": "77", "body": "Edited"},
    "Create file": {"path": "new.md", "file_content": "x", "commit_message": "Add"},
    "Edit file": {"path": "docs/README.md", "file_content": "x", "commit_message": "Edit"},
    "Delete file": {"path": "docs/README.md", "commit_message": "Remove"},
    "Create release": {"tag": "v2.0.0"},
    "Update release": {"release_id": "5", "release_name": "Two"},
    "Delete release": {"release_id": "5"},
    "Invite user": {"account": "newbie"},
    "Create branch": {"branch": "work/60", "commit": "main"},
    "Update branch": {"branch": "integration/export", "commit": "work/41"},
    "Delete branch": {"branch": "old"},
}


def test_every_write_the_node_offers_has_a_switch_and_a_case_here() -> None:
    settings = {s.key: s for s in NODE_TYPES[NodeKind.GITHUB].settings}
    options = list(settings["operation"].options or [])
    reading = (NODE_TYPES[NodeKind.GITHUB].effect or {})["reading"]
    assert not settings["operation"].disabled_options, "nothing is greyed: every operation is built"
    offered_writes = {o for o in options if o not in reading}
    assert offered_writes == set(WRITE_SWITCHES) == set(WRITE_CONFIGS)
    for key, _ in WRITE_SWITCHES.values():
        assert settings[key].type == "switch" and settings[key].default is False, key


@pytest.mark.parametrize("operation", sorted(WRITE_SWITCHES))
async def test_a_write_with_its_switch_off_sends_nothing_and_says_which_switch(
    github: FakeGithub, operation: str
) -> None:
    key, label = WRITE_SWITCHES[operation]
    # every OTHER switch on: only the switch of the operation's own group counts
    others = {k: True for k, _ in WRITE_SWITCHES.values() if k != key}
    result = await _run(github, operation, **WRITE_CONFIGS[operation], **others)
    assert result.outcome == "fail"
    assert result.reason == f"{operation} is off: turn on '{label}' on the node"
    assert github.hits == []  # not even the read before a file write
    on = await _run(github, operation, **WRITE_CONFIGS[operation], **{key: True})
    assert on.outcome == "pass", on.reason


# ── stage 2: issues, pull requests, reviews ──────────────────────────


async def test_an_issue_is_created_with_its_labels_and_its_number_and_address_come_back(
    github: FakeGithub,
) -> None:
    result = await _run(
        github,
        "Create issue",
        title="${node.Draft.data.title}",
        body="${node.Draft.data.text}",
        labels="bug\n\n  docs \n",
        allow_issues=True,
    )
    assert _sent(github) == [
        (
            "POST",
            "/repos/acme/tool/issues",
            {"title": 'Fix "login"', "body": "Line 1\nLine 2", "labels": ["bug", "docs"]},
        )
    ]
    assert result.data is not None
    assert (result.data["number"], result.data["state"], result.data["labels"]) == (
        12,
        "open",
        ["bug", "docs"],
    )
    assert result.data["url"] == result.output == "https://github.example/acme/tool/issues/12"


async def test_editing_an_issue_sends_only_what_is_set_and_never_a_state(
    github: FakeGithub,
) -> None:
    # the State setting of the lists is still in the config: it must not reach an edit (an issue number may be a PR)
    result = await _run(
        github, "Edit issue", number="7", body="New text", state="closed", allow_issues=True
    )
    assert _sent(github) == [("PATCH", "/repos/acme/tool/issues/7", {"body": "New text"})]
    assert result.data is not None and result.data["body"] == "New text"
    nothing = await _run(github, "Edit issue", number="7", title="  ", allow_issues=True)
    assert nothing.reason == "Edit issue changes nothing: set a title, a text or labels"
    assert len(github.hits) == 1


async def test_an_issue_is_locked_with_a_reason(github: FakeGithub) -> None:
    result = await _run(
        github, "Lock issue", number="7", lock_reason="too heated", allow_issues=True
    )
    assert _sent(github) == [
        ("PUT", "/repos/acme/tool/issues/7/lock", {"lock_reason": "too heated"})
    ]
    assert result.data == {"number": 7, "locked": True, "lock_reason": "too heated"}
    wrong = await _run(github, "Lock issue", number="7", lock_reason="bored", allow_issues=True)
    assert wrong.outcome == "fail" and "lock reason" in (wrong.reason or "")


async def test_a_pull_request_is_created_from_the_result_of_an_earlier_node(
    github: FakeGithub,
) -> None:
    result = await _run(
        github,
        "Create pull request",
        title="${node.Draft.data.title}",
        body="${node.Draft.data.text}",
        head="${var.branch}",
        base="main",
        draft=True,
        allow_pull_requests=True,
    )
    assert result.outcome == "pass", result.reason
    assert _sent(github) == [
        (
            "POST",
            "/repos/acme/tool/pulls",
            {
                "title": 'Fix "login"',
                "body": "Line 1\nLine 2",
                "head": "feature",
                "base": "main",
                "draft": True,
            },
        )
    ]
    assert result.data is not None
    assert (result.data["number"], result.data["state"], result.data["draft"]) == (21, "open", True)
    assert result.data["url"] == result.output == "https://github.example/acme/tool/pull/21"


async def test_a_fork_head_is_written_owner_colon_branch(github: FakeGithub) -> None:
    await _run(
        github,
        "Create pull request",
        title="T",
        head="someone:feature",
        base="main",
        allow_pull_requests=True,
    )
    assert github.hits[0].json()["head"] == "someone:feature"


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({"head": "", "base": "main"}, "needs a head branch and a base branch"),
        ({"head": "feature", "base": ""}, "needs a head branch and a base branch"),
        ({"head": "my branch", "base": "main"}, "not a usable git name"),
        ({"head": "a..b", "base": "main"}, "not a usable git name"),
        ({"head": "feature", "base": "main", "title": ""}, "The title is empty"),
        ({"head": "feature", "base": "main", "title": "x" * 257}, "The title is too long"),
    ],
)
async def test_a_pull_request_with_unusable_values_is_not_sent(
    github: FakeGithub, config: dict[str, Any], message: str
) -> None:
    result = await _run(
        github, "Create pull request", **{"title": "T", **config}, allow_pull_requests=True
    )
    assert result.outcome == "fail" and message in (result.reason or "")
    assert github.hits == []


async def test_a_refusal_of_github_names_its_reason(github: FakeGithub) -> None:
    result = await _run(
        github,
        "Create pull request",
        title="T",
        head="nothing-new",
        base="main",
        allow_pull_requests=True,
    )
    assert result.reason == (
        "GitHub answered HTTP 422: Validation Failed (No commits between main and nothing-new)"
    )


async def test_updating_a_pull_request_sends_title_text_and_base_only(github: FakeGithub) -> None:
    result = await _run(
        github,
        "Update pull request",
        number="9",
        title="New title",
        base="develop",
        state="closed",  # the setting of the lists: never sent
        draft=True,
        allow_pull_requests=True,
    )
    assert _sent(github) == [
        ("PATCH", "/repos/acme/tool/pulls/9", {"title": "New title", "base": "develop"})
    ]
    assert result.data is not None
    assert (result.data["title"], result.data["base"], result.data["state"]) == (
        "New title",
        "develop",
        "open",
    )
    nothing = await _run(github, "Update pull request", number="9", allow_pull_requests=True)
    assert nothing.reason == "Update pull request changes nothing: set a title, a text or a base"


@pytest.mark.parametrize(
    ("event", "body", "sent", "state"),
    [
        ("Comment", "Looks fine", {"event": "COMMENT", "body": "Looks fine"}, "COMMENTED"),
        ("Approve", "", {"event": "APPROVE"}, "APPROVED"),
        (
            "Request changes",
            "Please split",
            {"event": "REQUEST_CHANGES", "body": "Please split"},
            "CHANGES_REQUESTED",
        ),
    ],
)
async def test_a_review_is_created_with_its_event(
    github: FakeGithub, event: str, body: str, sent: dict[str, str], state: str
) -> None:
    result = await _run(
        github, "Create review", number="9", review_event=event, body=body, allow_reviews=True
    )
    assert _sent(github) == [("POST", "/repos/acme/tool/pulls/9/reviews", sent)]
    assert result.data is not None
    assert (result.data["id"], result.data["number"], result.data["state"]) == (80, 9, state)
    assert result.output == result.data["url"]


async def test_a_comment_review_needs_a_text_and_an_update_changes_the_text(
    github: FakeGithub,
) -> None:
    empty = await _run(github, "Create review", number="9", body=" ", allow_reviews=True)
    assert empty.reason == "The text is empty" and github.hits == []
    updated = await _run(
        github, "Update review", number="9", review_id="77", body="Edited", allow_reviews=True
    )
    assert _sent(github) == [("PUT", "/repos/acme/tool/pulls/9/reviews/77", {"body": "Edited"})]
    assert updated.data is not None and updated.data["body"] == "Edited"


# ── nothing merges or closes, nothing forces: the resource Branch (ADR-104, update of 2026-12-13) ──

BRANCH_WRITES = ("Create branch", "Update branch", "Delete branch")
#: Every address of the git database the node may call: the shapes, with ``*`` for the name of a branch.
GIT_ADDRESSES = {
    ("GET", "/repos/acme/tool/git/ref/heads/*"),
    ("POST", "/repos/acme/tool/git/refs"),
    ("PATCH", "/repos/acme/tool/git/refs/heads/*"),
    ("DELETE", "/repos/acme/tool/git/refs/heads/*"),
}


def _shape(hit: Any) -> tuple[str, str]:
    for prefix in ("/git/ref/heads/", "/git/refs/heads/"):
        if prefix in hit.route:
            return hit.method, hit.route.split(prefix)[0] + prefix + "*"
    return hit.method, hit.route


async def test_no_operation_merges_or_closes_and_none_forces(github: FakeGithub) -> None:
    """Every operation the node offers, with every switch on and every setting filled in (also a closed state): no request goes to a
    merge, none sends a state or a merge method, none sends force, and the only git addresses are the reference ones of the table.
    Replaces ``test_no_operation_merges_closes_or_deletes_a_branch`` (ADR-104, update of 2026-12-13): the branch operations are allowed
    now, the merge and the closing are not. Since ADR-183 increment 5 (sections 2.4 and 6.4, row 5 of section 12) the node also reads
    ``/branches``, ``/branches/NAME`` and ``/compare/BASE...HEAD``: the former pin that the code has no address ``/branches/`` is replaced by
    the narrower one that those are only ever read (GET) and that the code has no address of a merge, a rename, a protection or a sync."""
    settings = {s.key: s for s in NODE_TYPES[NodeKind.GITHUB].settings}
    everything = {
        "number": "9",
        "account": "acme",
        "review_id": "77",
        "release_id": "5",
        "path": "docs/README.md",
        "title": "T",
        "body": "B",
        "head": "feature",
        "base": "main",
        "tag": "v2",
        "release_name": "R",
        "comment": "C",
        "file_content": "F",
        "commit_message": "M",
        "state": "closed",
        "branch": "old",
        "commit": "work/41",
        "force": True,  # no setting of the node: it must not reach the wire
        **ALL_ON,
    }
    for operation in settings["operation"].options or []:
        await _run(github, operation, **everything)
    assert len(github.hits) >= 38
    for hit in github.hits:
        assert "/merge" not in hit.route, hit.route
        if "/git/" in hit.route:
            assert _shape(hit) in GIT_ADDRESSES, (hit.method, hit.route)
        if "/branches" in hit.route or "/compare/" in hit.route:
            assert hit.method == "GET" and not hit.body, (hit.method, hit.route)
        if hit.body:
            assert "state" not in hit.json(), (hit.method, hit.route)
            assert "merge_method" not in hit.json(), (hit.method, hit.route)
            assert hit.json().get("force") is not True, (hit.method, hit.route)
    assert {h.method for h in github.hits if "/git/refs" in h.route} >= {"POST", "PATCH", "DELETE"}
    reads = {
        h.route.split("/")[4]
        for h in github.hits
        if "/branches" in h.route or "/compare/" in h.route
    }
    assert reads == {"branches", "compare"}, "the three reads of the resource Branch were asked for"
    # the code has no address of a merge, of a branch's rename, protection or sync, and no way to say force
    source = inspect.getsource(github_runner)
    for address in ("/merge", "/rename", "/protection", "/sync", "/git/trees", "/git/commits"):
        assert address not in source, address
    assert '"force": True' not in source and "force=True" not in source
    assert "force" not in settings and "merge" not in " ".join(settings["operation"].options or [])


async def test_a_branch_is_moved_with_force_false_always(github: FakeGithub) -> None:
    result = await _run(
        github,
        "Update branch",
        branch="integration/export",
        commit=AHEAD_SHA,
        force=True,  # not a setting; whatever a stored config holds, the wire says false
        allow_branches=True,
    )
    assert result.outcome == "pass", result.reason
    assert [h for h in _sent(github) if h[0] == "PATCH"] == [
        (
            "PATCH",
            "/repos/acme/tool/git/refs/heads/integration/export",
            {"sha": AHEAD_SHA, "force": False},
        )
    ]


# ── Create branch ───────────────────────────────────────────────────


async def test_a_branch_is_created_at_a_commit(github: FakeGithub) -> None:
    result = await _run(
        github, "Create branch", branch="work/60", commit=AHEAD_SHA, allow_branches=True
    )
    assert result.outcome == "pass", result.reason
    assert _sent(github) == [
        ("GET", "/repos/acme/tool", None),  # the default branch is read first
        (
            "POST",
            "/repos/acme/tool/git/refs",
            {"ref": "refs/heads/work/60", "sha": AHEAD_SHA},
        ),
    ]
    assert result.data == {"name": "work/60", "sha": AHEAD_SHA, "created": True}
    assert result.output == "branch work/60 created"
    assert github.branches["work/60"] == AHEAD_SHA


async def test_a_branch_name_as_the_commit_is_read_to_its_tip_first(github: FakeGithub) -> None:
    result = await _run(
        github,
        "Create branch",
        branch="work/60",
        commit="integration/export",
        allow_branches=True,
    )
    assert result.outcome == "pass", result.reason
    assert _sent(github) == [
        ("GET", "/repos/acme/tool", None),
        ("GET", "/repos/acme/tool/git/ref/heads/integration/export", None),
        ("POST", "/repos/acme/tool/git/refs", {"ref": "refs/heads/work/60", "sha": MAIN_SHA}),
    ]
    assert result.data is not None and result.data["sha"] == MAIN_SHA


async def test_the_name_of_a_branch_is_checked_after_the_references_are_filled_in(
    github: FakeGithub,
) -> None:
    ok = await _run(
        github, "Create branch", branch="work/${var.branch}", commit="main", allow_branches=True
    )
    assert ok.data is not None and ok.data["name"] == "work/feature"
    assert github.hits[-1].json()["ref"] == "refs/heads/work/feature"
    # a value from an earlier result that would change the address is not sent
    github.hits.clear()
    refused = await _run(
        github,
        "Delete branch",
        branch="${node.Draft.data.title}",  # Fix "login": a space, a quote
        allow_branches=True,
    )
    assert refused.outcome == "fail" and "is not a usable git name" in (refused.reason or "")
    assert github.hits == []


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("", "The branch is not set"),
        ("my branch", "The branch 'my branch' is not a usable git name"),
        ("a..b", "The branch 'a..b' is not a usable git name"),
        ("a//b", "The branch 'a//b' is not a usable git name"),
        ("/lead", "The branch '/lead' is not a usable git name"),
        ("trail/", "The branch 'trail/' is not a usable git name"),
        ("name.lock", "The branch 'name.lock' is not a usable git name"),
        ("a/.hidden", "The branch 'a/.hidden' is not a usable git name"),
        ("dot.", "The branch 'dot.' is not a usable git name"),
        ("-flag", "The branch '-flag' is not a usable git name"),
        ("a:b", "The branch 'a:b' is not a usable git name"),
        ("a@{1}", "The branch 'a@{1}' is not a usable git name"),
        ("@", "The branch '@' is not a usable git name"),
        ("refs/heads/work", "A branch is written without refs/heads/: 'refs/heads/work'"),
        ("x" * 256, "is not a usable git name"),
    ],
)
@pytest.mark.parametrize("operation", BRANCH_WRITES)
async def test_a_branch_name_that_git_does_not_allow_is_not_sent(
    github: FakeGithub, operation: str, name: str, message: str
) -> None:
    result = await _run(github, operation, branch=name, commit="main", allow_branches=True)
    assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
    assert message in (result.reason or "")
    assert github.hits == [], "a malformed name is refused before anything is sent"


@pytest.mark.parametrize(
    ("commit", "message"),
    [
        ("", "The commit is not set"),
        ("a b", "The commit 'a b' is neither a full sha nor a usable branch name"),
        (
            "abc1234",
            "The commit 'abc1234' is neither a full sha nor the name of a branch of acme/tool",
        ),
    ],
)
@pytest.mark.parametrize("operation", ["Create branch", "Update branch"])
async def test_a_commit_that_is_neither_a_sha_nor_a_branch_is_refused(
    github: FakeGithub, operation: str, commit: str, message: str
) -> None:
    result = await _run(github, operation, branch="work/60", commit=commit, allow_branches=True)
    assert result.outcome == "fail" and message in (result.reason or "")
    assert not [h for h in github.hits if h.method in ("POST", "PATCH", "DELETE")]
    assert "work/60" not in github.branches


async def test_a_sha_that_the_repository_does_not_have_says_so(github: FakeGithub) -> None:
    result = await _run(
        github, "Create branch", branch="work/60", commit=sha_of(99), allow_branches=True
    )
    assert (result.outcome, result.error_kind) == ("fail", "not_found")
    assert result.reason == f"The commit '{sha_of(99)}' does not exist in acme/tool"
    assert "work/60" not in github.branches


async def test_a_branch_that_exists_is_not_made_again(github: FakeGithub) -> None:
    result = await _run(
        github, "Create branch", branch="work/41", commit=OLD_SHA, allow_branches=True
    )
    assert (result.outcome, result.error_kind) == ("fail", "refused")
    assert result.reason == "The branch 'work/41' already exists in acme/tool"
    assert github.branches["work/41"] == AHEAD_SHA, "nothing was moved"


async def test_the_default_branch_is_not_made_again_and_the_node_does_not_ask(
    github: FakeGithub,
) -> None:
    result = await _run(github, "Create branch", branch="main", commit=OLD_SHA, allow_branches=True)
    assert (result.outcome, result.error_kind) == ("fail", "refused")
    assert (
        result.reason == "The branch 'main' already exists in acme/tool: it is the default branch"
    )
    assert [h.method for h in github.hits] == ["GET"]  # only the read of the repository


# ── Update branch ───────────────────────────────────────────────────


async def test_a_branch_moves_forward_to_a_branch_name_or_a_sha(github: FakeGithub) -> None:
    moved = await _run(
        github,
        "Update branch",
        branch="integration/export",
        commit="work/41",
        allow_branches=True,
    )
    assert moved.outcome == "pass", moved.reason
    assert _sent(github) == [
        ("GET", "/repos/acme/tool", None),
        ("GET", "/repos/acme/tool/git/ref/heads/work/41", None),
        (
            "PATCH",
            "/repos/acme/tool/git/refs/heads/integration/export",
            {"sha": AHEAD_SHA, "force": False},
        ),
    ]
    assert moved.data == {"name": "integration/export", "sha": AHEAD_SHA, "updated": True}
    assert moved.output == "branch integration/export updated"
    assert github.branches["integration/export"] == AHEAD_SHA
    # to the commit it is at already: nothing to move, GitHub accepts it
    github.hits.clear()
    again = await _run(
        github, "Update branch", branch="integration/export", commit=AHEAD_SHA, allow_branches=True
    )
    assert again.outcome == "pass" and [h.method for h in github.hits] == ["GET", "PATCH"]


@pytest.mark.parametrize(
    ("commit", "why"),
    [
        ("work/52", "a branch that has diverged"),
        (SIDE_SHA, "a commit that has diverged"),
        ("old", "a branch that is behind (a rewind)"),
        (ROOT_SHA, "the first commit"),
    ],
)
async def test_a_move_that_is_no_fast_forward_is_refused_and_moves_nothing(
    github: FakeGithub, commit: str, why: str
) -> None:
    result = await _run(
        github, "Update branch", branch="integration/export", commit=commit, allow_branches=True
    )
    assert (result.outcome, result.error_kind) == ("fail", "refused"), why
    assert result.reason == (
        "The branch 'integration/export' was not moved: it is not a fast-forward "
        "(GitHub: Update is not a fast forward)"
    )
    assert github.branches["integration/export"] == MAIN_SHA, "the branch is where it was"
    patches = [h.json() for h in github.hits if h.method == "PATCH"]
    assert patches and all(p["force"] is False for p in patches)


async def test_a_branch_that_is_not_there_cannot_be_moved(github: FakeGithub) -> None:
    result = await _run(
        github, "Update branch", branch="nope", commit="work/41", allow_branches=True
    )
    assert (result.outcome, result.error_kind) == ("fail", "not_found")
    assert result.reason == "The branch 'nope' does not exist in acme/tool"
    assert "nope" not in github.branches


async def test_a_commit_that_names_no_branch_is_not_found_and_nothing_is_moved(
    github: FakeGithub,
) -> None:
    result = await _run(
        github, "Update branch", branch="integration/export", commit="nope", allow_branches=True
    )
    assert (result.outcome, result.error_kind) == ("fail", "not_found")
    assert result.reason == (
        "The commit 'nope' is neither a full sha nor the name of a branch of acme/tool"
    )
    assert not [h for h in github.hits if h.method == "PATCH"]


# ── Delete branch ───────────────────────────────────────────────────


async def test_a_branch_is_deleted(github: FakeGithub) -> None:
    result = await _run(github, "Delete branch", branch="work/52", allow_branches=True)
    assert result.outcome == "pass", result.reason
    assert _sent(github) == [
        ("GET", "/repos/acme/tool", None),
        ("DELETE", "/repos/acme/tool/git/refs/heads/work/52", None),
    ]
    assert result.data == {"name": "work/52", "deleted": True}
    assert result.output == "branch work/52 deleted"
    assert "work/52" not in github.branches and "work/41" in github.branches


@pytest.mark.parametrize("status", [422, 404])
@pytest.mark.parametrize("operation", ["Delete branch", "Update branch"])
async def test_a_branch_that_is_not_there_is_said_so_whichever_way_github_says_it(
    github: FakeGithub, operation: str, status: int
) -> None:
    """GitHub's reference names 422 for these endpoints; a 404 is taken the same way."""
    github.missing_status = status
    result = await _run(github, operation, branch="nope", commit="work/41", allow_branches=True)
    assert (result.outcome, result.error_kind) == ("fail", "not_found")
    assert result.reason == "The branch 'nope' does not exist in acme/tool"


# ── what is never moved or deleted ──────────────────────────────────


@pytest.mark.parametrize("operation", ["Update branch", "Delete branch"])
async def test_the_default_branch_is_never_moved_or_deleted(
    github: FakeGithub, operation: str
) -> None:
    result = await _run(github, operation, branch="main", commit="work/41", **ALL_ON)
    assert (result.outcome, result.error_kind) == ("fail", "refused")
    assert result.reason == (
        "The branch 'main' is the default branch of acme/tool and is never moved or deleted"
    )
    assert [h.method for h in github.hits] == ["GET"], "only the repository was read"
    assert github.branches["main"] == MAIN_SHA


@pytest.mark.parametrize("operation", ["Update branch", "Delete branch"])
async def test_the_default_branch_is_the_one_github_says_not_the_one_called_main(
    github: FakeGithub, operation: str
) -> None:
    github.default_branch = "trunk"
    github.branches["trunk"] = MAIN_SHA
    refused = await _run(github, operation, branch="trunk", commit="work/41", **ALL_ON)
    assert refused.reason == (
        "The branch 'trunk' is the default branch of acme/tool and is never moved or deleted"
    )
    assert "trunk" in github.branches
    # and a branch that is called main but is not the default one is an ordinary branch there
    github.hits.clear()
    allowed = await _run(github, operation, branch="main", commit="work/41", **ALL_ON)
    assert allowed.outcome == "pass", allowed.reason
    assert github.branches.get("main") == (AHEAD_SHA if operation == "Update branch" else None)
    assert github.branches["trunk"] == MAIN_SHA


@pytest.mark.parametrize("operation", ["Update branch", "Delete branch"])
async def test_a_protected_name_of_the_operator_is_never_moved_or_deleted(
    github: FakeGithub, operation: str
) -> None:
    github.branches["release"] = MAIN_SHA
    result = await _run(
        github,
        operation,
        protected=("staging", "release"),
        branch="release",
        commit="work/41",
        **ALL_ON,
    )
    assert (result.outcome, result.error_kind) == ("fail", "refused")
    assert result.reason == (
        "The branch 'release' is protected by the operator "
        "(OPENARTIFACT_EXTERNAL_AGENTS_PROTECTED_BRANCHES) and is never moved or deleted"
    )
    assert github.hits == [], "the list is the operator's and local: nothing was asked or sent"
    assert github.branches["release"] == MAIN_SHA
    # a name that is not on the list is an ordinary branch
    other = await _run(
        github, operation, protected=("staging",), branch="old", commit="work/41", **ALL_ON
    )
    assert other.outcome == "pass", other.reason


async def test_no_switch_and_no_setting_of_the_node_lifts_the_protection(
    github: FakeGithub,
) -> None:
    for operation in ("Update branch", "Delete branch"):
        for extra in ({}, {"force": True}, {"allow_branches": True, "ref": "main"}):
            await _run(
                github,
                operation,
                protected=("release",),
                branch="release",
                commit="old",
                **{**ALL_ON, **extra},
            )
            await _run(github, operation, branch="main", commit="old", **{**ALL_ON, **extra})
    assert not [h for h in github.hits if h.method in ("PATCH", "DELETE")]
    assert {"main", "integration/export"} <= set(github.branches)


# ── the switch, the token, GitHub's words ───────────────────────────


@pytest.mark.parametrize("operation", BRANCH_WRITES)
async def test_a_branch_write_needs_allow_branches_and_no_other_switch_will_do(
    github: FakeGithub, operation: str
) -> None:
    others = {k: True for k, _ in WRITE_SWITCHES.values() if k != "allow_branches"}
    result = await _run(github, operation, **WRITE_CONFIGS[operation], **others)
    assert (result.outcome, result.error_kind) == ("fail", "permission_denied")
    assert result.reason == f"{operation} is off: turn on 'Allow branches' on the node"
    assert github.hits == [], "not even the read of the repository"


async def test_no_branch_write_leaves_the_token_in_a_result_or_a_reason(
    github: FakeGithub,
) -> None:
    seen: list[NodeResult] = []
    for operation, config in (
        ("Create branch", {"branch": "work/41", "commit": "main"}),  # exists
        ("Update branch", {"branch": "integration/export", "commit": "work/52"}),  # no fast-forward
        ("Delete branch", {"branch": "nope"}),
        ("Delete branch", {"branch": "old"}),
    ):
        seen.append(await _run(github, operation, allow_branches=True, **config))
    assert [r.outcome for r in seen] == ["fail", "fail", "fail", "pass"]
    assert TOKEN not in json.dumps([(r.reason, r.output, r.data) for r in seen])
    assert {h.headers.get("Authorization") for h in github.hits} == {f"Bearer {TOKEN}"}


@pytest.mark.parametrize(
    ("operation", "config", "key"),
    [
        ("Create branch", {"branch": "work/41", "commit": "main"}, "exists"),
        ("Update branch", {"branch": "integration/export", "commit": "work/52"}, "no_fast_forward"),
        ("Update branch", {"branch": "nope", "commit": "work/41"}, "no_ref"),
        ("Delete branch", {"branch": "nope"}, "no_ref"),
    ],
)
async def test_when_githubs_words_differ_the_node_says_githubs_reason(
    github: FakeGithub, operation: str, config: dict[str, Any], key: str
) -> None:
    """The documentation gives the status codes, not the words: a refusal in other words is passed on as GitHub says it."""
    github.messages[key] = "Something else happened"
    result = await _run(github, operation, allow_branches=True, **config)
    assert (result.outcome, result.error_kind) == ("fail", "refused")
    assert result.reason == "GitHub answered HTTP 422: Something else happened"


async def test_a_refusal_of_the_host_such_as_a_protected_branch_is_passed_on(
    github: FakeGithub,
) -> None:
    github.messages["no_fast_forward"] = "At least 1 approving review is required"
    result = await _run(
        github,
        "Update branch",
        branch="integration/export",
        commit="work/52",
        allow_branches=True,
    )
    assert result.reason == "GitHub answered HTTP 422: At least 1 approving review is required"


# ── the fake itself answers as GitHub's reference says ──────────────


def _call(github: FakeGithub, method: str, path: str, **body: Any) -> httpx.Response:
    return httpx.request(
        method,
        f"{github.url}/repos/acme/tool{path}",
        json=body or None,
        headers={"Authorization": f"Bearer {TOKEN}"},
    )


def test_the_fake_follows_the_reference_of_the_git_refs_api(github: FakeGithub) -> None:
    """https://docs.github.com/en/rest/git/refs: create 201 or 422, update 200 or 422 (no fast-forward needs force), delete 204 or 422."""
    made = _call(github, "POST", "/git/refs", ref="refs/heads/x", sha=MAIN_SHA)
    assert made.status_code == 201 and made.json()["object"]["sha"] == MAIN_SHA
    assert _call(github, "POST", "/git/refs", ref="refs/heads/x", sha=MAIN_SHA).status_code == 422
    assert _call(github, "POST", "/git/refs", ref="heads/y", sha=MAIN_SHA).status_code == 422
    assert _call(github, "POST", "/git/refs", ref="refs/heads/z", sha=sha_of(99)).status_code == 422
    assert _call(github, "GET", "/git/ref/heads/x").json()["ref"] == "refs/heads/x"
    assert _call(github, "GET", "/git/ref/heads/nothing").status_code == 404
    # force false or left out: only a fast-forward; force true: any commit
    assert _call(github, "PATCH", "/git/refs/heads/x", sha=AHEAD_SHA).status_code == 200
    assert _call(github, "PATCH", "/git/refs/heads/x", sha=SIDE_SHA).status_code == 422
    assert _call(github, "PATCH", "/git/refs/heads/x", sha=SIDE_SHA, force=False).status_code == 422
    assert github.branches["x"] == AHEAD_SHA
    assert _call(github, "PATCH", "/git/refs/heads/x", sha=SIDE_SHA, force=True).status_code == 200
    assert _call(github, "PATCH", "/git/refs/heads/nothing", sha=MAIN_SHA).status_code == 422
    assert _call(github, "DELETE", "/git/refs/heads/x").status_code == 204
    assert _call(github, "DELETE", "/git/refs/heads/x").status_code == 422
    assert _call(github, "DELETE", "/git/refs/heads/main").status_code == 422  # the default branch
    assert "main" in github.branches


# ── stage 3: files and releases ──────────────────────────────────────


async def test_a_commit_message_of_the_standard_length_is_sent_whole(github: FakeGithub) -> None:
    """ADR-142, second pass: the message was refused above 1,020 characters (a model's summary of a change is often longer)."""
    message = "ü" * 100_000
    result = await _run(
        github,
        "Create file",
        path="notes/long.md",
        file_content="x",
        commit_message=message,
        allow_files=True,
    )
    ((_, _, sent),) = _sent(github)
    assert result.outcome == "pass" and sent["message"] == message


async def test_a_new_file_is_committed_with_its_content_and_branch(github: FakeGithub) -> None:
    result = await _run(
        github,
        "Create file",
        path="notes/new.md",
        file_content="${node.Draft.data.text}",
        commit_message="Add notes",
        ref="feature",
        allow_files=True,
    )
    ((method, route, sent),) = _sent(github)
    assert (method, route) == ("PUT", "/repos/acme/tool/contents/notes/new.md")
    assert sent == {
        "message": "Add notes",
        "branch": "feature",
        "content": base64.b64encode(b"Line 1\nLine 2").decode(),
    }
    assert result.data == {
        "path": "notes/new.md",
        "sha": "n1",
        "deleted": False,
        "commit_sha": "c0ffee",
        "commit_url": "https://github.example/acme/tool/commit/c0ffee",
        "url": "https://github.example/acme/tool/blob/main/notes/new.md",
    }


async def test_editing_a_file_reads_its_blob_on_the_branch_first(github: FakeGithub) -> None:
    result = await _run(
        github,
        "Edit file",
        path="docs/README.md",
        file_content=README + "More\n",
        commit_message="Extend",
        ref="main",
        allow_files=True,
    )
    assert result.outcome == "pass", result.reason
    first, second = github.hits
    assert (first.method, first.route, first.query) == (
        "GET",
        "/repos/acme/tool/contents/docs/README.md",
        {"ref": "main"},
    )
    assert (second.method, second.json()["sha"]) == ("PUT", "f1")  # the blob it replaces
    assert base64.b64decode(second.json()["content"]).decode() == README + "More\n"


async def test_deleting_a_file_names_its_blob(github: FakeGithub) -> None:
    result = await _run(
        github, "Delete file", path="docs/README.md", commit_message="Remove", allow_files=True
    )
    assert [(h.method, h.route) for h in github.hits] == [
        ("GET", "/repos/acme/tool/contents/docs/README.md"),
        ("DELETE", "/repos/acme/tool/contents/docs/README.md"),
    ]
    assert github.hits[1].json() == {"message": "Remove", "sha": "f1"}
    assert result.data is not None and result.data["deleted"] is True
    assert result.output == "https://github.example/acme/tool/commit/c0ffee"


async def test_a_folder_is_not_edited_or_deleted(github: FakeGithub) -> None:
    result = await _run(
        github, "Delete file", path="docs", commit_message="Remove", allow_files=True
    )
    assert result.reason == "Delete file works on a file: the path is not one"
    assert [h.method for h in github.hits] == ["GET"]  # nothing was deleted


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({"path": ""}, "The file path is not set"),
        ({"path": "docs/../../x"}, "'..'"),
        ({"commit_message": " "}, "The commit message is empty"),
        ({"file_content": "x" * 1_000_001}, "The file is too large"),
        ({"ref": "my branch"}, "not a usable git name"),
    ],
)
async def test_a_file_write_with_unusable_values_sends_nothing(
    github: FakeGithub, config: dict[str, Any], message: str
) -> None:
    base = {"path": "new.md", "file_content": "x", "commit_message": "Add", "allow_files": True}
    result = await _run(github, "Create file", **{**base, **config})
    assert result.outcome == "fail" and message in (result.reason or "")
    assert github.hits == []


async def test_a_release_is_created_named_after_its_tag_when_no_name_is_given(
    github: FakeGithub,
) -> None:
    result = await _run(
        github,
        "Create release",
        tag="v2.0.0",
        body="${node.Draft.data.text}",
        ref="main",
        prerelease=True,
        allow_releases=True,
    )
    assert _sent(github) == [
        (
            "POST",
            "/repos/acme/tool/releases",
            {
                "tag_name": "v2.0.0",
                "name": "v2.0.0",
                "body": "Line 1\nLine 2",
                "draft": False,
                "prerelease": True,
                "target_commitish": "main",
            },
        )
    ]
    assert result.data is not None
    assert (result.data["id"], result.data["tag"], result.data["prerelease"]) == (6, "v2.0.0", True)
    assert result.output == result.data["url"]


async def test_a_release_is_updated_with_what_is_set_and_deleted_by_its_id(
    github: FakeGithub,
) -> None:
    updated = await _run(
        github, "Update release", release_id="5", release_name="Two", allow_releases=True
    )
    deleted = await _run(github, "Delete release", release_id="5", allow_releases=True)
    assert _sent(github) == [
        ("PATCH", "/repos/acme/tool/releases/5", {"name": "Two"}),
        ("DELETE", "/repos/acme/tool/releases/5", None),
    ]
    assert updated.data is not None and updated.data["name"] == "Two"
    assert deleted.data == {"id": 5, "deleted": True}
    latest = await _run(github, "Delete release", release_id="latest", allow_releases=True)
    assert latest.outcome == "fail" and "whole number" in (latest.reason or "")


# ── inviting ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(("permission", "given"), [("pull", "read"), ("push", "write")])
async def test_a_person_is_invited_with_a_permission(
    github: FakeGithub, permission: str, given: str
) -> None:
    result = await _run(
        github, "Invite user", account="newbie", permission=permission, allow_invitations=True
    )
    assert _sent(github) == [
        ("PUT", "/repos/acme/tool/collaborators/newbie", {"permission": permission})
    ]
    assert result.data == {
        "id": 31,
        "invitee": "newbie",
        "permission": given,
        "invited": True,
        "url": "https://github.example/acme/tool/invitations",
    }
    assert result.output == result.data["url"]


async def test_someone_who_already_has_access_is_not_invited_again(github: FakeGithub) -> None:
    result = await _run(github, "Invite user", account="octo", allow_invitations=True)
    assert result.outcome == "pass" and result.output == "octo already has access"
    assert result.data is not None and result.data["invited"] is False


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({"account": "newbie", "permission": "admin"}, "The permission is one of"),
        ({"account": "newbie/../../x"}, "GitHub name"),
        ({"account": ""}, "The organization or user is not set"),
        ({"account": "newbie", "repository": ""}, "The repository is not set"),
        # GitHub answers 422 without a reason for this one; the node says what is wrong instead
        ({"account": "ACME"}, "ACME owns the repository and cannot be invited to it"),
    ],
)
async def test_an_invitation_with_unusable_values_is_not_sent(
    github: FakeGithub, config: dict[str, Any], message: str
) -> None:
    result = await _run(github, "Invite user", **config, allow_invitations=True)
    assert result.outcome == "fail" and message in (result.reason or "")
    assert github.hits == []


# ── the dry run ──────────────────────────────────────────────────────


def test_the_dry_run_says_what_a_write_would_have_sent() -> None:
    node = {
        "kind": "github",
        "config": {
            "operation": "Create pull request",
            "repository": "acme/tool",
            "title": "${node.Draft.data.title}",
        },
    }
    assert would_have(node, _view()) == (
        "run the GitHub operation 'Create pull request' on acme/tool: Fix \"login\""
    )


def test_a_long_id_is_also_taken_when_the_setting_is_saved() -> None:
    settings = {s.key: s for s in NODE_TYPES[NodeKind.GITHUB].settings}
    assert settings["review_id"].validate("6098590816") == "6098590816"
    assert settings["release_id"].validate("9223372036854775807") == "9223372036854775807"
    with pytest.raises(SettingError, match="whole number"):
        settings["review_id"].validate("1" * 20)


@pytest.mark.parametrize(
    ("operation", "config", "said"),
    [
        (
            "Create branch",
            {"branch": "work/${var.branch}", "commit": "main"},
            "run the GitHub operation 'Create branch' on acme/tool: branch 'work/feature' at 'main'",
        ),
        (
            "Update branch",
            {"branch": "integration/export", "commit": "${var.branch}"},
            "run the GitHub operation 'Update branch' on acme/tool: branch 'integration/export' to 'feature'",
        ),
        (
            "Delete branch",
            {"branch": "work/41", "title": "left over from another operation"},
            "run the GitHub operation 'Delete branch' on acme/tool: branch 'work/41'",
        ),
    ],
)
def test_the_dry_run_says_which_branch_it_would_have_made_moved_or_deleted(
    operation: str, config: dict[str, Any], said: str
) -> None:
    node = {
        "kind": "github",
        "config": {"operation": operation, "repository": "acme/tool", **config},
    }
    assert would_have(node, _view()) == said


async def test_a_dry_run_sends_nothing_for_a_branch_write(github: FakeGithub) -> None:
    from openartifact.engine.dry_run import skipped
    from openartifact.engine.executors import Limits

    node = {
        "kind": "github",
        "name": "Clean up",
        "config": {
            "operation": "Delete branch",
            "repository": "acme/tool",
            "api_url": github.url,
            "branch": "old",
            "allow_branches": True,
        },
    }
    result = await skipped(node, Limits(), _view())
    assert result.outcome == "pass"
    assert result.reason == (
        "Dry run: would have run the GitHub operation 'Delete branch' on acme/tool: branch 'old'"
    )
    assert github.hits == [] and "old" in github.branches


def test_a_branch_is_checked_when_the_setting_is_saved() -> None:
    settings = {s.key: s for s in NODE_TYPES[NodeKind.GITHUB].settings}
    branch = settings["branch"]
    assert branch.validate("work/${card.number}") == "work/${card.number}"  # filled in when it runs
    assert branch.validate("integration/export") == "integration/export"
    assert branch.validate("") == ""  # empty is for the run to refuse, as for the other texts
    for text, message in [
        ("a b", "not a usable git name"),
        ("a..b", "not a usable git name"),
        ("refs/heads/x", "without refs/heads/"),
        ("x.lock", "not a usable git name"),
        ("trail/", "not a usable git name"),
        ("a:b", "not a usable git name"),
        ("${secret:TOKEN}", "cannot be used in this setting"),
    ]:
        with pytest.raises(SettingError, match=message):
            branch.validate(text)
    commit = settings["commit"]
    assert commit.validate("main") == "main" and commit.validate(AHEAD_SHA) == AHEAD_SHA
    with pytest.raises(SettingError, match="cannot be used in this setting"):
        commit.validate("${secret:TOKEN}")
