"""The GitHub node beyond ADR-041 (card #159, ADR-104): the further reads, and the writes, each group behind its own
switch, against a fake GitHub. Nothing merges or closes a pull request or deletes a branch."""

from __future__ import annotations

import base64
import inspect
import json
from typing import Any

import pytest

from openartifact.engine import github_runner
from openartifact.engine.context import NodeIndex, RunContext, RunView
from openartifact.engine.dry_run import would_have
from openartifact.engine.github_runner import WRITE_SWITCHES, run_github
from openartifact.engine.results import NodeResult
from openartifact.graph.node_types import NODE_TYPES, SettingError
from openartifact.models.enums import NodeKind
from tests.github_support import LICENSE_TEXT, README, TOKEN, FakeGithub, github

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


# ── nothing merges, closes or deletes a branch ───────────────────────


async def test_no_operation_merges_closes_or_deletes_a_branch(github: FakeGithub) -> None:
    """Every operation the node offers, with every switch on and every setting filled in (also a closed state):
    no request goes to a merge or to the git references, and none sends a state."""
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
        **ALL_ON,
    }
    for operation in settings["operation"].options or []:
        await _run(github, operation, **everything)
    assert len(github.hits) >= 34
    for hit in github.hits:
        assert "/merge" not in hit.route and "/git/" not in hit.route, hit.route
        assert not (hit.method == "DELETE" and "/branches" in hit.route), hit.route
        if hit.body:
            assert "state" not in hit.json(), (hit.method, hit.route)
            assert "merge_method" not in hit.json(), (hit.method, hit.route)
    # and the code has no address of that kind to call
    source = inspect.getsource(github_runner)
    for address in ("/merge", "/git/refs", "/branches"):
        assert address not in source, address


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
