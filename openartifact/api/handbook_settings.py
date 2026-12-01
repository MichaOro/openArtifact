"""``/api/settings/handbook``: the manual sync of the handbook from the public repository (card #283, ADR-124 addendum).

Only the browser's router (``/api``) mounts it, not ``/api/v1`` and not the MCP server, and every route refuses a request with a Bearer
header (``403``, as the assistant's routes do). The sync runs **only** on ``POST /api/settings/handbook/sync``: no job, no timer, no call
at the start, and no tool of the assistant.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from contextlib import closing
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from openartifact.api.assistant_chat import browser_only
from openartifact.api.contract import GATED, errors
from openartifact.api.deps import SessionDep
from openartifact.handbook import state
from openartifact.handbook.fetch import guarded_fetch
from openartifact.handbook.sync import (
    DEFAULT_REF,
    DEFAULT_REPOSITORY,
    Fetch,
    SettingsError,
    SyncResult,
    loaded,
    sync,
)
from openartifact.security import require_operator

DESCRIPTION = (
    "The handbook (ADR-124) and its manual sync from the public repository (card #283), for the browser only: a request with an "
    "``Authorization: Bearer`` header is refused with ``403``, and these routes are neither on ``/api/v1`` nor in the MCP server. "
    "``repository`` (``owner/name``) and ``ref`` (a branch, default ``main``) are the only settings; the host is fixed to "
    "``codeload.github.com`` over HTTPS."
)
BUSY = "A handbook update is already running."


class HandbookWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repository: str = Field(max_length=200, description="owner/name of the public repository")
    ref: str = Field(max_length=100, description="The branch, for example main")


class SyncResultRead(BaseModel):
    status: str = Field(description="updated, up_to_date or failed")
    pages: int
    source_version: str | None
    source_ref: str | None
    fetched_at: str
    error: str | None


class HandbookRead(BaseModel):
    repository: str
    ref: str
    loaded: bool = Field(description="False until the first successful update")
    pages: int
    source_version: str | None = Field(description="handbook_version of the page index")
    source_ref: str | None
    fetched_at: str | None = Field(description="When the loaded set was fetched (UTC)")
    last_result: SyncResultRead | None = Field(
        description="The result of the last update, kept over a restart"
    )


def _database(request: Request) -> sqlite3.Connection:
    settings = request.app.state.settings
    # opened here and used in worker threads one at a time; autocommit mode, as ``replace_all`` needs
    return sqlite3.connect(
        settings.data_dir / settings.database_filename,
        timeout=30,
        isolation_level=None,
        check_same_thread=False,
    )


async def _read(request: Request, session: Any) -> HandbookRead:
    repository, ref = await state.load_choice(session)
    last = await state.load_last(session)
    with closing(_database(request)) as conn:
        count, version, source_ref, fetched_at = loaded(conn)
    return HandbookRead(
        repository=repository,
        ref=ref,
        loaded=count > 0,
        pages=count,
        source_version=version,
        source_ref=source_ref,
        fetched_at=fetched_at,
        last_result=SyncResultRead(**last) if last else None,
    )


def _fetch(request: Request) -> Fetch:
    """The injected fetch of a test, else the guarded request of the application (a test base may reach this machine)."""
    injected: Fetch | None = getattr(request.app.state, "handbook_fetch", None)
    if injected is not None:
        return injected
    return guarded_fetch(allow_private=request.app.state.settings.handbook_test_base is not None)


def build_handbook_router(prefix: str, tags: Sequence[str]) -> APIRouter:
    router = APIRouter(
        prefix=f"{prefix}/settings/handbook",
        tags=list(tags),
        responses=GATED,
        dependencies=[Depends(browser_only)],
    )

    @router.get(
        "",
        response_model=HandbookRead,
        name="get_handbook",
        summary="Get the handbook's settings and state",
        description=DESCRIPTION
        + f" Without a saved choice: ``{DEFAULT_REPOSITORY}`` and ``{DEFAULT_REF}``.",
    )
    async def get_handbook(request: Request, session: SessionDep) -> HandbookRead:
        return await _read(request, session)

    @router.put(
        "",
        response_model=HandbookRead,
        name="put_handbook",
        summary="Change the repository and branch of the handbook",
        description=DESCRIPTION
        + " A repository or branch that does not pass the check is ``422``.",
        responses=errors(422, write=True, body=True),
        dependencies=[Depends(require_operator)],
    )
    async def put_handbook(
        payload: HandbookWrite, request: Request, session: SessionDep
    ) -> HandbookRead:
        log = request.app.state.security_log
        try:
            repository, ref = await state.save_choice(session, payload.repository, payload.ref)
        except SettingsError as error:
            await log.record(
                "handbook.settings", "refused", payload.repository[:100], {"reason": str(error)}
            )
            raise HTTPException(422, str(error)) from None
        await session.commit()
        await log.record("handbook.settings", "ok", repository, {"ref": ref})
        return await _read(request, session)

    @router.post(
        "/sync",
        response_model=SyncResultRead,
        name="sync_handbook",
        summary="Update the handbook from the repository",
        description=DESCRIPTION
        + " Fetches the archive of the branch with the ETag of the last update; ``200`` with ``status`` ``updated``, ``up_to_date`` "
        "or ``failed`` (then ``error`` says why and the loaded pages stay as they were). ``409`` while another update runs.",
        responses=errors(409, write=True),
        dependencies=[Depends(require_operator)],
    )
    async def sync_handbook(request: Request, session: SessionDep) -> SyncResultRead:
        lock = request.app.state.handbook_lock
        if lock.locked():
            raise HTTPException(409, BUSY)
        async with lock:
            settings = await state.load_settings(
                session, request.app.state.settings.handbook_test_base
            )
            await (
                session.rollback()
            )  # the read must not hold the database while the archive is fetched
            conn = _database(request)
            try:
                result: SyncResult = await sync(conn, settings, _fetch(request))
            finally:
                conn.close()
            await state.save_result(session, settings, result)
            await session.commit()
        await request.app.state.security_log.record(
            "handbook.sync",
            "ok" if result.status != "failed" else "failed",
            f"{settings.repository}@{settings.ref}",
            {"status": result.status, "pages": result.pages, "error": result.error},
        )
        return SyncResultRead(**result.public())  # type: ignore[arg-type]

    return router
