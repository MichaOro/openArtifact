"""Reading GitHub for the assistant (card #290, ADR-125 addendum): the one way the reading GitHub tools reach the network.

The host and the base address are fixed in code (:data:`BASE`); the user and the model choose only the repository, the path and the
numbers, and every such value is checked before it becomes a part of an address. The request goes through the guarded path of the
HTTP node (``engine.http_runner.guarded_exchange``: every address of the host vetted and pinned, no redirect, no proxy, a capped
body), is always a ``GET``, and is bounded in size and time. Nothing here writes.

A token is sent only when the user assigned a credential to the assistant (Settings > Personal > Assistant) and only to this host.
It is read from the stored credentials at the call, put in the one header and nowhere else: not in the answer, not in an error, not in
a notice. Without a token GitHub allows about 60 calls an hour; when the limit is reached the call refuses with the time it works
again (``X-RateLimit-Reset``) and posts a notice (``assistant/notices.py``) that the window shows.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote, urlencode

import httpx
from sqlalchemy import select

from openartifact.assistant.notices import GITHUB_RATE_LIMIT, stamp
from openartifact.assistant.tool import AssistantToolError, ToolContext
from openartifact.engine.http_runner import (
    AddressRefusedError,
    ConnectFailedError,
    guarded_exchange,
)
from openartifact.models.credentials import Credential

#: The fixed host and base address. A constant, not a setting: neither the user nor the model can choose another.
HOST = "api.github.com"
BASE = f"https://{HOST}"
#: The repository the tools use when none is named: the application's own.
DEFAULT_REPOSITORY = "MichaOro/openArtifact"
TIMEOUT_SECONDS = 20
#: The most one answer of GitHub is read (a file of 1 MB is about 1.4 MB as base64 in JSON).
RESPONSE_LIMIT_BYTES = 1_572_864
USER_AGENT = "OpenArtifact-assistant"
#: A tool answer is cut at 16 KiB by the toolbox; the texts a tool keeps stay well below it. A text longer than this (a file, the body of an issue or of a release, a
#: comment) comes in parts of this size: the answer says where the part ends and the call continues there with ``offset`` (ADR-142, second pass), so the whole text is
#: reachable.
TEXT_LIMIT_CHARS = 8000
#: What a *survey* shows of a body (a list of search results): a preview, the whole text is one ``github_get_issue`` away.
BODY_LIMIT_CHARS = 2000
CUT_MARK = "…[cut]"

_REPOSITORY = re.compile(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}")
_GIT_NAME = re.compile(r"[^\s\x00-\x1f\x7f~^?*\[\\:]+")
_TAG = re.compile(r"[A-Za-z0-9_./+-]{1,100}")


def clip(text: Any, limit: int) -> Any:
    """``text`` cut to ``limit`` characters with a mark; anything that is not a string is returned as it is."""
    if isinstance(text, str) and len(text) > limit:
        return text[:limit] + CUT_MARK
    return text


def offset_of(value: Any) -> int:
    """The ``offset`` argument of a call: a whole number of characters from 0 (the default)."""
    if value in (None, ""):
        return 0
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise AssistantToolError("invalid: offset is a whole number of characters from 0")
    return value


def part_of(text: str, offset: int, name: str = "text") -> dict[str, Any]:
    """The part of ``text`` from ``offset`` (at most :data:`TEXT_LIMIT_CHARS` characters) as the fields an answer carries it in: ``name``, ``NAME_length``,
    ``NAME_truncated`` and ``next_offset`` (``None`` when the text ends in this part), so a model reads a long text to its end."""
    part = text[offset : offset + TEXT_LIMIT_CHARS]
    end = offset + len(part)
    more = end < len(text)
    return {
        name: part,
        f"{name}_length": len(text),
        f"{name}_truncated": more,
        "next_offset": end if more else None,
    }


def repository(value: Any) -> str:
    """``owner/name`` checked; empty gives the application's own repository."""
    text = str(value or "").strip() or DEFAULT_REPOSITORY
    if not _REPOSITORY.fullmatch(text) or any(part in (".", "..") for part in text.split("/")):
        raise AssistantToolError(
            "invalid: a repository is written owner/name, like MichaOro/openArtifact"
        )
    return text


def file_path(value: Any, *, needed: bool = False) -> str:
    """The path inside a repository, percent-encoded segment by segment; ``..`` and a leading ``/`` are refused."""
    text = str(value or "").strip()
    if text.startswith("/"):
        raise AssistantToolError("invalid: a path must not start with /")
    segments = [s for s in text.split("/") if s != ""]
    if any(s in (".", "..") for s in segments) or "\x00" in text:
        raise AssistantToolError("invalid: a path must not contain '..'")
    if needed and not segments:
        raise AssistantToolError("invalid: the path of a file is needed")
    return "/".join(quote(s, safe="") for s in segments)


def git_ref(value: Any) -> str:
    """A branch, a tag or a commit (empty: the default branch)."""
    text = str(value or "").strip()
    if text and (len(text) > 200 or not _GIT_NAME.fullmatch(text) or ".." in text):
        raise AssistantToolError("invalid: the ref is not a usable branch, tag or commit")
    return text


def tag_name(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if not _TAG.fullmatch(text) or ".." in text:
        raise AssistantToolError("invalid: the tag is not usable")
    return quote(text, safe="/")


def number(value: Any) -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, int | str)
        or not str(value).strip().isdigit()
    ):
        raise AssistantToolError("invalid: the number is a whole number such as 42")
    n = int(str(value).strip())
    if not 1 <= n <= 999_999_999:
        raise AssistantToolError("invalid: the number is a whole number such as 42")
    return n


def count(value: Any, default: int = 10, high: int = 30) -> int:
    """How many items a list holds: a whole number from 1 to ``high``."""
    if value in (None, ""):
        return default
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= high:
        raise AssistantToolError(f"invalid: the count is a whole number from 1 to {high}")
    return value


async def _token(ctx: ToolContext) -> tuple[str | None, str | None]:
    """(the token, a note). The token only when a credential is assigned and its value can be read; the note says why not otherwise."""
    if not ctx.github_credential:
        return None, None
    async with ctx.session() as db:
        found = await db.scalar(select(Credential).where(Credential.name == ctx.github_credential))
    value = (
        (await ctx.secret_values()).get(ctx.github_credential) if found and found.enabled else None
    )
    if not value:
        return None, (
            "the credential assigned to the assistant is not available (deleted, switched off or empty); "
            "the call went out without a token"
        )
    return value, None


def _reset(headers: httpx.Headers) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(headers.get("x-ratelimit-reset", "")), UTC)
    except (ValueError, OverflowError, OSError):
        pass
    try:
        seconds = int(headers.get("retry-after", ""))
    except ValueError:
        return None
    return datetime.fromtimestamp(datetime.now(UTC).timestamp() + max(seconds, 0), UTC)


def _is_rate_limit(status: int, headers: httpx.Headers) -> bool:
    return status in (403, 429) and (
        headers.get("x-ratelimit-remaining") == "0" or "retry-after" in headers
    )


def _rate_limited(ctx: ToolContext, headers: httpx.Headers, used_token: bool) -> AssistantToolError:
    when = _reset(headers)
    if ctx.notices is not None:
        ctx.notices.post(GITHUB_RATE_LIMIT, resets_at=when, token=used_token)
    what = (
        "the limit of the assigned token"
        if used_token
        else "GitHub's limit for calls without a token"
    )
    again = (
        f"works again from {stamp(when)} (UTC)"
        if when
        else "should work again in about an hour (GitHub did not say when)"
    )
    return AssistantToolError(
        f"rate_limited: {what} is reached, so GitHub cannot be read now; it {again}. "
        "Tell the user that you cannot act on GitHub until then; do not retry before."
    )


async def get(
    ctx: ToolContext,
    route: str,
    query: Mapping[str, Any] | None = None,
    *,
    needs_token: bool = False,
) -> tuple[Any, bool]:
    """One GET of GitHub's REST API: (the parsed JSON, whether a token was used). ``route`` starts with ``/``.

    Raises :class:`AssistantToolError` with the reason in plain words (never the token, never GitHub's own text)."""
    token, note = await _token(ctx)
    if needs_token and token is None:
        raise AssistantToolError(
            "needs_token: this search needs a GitHub token. The user can add a GitHub access token in Credentials "
            "and assign it to the assistant in Settings > Personal > Assistant"
            + (f" ({note})" if note else "")
        )
    url = (ctx.github_base or BASE) + route + (f"?{urlencode(dict(query))}" if query else "")
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": USER_AGENT,
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            got = await guarded_exchange(
                "GET",
                url,
                headers,
                None,
                timeout=float(TIMEOUT_SECONDS),
                limit=RESPONSE_LIMIT_BYTES,
                allow_private=ctx.github_base is not None,
            )
    except (AddressRefusedError, ConnectFailedError, ValueError):
        raise AssistantToolError("unavailable: GitHub could not be reached") from None
    except TimeoutError:
        raise AssistantToolError(
            f"unavailable: GitHub did not answer within {TIMEOUT_SECONDS} seconds"
        ) from None
    except httpx.HTTPError as error:
        raise AssistantToolError(
            f"unavailable: GitHub could not be reached ({type(error).__name__})"
        ) from None
    status = got.status
    if _is_rate_limit(status, got.headers):
        raise _rate_limited(ctx, got.headers, token is not None)
    if status == 401:
        raise AssistantToolError(
            "refused: GitHub did not accept the token assigned to the assistant (HTTP 401); the user checks it in Credentials"
            if token
            else "refused: GitHub asks for a token for this call (HTTP 401)"
        )
    if status == 404:
        raise AssistantToolError(
            "not_found: GitHub has no such repository, path, ref or number, or it is private"
            + ("" if token else " (no token is assigned, so only public data is visible)")
        )
    if status == 403:
        raise AssistantToolError("refused: GitHub refused the request (HTTP 403)")
    if 300 <= status < 400:
        raise AssistantToolError(
            f"refused: GitHub redirected the request (HTTP {status}), for example for a repository that was renamed; use the new name"
        )
    if not 200 <= status < 300:
        raise AssistantToolError(f"unavailable: GitHub answered HTTP {status}")
    if got.truncated:
        raise AssistantToolError("too_large: the answer of GitHub is larger than the tool reads")
    try:
        return json.loads(got.text), token is not None
    except ValueError:
        raise AssistantToolError("unavailable: GitHub did not answer with JSON") from None


def login(user: Any) -> str | None:
    return str(user["login"]) if isinstance(user, dict) and user.get("login") else None


def shape_issue(o: Mapping[str, Any], body_limit: int | None = BODY_LIMIT_CHARS) -> dict[str, Any]:
    """The facts of an issue; its body is a preview of ``body_limit`` characters (``None``: no body, the caller reads it in parts)."""
    shaped = {
        "number": o.get("number"),
        "title": clip(o.get("title"), 300),
        "state": o.get("state"),
        "is_pull_request": "pull_request" in o,
        "author": login(o.get("user")),
        "labels": [str(x.get("name")) for x in o.get("labels") or [] if isinstance(x, dict)],
        "comments": o.get("comments"),
        "created_at": o.get("created_at"),
        "updated_at": o.get("updated_at"),
        "closed_at": o.get("closed_at"),
        "html_url": o.get("html_url"),
    }
    if body_limit is not None:
        shaped["body"] = clip(o.get("body"), body_limit)
    return shaped


def shape_comment(o: Mapping[str, Any]) -> dict[str, Any]:
    """A comment as a preview of 1000 characters with its ``body_length``; ``github_get_issue`` with ``comment`` and ``offset`` reads it whole."""
    body = o.get("body")
    return {
        "author": login(o.get("user")),
        "created_at": o.get("created_at"),
        "body": clip(body, 1000),
        "body_length": len(body) if isinstance(body, str) else 0,
    }


def shape_release(o: Mapping[str, Any], body_limit: int | None = 1500) -> dict[str, Any]:
    """The facts of a release; its notes are a preview of ``body_limit`` characters (``None``: no notes, the caller reads them in parts)."""
    shaped = {
        "tag": o.get("tag_name"),
        "name": clip(o.get("name"), 200),
        "draft": o.get("draft"),
        "prerelease": o.get("prerelease"),
        "published_at": o.get("published_at"),
        "html_url": o.get("html_url"),
    }
    if body_limit is not None:
        shaped["body"] = clip(o.get("body"), body_limit)
    return shaped


def shape_entry(o: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "name": o.get("name"),
        "path": o.get("path"),
        "type": o.get("type"),
        "size": o.get("size"),
    }


__all__ = [
    "BASE",
    "DEFAULT_REPOSITORY",
    "HOST",
    "RESPONSE_LIMIT_BYTES",
    "TEXT_LIMIT_CHARS",
    "TIMEOUT_SECONDS",
    "clip",
    "count",
    "file_path",
    "get",
    "git_ref",
    "number",
    "offset_of",
    "part_of",
    "repository",
    "tag_name",
]
