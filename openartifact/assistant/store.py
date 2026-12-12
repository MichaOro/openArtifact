"""The storage of assistant sessions: a session and its messages, in the caller's transaction (card #258, ADR-127).

Same shape as the other services: every function works in the session of the caller and flushes but never commits. There is no loop,
no route and no event here (the run is card #268). The store keeps at most ``MAX_SESSIONS`` sessions, a text is cut to ``TEXT_MAX``
characters with a marker, and nothing that names a secret is stored (:func:`openartifact.changes.recorder.clean`).
"""

from __future__ import annotations

import contextlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.changes.recorder import clean
from openartifact.engine.limits import content_chars
from openartifact.models import AssistantMessage, AssistantSession
from openartifact.schemas_common import BODY_MAX_LENGTH

#: The newest sessions that stay; creating one more removes the oldest, with its messages.
MAX_SESSIONS = 50
#: A message text is kept whole up to the length of a content string in effect (ADR-142; ADR-178 addendum 3: ``limits.content_chars()``, the length
#: stored now, read when the text is stored); a longer one is cut and ends with :data:`CUT_MARKER`. It was 20000 for the model and the tools: an answer
#: of the model longer than that came back cut on the next turn, and what the window showed was cut too. ``TEXT_MAX`` is the length at the default sizes.
TEXT_MAX = BODY_MAX_LENGTH
#: The text of the USER, up to what the chat accepts (card #429): the model reads the stored text again on a follow-up (the same bound).
USER_TEXT_MAX = TEXT_MAX
CUT_MARKER = "\n[cut]"
TITLE_MAX = 60
ERROR_MAX = 200
#: The text of the arguments of one tool call.
ARGUMENTS_MAX = 200
TOOL_NAME_MAX = 64
ORIGIN = "assistant"
STATUSES = ("running", "done", "stopped", "failed", "limit")
ROLES = ("user", "assistant", "tool")
PAGE_MAX = 200


class MessageRead(BaseModel):
    seq: int
    role: str
    text: str
    tool_calls: list[dict[str, Any]]
    tokens: int
    #: The split of ``tokens`` for the round of an assistant message; ``None`` for an older message and for one that is no round.
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    created_at: datetime


class SessionRead(BaseModel):
    id: str
    started_at: datetime
    ended_at: datetime | None
    status: str
    origin: str
    title: str
    definition: dict[str, Any]
    tokens_in: int
    tokens_out: int
    error: str | None
    messages: list[MessageRead] | None = None


class SessionNotFoundError(LookupError):
    """No session has this id."""


class MessageNotFoundError(LookupError):
    """The session has no message with this ``seq``."""


def snapshot_of(frozen: dict[str, Any]) -> dict[str, Any]:
    """What a session keeps of its frozen definition (:func:`freeze_assistant`): the provider NAME, the model, the limits, the tools.

    No prompt, no base URL and no secret name.
    """
    provider = frozen.get("provider") or {}
    return {
        "provider": provider.get("name"),
        "model": frozen.get("model"),
        "limits": dict(frozen.get("limits") or {}),
        "tools": list(frozen.get("tools") or []),
        "allow_writes": bool(frozen.get("allow_writes", False)),
    }


def cut_text(text: str, role: str = "assistant") -> str:
    """``text`` as it is stored: at most ``TEXT_MAX`` characters including the marker (``USER_TEXT_MAX`` for the user's own)."""
    limit = content_chars()  # the user's text and the model's: the same length (USER_TEXT_MAX, TEXT_MAX at the default sizes)
    if len(text) <= limit:
        return text
    return text[: limit - len(CUT_MARKER)] + CUT_MARKER


def _safe_definition(definition: dict[str, Any]) -> dict[str, Any]:
    """The definition after :func:`clean`. The numbers under ``limits`` stay as they are: a name like ``token_budget`` says *token*, but
    a number is no secret and :func:`clean` would hide it."""
    limits = definition.get("limits")
    safe = clean({key: value for key, value in definition.items() if key != "limits"})
    if isinstance(limits, dict):
        safe["limits"] = {
            str(key): value
            for key, value in limits.items()
            if isinstance(value, int | float) and not isinstance(value, bool)
        }
    return safe  # type: ignore[no-any-return]


def _title(text: str) -> str:
    one_line = " ".join(text.split())
    return one_line if len(one_line) <= TITLE_MAX else one_line[: TITLE_MAX - 1] + "…"


def _arguments(value: Any) -> str:
    """The arguments of a tool call as short text: values under secret names hidden, cut to ``ARGUMENTS_MAX``."""
    if isinstance(value, str):
        with contextlib.suppress(ValueError):
            value = json.loads(value)
    text = value if isinstance(value, str) else json.dumps(clean(value), ensure_ascii=False)
    return text if len(text) <= ARGUMENTS_MAX else text[: ARGUMENTS_MAX - 1] + "…"


def _tool_call(call: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": str(call.get("name", ""))[:TOOL_NAME_MAX],
        "arguments": _arguments(call.get("arguments", {})),
        "ok": bool(call.get("ok", True)),
    }


def _read(row: AssistantSession, messages: list[AssistantMessage] | None = None) -> SessionRead:
    return SessionRead(
        id=row.id,
        started_at=row.started_at,
        ended_at=row.ended_at,
        status=row.status,
        origin=row.origin,
        title=row.title,
        definition=json.loads(row.definition),
        tokens_in=row.tokens_in,
        tokens_out=row.tokens_out,
        error=row.error,
        messages=None
        if messages is None
        else [
            MessageRead(
                seq=m.seq,
                role=m.role,
                text=m.text,
                tool_calls=json.loads(m.tool_calls),
                tokens=m.tokens,
                prompt_tokens=m.prompt_tokens,
                completion_tokens=m.completion_tokens,
                created_at=m.created_at,
            )
            for m in messages
        ],
    )


async def create_session(
    session: AsyncSession,
    definition: dict[str, Any],
    first_message: str = "",
    *,
    at: datetime | None = None,
) -> SessionRead:
    """Start a session in the caller's transaction (not committed) and keep the newest ``MAX_SESSIONS``.

    ``definition`` is stored after :func:`clean` (build it with :func:`snapshot_of`); ``first_message`` gives the title.
    """
    row = AssistantSession(
        id=str(uuid.uuid4()),
        started_at=at or datetime.now(UTC),
        status="running",
        origin=ORIGIN,
        title=_title(first_message),
        definition=json.dumps(_safe_definition(definition), ensure_ascii=False),
    )
    session.add(row)
    await session.flush()
    await _prune(session)
    return _read(row)


async def _row(session: AsyncSession, session_id: str) -> AssistantSession:
    row = await session.get(AssistantSession, session_id)
    if row is None:
        raise SessionNotFoundError(f"no assistant session {session_id!r}")
    return row


async def append_message(
    session: AsyncSession,
    session_id: str,
    role: str,
    text: str = "",
    *,
    tool_calls: list[dict[str, Any]] | None = None,
    tokens: int = 0,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    at: datetime | None = None,
) -> MessageRead:
    """Add the next message (``seq`` is the highest so far plus one) in the caller's transaction.

    A tool call is ``{"name", "arguments", "ok"}``; its arguments are cut and hide secrets. Raises ``ValueError`` for an unknown role
    and :class:`SessionNotFoundError` for an unknown session.
    """
    if role not in ROLES:
        raise ValueError(f"unknown role {role!r}, expected one of {ROLES}")
    await _row(session, session_id)
    last = await session.scalar(
        select(func.max(AssistantMessage.seq)).where(AssistantMessage.session_id == session_id)
    )
    row = AssistantMessage(
        session_id=session_id,
        seq=(last or 0) + 1,
        role=role,
        text=cut_text(text, role),
        tool_calls=json.dumps([_tool_call(c) for c in tool_calls or []], ensure_ascii=False),
        tokens=max(tokens, 0),
        prompt_tokens=None if prompt_tokens is None else max(prompt_tokens, 0),
        completion_tokens=None if completion_tokens is None else max(completion_tokens, 0),
        created_at=at or datetime.now(UTC),
    )
    session.add(row)
    await session.flush()
    return MessageRead(
        seq=row.seq,
        role=row.role,
        text=row.text,
        tool_calls=json.loads(row.tool_calls),
        tokens=row.tokens,
        prompt_tokens=row.prompt_tokens,
        completion_tokens=row.completion_tokens,
        created_at=row.created_at,
    )


async def update_tool_calls(
    session: AsyncSession, session_id: str, seq: int, tool_calls: list[dict[str, Any]]
) -> None:
    """Replace the calls of a message (the arguments and the outcome are known when the calls are done). The calls are cut and hide
    secrets as in :func:`append_message`. Raises :class:`MessageNotFoundError`."""
    row = await session.scalar(
        select(AssistantMessage).where(
            AssistantMessage.session_id == session_id, AssistantMessage.seq == seq
        )
    )
    if row is None:
        raise MessageNotFoundError(f"no message {seq} in assistant session {session_id!r}")
    row.tool_calls = json.dumps([_tool_call(c) for c in tool_calls], ensure_ascii=False)
    await session.flush()


async def add_tokens(
    session: AsyncSession, session_id: str, tokens_in: int, tokens_out: int
) -> None:
    """Add the tokens of one round to the totals of the session (in the database, so no earlier read can lower them)."""
    done = await session.execute(
        update(AssistantSession)
        .where(AssistantSession.id == session_id)
        .values(
            tokens_in=AssistantSession.tokens_in + max(tokens_in, 0),
            tokens_out=AssistantSession.tokens_out + max(tokens_out, 0),
        )
    )
    if not getattr(done, "rowcount", 0):
        raise SessionNotFoundError(f"no assistant session {session_id!r}")
    await session.flush()


async def finish_session(
    session: AsyncSession,
    session_id: str,
    status: str,
    *,
    tokens_in: int | None = None,
    tokens_out: int | None = None,
    error: str | None = None,
    at: datetime | None = None,
) -> SessionRead:
    """End a session: the final status, the end time and a short error text (cut to ``ERROR_MAX``). The token totals are written round by
    round (:func:`add_tokens`); numbers given here only raise them, they never set them back."""
    if status not in STATUSES or status == "running":
        raise ValueError(f"a session ends as one of {STATUSES[1:]}, got {status!r}")
    row = await _row(session, session_id)
    row.status = status
    row.ended_at = at or datetime.now(UTC)
    row.tokens_in = max(row.tokens_in, tokens_in or 0)
    row.tokens_out = max(row.tokens_out, tokens_out or 0)
    row.error = None if error is None else error[:ERROR_MAX]
    await session.flush()
    return _read(row)


async def reopen_session(session: AsyncSession, session_id: str) -> None:
    """Set a finished session back to ``running`` for the next user message (card #268); the token totals stay."""
    row = await _row(session, session_id)
    row.status = "running"
    row.ended_at = None
    row.error = None
    await session.flush()


async def close_running(session: AsyncSession, error: str, *, at: datetime | None = None) -> int:
    """Close every session that is still ``running`` as ``failed`` with ``error`` (a crash or restart left it); returns how many."""
    done = await session.execute(
        update(AssistantSession)
        .where(AssistantSession.status == "running")
        .values(status="failed", ended_at=at or datetime.now(UTC), error=error[:ERROR_MAX])
    )
    await session.flush()
    return int(getattr(done, "rowcount", 0) or 0)


async def list_sessions(
    session: AsyncSession, *, limit: int = 20, offset: int = 0
) -> list[SessionRead]:
    """The sessions without their messages, newest first, ``limit`` 1 to ``PAGE_MAX``."""
    limit = min(max(limit, 1), PAGE_MAX)
    rows = await session.scalars(
        select(AssistantSession)
        .order_by(AssistantSession.started_at.desc(), AssistantSession.id.desc())
        .limit(limit)
        .offset(max(offset, 0))
    )
    return [_read(row) for row in rows]


async def get_session(session: AsyncSession, session_id: str) -> SessionRead:
    """One session with its messages in order. Raises :class:`SessionNotFoundError`."""
    row = await _row(session, session_id)
    messages = await session.scalars(
        select(AssistantMessage)
        .where(AssistantMessage.session_id == session_id)
        .order_by(AssistantMessage.seq)
    )
    return _read(row, list(messages))


async def delete_session(session: AsyncSession, session_id: str) -> None:
    """Remove a session; its messages go with it (``ON DELETE CASCADE``). Raises :class:`SessionNotFoundError`."""
    row = await _row(session, session_id)
    await session.delete(row)
    await session.flush()


async def delete_finished(session: AsyncSession) -> int:
    """Remove every session that is not running, with its messages (``ON DELETE CASCADE``); returns how many.

    One statement, so a session that is running stays whatever happens meanwhile; a running one is never touched.
    """
    done = await session.execute(
        delete(AssistantSession).where(AssistantSession.status != "running")
    )
    await session.flush()
    return int(getattr(done, "rowcount", 0) or 0)


async def _prune(session: AsyncSession) -> None:
    """Delete the oldest sessions beyond ``MAX_SESSIONS``; the messages follow by the cascade."""
    total = await session.scalar(select(func.count()).select_from(AssistantSession))
    excess = (total or 0) - MAX_SESSIONS
    if excess <= 0:
        return
    oldest = (
        select(AssistantSession.id)
        .order_by(AssistantSession.started_at, AssistantSession.id)
        .limit(excess)
    )
    await session.execute(delete(AssistantSession).where(AssistantSession.id.in_(oldest)))
