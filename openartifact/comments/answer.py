"""Answering a question (ADR-103): the answer is stored as a comment and a NEW run starts at the pipeline, stage and action the person chose.

One flow for every way in (the browser, ``/api/v1``, MCP). Nothing is stored when the run could not start: what would refuse the start
(an archived card, the emergency stop, a run on its way, the limits, a target that does not fit) is asked first, and an answer that is stored
but whose start is refused after all (a race) is taken away again without a trace. The card keeps its own pipeline, stage, action, lane and
position: the run starts elsewhere, it does not move the card.
"""

from __future__ import annotations

from pydantic import BaseModel

from openartifact.comments.schemas import ANSWER, Author, CommentRead
from openartifact.comments.service import CommentService
from openartifact.engine.schemas import RunRead
from openartifact.exceptions import ArtifactError
from openartifact.models import StartedBy
from openartifact.tasks.service import ArtifactService


class AnswerRead(BaseModel):
    """What answering gives back: the answer as a comment and the run it started."""

    comment: CommentRead
    run: RunRead


async def answer_question(
    comments: CommentService,
    artifacts: ArtifactService,
    ref: str,
    question_id: str,
    text: str,
    pipeline: str,
    stage: str,
    action: str,
    author: Author,
    started_by: StartedBy,
) -> AnswerRead:
    """Answer the question ``question_id`` of the card ``ref`` and start the run that carries on there (see the module text)."""
    question = await comments.question(ref, question_id)
    if question.answered:
        raise ArtifactError(409, "The question is already answered", "answered")
    pipeline_id, stage_id, action_id = await artifacts.resolve_target(pipeline, stage, action)
    await artifacts.check_can_start(ref, pipeline_id, stage_id, action_id)
    answer = await comments.add(ref, text, author, kind=ANSWER, answers_id=question.id)
    try:
        run = await artifacts.start(
            ref, pipeline_id, stage_id, action_id, started_by=started_by, retarget=False
        )
    except ArtifactError:
        await comments.discard(ref, answer.id)
        raise
    return AnswerRead(comment=answer, run=run)
