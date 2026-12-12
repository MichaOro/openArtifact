"""The Workbench of a card (card #241, ADR-123): the files its Workbench nodes kept and the files the user uploaded, for the view at the card.

``GET /api/tasks/{task_id}/workbench`` lists the files of the nodes grouped by the execution that wrote them, the uploads and the persisted files in
groups of their own (metadata only), ``GET .../{file_id}`` gives one as text and ``GET .../{file_id}/download`` as a download. The nodes add, replace
and remove their files; the user, in the browser only, uploads a text file (``POST .../upload``, card #368), persists a file of a run or every file of
an execution (``POST .../{file_id}/persist``, ``POST .../executions/{execution_id}/persist``, card #631) and removes a file they uploaded or persisted
(``DELETE .../{file_id}``): these routes refuse a request with a Bearer header (``403``) and are neither on ``/api/v1`` nor in MCP or the assistant. A file's text is what a
run or a person made, so the answers say so (``untrusted``) and the download is never a page the browser may run.

The three read routes answer a card that does not exist with ``404`` and the code ``card_gone``, and a file that is not in the card's Workbench (never
was, or was removed, or went with its execution or the cleaning) with ``404`` ``file_gone``: a link to a file (card #578) names the reason with them.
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


class WorkbenchPersistedRead(WorkbenchFileRead):
    """A file of a run the user persisted (card #631): the fields of every file, the number of the execution that wrote it (``None`` when it is not
    known) and when the user persisted it."""

    execution_number: int | None
    persisted: UtcDateTime


class WorkbenchRead(BaseModel):
    """The Workbench of a card: the executions that wrote files (newest first), the files the user uploaded (the group "Manual upload"), the files
    the user persisted (the group "Persisted"; both owned by the card, in no execution) and the totals."""

    executions: list[WorkbenchExecutionRead]
    uploads: list[WorkbenchFileRead]
    persisted: list[WorkbenchPersistedRead]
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
        raise ArtifactError(404, "Artifact not found", "card_gone")


@router.get(
    "",
    response_model=WorkbenchRead,
    summary="Get the Workbench of a card",
    responses=errors(404, 422),
)
async def get_workbench(task_id: str, session: SessionDep) -> dict[str, Any]:
    """The files the card's Workbench nodes kept, grouped by the execution that wrote them (newest first), with name, size, type, the node
    that wrote them and the times of writing and of the last change; then the files the user uploaded and those the user persisted (with the number
    of their execution and the time). No content. Reads only."""
    await _require(session, task_id)
    return await workbench.explorer(session, task_id)


async def _file(session: SessionDep, task_id: str, file_id: str) -> tuple[Any, str]:
    await _require(session, task_id)
    try:
        found = await workbench.file_of(session, task_id, file_id)
    except workbench.WorkbenchError as error:
        raise ArtifactError(409, str(error), code="damaged") from None
    if found is None:
        # no tombstones are kept: whether it never was, was removed or went with its execution is not known, only that it is not there
        raise ArtifactError(404, "File not found", "file_gone")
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


#: The codes of a refusal that is a conflict with the state of the file (``409``); the others are ``422``.
CONFLICTS = (
    "name_taken",
    "not_an_upload",
    "not_a_run_file",
    "already_persisted",
    "execution_running",
    "no_files",
    "changed",
)


def _refusal(error: workbench.WorkbenchError) -> ArtifactError:
    """A :class:`WorkbenchError` of the user's routes as the answer: ``404`` when the card, file or execution is gone, ``409`` for a conflict with
    the state of the file (a taken name, a file a node wrote, one persisted already, a running execution), else ``422``; the ``code`` says which."""
    if error.kind == "not_found":
        return ArtifactError(404, str(error), error.code)
    extra = {"suggestion": error.suggestion} if error.code == "name_taken" else None
    status = 409 if error.code in CONFLICTS else 422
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
    summary="Remove a file the user uploaded or persisted in the Workbench",
    description=BROWSER_ONLY
    + " Only a file the user uploaded or persisted can be removed here (``409`` with the code ``not_an_upload`` for a file of an execution); the "
    "nodes remove their own files.",
    responses=errors(404, 409, 422, write=True),
)
async def remove_upload(
    task_id: str, file_id: str, request: Request, session: SessionDep
) -> Response:
    """Delete the uploaded or persisted file; the removal is a security event (``workbench.upload_remove`` or ``workbench.persisted_remove``) with
    the number of the card and the name of the file."""
    task = await session.scalar(select(Task).where(Task.id == task_id))
    if task is None:
        raise ArtifactError(404, "Artifact not found")
    try:
        path, source = await workbench.Workbench(new_session).remove_upload(task_id, file_id)
    except workbench.WorkbenchError as error:
        raise _refusal(error) from None
    action = (
        "workbench.persisted_remove" if source == workbench.PERSISTED else "workbench.upload_remove"
    )
    await request.app.state.security_log.record(
        action, "ok", f"#{task.number}", {"artifact": task.number, "name": path}
    )
    return Response(status_code=204)


# ── what only the browser does: persist a file of a run (card #631) ──

PERSIST = (
    " A persisted file is detached from its execution: it belongs to the card like an upload (the group Persisted), stays when the execution is "
    "deleted by hand or by a rule, and goes with the card, the days after archiving or the user's removal; a node reads it but cannot replace or "
    "remove it. Refused: an upload (``409 not_a_run_file``), a file persisted already (``409 already_persisted``), a file of an execution that has "
    "not ended (``409 execution_running``) and files that would pass the limits of the Workbench, counted over the uploads and persisted files of "
    "the card (``422 limit_reached``, the message says by how much). Every persisted file is a security event ``workbench.persist`` (card, name, "
    "size, execution and node; never the content)."
)


async def _persisted(
    request: Request, task: Task, made: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    for file in made:
        await request.app.state.security_log.record(
            "workbench.persist",
            "ok",
            f"#{task.number}",
            {
                "artifact": task.number,
                "name": file["path"],
                "size": file["size"],
                "execution": file["execution_number"],
                "node": file["node"],
            },
        )
    return made


async def _refused_persist(
    request: Request, task: Task, error: workbench.WorkbenchError, what: dict[str, str]
) -> ArtifactError:
    await request.app.state.security_log.record(
        "workbench.persist",
        "refused",
        f"#{task.number}",
        {"artifact": task.number, **what, "reason": error.code or error.kind},
        throttle="workbench.persist",
    )
    return _refusal(error)


async def _card(session: SessionDep, task_id: str) -> Task:
    task = await session.scalar(select(Task).where(Task.id == task_id))
    if task is None:
        raise ArtifactError(404, "Artifact not found")
    return task


@router.post(
    "/{file_id}/persist",
    response_model=WorkbenchPersistedRead,
    dependencies=[Depends(browser_only)],
    summary="Persist a file of a run in the Workbench of a card",
    description=BROWSER_ONLY + PERSIST,
    responses=errors(404, 409, 422, write=True),
)
async def persist_file(
    task_id: str, file_id: str, request: Request, session: SessionDep
) -> dict[str, Any]:
    """Detach the file from the execution that wrote it and answer with its entry in the group Persisted."""
    task = await _card(session, task_id)
    limits, _ = await load_limits(session)
    try:
        made = await workbench.Workbench(new_session).persist(task_id, file_id, limits.workbench())
    except workbench.WorkbenchError as error:
        raise await _refused_persist(request, task, error, {"file": file_id}) from None
    return (await _persisted(request, task, [made]))[0]


@router.post(
    "/executions/{execution_id}/persist",
    response_model=list[WorkbenchPersistedRead],
    dependencies=[Depends(browser_only)],
    summary="Persist every file an execution wrote in the Workbench of a card",
    description=BROWSER_ONLY
    + " All files the execution wrote are persisted together, or none (``409 no_files`` for an execution without files)."
    + PERSIST,
    responses=errors(404, 409, 422, write=True),
)
async def persist_execution(
    task_id: str, execution_id: str, request: Request, session: SessionDep
) -> list[dict[str, Any]]:
    """Detach every file of the execution from it and answer with their entries in the group Persisted."""
    task = await _card(session, task_id)
    limits, _ = await load_limits(session)
    try:
        made = await workbench.Workbench(new_session).persist_execution(
            task_id, execution_id, limits.workbench()
        )
    except workbench.WorkbenchError as error:
        raise await _refused_persist(request, task, error, {"execution_id": execution_id}) from None
    return await _persisted(request, task, made)
