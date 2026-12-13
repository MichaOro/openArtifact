"""What can be done with comments, once, for every way in (browser, ``/api/v1``, MCP, the artifact node)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.activity.recorder import SYSTEM, record
from openartifact.comments.questions import answers_of, open_counts
from openartifact.comments.schemas import (
    ANSWER,
    AUTHOR_MAX_LENGTH,
    BROWSER,
    COMMENT,
    COMMENT_KINDS,
    QUESTION,
    Author,
    CommentRead,
    delete_refusal,
    edit_refusal,
)
from openartifact.database import SessionOpener
from openartifact.engine.resume import TEXT
from openartifact.events import EventBus
from openartifact.exceptions import ArtifactError
from openartifact.models import Task, TaskActivity, TaskComment
from openartifact.security import ADMIN, principal
from openartifact.tasks.service import ArtifactService

NOT_FOUND = "Comment not found"


def _answers_with_text(resume: str) -> bool:
    """Whether the block of a question says that it is answered with a text (*Ask the user*, ADR-150), not with a decision."""
    # a block can hold the results of earlier nodes, megabytes of them: it is read only when it can say so
    if '"answer"' not in resume:
        return False
    try:
        data = json.loads(resume)
    except ValueError:
        return False
    return isinstance(data, dict) and data.get("answer") == TEXT


def author_of(channel: str, requested: str | None = None) -> Author:
    """Who the current request is, by what authenticated it (never by what the caller claims).

    ``channel`` is how the request came in: ``user`` (the browser's API), ``api`` or ``mcp``. A managed token writes under
    its own name; the administrative token may name an author (``requested``); a request without a bearer token is the
    browser ("You") on the browser's API and the channel's own name elsewhere.
    """
    who = principal.get()
    if who is None:
        return Author(channel, "You" if channel == "user" else channel)
    if who == ADMIN:
        name = (requested or "").strip()[:AUTHOR_MAX_LENGTH]
        return Author("api" if channel == "user" else channel, name or channel)
    return Author("api" if channel == "user" else channel, who[:AUTHOR_MAX_LENGTH])


class CommentService:
    """Comments of artifacts; publishes ``comment.created``, ``comment.updated`` and ``comment.deleted``, and ``task.questions`` when the
    number of open questions of a card changes (a question or an answer was added or deleted, ADR-103)."""

    def __init__(self, session: SessionOpener, bus: EventBus) -> None:
        self._session = session
        self._bus = bus

    async def comments(
        self, ref: str, newest: int | None = None, caller: Author | None = None
    ) -> list[CommentRead]:
        """The comments of an artifact, oldest first; with ``newest`` only that many of the newest ones (still oldest first). ``caller`` is who
        asks: each comment says whether that caller may edit it (``editable``)."""
        async with self._session() as session:
            task = await ArtifactService._task(session, ref)
            query = select(TaskComment).where(TaskComment.task_id == task.id)
            if newest is not None:
                rows = (
                    await session.scalars(
                        query.order_by(TaskComment.created_at.desc(), TaskComment.id.desc()).limit(
                            newest
                        )
                    )
                ).all()
                rows = list(reversed(rows))
            else:
                rows = list(
                    await session.scalars(query.order_by(TaskComment.created_at, TaskComment.id))
                )
            return await self._reads(session, rows, caller)

    @staticmethod
    async def _reads(
        session: AsyncSession, rows: list[TaskComment], caller: Author | None = None
    ) -> list[CommentRead]:
        """The comments as the API shows them: a question says whether (and by which comment) it was answered (one query for all), and each
        says whether ``caller`` may edit it (``False`` without a caller)."""
        answers = await answers_of(session, [r.id for r in rows if r.kind == QUESTION])
        reads = [CommentRead.model_validate(r) for r in rows]
        for read, row in zip(reads, rows, strict=True):
            if read.kind == QUESTION:
                read.answer_id = answers.get(read.id)
                read.answered = read.answer_id is not None
                # a question with a block is a yes/no question (ADR-105) or, when the block says ``answer: text``, a free-text one that carries on (ADR-150);
                # the block itself is never read out
                read.continues = row.resume is not None and _answers_with_text(row.resume)
                read.approval = row.resume is not None and not read.continues
            read.editable = (
                caller is not None
                and edit_refusal(read.kind, read.author_kind, read.author, caller) is None
            )
            read.deletable = (
                caller is not None
                and delete_refusal(read.kind, read.author_kind, read.author, caller) is None
            )
        return reads

    async def add(
        self,
        ref: str,
        body: str,
        author: Author,
        kind: str = COMMENT,
        answers_id: str | None = None,
        resume: dict[str, object] | None = None,
        decision: str | None = None,
    ) -> CommentRead:
        """Add a comment to the artifact. ``kind`` is ``comment`` or ``question`` (the Artifact node's *Ask the user*); an ``answer`` only
        comes through :meth:`answer`, which says which question it answers (ADR-103). ``resume`` (a ``question`` only) is the block of a yes/no
        question that lets the answer carry on in the same pipeline (ADR-105); ``decision`` (an ``answer`` only) is ``approved`` or ``rejected``."""
        if kind not in COMMENT_KINDS or (kind == ANSWER and not answers_id):
            raise ArtifactError(422, "kind is comment, question or answer (with its question)")
        async with self._session() as session:
            task = await ArtifactService._task(session, ref)
            ArtifactService.forbid_archived(task)
            now = datetime.now(UTC)
            row = TaskComment(
                id=str(uuid.uuid4()),
                task_id=task.id,
                body=body,
                author_kind=author.kind,
                author=author.name[:AUTHOR_MAX_LENGTH],
                execution_id=author.execution_id,
                kind=kind,
                answers_id=answers_id if kind == ANSWER else None,
                resume=json.dumps(resume) if resume is not None and kind == QUESTION else None,
                decision=decision if kind == ANSWER else None,
                created_at=now,
                updated_at=now,
            )
            if kind == ANSWER and (await answers_of(session, [str(answers_id)])):
                raise ArtifactError(409, "The question is already answered", "answered")
            session.add(row)
            await session.flush()
            entry = await record(
                session, task.id, "comment", author, {"comment_id": row.id}, at=now
            )
            await session.commit()
            read = (await self._reads(session, [row], author))[0]
            shown = (await self._reads(session, [row], BROWSER))[0]
            opened = await self._open_event(session, task.id) if kind != COMMENT else None
        self._bus.publish("comment.created", shown.model_dump(mode="json"))
        self._bus.publish("activity.created", entry.model_dump(mode="json"))
        if opened is not None:
            self._bus.publish("task.questions", opened)
        return read

    @staticmethod
    async def _open_event(session: AsyncSession, task_id: str) -> dict[str, object]:
        """The data of ``task.questions``: the card and how many questions of it are open now."""
        return {
            "task_id": task_id,
            "open_questions": (await open_counts(session, [task_id])).get(task_id, 0),
        }

    async def discard(self, ref: str, comment_id: str) -> None:
        """Take a comment away without a trace in the activity (the answer to a question whose run could not start, ADR-103): the comment
        and its ``comment`` entry go, no ``comment_deleted`` entry is left."""
        async with self._session() as session:
            row = await session.get(TaskComment, comment_id)
            if row is None:
                return
            task_id, counted = row.task_id, row.kind != COMMENT
            await session.delete(row)
            await session.execute(
                delete(TaskActivity).where(
                    TaskActivity.task_id == task_id,
                    TaskActivity.kind == "comment",
                    func.json_extract(TaskActivity.data, "$.comment_id") == comment_id,
                )
            )
            await session.commit()
            opened = await self._open_event(session, task_id) if counted else None
        self._bus.publish("comment.deleted", {"id": comment_id, "task_id": task_id})
        if opened is not None:
            self._bus.publish("task.questions", opened)

    async def resume_of(self, ref: str, comment_id: str) -> dict[str, object] | None:
        """The block of a yes/no question that lets the answer carry on (ADR-105); ``None`` for every other comment. Never given to a caller outside the
        application."""
        async with self._session() as session:
            task = await ArtifactService._task(session, ref)
            row = await session.get(TaskComment, comment_id)
            if row is None or row.task_id != task.id:
                raise ArtifactError(404, NOT_FOUND)
            if row.resume is None:
                return None
            data = json.loads(row.resume)
            return data if isinstance(data, dict) else None

    async def question(self, ref: str, comment_id: str) -> CommentRead:
        """The question of this id on this card (404 for another comment, 422 for a comment that is not a question)."""
        async with self._session() as session:
            task = await ArtifactService._task(session, ref)
            row = await session.get(TaskComment, comment_id)
            if row is None or row.task_id != task.id:
                raise ArtifactError(404, NOT_FOUND)
            if row.kind != QUESTION:
                raise ArtifactError(422, "That comment is not a question")
            return (await self._reads(session, [row]))[0]

    async def comment(self, ref: str, comment_id: str) -> CommentRead:
        """One comment of this card (404 for an unknown one and for one of another card). Reads, also on an archived card."""
        async with self._session() as session:
            task = await ArtifactService._task(session, ref)
            row = await session.get(TaskComment, comment_id)
            if row is None or row.task_id != task.id:
                raise ArtifactError(404, NOT_FOUND)
            return (await self._reads(session, [row]))[0]

    async def update(self, ref: str, comment_id: str, body: str, caller: Author) -> CommentRead:
        """Change the text of a comment; ``updated_at`` marks it as edited. Only its own writer may (``edit_refusal``: same author kind and
        name); an answer and a question never: 403 ``not_editable`` and the comment stays as it is."""
        async with self._session() as session:
            row = await self._row(session, ref, comment_id)
            refusal = edit_refusal(row.kind, row.author_kind, row.author, caller)
            if refusal is not None:
                raise ArtifactError(403, refusal, "not_editable")
            row.body = body
            row.updated_at = datetime.now(UTC)
            await session.commit()
            read = (await self._reads(session, [row], caller))[0]
            shown = (await self._reads(session, [row], BROWSER))[0]
        self._bus.publish("comment.updated", shown.model_dump(mode="json"))
        return read

    async def delete(self, ref: str, comment_id: str, actor: Author = SYSTEM) -> None:
        """Delete a comment. Its ``comment`` entry in the activity is replaced by one ``comment_deleted`` entry (who, when);
        the text is gone from everywhere (ADR-058). Only its own writer may (``delete_refusal``: same author kind and name); an answer and a
        question never: 403 ``not_deletable`` and nothing changes. The application itself (``SYSTEM``) is not refused."""
        async with self._session() as session:
            row = await self._row(session, ref, comment_id)
            if actor != SYSTEM:
                refusal = delete_refusal(row.kind, row.author_kind, row.author, actor)
                if refusal is not None:
                    raise ArtifactError(403, refusal, "not_deletable")
            task_id = row.task_id
            counted = (
                row.kind != COMMENT
            )  # a question or an answer changes the number of open questions
            await session.delete(row)
            await session.execute(
                delete(TaskActivity).where(
                    TaskActivity.task_id == task_id,
                    TaskActivity.kind == "comment",
                    func.json_extract(TaskActivity.data, "$.comment_id") == comment_id,
                )
            )
            entry = await record(session, task_id, "comment_deleted", actor)
            await session.commit()
            opened = await self._open_event(session, task_id) if counted else None
        self._bus.publish("comment.deleted", {"id": comment_id, "task_id": task_id})
        self._bus.publish("activity.created", entry.model_dump(mode="json"))
        if opened is not None:
            self._bus.publish("task.questions", opened)

    @staticmethod
    async def _row(session: AsyncSession, ref: str, comment_id: str) -> TaskComment:
        task: Task = await ArtifactService._task(session, ref)
        ArtifactService.forbid_archived(task)
        row = await session.get(TaskComment, comment_id)
        if row is None or row.task_id != task.id:
            raise ArtifactError(404, NOT_FOUND)
        return row
