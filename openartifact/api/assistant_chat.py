"""``/api/assistant/*``: the conversation with the assistant, reachable ONLY from the application window (card #262, ADR-127 addendum).

The sessions of ``assistant/session.py`` are started, continued, stopped, read and deleted here, and a start is confirmed here (card #271).
Only the browser's router (``/api``) mounts it: not ``/api/v1``, not the MCP server. Every route has the dependency :func:`browser_only`,
which refuses a request that carries a Bearer header (the existing ``security.principal`` is set for exactly those: "only a bearer header
makes a principal, a session cookie is the browser"), also with a valid token. The answer to a message is not a stream: a start returns
the id at once and the page reads the transcript with ``GET .../{id}`` until the status is no longer ``running``.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator

from openartifact.api.contract import GATED, errors
from openartifact.api.deps import SessionDep
from openartifact.assistant import session as run
from openartifact.assistant import store, ui_context
from openartifact.assistant.config import AssistantError
from openartifact.assistant.session import AssistantBusyError, AssistantStateError
from openartifact.assistant.start_grant import grant_start
from openartifact.engine import stop_switch
from openartifact.engine.limits import ContentText
from openartifact.schemas_common import BODY_MAX_LENGTH
from openartifact.security import principal

#: The longest message the assistant takes from the window: the system's own write limit for a card body and a comment (card #429), the
#: content length in effect (``ContentText``); this is its value at the default sizes (ADR-178 addendum 3).
MESSAGE_MAX = BODY_MAX_LENGTH
REFUSED = "The assistant is only available from the application window."

DESCRIPTION = (
    "The assistant (ADR-125, ADR-127) is reachable from the application window only: a request with an ``Authorization: Bearer`` header "
    "(an API token, also a valid one) is refused with ``403``, and these routes are neither on ``/api/v1`` nor in the MCP server. "
    "One session runs at a time (``409`` otherwise)."
)


async def browser_only() -> None:
    """Refuse every request that carries a Bearer token. The browser (a session cookie) and an instance without any token (open mode)
    have no principal and pass."""
    if principal.get() is not None:
        raise HTTPException(403, REFUSED)


class MessageWrite(BaseModel):
    message: ContentText = Field(
        min_length=1,
        description="The user's message (1 character up to the content length in effect, Settings > Personal > Execution, Content length)",
    )

    @field_validator("message")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("The message is empty")
        return value


class FollowUpWrite(MessageWrite):
    confirm_start: bool = Field(
        default=False,
        description="The user's click on Confirm: the new run may start ONE pipeline (the token is for this run only)",
    )


class SessionState(BaseModel):
    id: str
    status: str


class HistoryCleared(BaseModel):
    deleted: int


class SessionSummary(BaseModel):
    id: str
    title: str
    status: str
    started_at: datetime
    ended_at: datetime | None
    tokens_in: int
    tokens_out: int


class ToolCallRead(BaseModel):
    name: str
    arguments: str
    ok: bool


class ChatMessageRead(BaseModel):
    seq: int
    role: str
    text: str
    tool_calls: list[ToolCallRead]
    tokens: int
    #: The split of ``tokens`` for the round of an assistant message; ``None`` for an older message, a message that is no round and a provider that gave none.
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    created_at: datetime


class NoticeRead(BaseModel):
    kind: str
    resets_at: str | None
    token: bool


class SessionTranscript(SessionSummary):
    error: str | None
    notices: list[NoticeRead]
    messages: list[ChatMessageRead]


def _summary(found: store.SessionRead) -> dict[str, Any]:
    return {
        "id": found.id,
        "title": found.title,
        "status": found.status,
        "started_at": found.started_at,
        "ended_at": found.ended_at,
        "tokens_in": found.tokens_in,
        "tokens_out": found.tokens_out,
    }


def _refusal(error: Exception) -> HTTPException:
    if isinstance(error, AssistantBusyError | AssistantStateError):
        return HTTPException(409, str(error))
    if isinstance(error, AssistantError):
        # the emergency stop is a state of the instance, a definition that cannot run is the caller's to fix
        return HTTPException(409 if str(error) == stop_switch.MESSAGE else 422, str(error))
    if isinstance(error, store.SessionNotFoundError):
        return HTTPException(404, "No such session")
    if isinstance(error, ValueError):
        return HTTPException(422, str(error))
    raise error


def build_assistant_chat_router(prefix: str, tags: Sequence[str]) -> APIRouter:
    router = APIRouter(
        prefix=f"{prefix}/assistant",
        tags=list(tags),
        responses=GATED,
        dependencies=[Depends(browser_only)],
    )

    async def found(session: SessionDep, session_id: str) -> store.SessionRead:
        try:
            return await store.get_session(session, session_id)
        except store.SessionNotFoundError as error:
            raise _refusal(error) from None

    @router.post(
        "/sessions",
        status_code=201,
        response_model=SessionState,
        name="start_assistant_session",
        summary="Start an assistant session",
        description=DESCRIPTION
        + " Starts a session with the first message and returns its id at once; the run goes on in the background. "
        "``409`` while a session runs or the emergency stop is on, ``422`` for a message that is empty or longer than 4000 characters "
        "or an assistant that is not set up (no provider or model).",
        responses=errors(409, 422, write=True, body=True),
    )
    async def start_session(payload: MessageWrite, request: Request) -> SessionState:
        try:
            session_id = await run.start_session(request.app, payload.message)
        except (AssistantBusyError, AssistantError, ValueError) as error:
            raise _refusal(error) from None
        request.state.assistant_session_id = (
            session_id  # for the security event of the start (api/audit.py)
        )
        return SessionState(id=session_id, status="running")

    @router.post(
        "/sessions/{session_id}/messages",
        status_code=202,
        response_model=SessionState,
        name="send_assistant_message",
        summary="Send a message to a finished assistant session",
        description=DESCRIPTION
        + " Continues a session that is not running; the answer is read from the transcript. ``409`` while this or another session runs. "
        "``confirm_start: true`` is the user's click on Confirm (card #275): the new run holds a token for ONE start of a pipeline, "
        "granted before its first model turn and revoked when that run ends; a message without the flag carries no token.",
        responses=errors(404, 409, 422, write=True, body=True),
    )
    async def send_message(
        session_id: str, payload: FollowUpWrite, request: Request
    ) -> SessionState:
        try:
            await run.send_message(
                request.app, session_id, payload.message, confirm_start=payload.confirm_start
            )
        except (
            AssistantBusyError,
            AssistantStateError,
            AssistantError,
            store.SessionNotFoundError,
            ValueError,
        ) as error:
            raise _refusal(error) from None
        if payload.confirm_start:  # a confirmation is a security event, here as on confirm-start (the audit middleware reads no body)
            await request.app.state.security_log.record(
                "assistant.confirm_start",
                "ok",
                session_id,
                {"with_message": True, "channel": "assistant", "session_id": session_id},
            )
        return SessionState(id=session_id, status="running")

    @router.post(
        "/sessions/{session_id}/stop",
        response_model=SessionState,
        name="stop_assistant_session",
        summary="Stop the running assistant session",
        description=DESCRIPTION
        + " Ends the run cleanly and returns once the transcript so far is stored; ``409`` when the session does not run.",
        responses=errors(404, 409, 422, write=True),
    )
    async def stop_session(session_id: str, request: Request, session: SessionDep) -> SessionState:
        await found(session, session_id)
        if not await run.stop_session(request.app, session_id):
            raise HTTPException(409, "The session is not running")
        session.expire_all()  # the run has written the end meanwhile, in a session of its own
        return SessionState(id=session_id, status=(await found(session, session_id)).status)

    @router.post(
        "/sessions/{session_id}/confirm-start",
        response_model=SessionState,
        name="confirm_assistant_start",
        summary="Confirm a start of a pipeline by the assistant",
        description=DESCRIPTION
        + " The user's click that allows the running session ONE start of a pipeline (card #271); the token expires after ten minutes "
        "and with the end of the run. ``404`` for an unknown session, ``409`` when the session does not run.",
        responses=errors(404, 409, 422, write=True),
    )
    async def confirm_start(session_id: str, request: Request, session: SessionDep) -> SessionState:
        current = await found(session, session_id)
        if current.status != "running" or not run.is_running(request.app, session_id):
            raise HTTPException(409, "The session is not running")
        grant_start(session_id)
        return SessionState(id=session_id, status=current.status)

    @router.post(
        "/sessions/{session_id}/ui-context",
        status_code=204,
        name="answer_assistant_ui_context",
        summary="Answer the assistant's request for the screen",
        description=DESCRIPTION
        + " The page's answer to ``assistant.context_request`` (card #289): the path, the title, the open card or pipeline, the open node "
        "and the texts in view, of a fixed shape. It is taken only while the running session waits for exactly this ``request_id``, once; "
        "``409`` otherwise (nothing was asked, or it was answered already). Nothing is stored.",
        responses=errors(404, 409, 422, write=True, body=True),
    )
    async def answer_ui_context(
        session_id: str, payload: ui_context.ScreenAnswer, session: SessionDep
    ) -> None:
        await found(session, session_id)
        report = ui_context.ScreenReport(**payload.model_dump(exclude={"request_id"}))
        if not ui_context.deliver(session_id, payload.request_id, report):
            raise HTTPException(409, "No screen context was asked for")

    @router.get(
        "/sessions",
        response_model=list[SessionSummary],
        name="list_assistant_sessions",
        summary="List the assistant sessions",
        description=DESCRIPTION + " Newest first, at most 50 are kept.",
        responses=errors(422),
    )
    async def list_sessions(
        session: SessionDep,
        limit: Annotated[int, Query(ge=1, le=store.PAGE_MAX)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[SessionSummary]:
        rows = await store.list_sessions(session, limit=limit, offset=offset)
        return [SessionSummary(**_summary(row)) for row in rows]

    @router.get(
        "/sessions/{session_id}",
        response_model=SessionTranscript,
        name="get_assistant_session",
        summary="Read an assistant session with its transcript",
        description=DESCRIPTION
        + " The messages in order (``user``, ``assistant`` with its ``tool_calls`` whose arguments are cut, and ``tool`` results); "
        "poll it while the ``status`` is ``running``. ``error`` is a short text when the session failed or was stopped. ``notices`` are the small "
        "facts in force now that the window shows beside the conversation (card #290): ``kind`` ``github_rate_limit`` (the reading GitHub tools "
        "reached GitHub's limit; ``resets_at`` is the UTC time they work again, ``null`` when GitHub did not say, ``token`` whether the limit "
        "was the assigned token's); a notice ends by itself.",
        responses=errors(404, 422),
    )
    async def get_session(
        session_id: str, request: Request, session: SessionDep
    ) -> SessionTranscript:
        row = await found(session, session_id)
        board = getattr(request.app.state, "assistant_notices", None)
        return SessionTranscript(
            **_summary(row),
            error=row.error,
            notices=[NoticeRead(**n) for n in board.active()] if board else [],
            messages=[ChatMessageRead(**m.model_dump()) for m in row.messages or []],
        )

    @router.delete(
        "/sessions/{session_id}",
        status_code=204,
        name="delete_assistant_session",
        summary="Delete a finished assistant session",
        description=DESCRIPTION + " ``409`` for a session that runs: stop it first.",
        responses=errors(404, 409, 422, write=True),
    )
    async def delete_session(session_id: str, session: SessionDep) -> None:
        row = await found(session, session_id)
        if row.status == "running":
            raise HTTPException(409, "The session is running: stop it first")
        await store.delete_session(session, session_id)
        await session.commit()

    @router.delete(
        "/sessions",
        response_model=HistoryCleared,
        name="clear_assistant_history",
        summary="Delete every finished assistant session",
        description=DESCRIPTION
        + " Removes all sessions that are not running, with their transcripts, in one step, and returns how many; a session that runs "
        "is never removed. There is no undo.",
        responses=errors(422, write=True),
    )
    async def clear_history(session: SessionDep) -> HistoryCleared:
        deleted = await store.delete_finished(session)
        await session.commit()
        return HistoryCleared(deleted=deleted)

    return router
