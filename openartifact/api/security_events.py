"""The security events (``/api/security-events``, WP-06): the operator reads them, the newest first; nobody changes them."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from openartifact.api.contract import GATED, errors
from openartifact.security import require_operator
from openartifact.security_events import RefusalsRead, SecurityEventRead, SecurityLog

router = APIRouter(
    prefix="/api/security-events",
    tags=["security"],
    responses=GATED | errors(403),
    dependencies=[Depends(require_operator)],
)


def get_log(request: Request) -> SecurityLog:
    log: SecurityLog = request.app.state.security_log
    return log


@router.get(
    "", response_model=list[SecurityEventRead], summary="The security events", responses=errors(422)
)
async def list_security_events(
    log: Annotated[SecurityLog, Depends(get_log)],
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    before: datetime | None = None,
) -> list[SecurityEventRead]:
    """Sign-ins, sign-outs, refused tokens, changes of credentials, secrets, providers and settings, ended sessions and runs
    of code, the newest first; ``before`` (the ``at`` of the last one shown) pages back. Never a value or a token."""
    return await log.list(limit, before)


@router.get("/refusals", response_model=RefusalsRead, summary="The sign-ins that were turned away")
async def count_refusals(log: Annotated[SecurityLog, Depends(get_log)]) -> RefusalsRead:
    """How many sign-ins were turned away since the application started (wrong or unknown bearer tokens and sessions, wrong tokens at
    the sign-in page, refused or failed single sign-ons), by kind, and when the last one was. Every refusal counts, also the ones
    the table does not store when they come in a flood. The count is in memory: a restart starts again at zero."""
    return log.refusals()
