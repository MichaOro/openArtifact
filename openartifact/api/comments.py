"""Comment routes (ADR-055): the same four operations for the browser (``/api/tasks/{ref}/comments``) and the
integration API (``/api/v1/artifacts/{ref}/comments``). Only the channel differs: it decides, together with the
token, who the author is (``comments.service.author_of``)."""

from __future__ import annotations

from enum import Enum

from fastapi import APIRouter, Request, Response, status

from openartifact.api.contract import STARTED_OR_QUEUED, errors
from openartifact.api.deps import CommentsDep, ServiceDep
from openartifact.comments.answer import AnswerRead, answer_question
from openartifact.comments.origin import NOT_ANSWERABLE_BY_TOOL, made_by_tool
from openartifact.comments.schemas import CommentRead, CommentUpdate, CommentWrite, QuestionWrite
from openartifact.comments.service import author_of
from openartifact.exceptions import ArtifactError
from openartifact.models import RunStatus, StartedBy

LIST_DESCRIPTION = (
    "The comments of the artifact, oldest first. A comment is plain text; ``author_kind`` is ``user`` (the browser), "
    "``api``, ``mcp``, ``run`` (a pipeline node, with its ``execution_id``) or ``system``, ``author`` the name."
)
ADD_DESCRIPTION = (
    "Add a comment (plain text, 1 character up to the content length: 100000 unless raised in Settings > Personal > Execution, Content length; line breaks are kept). It is written under the name of the "
    "managed token that made the request and cannot be changed by the caller; only the administrative token may pass "
    "``author`` (1 to 64 characters), else the author is the channel's name. Publishes ``comment.created``."
)
ANSWER_DESCRIPTION = (
    "Answer a question (a comment of the kind ``question``, written by the Artifact node's *Ask the user*) and carry on. A question with ``continues: true`` "
    "(*Ask the user* since ADR-150) is answered with the ``text`` alone (required): it is stored as a comment of the kind ``answer`` and a NEW run of the "
    "same pipeline starts at the action that asked and goes on from the node, whose result is the text; ``pipeline``, ``stage``, ``action`` and ``decision`` must "
    "not be sent (422), 409 ``resume_gone`` when the published pipeline no longer has the node. A question without ``continues`` and ``approval`` (written before) "
    "is answered with the ``text`` and a NEW run of the artifact that starts at the ``pipeline``, ``stage`` and ``action`` named here (an id, a slug or "
    "a name; all three are required, there is no default). The artifact keeps its own pipeline, stage, action, lane and position. Nothing is "
    "stored when the run cannot start: 409 for a run that is on its way (``already being processed``), ``stopped``, ``parallel_limit`` or "
    "``archived``, 422 for a target that does not fit, 409 ``answered`` for a question that has its answer. Publishes ``comment.created`` and "
    "``task.questions``. A question of the Artifact node's *Ask yes or no* (``approval: true``) is answered with ``decision`` (``approve`` or ``reject``) "
    "and an optional ``text`` instead: ``pipeline``, ``stage`` and ``action`` must not be sent (422); the new run goes on in the pipeline that asked, after the "
    "node, with its answer ``true`` or ``false``; 409 ``resume_gone`` when the published pipeline no longer has that node. A guard's question "
    "(consequence *Ask the user*, ADR-110) is a yes/no question too: ``approve`` starts a new run that goes on after the last completed node (or with the "
    "next action or stage), ``reject`` stores the answer and starts nothing (``run`` is ``null``). A question is never answered by a tool of an agent: a "
    "request that the engine made for an agent's HTTP or MCP tool carries a marker and is refused with 403 ``not_answerable_by_tool``."
)


def build_comments_router(prefix: str, channel: str, tags: list[str | Enum]) -> APIRouter:
    """The comment routes under ``prefix`` (``{ref}``: the id or the number of the artifact) for a channel (``user``,
    ``api``)."""
    router = APIRouter(prefix=prefix, tags=tags)

    @router.get(
        "/{ref}/comments",
        response_model=list[CommentRead],
        summary="List the comments of an artifact",
        description=LIST_DESCRIPTION,
        responses=errors(404, 422),
    )
    async def list_comments(ref: str, service: CommentsDep) -> list[CommentRead]:
        return await service.comments(ref, caller=author_of(channel))

    @router.post(
        "/{ref}/comments",
        response_model=CommentRead,
        status_code=status.HTTP_201_CREATED,
        summary="Add a comment to an artifact",
        description=ADD_DESCRIPTION,
        responses=errors(404, 422, write=True, body=True),
    )
    async def add_comment(ref: str, payload: CommentWrite, service: CommentsDep) -> CommentRead:
        return await service.add(ref, payload.body, author_of(channel, payload.author))

    @router.post(
        "/{ref}/questions/{comment_id}/answer",
        response_model=AnswerRead,
        status_code=status.HTTP_201_CREATED,
        summary="Answer a question to the user and carry on in another pipeline",
        description=ANSWER_DESCRIPTION,
        responses={**errors(403, 404, 409, 422, write=True, body=True), **STARTED_OR_QUEUED},
    )
    async def answer(
        ref: str,
        comment_id: str,
        payload: QuestionWrite,
        request: Request,
        response: Response,
        comments: CommentsDep,
        artifacts: ServiceDep,
    ) -> AnswerRead:
        if made_by_tool(request.headers):  # an agent's tool never answers for the person (ADR-110)
            raise ArtifactError(403, NOT_ANSWERABLE_BY_TOOL, "not_answerable_by_tool")
        answered = await answer_question(
            comments,
            artifacts,
            ref,
            comment_id,
            payload.text,
            payload.pipeline,
            payload.stage,
            payload.action,
            author_of(channel, payload.author),
            StartedBy.USER if channel == "user" else StartedBy.API,
            payload.decision,
        )
        if answered.run is not None and answered.run.status == RunStatus.QUEUED:
            response.status_code = (
                status.HTTP_202_ACCEPTED
            )  # the new run waits in the queue (ADR-129)
        return answered

    @router.patch(
        "/{ref}/comments/{comment_id}",
        response_model=CommentRead,
        summary="Change the text of a comment",
        responses=errors(404, 422, write=True, body=True),
    )
    async def update_comment(
        ref: str, comment_id: str, payload: CommentUpdate, service: CommentsDep
    ) -> CommentRead:
        """Replace the text; ``updated_at`` then differs from ``created_at`` (the UI says "edited"). Only the writer of a comment may
        change it (the same author kind and name); an answer and a question never: 403 ``not_editable`` with the reason. Publishes
        ``comment.updated``."""
        return await service.update(ref, comment_id, payload.body, author_of(channel))

    @router.delete(
        "/{ref}/comments/{comment_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        summary="Delete a comment",
        responses=errors(403, 404, 422, write=True),
    )
    async def delete_comment(ref: str, comment_id: str, service: CommentsDep) -> Response:
        """Delete a comment. Only its own writer may (the same author kind and name); an answer and a question never: 403 ``not_deletable``
        with the reason. Publishes ``comment.deleted``."""
        await service.delete(ref, comment_id, author_of(channel))
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return router
