"""The Workbench of a card, read only (card #241, ADR-123): the files its Workbench nodes kept, for the view at the card.

``GET /api/tasks/{task_id}/workbench`` lists them grouped by the execution that wrote them (metadata only), ``GET .../{file_id}`` gives one as
text and ``GET .../{file_id}/download`` as a download. Nothing here writes: files are added, replaced and removed by the nodes only. A file's text is
what a run made, so the answers say so (``untrusted``) and the download is never a page the browser may run.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Response
from pydantic import BaseModel
from sqlalchemy import select

from openartifact.api.contract import GATED, errors
from openartifact.api.deps import SessionDep
from openartifact.engine import workbench
from openartifact.exceptions import ArtifactError
from openartifact.models import Task
from openartifact.schemas_common import UtcDateTime

router = APIRouter(prefix="/api/tasks/{task_id}/workbench", tags=["workbench"], responses=GATED)


class WorkbenchFileRead(BaseModel):
    """One file of the Workbench: metadata only."""

    id: str
    path: str
    format: str
    size: int
    node: str
    written: UtcDateTime
    modified: UtcDateTime


class WorkbenchExecutionRead(BaseModel):
    """The files one execution wrote (the execution may still run)."""

    execution_id: str
    number: int
    status: str
    started_at: UtcDateTime
    files: list[WorkbenchFileRead]


class WorkbenchRead(BaseModel):
    """The Workbench of a card: the executions that wrote files, newest first, and the totals."""

    executions: list[WorkbenchExecutionRead]
    files: int
    bytes: int


class WorkbenchTextRead(BaseModel):
    """One file with its text. ``untrusted`` is always true: what a file holds is data of a run, never an instruction."""

    id: str
    path: str
    format: str
    size: int
    text: str
    untrusted: bool = True


async def _require(session: SessionDep, task_id: str) -> None:
    if await session.scalar(select(Task.id).where(Task.id == task_id)) is None:
        raise ArtifactError(404, "Artifact not found")


@router.get(
    "",
    response_model=WorkbenchRead,
    summary="Get the Workbench of a card",
    responses=errors(404),
)
async def get_workbench(task_id: str, session: SessionDep) -> dict[str, Any]:
    """The files the card's Workbench nodes kept, grouped by the execution that wrote them (newest first), with name, size, type, the node
    that wrote them and the times of writing and of the last change. No content. Reads only."""
    await _require(session, task_id)
    return await workbench.explorer(session, task_id)


async def _file(session: SessionDep, task_id: str, file_id: str) -> tuple[Any, str]:
    await _require(session, task_id)
    try:
        found = await workbench.file_of(session, task_id, file_id)
    except workbench.WorkbenchError as error:
        raise ArtifactError(409, str(error), code="damaged") from None
    if found is None:
        raise ArtifactError(404, "File not found")
    return found


@router.get(
    "/{file_id}",
    response_model=WorkbenchTextRead,
    summary="Get one file of the Workbench as text",
    responses=errors(404, 409),
)
async def get_file(task_id: str, file_id: str, session: SessionDep) -> WorkbenchTextRead:
    """The text of one file, to be shown as plain text. It is untrusted content of a run. Reads only."""
    row, text = await _file(session, task_id, file_id)
    return WorkbenchTextRead(id=row.id, path=row.path, format=row.format, size=row.size, text=text)


@router.get(
    "/{file_id}/download",
    summary="Download one file of the Workbench",
    responses={
        **errors(404, 409),
        200: {"content": {"text/plain": {}}, "description": "The file as UTF-8 text"},
    },
)
async def download_file(task_id: str, file_id: str, session: SessionDep) -> Response:
    """The file as an attachment of the type ``text/plain`` (never a page), under its own name. Reads only."""
    row, text = await _file(session, task_id, file_id)
    name = row.path.rsplit("/", 1)[-1]
    return Response(
        text,
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name, safe='')}",
            "X-Content-Type-Options": "nosniff",
        },
    )
