"""Which questions are open (ADR-103): a question is a comment of the kind ``question``; it is open while no ``answer`` points at it.

A leaf module (models only): the artifact service counts the open questions of the cards it reads, the comment service marks the
questions it lists as answered or not.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from openartifact.models import TaskComment

CHUNK = 500  # SQLite limits the variables of one statement


async def open_counts(session: AsyncSession, task_ids: Iterable[str]) -> dict[str, int]:
    """How many open questions each card has (only cards that have some are in the answer): one grouped query per chunk, never one per card."""
    ids = list(dict.fromkeys(task_ids))
    counts: dict[str, int] = {}
    answer = aliased(TaskComment)
    for start in range(0, len(ids), CHUNK):
        chunk = ids[start : start + CHUNK]
        rows = await session.execute(
            select(TaskComment.task_id, func.count())
            .where(
                TaskComment.task_id.in_(chunk),
                TaskComment.kind == "question",
                ~select(answer.id).where(answer.answers_id == TaskComment.id).exists(),
            )
            .group_by(TaskComment.task_id)
        )
        counts.update({task_id: n for task_id, n in rows})
    return counts


async def answers_of(session: AsyncSession, question_ids: Iterable[str]) -> dict[str, str]:
    """The id of the (first) answer of each question that has one."""
    ids = list(dict.fromkeys(question_ids))
    found: dict[str, str] = {}
    for start in range(0, len(ids), CHUNK):
        chunk = ids[start : start + CHUNK]
        rows = await session.execute(
            select(TaskComment.answers_id, TaskComment.id)
            .where(TaskComment.answers_id.in_(chunk), TaskComment.kind == "answer")
            .order_by(TaskComment.created_at, TaskComment.id)
        )
        for question_id, answer_id in rows:
            if question_id is not None:
                found.setdefault(question_id, answer_id)
    return found
