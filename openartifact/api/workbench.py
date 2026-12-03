"""The Workbench of a card (card #241, ADR-123): the files its Workbench nodes kept and the files the user uploaded, for the view at the card.

``GET /api/tasks/{task_id}/workbench`` lists the files of the nodes grouped by the execution that wrote them and the uploads in a group of their own
(metadata only), ``GET .../{file_id}`` gives one as text and ``GET .../{file_id}/download`` as a download. The nodes add, replace and remove their
files; the user, in the browser only, uploads a text file (``POST .../upload``, card #368) and removes a file they uploaded (``DELETE .../{file_id}``):
these two routes refuse a request with a Bearer header (``403``) and are neither on ``/api/v1`` nor in MCP or the assistant. A file's text is what a
run or a person made, so the answers say so (``untrusted``) and the download is never a page the browser may run.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from openartifact.api.assistant_chat import browser_only
from openartifact.api.contract import GATED, errors
from openartifact.api.deps import SessionDep
from openartifact.database import new_session
from openartifact.engine import workbench
from openartifact.engine.limits import load_limits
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
    """The Workbench of a card: the executions that wrote files (newest first), the files the user uploaded (the group "Manual upload", owned by the
    card, in no execution) and the totals."""

    executions: list[WorkbenchExecutionRead]
    uploads: list[WorkbenchFileRead]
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
    responses=errors(404, 422),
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
    responses=errors(404, 409, 422),
)
async def get_file(task_id: str, file_id: str, session: SessionDep) -> WorkbenchTextRead:
    """The text of one file, to be shown as plain text. It is untrusted content of a run. Reads only."""
    row, text = await _file(session, task_id, file_id)
    return WorkbenchTextRead(id=row.id, path=row.path, format=row.format, size=row.size, text=text)


@router.get(
    "/{file_id}/download",
    summary="Download one file of the Workbench",
    responses={
        **errors(404, 409, 422),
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
        },
    )


# ── what only the browser does: upload a file, remove an upload (card #368) ──


class UploadWrite(BaseModel):
    """A file to upload: its name and its bytes as base64 (the server looks at the bytes, so the content decides, not the ending of the name)."""

    name: str = Field(
        min_length=1, max_length=255, description="The name of the file, a path of plain names"
    )
    content_base64: str = Field(
        max_length=workbench.UPLOAD_MAX_BASE64, description="The bytes of the file, base64 encoded"
    )


BROWSER_ONLY = (
    "For the browser only: a request with an ``Authorization: Bearer`` header (an API token, also a valid one) is refused with ``403``; the route is "
    "neither on ``/api/v1`` nor in the MCP server, and the assistant has no tool for it."
)


def _refusal(error: workbench.WorkbenchError) -> ArtifactError:
    """An upload's :class:`WorkbenchError` as the answer: ``404`` when the card or file is gone, ``409`` for a taken name (and a file a node wrote),
    else ``422``; the ``code`` says which."""
    if error.kind == "not_found":
        return ArtifactError(404, str(error), error.code)
    extra = {"suggestion": error.suggestion} if error.code == "name_taken" else None
    status = 409 if error.code in ("name_taken", "not_an_upload") else 422
    return ArtifactError(status, str(error), error.code or "invalid_upload", extra)


@router.post(
    "/upload",
    status_code=201,
    response_model=WorkbenchFileRead,
    dependencies=[Depends(browser_only)],
    summary="Upload a text file to the Workbench of a card",
    description=BROWSER_ONLY
    + " The file must be text a model can read (valid UTF-8 without a NUL; a PDF, an image or any other binary file is refused, and so is a draw.io "
    "file with a compressed diagram), checked by its content. It belongs to the card, not to an execution. A name that is taken (case does not matter) "
    "is never overwritten: ``409`` with the code ``name_taken`` and a free name as ``suggestion``. The limits are those of the Workbench "
    "(files, bytes of a file, bytes together) counted over the uploads of the card.",
    responses=errors(404, 409, 422, write=True, body=True),
)
async def upload_file(
    task_id: str, payload: UploadWrite, request: Request, session: SessionDep
) -> dict[str, Any]:
    """Keep the file in the Workbench of the card under its name and answer with its entry in the list."""
    task = await session.scalar(select(Task).where(Task.id == task_id))
    if task is None:
        raise ArtifactError(404, "Artifact not found")
    limits, _ = await load_limits(session)
    log = request.app.state.security_log
    target, size = f"#{task.number}", 0
    try:
        data = workbench.decode_content(payload.content_base64)
        size = len(data)
        made = await workbench.Workbench(new_session).upload(
            task_id=task_id, name=payload.name, data=data, limits=limits.workbench()
        )
    except workbench.WorkbenchError as error:
        await log.record(
            "workbench.upload",
            "refused",
            target,
            {"artifact": task.number, "name": payload.name, "size": size, "reason": error.code},
            throttle="workbench.upload",
        )
        raise _refusal(error) from None
    await log.record(
        "workbench.upload",
        "ok",
        target,
        {"artifact": task.number, "name": made["path"], "size": made["size"]},
    )
    return made


@router.delete(
    "/{file_id}",
    status_code=204,
    dependencies=[Depends(browser_only)],
    summary="Remove a file the user uploaded to the Workbench",
    description=BROWSER_ONLY
    + " Only an uploaded file can be removed here (``409`` with the code ``not_an_upload`` for a file a node wrote); the nodes remove their own files.",
    responses=errors(404, 409, 422, write=True),
)
async def remove_upload(
    task_id: str, file_id: str, request: Request, session: SessionDep
) -> Response:
    """Delete the uploaded file; the removal is a security event with the number of the card and the name of the file."""
    task = await session.scalar(select(Task).where(Task.id == task_id))
    if task is None:
        raise ArtifactError(404, "Artifact not found")
    try:
        path = await workbench.Workbench(new_session).remove_upload(task_id, file_id)
    except workbench.WorkbenchError as error:
        raise _refusal(error) from None
    await request.app.state.security_log.record(
        "workbench.upload_remove", "ok", f"#{task.number}", {"artifact": task.number, "name": path}
    )
    return Response(status_code=204)
