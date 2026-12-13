"""Runs a GitHub node: one call of GitHub's REST API (ADR-041); writing only behind a switch per group (ADR-104).

The node goes through the guarded HTTP path of the HTTP node (``http_runner.guarded_exchange``: every address of
the host vetted and pinned, no redirect, no proxy, a capped body), with the token of a secret as a bearer token.
Every value that becomes a part of the address (the repository, the number, the path of a file) is checked or
percent-encoded after the references are resolved, so an earlier result cannot change which address is called.

GitHub's objects are large and full of URLs; the node keeps the useful facts of each (see the ``_shape`` functions)
and puts them in ``data``: one object as the object itself, a list as ``{"items": [...], "count": n, "truncated":
bool}``, so that a later step (a loop) can take the list. The output is the same as JSON, or the text of a file or
of a diff.

Writing: every operation that changes something on GitHub (also *Invite user*) names the switch of its group in :data:`WRITE_SWITCHES`;
with the switch off the node fails before it sends anything. No operation merges or closes a pull request: *Update pull request* sends
only the title, the text and the base, *Edit issue* never the state (GitHub's issues are pull requests too, so a state there could close
one).

The resource Branch (ADR-104, update of 2026-12-13; ADR-183 sections 2.4 and 6.4) creates, moves forward and deletes a branch behind the
switch *Allow branches*: a move is a fast-forward only (``force`` is always false, nothing in the node can say otherwise), the default
branch of the repository (read first) and the names of the operator's list (:data:`PROTECTED_SETTING`) are never moved or deleted, and the
only git addresses called are the reference ones (``/git/refs``, ``/git/refs/heads/NAME``, ``/git/ref/heads/NAME``).

The three reads of the resource (ADR-183 sections 2.4 and 6.4, increment 5) need no switch and send only ``GET``: *Get branch* and *List branches*
read the repository for its default branch and then the branch or the page of branches (``/branches/NAME``, ``/branches``), *Compare branches* is
one call of ``/compare/BASE...HEAD``. ``protected`` in their facts is the operator's list (:data:`PROTECTED_SETTING`), not the flag of a branch
protection of the host.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import re
import time
from collections.abc import Awaitable, Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote, urlencode

import httpx

from openartifact.engine.context import WHOLE_VALUE_LIMIT_BYTES, ContextError, RunView
from openartifact.engine.error_kinds import ErrorKind, kind_for_http_status
from openartifact.engine.http_runner import (
    AddressRefusedError,
    ConnectFailedError,
    Exchange,
    guarded_exchange,
)
from openartifact.engine.limits import content_chars, whole_value_bytes
from openartifact.engine.results import NodeResult, failed
from openartifact.schemas_common import BODY_MAX_LENGTH

#: What a node keeps of an answer in ``data``: what a run keeps whole beside its context (ADR-142, second pass), not the 48 KiB of the first version. A text
#: of the standard length (GitHub's own bound for a body is 65,536 characters) and a file of the contents API (1 MB) are in ``data`` whole; the run context
#: sheds what does not fit its 64 KiB and a reference reads it whole from the step (ADR-174, addendum 4). A *list* that is larger than this keeps the items that
#: fit and says how many were left out (``truncated``, and a note in the step): ``Limit`` makes the page smaller.
#: The value at the default size: the node reads the size of a value kept whole in effect, ``whole_value_bytes()`` (in a run the one the execution froze, ADR-178).
DATA_LIMIT_BYTES = WHOLE_VALUE_LIMIT_BYTES
#: A text of an object in a list or not: whole (the length of a content string, ADR-142). It was 8,000 characters in a *list* (a survey) until the second pass.
#: The values at the default sizes: the node reads the length in effect, ``content_chars()`` (in a run the one the execution froze, ADR-178 addendum 3).
BODY_LIMIT_CHARS = BODY_MAX_LENGTH
#: A text of one object.
WHOLE_BODY_CHARS = BODY_MAX_LENGTH
#: The patch of a file of a pull request: whole, as far as GitHub gives it (it was 4,000 characters until the second pass); at most the size of a value kept whole.
#: The value at the default size: the node reads the size of a value kept whole in effect, ``whole_value_bytes()`` (in a run the one the execution froze, ADR-178).
PATCH_LIMIT_CHARS = WHOLE_VALUE_LIMIT_BYTES
#: The longest text the node sends as a comment, the text of an issue, a pull request, a review or a release.
COMMENT_LIMIT_CHARS = 65536
TITLE_LIMIT_CHARS = 256
NAME_LIMIT_CHARS = 255
#: The largest file the node writes (GitHub's contents API reads at most 1 MB back).
FILE_LIMIT_BYTES = 1_000_000
LABELS_LIMIT = 100
CUT_MARK = "…[cut]"
_REPOSITORY = re.compile(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}")
_ACCOUNT = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
_NUMBER = re.compile(r"[0-9]{1,9}")
#: The ID of a review, a comment or a release: GitHub's IDs are 64-bit and already longer than 9 digits.
_ID = re.compile(r"[0-9]{1,19}")
#: A branch, a tag or another git name sent in the body of a request: no space, no control character (``:`` stays for
#: the head of a fork, ``owner:branch``).
_GIT_NAME = re.compile(r"[^\s\x00-\x1f\x7f~^?*\[\\]+")
#: The operations that need the number of an issue or a pull request.
_NEEDS_NUMBER = frozenset(
    {
        "Get issue",
        "Get pull request",
        "Get pull request diff",
        "List pull request files",
        "List comments",
        "Create comment",
        "Edit issue",
        "Lock issue",
        "Update pull request",
        "Create review",
        "Get review",
        "List reviews",
        "Update review",
    }
)
#: The operations on an account (an organization or a user) instead of a repository.
_ON_ACCOUNT = frozenset({"List organization repositories", "List user repositories"})
#: Each operation that writes, with the key and the label of the switch that allows it.
WRITE_SWITCHES: dict[str, tuple[str, str]] = {
    "Create comment": ("allow_comments", "Allow comments"),
    "Create issue": ("allow_issues", "Allow issues"),
    "Edit issue": ("allow_issues", "Allow issues"),
    "Lock issue": ("allow_issues", "Allow issues"),
    "Create pull request": ("allow_pull_requests", "Allow pull requests"),
    "Update pull request": ("allow_pull_requests", "Allow pull requests"),
    "Create review": ("allow_reviews", "Allow reviews"),
    "Update review": ("allow_reviews", "Allow reviews"),
    "Create file": ("allow_files", "Allow files"),
    "Edit file": ("allow_files", "Allow files"),
    "Delete file": ("allow_files", "Allow files"),
    "Create release": ("allow_releases", "Allow releases"),
    "Update release": ("allow_releases", "Allow releases"),
    "Delete release": ("allow_releases", "Allow releases"),
    "Invite user": ("allow_invitations", "Allow invitations"),
    "Create branch": ("allow_branches", "Allow branches"),
    "Update branch": ("allow_branches", "Allow branches"),
    "Delete branch": ("allow_branches", "Allow branches"),
}
#: The operations of the resource Branch that write: they take a branch and, but a delete, a commit.
BRANCH_WRITES = ("Create branch", "Update branch", "Delete branch")
#: The operations of the resource Branch that only read (no switch): one branch, a page of branches, the comparison of two.
BRANCH_READS = ("Get branch", "List branches", "Compare branches")
#: The setting of the instance that names the branches no node moves or deletes (``Settings.external_agents_protected_branches``).
PROTECTED_SETTING = "OPENARTIFACT_EXTERNAL_AGENTS_PROTECTED_BRANCHES"
#: A commit as GitHub's reference endpoints take it: the whole id (40 hexadecimal digits); anything else is the name of a branch.
_SHA = re.compile(r"[0-9a-fA-F]{40}")
_REVIEW_EVENTS = {"Comment": "COMMENT", "Approve": "APPROVE", "Request changes": "REQUEST_CHANGES"}
_LOCK_REASONS = ("resolved", "off-topic", "too heated", "spam")
#: The roles an invitation may give (GitHub's names); ``admin`` is left out: it could delete the repository.
_PERMISSIONS = ("pull", "triage", "push", "maintain")
_USER_AGENT = "OpenArtifact"


class GithubError(Exception):
    """The call cannot be made or did not work out (the message is the node's reason). ``kind`` is the error kind of the node's failure
    (ADR-112): a value that cannot be used unless a raise says otherwise."""

    def __init__(self, message: str, kind: ErrorKind = "invalid_input") -> None:
        super().__init__(message)
        self.kind: ErrorKind = kind


# ── shaping ──────────────────────────────────────────────────────────


def _cut(text: Any, limit: int) -> Any:
    if isinstance(text, str) and len(text) > limit:
        return text[:limit] + CUT_MARK
    return text


def _login(user: Any) -> str | None:
    return str(user["login"]) if isinstance(user, dict) and user.get("login") else None


def _shape_repository(o: Mapping[str, Any]) -> dict[str, Any]:
    license_ = o.get("license") or {}
    return {
        "full_name": o.get("full_name"),
        "description": o.get("description"),
        "private": o.get("private"),
        "archived": o.get("archived"),
        "default_branch": o.get("default_branch"),
        "language": o.get("language"),
        "topics": o.get("topics") or [],
        "stars": o.get("stargazers_count"),
        "forks": o.get("forks_count"),
        "open_issues": o.get("open_issues_count"),
        "license": license_.get("spdx_id") or license_.get("name"),
        "html_url": o.get("html_url"),
        "created_at": o.get("created_at"),
        "pushed_at": o.get("pushed_at"),
    }


def _shape_issue(o: Mapping[str, Any], body: int | None = None) -> dict[str, Any]:
    return {
        "number": o.get("number"),
        "title": o.get("title"),
        "state": o.get("state"),
        "author": _login(o.get("user")),
        "labels": [str(x.get("name")) for x in o.get("labels") or [] if isinstance(x, dict)],
        "assignees": [a for a in map(_login, o.get("assignees") or []) if a],
        "comments": o.get("comments"),
        "created_at": o.get("created_at"),
        "updated_at": o.get("updated_at"),
        "closed_at": o.get("closed_at"),
        "html_url": o.get("html_url"),
        "body": _cut(o.get("body"), content_chars() if body is None else body),
    }


def _shape_pull(o: Mapping[str, Any], body: int | None = None) -> dict[str, Any]:
    head, base = o.get("head") or {}, o.get("base") or {}
    return {
        **_shape_issue(o, body),
        "draft": o.get("draft"),
        "merged": o.get("merged"),
        "mergeable": o.get("mergeable"),
        "head": head.get("ref"),
        "head_sha": head.get("sha"),
        "base": base.get("ref"),
        "additions": o.get("additions"),
        "deletions": o.get("deletions"),
        "changed_files": o.get("changed_files"),
        "commits": o.get("commits"),
        "merged_at": o.get("merged_at"),
    }


def _shape_pull_file(o: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "filename": o.get("filename"),
        "status": o.get("status"),
        "additions": o.get("additions"),
        "deletions": o.get("deletions"),
        "changes": o.get("changes"),
        "patch": _cut(o.get("patch"), whole_value_bytes()),
    }


def _shape_compared_file(o: Mapping[str, Any]) -> dict[str, Any]:
    """A changed file of a comparison: what happened to it; the patch is left out (*Get pull request diff* has the text), so that the up to 300
    files GitHub lists for one comparison do not fill what a run keeps whole."""
    return {
        "filename": o.get("filename"),
        "status": o.get("status"),
        "additions": o.get("additions"),
        "deletions": o.get("deletions"),
        "changes": o.get("changes"),
    }


def _shape_comment(o: Mapping[str, Any], body: int | None = None) -> dict[str, Any]:
    return {
        "id": o.get("id"),
        "author": _login(o.get("user")),
        "body": _cut(o.get("body"), content_chars() if body is None else body),
        "created_at": o.get("created_at"),
        "updated_at": o.get("updated_at"),
        "html_url": o.get("html_url"),
    }


def _shape_entry(o: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "name": o.get("name"),
        "path": o.get("path"),
        "type": o.get("type"),
        "size": o.get("size"),
        "html_url": o.get("html_url"),
    }


def _shape_release(o: Mapping[str, Any], body: int | None = None) -> dict[str, Any]:
    return {
        "id": o.get("id"),
        "tag": o.get("tag_name"),
        "name": o.get("name"),
        "draft": o.get("draft"),
        "prerelease": o.get("prerelease"),
        "author": _login(o.get("author")),
        "target": o.get("target_commitish"),
        "created_at": o.get("created_at"),
        "published_at": o.get("published_at"),
        "html_url": o.get("html_url"),
        "body": _cut(o.get("body"), content_chars() if body is None else body),
    }


def _shape_review(o: Mapping[str, Any], body: int | None = None) -> dict[str, Any]:
    return {
        "id": o.get("id"),
        "author": _login(o.get("user")),
        "state": o.get("state"),
        "body": _cut(o.get("body"), content_chars() if body is None else body),
        "commit_id": o.get("commit_id"),
        "submitted_at": o.get("submitted_at"),
        "html_url": o.get("html_url"),
    }


def _shape_profile(o: Mapping[str, Any]) -> dict[str, Any]:
    files = o.get("files") or {}
    return {
        "health_percentage": o.get("health_percentage"),
        "description": o.get("description"),
        "documentation": o.get("documentation"),
        "files": sorted(name for name, value in files.items() if value),
        "updated_at": o.get("updated_at"),
    }


def _shape_path(o: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "path": o.get("path"),
        "title": o.get("title"),
        "count": o.get("count"),
        "uniques": o.get("uniques"),
    }


def _shape_referrer(o: Mapping[str, Any]) -> dict[str, Any]:
    return {"referrer": o.get("referrer"), "count": o.get("count"), "uniques": o.get("uniques")}


def _fit_items(items: list[Any], limit: int) -> tuple[list[Any], bool]:
    """The items that fit in ``limit`` bytes of JSON, and whether some were left out."""
    size = 2
    kept: list[Any] = []
    for item in items:
        cost = len(json.dumps(item, ensure_ascii=False).encode("utf-8")) + 1
        if size + cost > limit:
            return kept, True
        kept.append(item)
        size += cost
    return kept, False


# ── the values of the request ────────────────────────────────────────


def _setting(config: Mapping[str, Any], key: str, view: RunView) -> str:
    return view.render(str(config.get(key) or "")).strip()


def _api_base(config: Mapping[str, Any]) -> str:
    base = str(config.get("api_url") or "https://api.github.com").strip().rstrip("/")
    return base


def _repository(config: Mapping[str, Any], view: RunView) -> str:
    text = _setting(config, "repository", view)
    if not text:
        raise GithubError("The repository is not set")
    if not _REPOSITORY.fullmatch(text) or any(part in (".", "..") for part in text.split("/")):
        raise GithubError("A repository is written owner/name")
    return text


def _account(config: Mapping[str, Any], view: RunView) -> str:
    text = _setting(config, "account", view)
    if not text:
        raise GithubError("The organization or user is not set")
    if not _ACCOUNT.fullmatch(text):
        raise GithubError("An organization or user is a GitHub name such as octo-org")
    return text


def _whole(config: Mapping[str, Any], key: str, what: str, view: RunView) -> str:
    text = _setting(config, key, view)
    if not text:
        raise GithubError(f"The {what} is not set")
    if not _ID.fullmatch(text):
        raise GithubError(f"{what[0].upper()}{what[1:]}: a whole number such as 42")
    return text


def _number(config: Mapping[str, Any], view: RunView) -> str:
    text = _setting(config, "number", view)
    if not text:
        raise GithubError("The number is not set")
    if not _NUMBER.fullmatch(text):
        raise GithubError("A number is a whole number such as 42")
    return text


def _file_path(config: Mapping[str, Any], view: RunView, *, needed: bool = False) -> str:
    text = _setting(config, "path", view)
    if text.startswith("/"):
        raise GithubError("A path must not start with /")
    segments = [s for s in text.split("/") if s != ""]
    if any(s in (".", "..") for s in segments):
        raise GithubError("A path must not contain '..'")
    if needed and not segments:
        raise GithubError("The file path is not set")
    return "/".join(quote(s, safe="") for s in segments)


def _git_name(config: Mapping[str, Any], key: str, what: str, view: RunView) -> str:
    """A branch, a tag or a commit sent in the body of a request (empty: not set)."""
    text = _setting(config, key, view)
    if text and (len(text) > NAME_LIMIT_CHARS or not _GIT_NAME.fullmatch(text) or ".." in text):
        raise GithubError(f"The {what} '{_cut(text, 60)}' is not a usable git name")
    return text


def _text(
    config: Mapping[str, Any],
    key: str,
    what: str,
    view: RunView,
    *,
    limit: int = COMMENT_LIMIT_CHARS,
    needed: bool = False,
) -> str:
    """A text sent to GitHub (a title, the text of an issue): references resolved, bounded, empty only if allowed."""
    text = view.render(str(config.get(key) or ""))
    if needed and not text.strip():
        raise GithubError(f"The {what} is empty")
    if len(text) > limit:
        raise GithubError(f"The {what} is too long (at most {limit} characters)")
    return text


def _labels(config: Mapping[str, Any], view: RunView) -> list[str] | None:
    """The labels, one per line; ``None`` when the setting is empty (leave them as they are)."""
    lines = [line.strip() for line in view.render(str(config.get("labels") or "")).splitlines()]
    names = [line for line in lines if line]
    if not names:
        return None
    if len(names) > LABELS_LIMIT or any(len(name) > 50 for name in names):
        raise GithubError(f"At most {LABELS_LIMIT} labels of at most 50 characters each")
    return names


def _json_body(payload: Mapping[str, Any]) -> tuple[dict[str, str], bytes]:
    return {"Content-Type": "application/json"}, json.dumps(payload).encode("utf-8")


def check_switch(config: Mapping[str, Any], operation: str) -> None:
    """:class:`GithubError` when ``operation`` writes and its switch is off."""
    if operation in WRITE_SWITCHES:
        key, label = WRITE_SWITCHES[operation]
        if not config.get(key):
            raise GithubError(
                f"{operation} is off: turn on '{label}' on the node", "permission_denied"
            )


# ── the request ──────────────────────────────────────────────────────

_Request = tuple[str, str, dict[str, str], bytes | None]


def _account_request(config: Mapping[str, Any], view: RunView, operation: str) -> _Request:
    name = _account(config, view)
    limit = int(config.get("limit") or 30)
    where = "orgs" if operation == "List organization repositories" else "users"
    query = urlencode(
        {"per_page": limit, "sort": "updated"} if where == "users" else {"per_page": limit}
    )
    return "GET", f"{_api_base(config)}/{where}/{name}/repos?{query}", {}, None


def _read_request(
    base: str, config: Mapping[str, Any], view: RunView, operation: str, number: str
) -> _Request | None:
    state = str(config.get("state") or "open")
    limit = int(config.get("limit") or 30)
    page = urlencode({"state": state, "per_page": limit})
    only_page = urlencode({"per_page": limit})
    if operation == "Get repository":
        return "GET", base, {}, None
    if operation == "Get license":
        return "GET", f"{base}/license", {}, None
    if operation == "Get profile":
        return "GET", f"{base}/community/profile", {}, None
    if operation == "List popular paths":
        return "GET", f"{base}/traffic/popular/paths", {}, None
    if operation == "List referrers":
        return "GET", f"{base}/traffic/popular/referrers", {}, None
    if operation == "List issues":
        return "GET", f"{base}/issues?{page}", {}, None
    if operation == "Get issue":
        return "GET", f"{base}/issues/{number}", {}, None
    if operation == "List pull requests":
        return "GET", f"{base}/pulls?{page}", {}, None
    if operation == "Get pull request":
        return "GET", f"{base}/pulls/{number}", {}, None
    if operation == "Get pull request diff":
        return "GET", f"{base}/pulls/{number}", {"Accept": "application/vnd.github.diff"}, None
    if operation == "List pull request files":
        return "GET", f"{base}/pulls/{number}/files?{only_page}", {}, None
    if operation == "Get file":
        path = _file_path(config, view)
        ref = _setting(config, "ref", view)
        query = f"?{urlencode({'ref': ref})}" if ref else ""
        return "GET", f"{base}/contents/{path}{query}", {}, None
    if operation == "List comments":
        return "GET", f"{base}/issues/{number}/comments?{only_page}", {}, None
    if operation == "Get release":
        release = _setting(config, "release_id", view)
        if release == "latest":
            return "GET", f"{base}/releases/latest", {}, None
        return (
            "GET",
            f"{base}/releases/{_whole(config, 'release_id', 'release ID', view)}",
            {},
            None,
        )
    if operation == "List releases":
        return "GET", f"{base}/releases?{only_page}", {}, None
    if operation == "Get review":
        review = _whole(config, "review_id", "review ID", view)
        return "GET", f"{base}/pulls/{number}/reviews/{review}", {}, None
    if operation == "List reviews":
        return "GET", f"{base}/pulls/{number}/reviews?{only_page}", {}, None
    return None


def _issue_request(
    base: str, config: Mapping[str, Any], view: RunView, operation: str, number: str
) -> _Request | None:
    if operation == "Create comment":
        text = _text(config, "comment", "comment", view, needed=True)
        return "POST", f"{base}/issues/{number}/comments", *_json_body({"body": text})
    if operation == "Create issue":
        payload: dict[str, Any] = {
            "title": _text(config, "title", "title", view, limit=TITLE_LIMIT_CHARS, needed=True),
            "body": _text(config, "body", "text", view),
        }
        if (labels := _labels(config, view)) is not None:
            payload["labels"] = labels
        return "POST", f"{base}/issues", *_json_body(payload)
    if operation == "Edit issue":
        # never the state: an issue number may be a pull request, and a state there would close it
        payload = {}
        if title := _text(config, "title", "title", view, limit=TITLE_LIMIT_CHARS).strip():
            payload["title"] = title
        if (body := _text(config, "body", "text", view)).strip():
            payload["body"] = body
        if (labels := _labels(config, view)) is not None:
            payload["labels"] = labels
        if not payload:
            raise GithubError("Edit issue changes nothing: set a title, a text or labels")
        return "PATCH", f"{base}/issues/{number}", *_json_body(payload)
    if operation == "Lock issue":
        reason = str(config.get("lock_reason") or "resolved")
        if reason not in _LOCK_REASONS:
            raise GithubError(f"The lock reason is one of: {', '.join(_LOCK_REASONS)}")
        return "PUT", f"{base}/issues/{number}/lock", *_json_body({"lock_reason": reason})
    return None


def _pull_request(
    base: str, config: Mapping[str, Any], view: RunView, operation: str, number: str
) -> _Request | None:
    if operation == "Create pull request":
        head = _git_name(config, "head", "head branch", view)
        target = _git_name(config, "base", "base branch", view)
        if not head or not target:
            raise GithubError("A pull request needs a head branch and a base branch")
        payload = {
            "title": _text(config, "title", "title", view, limit=TITLE_LIMIT_CHARS, needed=True),
            "body": _text(config, "body", "text", view),
            "head": head,
            "base": target,
            "draft": bool(config.get("draft")),
        }
        return "POST", f"{base}/pulls", *_json_body(payload)
    if operation == "Update pull request":
        # only these three: never the state (no closing), and there is no merge here
        payload = {}
        if title := _text(config, "title", "title", view, limit=TITLE_LIMIT_CHARS).strip():
            payload["title"] = title
        if (body := _text(config, "body", "text", view)).strip():
            payload["body"] = body
        if target := _git_name(config, "base", "base branch", view):
            payload["base"] = target
        if not payload:
            raise GithubError("Update pull request changes nothing: set a title, a text or a base")
        return "PATCH", f"{base}/pulls/{number}", *_json_body(payload)
    if operation == "Create review":
        event = _REVIEW_EVENTS.get(str(config.get("review_event") or "Comment"))
        if event is None:
            raise GithubError(f"The review event is one of: {', '.join(_REVIEW_EVENTS)}")
        body = _text(config, "body", "text", view, needed=event != "APPROVE")
        payload = {"event": event, **({"body": body} if body.strip() else {})}
        return "POST", f"{base}/pulls/{number}/reviews", *_json_body(payload)
    if operation == "Update review":
        review = _whole(config, "review_id", "review ID", view)
        body = _text(config, "body", "text", view, needed=True)
        return "PUT", f"{base}/pulls/{number}/reviews/{review}", *_json_body({"body": body})
    return None


def _invite_request(
    base: str, config: Mapping[str, Any], view: RunView, operation: str
) -> _Request | None:
    if operation != "Invite user":
        return None
    invitee = _account(config, view)
    owner = base.rsplit("/", 2)[-2]
    if invitee.lower() == owner.lower():
        raise GithubError(f"{invitee} owns the repository and cannot be invited to it", "refused")
    permission = str(config.get("permission") or "pull")
    if permission not in _PERMISSIONS:
        raise GithubError(f"The permission is one of: {', '.join(_PERMISSIONS)}")
    return "PUT", f"{base}/collaborators/{invitee}", *_json_body({"permission": permission})


def _release_request(
    base: str, config: Mapping[str, Any], view: RunView, operation: str
) -> _Request | None:
    if operation == "Create release":
        tag = _git_name(config, "tag", "tag", view)
        if not tag:
            raise GithubError("The tag is not set")
        payload: dict[str, Any] = {
            "tag_name": tag,
            "name": _text(config, "release_name", "release name", view, limit=NAME_LIMIT_CHARS)
            or tag,
            "body": _text(config, "body", "text", view),
            "draft": bool(config.get("draft")),
            "prerelease": bool(config.get("prerelease")),
        }
        if target := _git_name(config, "ref", "target", view):
            payload["target_commitish"] = target
        return "POST", f"{base}/releases", *_json_body(payload)
    if operation == "Update release":
        release = _whole(config, "release_id", "release ID", view)
        payload = {}
        if tag := _git_name(config, "tag", "tag", view):
            payload["tag_name"] = tag
        if name := _text(
            config, "release_name", "release name", view, limit=NAME_LIMIT_CHARS
        ).strip():
            payload["name"] = name
        if (body := _text(config, "body", "text", view)).strip():
            payload["body"] = body
        if not payload:
            raise GithubError("Update release changes nothing: set a tag, a name or a text")
        return "PATCH", f"{base}/releases/{release}", *_json_body(payload)
    if operation == "Delete release":
        release = _whole(config, "release_id", "release ID", view)
        return "DELETE", f"{base}/releases/{release}", {}, None
    return None


def _file_request(
    base: str, config: Mapping[str, Any], view: RunView, operation: str, sha: str | None
) -> _Request | None:
    if operation not in ("Create file", "Edit file", "Delete file"):
        return None
    path = _file_path(config, view, needed=True)
    message = _text(
        config, "commit_message", "commit message", view, limit=content_chars(), needed=True
    )
    branch = _git_name(config, "ref", "branch", view)
    payload: dict[str, Any] = {"message": message, **({"branch": branch} if branch else {})}
    if operation != "Delete file":
        content = view.render(str(config.get("file_content") or "")).encode("utf-8")
        if len(content) > FILE_LIMIT_BYTES:
            raise GithubError(f"The file is too large (at most {FILE_LIMIT_BYTES} bytes)")
        payload["content"] = base64.b64encode(content).decode("ascii")
    if sha:
        payload["sha"] = sha
    method = "DELETE" if operation == "Delete file" else "PUT"
    return method, f"{base}/contents/{path}", *_json_body(payload)


# ── the resource Branch (ADR-104, update of 2026-12-13) ──────────────


def branch_name_problem(text: str) -> str | None:
    """Why ``text`` cannot be the name of a branch (what git allows in a name, and no ``refs/heads/`` in front), or ``None`` when it can.

    The name becomes a part of an address and of a reference, so it is checked in full, and the settings check a name that has no reference in
    it when they are saved (``graph/validators.py``)."""
    if text.startswith("refs/"):
        return f"A branch is written without refs/heads/: '{_cut(text, 60)}'"
    segments = text.split("/")
    if (
        len(text) > NAME_LIMIT_CHARS
        or not _GIT_NAME.fullmatch(text)
        or ".." in text
        or ":" in text
        or "@{" in text
        or text == "@"
        or text.startswith("-")
        or text.endswith(".")
        or any(not s or s.startswith(".") or s.endswith(".lock") for s in segments)
    ):
        return f"The branch '{_cut(text, 60)}' is not a usable git name"
    return None


def commit_problem(text: str) -> str | None:
    """Why ``text`` is no commit for a branch (a whole sha or the name of a branch), or ``None`` when it is one."""
    if _SHA.fullmatch(text) or branch_name_problem(text) is None:
        return None
    return f"The commit '{_cut(text, 60)}' is neither a full sha nor a usable branch name"


@dataclass(frozen=True)
class _BranchPlan:
    """What a write of the resource Branch is asked to do, with every value checked and nothing sent yet."""

    operation: str
    repository: str
    branch: str
    commit: str  # a whole sha or the name of a branch; empty for a delete


def _branch_plan(
    config: Mapping[str, Any],
    view: RunView,
    operation: str,
    protected: Collection[str],
) -> _BranchPlan:
    """The checks of a branch write that need no request: the switch first, then the values, then the operator's list (:class:`GithubError`)."""
    check_switch(config, operation)
    repository = _repository(config, view)
    branch = _setting(config, "branch", view)
    if not branch:
        raise GithubError("The branch is not set")
    if problem := branch_name_problem(branch):
        raise GithubError(problem)
    commit = ""
    if operation != "Delete branch":
        commit = _setting(config, "commit", view)
        if not commit:
            raise GithubError("The commit is not set")
        if problem := commit_problem(commit):
            raise GithubError(problem)
    if operation != "Create branch" and branch in protected:
        raise GithubError(
            f"The branch '{branch}' is protected by the operator ({PROTECTED_SETTING}) and is never moved or deleted",
            "refused",
        )
    return _BranchPlan(operation, repository, branch, commit)


#: Asked to make an error of a refusal of GitHub that is more to the point than the general one (``None``: the general one is right).
_Explain = Callable[[Exchange], GithubError | None]
#: The call of ``run_github``: one request through the guarded path, an answer that is not a success is an error.
_Call = Callable[..., Awaitable[Exchange]]


def _reference_path(branch: str) -> str:
    return "/".join(quote(segment, safe="") for segment in branch.split("/"))


def _in_words(got: Exchange) -> str:
    return _message(got).lower()


def _explain_branch(plan: _BranchPlan, sha: str) -> _Explain:
    """GitHub answers the three reference endpoints with 422 and a reason (404 for a branch that is not there is taken the same way):
    the reasons that have a plain version are said plainly, every other one is left to the general refusal, which passes GitHub's words on."""
    where, branch = plan.repository, plan.branch

    def explain(got: Exchange) -> GithubError | None:
        said = _in_words(got)
        missing = got.status == 404 or (got.status == 422 and "reference does not exist" in said)
        if plan.operation != "Create branch" and missing:
            return GithubError(f"The branch '{branch}' does not exist in {where}", "not_found")
        if got.status != 422:
            return None
        if "object does not exist" in said:
            return GithubError(f"The commit '{sha}' does not exist in {where}", "not_found")
        if plan.operation == "Create branch" and "already exists" in said:
            return GithubError(f"The branch '{branch}' already exists in {where}", "refused")
        if plan.operation == "Update branch" and "fast forward" in said.replace("-", " "):
            return GithubError(
                f"The branch '{branch}' was not moved: it is not a fast-forward (GitHub: {_message(got)})",
                "refused",
            )
        return None

    return explain


async def _tip_of(plan: _BranchPlan, base: str, call: _Call, limit: int) -> str:
    """The commit a branch write works with: a whole sha as it is, the name of a branch read to the commit it points at (one read)."""
    if _SHA.fullmatch(plan.commit):
        return plan.commit.lower()

    def explain(got: Exchange) -> GithubError | None:
        if got.status != 404:
            return None
        return GithubError(
            f"The commit '{plan.commit}' is neither a full sha nor the name of a branch of {plan.repository}",
            "not_found",
        )

    item = _json(
        await call(
            ("GET", f"{base}/git/ref/heads/{_reference_path(plan.commit)}", {}, None), explain
        ),
        limit,
    )
    found = str((item.get("object") or {}).get("sha") or "") if isinstance(item, dict) else ""
    if not _SHA.fullmatch(found):
        raise GithubError("GitHub did not say which commit the branch points at", "unavailable")
    return found.lower()


async def _default_branch(base: str, call: _Call, limit: int, *, writing: bool) -> str:
    """The default branch of the repository, read from the repository itself; a repository that does not say stops the operation, since a branch
    would be marked or moved on a guess."""
    repository = _json(await call(("GET", base, {}, None)), limit)
    default = str(repository.get("default_branch") or "") if isinstance(repository, dict) else ""
    if not default:
        said = "GitHub did not say which branch is the default one"
        raise GithubError(f"{said}: nothing was changed" if writing else said, "unavailable")
    return default


async def _write_branch(plan: _BranchPlan, base: str, call: _Call, limit: int) -> NodeResult:
    """Create, move forward or delete one branch: read the repository for its default branch, refuse that one, resolve the commit, write once."""
    default = await _default_branch(base, call, limit, writing=True)
    if plan.branch == default:
        if plan.operation == "Create branch":
            raise GithubError(
                f"The branch '{plan.branch}' already exists in {plan.repository}: it is the default branch",
                "refused",
            )
        raise GithubError(
            f"The branch '{plan.branch}' is the default branch of {plan.repository} and is never moved or deleted",
            "refused",
        )
    sha = "" if plan.operation == "Delete branch" else await _tip_of(plan, base, call, limit)
    explain = _explain_branch(plan, sha)
    address = f"{base}/git/refs/heads/{_reference_path(plan.branch)}"
    if plan.operation == "Delete branch":
        await call(("DELETE", address, {}, None), explain)
        data: dict[str, Any] = {"name": plan.branch, "deleted": True}
        return NodeResult("pass", output=f"branch {plan.branch} deleted", data=data)
    if plan.operation == "Create branch":
        body = {"ref": f"refs/heads/{plan.branch}", "sha": sha}
        request: _Request = ("POST", f"{base}/git/refs", *_json_body(body))
    else:  # a fast-forward only: GitHub's reference says that leaving force out or false makes sure no work is overwritten
        request = ("PATCH", address, *_json_body({"sha": sha, "force": False}))
    item = _json(await call(request, explain), limit)
    made = str((item.get("object") or {}).get("sha") or "") if isinstance(item, dict) else ""
    key, word = (
        ("created", "created") if plan.operation == "Create branch" else ("updated", "updated")
    )
    data = {"name": plan.branch, "sha": made or sha, key: True}
    return NodeResult("pass", output=f"branch {plan.branch} {word}", data=data)


@dataclass(frozen=True)
class _BranchRead:
    """What a read of the resource Branch is asked for, with every value checked and nothing sent yet (the values the operation does not use are empty)."""

    operation: str
    repository: str
    branch: str  # Get branch
    base: str  # Compare branches: the side the head is measured against
    head: str
    limit: int  # List branches: the size of the page


def _compared(config: Mapping[str, Any], key: str, view: RunView) -> str:
    """One side of a comparison: a whole sha or a branch name of this repository (a branch of a fork, ``owner:branch``, is a comparison across
    repositories and is not offered)."""
    text = _setting(config, key, view)
    if not text:
        raise GithubError(f"The {key} is not set")
    if _SHA.fullmatch(text):
        return text
    if problem := branch_name_problem(text):
        if text.startswith("refs/"):
            raise GithubError(problem)
        raise GithubError(
            f"The {key} '{_cut(text, 60)}' is neither a full sha nor a usable branch name"
        )
    return text


def _branch_read_plan(config: Mapping[str, Any], view: RunView, operation: str) -> _BranchRead:
    """The checks of a branch read that need no request: the repository first, then the values (:class:`GithubError`). No switch: a read needs none."""
    repository = _repository(config, view)
    branch = base = head = ""
    limit = 30
    if operation == "List branches":
        limit = int(config.get("limit") or 30)
    elif operation == "Get branch":
        branch = _setting(config, "branch", view)
        if not branch:
            raise GithubError("The branch is not set")
        if problem := branch_name_problem(branch):
            raise GithubError(problem)
    elif operation == "Compare branches":
        base, head = _compared(config, "base", view), _compared(config, "head", view)
    return _BranchRead(operation, repository, branch, base, head, limit)


async def _compare_branches(plan: _BranchRead, base: str, call: _Call, limit: int) -> NodeResult:
    """``GET /compare/BASE...HEAD``. GitHub's page *Compare two commits* says that with a paging parameter the files are listed on the first page only,
    up to 300 for the whole comparison; the node sends none and takes what the answer lists. What stays is how far ahead and behind, where the two
    meet, and the files as far as a run keeps them whole (``truncated`` and a note say when some are left out)."""

    def explain(got: Exchange) -> GithubError | None:
        if got.status != 404:
            return None
        return GithubError(
            f"Not found, or the token has no access: '{plan.base}' or '{plan.head}' in {plan.repository}",
            "not_found",
        )

    address = f"{base}/compare/{_reference_path(plan.base)}...{_reference_path(plan.head)}"
    item = _json(await call(("GET", address, {}, None), explain), limit)
    if not isinstance(item, dict):
        raise GithubError("GitHub did not answer with an object", "unavailable")
    shaped = [_shape_compared_file(f) for f in item.get("files") or [] if isinstance(f, dict)]
    kept, truncated = _fit_items(shaped, whole_value_bytes())
    merge = item.get("merge_base_commit")
    data: dict[str, Any] = {
        "status": item.get("status"),
        "ahead_by": item.get("ahead_by"),
        "behind_by": item.get("behind_by"),
        "merge_base": merge.get("sha") if isinstance(merge, dict) else None,
        "files": kept,
        "truncated": truncated,
    }
    result = NodeResult("pass", output=json.dumps(data, ensure_ascii=False), data=data)
    if truncated:
        result.reason = (
            f"Note: {len(shaped) - len(kept)} of {len(shaped)} files are left out: the files of the comparison are more than the "
            f"{whole_value_bytes() // 1024} KiB a run keeps whole"
        )
    return result


async def _read_branch(
    plan: _BranchRead, base: str, call: _Call, limit: int, protected: Collection[str]
) -> NodeResult:
    """Get one branch, list a page of branches or compare two: only ``GET``. *Get* and *List* read the repository first for its default branch."""
    if plan.operation == "Compare branches":
        return await _compare_branches(plan, base, call, limit)
    default = await _default_branch(base, call, limit, writing=False)

    def shape(o: Mapping[str, Any]) -> dict[str, Any]:
        commit, name = o.get("commit"), str(o.get("name") or "")
        return {
            "name": o.get("name"),
            "sha": commit.get("sha") if isinstance(commit, dict) else None,
            "protected": name in protected,
            "is_default": name == default,
        }

    if plan.operation == "List branches":
        page = urlencode({"per_page": plan.limit})
        return _list(_json(await call(("GET", f"{base}/branches?{page}", {}, None)), limit), shape)

    def explain(got: Exchange) -> GithubError | None:
        if got.status != 404:  # the repository was read a moment ago: a 404 now is the branch
            return None
        return GithubError(
            f"The branch '{plan.branch}' does not exist in {plan.repository}", "not_found"
        )

    address = f"{base}/branches/{_reference_path(plan.branch)}"
    return _object(_json(await call(("GET", address, {}, None), explain), limit), shape)


def _request(
    config: Mapping[str, Any], view: RunView, operation: str, *, sha: str | None = None
) -> _Request:
    """(method, address, extra headers, body) of ``operation``; :class:`GithubError` when a value is not usable or the
    switch of a writing operation is off. ``sha``: the blob a file write replaces (see :func:`_sha_request`)."""
    check_switch(config, operation)
    if operation in _ON_ACCOUNT:
        return _account_request(config, view, operation)
    base = f"{_api_base(config)}/repos/{_repository(config, view)}"
    number = _number(config, view) if operation in _NEEDS_NUMBER else ""
    for made in (
        _read_request(base, config, view, operation, number),
        _issue_request(base, config, view, operation, number),
        _pull_request(base, config, view, operation, number),
        _release_request(base, config, view, operation),
        _file_request(base, config, view, operation, sha),
        _invite_request(base, config, view, operation),
    ):
        if made is not None:
            return made
    raise GithubError(f"The operation '{operation}' is not known")


def _sha_request(config: Mapping[str, Any], view: RunView) -> _Request:
    """Edit file and Delete file name the blob they replace: read it first, on the branch they write to."""
    base = f"{_api_base(config)}/repos/{_repository(config, view)}"
    path = _file_path(config, view, needed=True)
    branch = _git_name(config, "ref", "branch", view)
    query = f"?{urlencode({'ref': branch})}" if branch else ""
    return "GET", f"{base}/contents/{path}{query}", {}, None


def _message(got: Exchange) -> str:
    try:
        parsed = json.loads(got.text)
        text = str(parsed.get("message") or "") if isinstance(parsed, dict) else ""
        errors = parsed.get("errors") if isinstance(parsed, dict) else None
        if isinstance(errors, list) and errors:
            first = errors[0]
            detail = first.get("message") or first.get("code") if isinstance(first, dict) else first
            if detail:
                text = f"{text} ({detail})" if text else str(detail)
    except ValueError:
        text = ""
    return text[:200]


def _refusal(got: Exchange, config: Mapping[str, Any], view: RunView) -> GithubError:
    status, message = got.status, _message(got)
    if status == 401:
        return GithubError("GitHub refused the token (HTTP 401)", "permission_denied")
    if status in (403, 429) and got.headers.get("x-ratelimit-remaining") == "0":
        try:
            reset = datetime.fromtimestamp(int(got.headers.get("x-ratelimit-reset", "")), UTC)
            when = reset.isoformat(timespec="minutes").replace("+00:00", "Z")
        except (ValueError, OverflowError, OSError):
            when = "a later time"
        return GithubError(f"GitHub rate limit reached; it resets at {when}", "unavailable")
    if status == 403:
        return GithubError(
            f"GitHub refused the request (HTTP 403): {message or 'no reason given'}",
            "permission_denied",
        )
    if status == 404:
        key = "account" if str(config.get("operation")) in _ON_ACCOUNT else "repository"
        try:
            where = _setting(config, key, view) or f"the {key}"
        except ContextError:
            where = f"the {key}"
        return GithubError(f"Not found, or the token has no access: {where}", "not_found")
    if 300 <= status < 400:
        return GithubError(
            f"GitHub redirected the request (HTTP {status}), for example for a repository that "
            "was renamed: use its new name",
            "refused",
        )
    return GithubError(
        f"GitHub answered HTTP {status}: {message or 'no reason given'}",
        kind_for_http_status(status),
    )


# ── the answer ───────────────────────────────────────────────────────


def _json(got: Exchange, limit: int) -> Any:
    if got.truncated:
        raise GithubError(
            f"The answer of GitHub is larger than the limit of {limit} bytes", "refused"
        )
    try:
        return json.loads(got.text)
    except ValueError:
        raise GithubError("GitHub did not answer with JSON", "unavailable") from None


def _of_one(
    shape: Callable[[Mapping[str, Any], int], dict[str, Any]],
) -> Callable[[Mapping[str, Any]], dict[str, Any]]:
    """The shape of *one* object: its text is kept whole (:data:`WHOLE_BODY_CHARS`), where a list cuts every text to a survey."""
    return lambda o: shape(o, content_chars())


def _list(items: Any, shape: Callable[[Mapping[str, Any]], dict[str, Any]]) -> NodeResult:
    if not isinstance(items, list):
        raise GithubError("GitHub did not answer with a list", "unavailable")
    shaped = [shape(i) for i in items if isinstance(i, dict)]
    most = whole_value_bytes()
    kept, truncated = _fit_items(shaped, most)
    data = {"items": kept, "count": len(kept), "truncated": truncated}
    result = NodeResult("pass", output=json.dumps(kept, ensure_ascii=False), data=data)
    if truncated:
        result.reason = (
            f"Note: {len(shaped) - len(kept)} of {len(shaped)} items are left out: the texts of the page are more than the "
            f"{most // 1024} KiB a run keeps whole. Set Limit lower to read fewer items"
        )
    return result


def _object(item: Any, shape: Callable[[Mapping[str, Any]], dict[str, Any]]) -> NodeResult:
    if not isinstance(item, dict):
        raise GithubError("GitHub did not answer with an object", "unavailable")
    data = shape(item)
    return NodeResult("pass", output=json.dumps(data, ensure_ascii=False), data=data)


def _decoded(item: Mapping[str, Any]) -> tuple[str, str, bool]:
    """(the whole text, what ``data`` keeps of it, whether that was cut) of base64 content of the contents API."""
    if item.get("encoding") != "base64":
        raise GithubError(
            "GitHub does not return files over 1 MB through the contents API", "refused"
        )
    try:
        text = base64.b64decode(str(item.get("content") or "")).decode("utf-8", errors="replace")
    except (binascii.Error, ValueError):
        raise GithubError("The content of the file could not be read", "unavailable") from None
    return text, text, False


def _file(item: Any) -> NodeResult:
    if isinstance(item, list):
        return _list(item, _shape_entry)
    if not isinstance(item, dict) or item.get("type") not in ("file", "symlink", "submodule"):
        raise GithubError("GitHub did not answer with a file", "unavailable")
    text, kept, cut = _decoded(item)
    facts = {
        "name": item.get("name"),
        "path": item.get("path"),
        "type": item.get("type"),
        "size": item.get("size"),
        "sha": item.get("sha"),
        "html_url": item.get("html_url"),
        "content": kept,
        "truncated": cut,
    }
    return NodeResult("pass", output=text, data=facts)


def _license(item: Any) -> NodeResult:
    if not isinstance(item, dict):
        raise GithubError("GitHub did not answer with an object", "unavailable")
    text, kept, cut = _decoded(item)
    about = item.get("license") or {}
    facts = {
        "name": about.get("name"),
        "spdx_id": about.get("spdx_id"),
        "path": item.get("path"),
        "html_url": item.get("html_url"),
        "content": kept,
        "truncated": cut,
    }
    return NodeResult("pass", output=text, data=facts)


def _diff(got: Exchange) -> NodeResult:
    return NodeResult(
        "pass",
        output=got.text,
        data={"diff": got.text, "truncated": got.truncated},
    )


def _written(data: dict[str, Any]) -> NodeResult:
    """A write's result: its facts with ``url`` (the address of what was made or changed), which is also the output."""
    data = {**data, "url": data.get("html_url")}
    return NodeResult("pass", output=str(data.get("url") or ""), data=data)


def _file_written(item: Any, operation: str) -> NodeResult:
    item = item if isinstance(item, dict) else {}
    content, commit = item.get("content") or {}, item.get("commit") or {}
    data = {
        "path": content.get("path"),
        "sha": content.get("sha"),
        "deleted": operation == "Delete file",
        "commit_sha": commit.get("sha"),
        "commit_url": commit.get("html_url"),
        "url": content.get("html_url") or commit.get("html_url"),
    }
    return NodeResult("pass", output=str(data["url"] or ""), data=data)


def _invited(got: Exchange, config: Mapping[str, Any], view: RunView, limit: int) -> NodeResult:
    """201: an invitation was sent; 204: the account already had access (or, a member of the organization, was added)."""
    invitee = _account(config, view)
    permission = str(config.get("permission") or "pull")
    if got.status == 204 or not got.text.strip():
        data: dict[str, Any] = {
            "id": None,
            "invitee": invitee,
            "permission": permission,
            "invited": False,
            "url": None,
        }
        return NodeResult("pass", output=f"{invitee} already has access", data=data)
    item = _json(got, limit)
    item = item if isinstance(item, dict) else {}
    data = {
        "id": item.get("id"),
        "invitee": _login(item.get("invitee")) or invitee,
        "permission": item.get("permissions") or permission,
        "invited": True,
        "url": item.get("html_url"),
    }
    return NodeResult("pass", output=str(data["url"] or ""), data=data)


#: How the answer of each reading operation (and of a write with an object back) becomes the result.
_READ_RESULTS: dict[str, Callable[[Any], NodeResult]] = {
    "Get repository": lambda p: _object(p, _shape_repository),
    "Get profile": lambda p: _object(p, _shape_profile),
    "Get license": _license,
    "List popular paths": lambda p: _list(p, _shape_path),
    "List referrers": lambda p: _list(p, _shape_referrer),
    "List organization repositories": lambda p: _list(p, _shape_repository),
    "List user repositories": lambda p: _list(p, _shape_repository),
    "Get issue": lambda p: _object(p, _of_one(_shape_issue)),
    "List pull requests": lambda p: _list(p, _shape_pull),
    "Get pull request": lambda p: _object(p, _of_one(_shape_pull)),
    "List pull request files": lambda p: _list(p, _shape_pull_file),
    "Get file": _file,
    "List comments": lambda p: _list(p, _shape_comment),
    "Get release": lambda p: _object(p, _of_one(_shape_release)),
    "List releases": lambda p: _list(p, _shape_release),
    "Get review": lambda p: _object(p, _of_one(_shape_review)),
    "List reviews": lambda p: _list(p, _shape_review),
    "Create comment": lambda p: _written(_of_one(_shape_comment)(p if isinstance(p, dict) else {})),
    "Create issue": lambda p: _written(_of_one(_shape_issue)(p if isinstance(p, dict) else {})),
    "Edit issue": lambda p: _written(_of_one(_shape_issue)(p if isinstance(p, dict) else {})),
    "Create pull request": lambda p: _written(
        _of_one(_shape_pull)(p if isinstance(p, dict) else {})
    ),
    "Update pull request": lambda p: _written(
        _of_one(_shape_pull)(p if isinstance(p, dict) else {})
    ),
    "Create release": lambda p: _written(_of_one(_shape_release)(p if isinstance(p, dict) else {})),
    "Update release": lambda p: _written(_of_one(_shape_release)(p if isinstance(p, dict) else {})),
}


def _result(
    operation: str, got: Exchange, limit: int, config: Mapping[str, Any], view: RunView
) -> NodeResult:
    if operation == "Get pull request diff":
        return _diff(got)
    if operation == "Lock issue":  # 204, no body
        number = int(_number(config, view))
        reason = str(config.get("lock_reason") or "resolved")
        return NodeResult(
            "pass",
            output=f"#{number} locked",
            data={"number": number, "locked": True, "lock_reason": reason},
        )
    if operation == "Invite user":
        return _invited(got, config, view, limit)
    if operation == "Delete release":  # 204, no body
        release = int(_whole(config, "release_id", "release ID", view))
        return NodeResult(
            "pass", output=f"release {release} deleted", data={"id": release, "deleted": True}
        )
    parsed = _json(got, limit)
    if operation == "List issues":
        # GitHub's list of issues holds pull requests too
        issues = (
            [i for i in parsed if isinstance(i, dict) and "pull_request" not in i]
            if isinstance(parsed, list)
            else parsed
        )
        return _list(issues, _shape_issue)
    if operation in ("Create review", "Update review"):
        data = {
            **_of_one(_shape_review)(parsed if isinstance(parsed, dict) else {}),
            "number": int(_number(config, view)),
        }
        return _written(data)
    if operation in ("Create file", "Edit file", "Delete file"):
        return _file_written(parsed, operation)
    return _READ_RESULTS[operation](parsed)


async def run_github(
    config: Mapping[str, Any],
    *,
    token: str | None,
    view: RunView | None = None,
    operator_allows_private: bool,
    response_limit_bytes: int,
    protected_branches: Collection[str] = (),
) -> NodeResult:
    """Do what the node's operation says; the result passes when GitHub answers with what was asked for.

    ``protected_branches``: the operator's names that a branch write never moves or deletes (``OPENARTIFACT_EXTERNAL_AGENTS_PROTECTED_BRANCHES``)."""
    view = view or RunView()
    operation = str(config.get("operation") or "Get repository")
    started = time.monotonic()
    timeout = float(config.get("timeout_seconds") or 30)
    needs_sha = operation in ("Edit file", "Delete file")
    plan: _BranchPlan | None = None
    branch_read: _BranchRead | None = None
    first: _Request | None = None
    request: _Request = ("GET", "", {}, None)  # a branch operation makes its own requests
    try:
        # every value is checked (and a write's switch) before anything is sent
        if operation in BRANCH_WRITES:
            plan = _branch_plan(config, view, operation, tuple(protected_branches))
        elif operation in BRANCH_READS:
            branch_read = _branch_read_plan(config, view, operation)
        else:
            first = _sha_request(config, view) if needs_sha else None
            request = _request(config, view, operation, sha="pending" if needs_sha else None)
    except (GithubError, ContextError) as error:
        return failed(
            str(error), kind=error.kind if isinstance(error, GithubError) else "invalid_input"
        )
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": _USER_AGENT,
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    async def call(request: _Request, explain: _Explain | None = None) -> Exchange:
        how, where, more, payload = request
        got = await guarded_exchange(
            how,
            where,
            {**headers, **more},
            payload,
            timeout=timeout,
            limit=response_limit_bytes,
            allow_private=operator_allows_private,
        )
        if not 200 <= got.status < 300:
            raise (explain(got) if explain else None) or _refusal(got, config, view)
        return got

    try:
        async with asyncio.timeout(timeout):
            if plan is not None:
                base = f"{_api_base(config)}/repos/{plan.repository}"
                result = await _write_branch(plan, base, call, response_limit_bytes)
            elif branch_read is not None:
                base = f"{_api_base(config)}/repos/{branch_read.repository}"
                result = await _read_branch(
                    branch_read, base, call, response_limit_bytes, tuple(protected_branches)
                )
            else:
                if first is not None:
                    current = _json(await call(first), response_limit_bytes)
                    if (
                        not isinstance(current, dict)
                        or current.get("type") != "file"
                        or not current.get("sha")
                    ):
                        raise GithubError(f"{operation} works on a file: the path is not one")
                    request = _request(config, view, operation, sha=str(current["sha"]))
                got = await call(request)
                result = _result(operation, got, response_limit_bytes, config, view)
    except GithubError as error:
        return failed(str(error), kind=error.kind, duration=time.monotonic() - started)
    except AddressRefusedError as error:
        return failed(str(error), kind="refused", duration=time.monotonic() - started)
    except ConnectFailedError as error:
        return failed(str(error), kind="unavailable", duration=time.monotonic() - started)
    except TimeoutError:
        return failed(
            f"Timeout after {timeout:g} s", kind="timeout", duration=time.monotonic() - started
        )
    except ValueError:
        return failed(
            "The API address is not valid",
            kind="invalid_input",
            duration=time.monotonic() - started,
        )
    except httpx.HTTPError as error:
        return failed(
            f"The request failed ({type(error).__name__})",
            kind="unavailable",
            duration=time.monotonic() - started,
        )
    result.duration = time.monotonic() - started
    return result
