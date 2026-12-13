"""Answering a question (ADR-103, ADR-105, ADR-150): the answer is stored as a comment and a NEW run starts.

One flow for every way in (the browser, ``/api/v1``, MCP). Nothing is stored when the run could not start: what would refuse the start
(an archived card, the emergency stop, a run on its way, the limits, a target that does not fit) is asked first, and an answer that is stored
but whose start is refused after all (a race) is taken away again without a trace. The card keeps its own pipeline, stage, action, lane and
position: the run starts elsewhere, it does not move the card.

* A **free-text** question (*Ask the user*, ADR-150): the person gives the text. The new run starts in the pipeline that asked, at the action that asked, and
  goes on after the node with the text as the node's result (``output`` and ``data.text``) and the earlier results it carries (``engine/resume.py``).
* A **free-text** question **without a block** (written before ADR-150): the person gives the text and the pipeline, stage and action the new run starts at.
* A **yes/no** question (*Ask yes or no*, ADR-105): the person gives a decision (and may add a text). The new run starts in the pipeline that asked, at the
  action that asked, and goes on after the node with the answer (``true`` or ``false``) and the earlier results it carries (``engine/resume.py``).
"""

from __future__ import annotations

from pydantic import BaseModel

from openartifact.comments.schemas import (
    ANSWER,
    APPROVE,
    APPROVED,
    REJECT,
    REJECTED,
    Author,
    CommentRead,
    clean_body,
)
from openartifact.comments.service import CommentService
from openartifact.engine.resume import AFTER
from openartifact.engine.schemas import RunRead
from openartifact.exceptions import ArtifactError
from openartifact.models import StartedBy
from openartifact.tasks.service import ArtifactService


class AnswerRead(BaseModel):
    """What answering gives back: the answer as a comment and the run it started (``None`` for a "no" to a guard's question, ADR-110: nothing starts)."""

    comment: CommentRead
    run: RunRead | None = None


async def answer_question(
    comments: CommentService,
    artifacts: ArtifactService,
    ref: str,
    question_id: str,
    text: str,
    pipeline: str | None,
    stage: str | None,
    action: str | None,
    author: Author,
    started_by: StartedBy,
    decision: str | None = None,
) -> AnswerRead:
    """Answer the question ``question_id`` of the card ``ref`` and start the run that carries on (see the module text)."""
    question = await comments.question(ref, question_id)
    if question.answered:
        raise ArtifactError(409, "The question is already answered", "answered")
    if question.approval or question.continues:
        return await _answer_with_block(
            comments,
            artifacts,
            ref,
            question,
            text,
            pipeline,
            stage,
            action,
            author,
            started_by,
            decision,
        )
    if decision is not None:
        raise ArtifactError(
            422,
            "This question is answered with a text and a pipeline, stage and action, not with a decision",
        )
    if not (pipeline and stage and action):
        raise ArtifactError(422, "pipeline, stage and action are required to answer this question")
    body = clean_body(text)
    if not body.strip():
        raise ArtifactError(422, "An answer cannot be empty")
    pipeline_id, stage_id, action_id = await artifacts.resolve_target(pipeline, stage, action)
    await artifacts.check_can_start(ref, pipeline_id, stage_id, action_id)
    answer = await comments.add(ref, body, author, kind=ANSWER, answers_id=question.id)
    try:
        run = await artifacts.start(
            ref, pipeline_id, stage_id, action_id, started_by=started_by, retarget=False
        )
    except ArtifactError:
        await comments.discard(ref, answer.id)
        raise
    return AnswerRead(comment=answer, run=run)


async def _answer_with_block(
    comments: CommentService,
    artifacts: ArtifactService,
    ref: str,
    question: CommentRead,
    text: str,
    pipeline: str | None,
    stage: str | None,
    action: str | None,
    author: Author,
    started_by: StartedBy,
    decision: str | None,
) -> AnswerRead:
    """The answer to a question that carries a block: the answer comment and the new run that goes on after the node. A yes/no question is answered with a decision
    (``approved`` or ``rejected``, with the text if there is one); a free-text question (*Ask the user*) with a text, which is the node's result."""
    free_text = question.continues
    if free_text:
        if decision is not None:
            raise ArtifactError(422, "This question is answered with a text, not with a decision")
    elif decision not in (APPROVE, REJECT):
        raise ArtifactError(422, "decision is approve or reject for this question")
    if pipeline or stage or action:
        raise ArtifactError(
            422,
            f"{'A free-text' if free_text else 'A yes or no'} question goes on in the pipeline that asked: do not send pipeline, stage or action",
        )
    block = await comments.resume_of(ref, question.id)
    if block is None:  # a question that was marked as one with a block has its block
        raise ArtifactError(422, "That question cannot be answered this way")
    approved = None if free_text else decision == APPROVE
    note = clean_body(text).strip()
    if free_text and not note:
        raise ArtifactError(422, "An answer cannot be empty")
    body = note or ("Approved" if approved else "Rejected")
    if block.get("kind") == AFTER and not approved:
        # a guard asked whether to go on (ADR-110) and the answer is no: the run stays ended, nothing starts; the answer stands on the card
        answer = await comments.add(
            ref, body, author, kind=ANSWER, answers_id=question.id, decision=REJECTED
        )
        return AnswerRead(comment=answer, run=None)
    resume = {"block": block, "approved": approved, "text": note}
    pipeline_id = str(block["pipeline_id"])
    stage_id = None if block.get("stage_id") is None else str(block["stage_id"])
    action_id = None if block.get("action_id") is None else str(block["action_id"])
    await artifacts.check_can_start(ref, pipeline_id, stage_id, action_id, resume=block)
    answer = await comments.add(
        ref,
        body,
        author,
        kind=ANSWER,
        answers_id=question.id,
        decision=None if free_text else (APPROVED if approved else REJECTED),
    )
    try:
        run = await artifacts.start(
            ref,
            pipeline_id,
            stage_id,
            action_id,
            started_by=started_by,
            retarget=False,
            resume=resume,
        )
    except ArtifactError:
        await comments.discard(ref, answer.id)
        raise
    return AnswerRead(comment=answer, run=run)
