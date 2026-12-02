"""``/api/startup-findings``: what the start found that was wrong or weak, and the acknowledgement (card #295, ADR-101 and ADR-106 addenda).

The window that shows the findings reads them here and acknowledges them here. Only the browser's router (``/api``) mounts it: not
``/api/v1``, not the MCP server, and the acknowledgement refuses a request that carries a Bearer header (``browser_only`` of the
assistant's routes), also with a valid token: a finding is for the person who sits at the application, the cause is a matter for the
configuration and the host. The list is open to the operator like every page's data.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from openartifact.api.contract import GATED, errors
from openartifact.models import StartupFinding
from openartifact.schemas_common import UtcDateTime
from openartifact.security import principal, require_operator
from openartifact.startup_findings_service import Filter, StartupFindings

REFUSED = "Startup findings are acknowledged from the application window only."

router = APIRouter(
    prefix="/api/startup-findings",
    tags=["startup findings"],
    responses=GATED | errors(403),
    dependencies=[Depends(require_operator)],
)


def get_findings(request: Request) -> StartupFindings:
    service: StartupFindings = request.app.state.startup_findings
    return service


ServiceDep = Annotated[StartupFindings, Depends(get_findings)]


async def browser_only() -> None:
    """Refuse a request with a Bearer header; the browser (a session cookie) and an instance without a token (open mode) pass."""
    if principal.get() is not None:
        raise HTTPException(403, REFUSED)


class StartupFindingRead(BaseModel):
    """One finding of the start. ``subject`` is a setting's name or a path, never a value; ``message`` is the English sentence the log carries."""

    id: str
    code: str
    severity: Literal["warning", "notice"]
    subject: str
    suggestion: str | None
    message: str
    first_seen_at: UtcDateTime
    last_seen_at: UtcDateTime
    acknowledged: bool
    acknowledged_at: UtcDateTime | None

    @classmethod
    def of(cls, row: StartupFinding) -> StartupFindingRead:
        return cls(
            id=row.id,
            code=row.code,
            severity=row.severity,  # type: ignore[arg-type]
            subject=row.subject,
            suggestion=row.suggestion,
            message=row.message,
            first_seen_at=row.first_seen_at,
            last_seen_at=row.last_seen_at,
            acknowledged=row.acknowledged_at is not None,
            acknowledged_at=row.acknowledged_at,
        )


class StartupFindingsAcknowledge(BaseModel):
    """``POST /api/startup-findings/acknowledge``: the findings that were seen, by id, or ``all`` of the unseen ones."""

    model_config = ConfigDict(extra="forbid")

    ids: list[str] | None = Field(default=None, min_length=1, max_length=500)
    all: bool = False

    @model_validator(mode="after")
    def _one_of(self) -> StartupFindingsAcknowledge:
        if (self.ids is None) == (not self.all):
            raise ValueError("send either ids or all: true")
        return self


class StartupFindingsAcknowledged(BaseModel):
    """How many findings an acknowledge marked now and which (asking again marks none)."""

    acknowledged: int
    ids: list[str]


@router.get(
    "",
    response_model=list[StartupFindingRead],
    summary="What the start found that was wrong or weak",
    responses=errors(422),
)
async def list_startup_findings(
    service: ServiceDep, acknowledged: Annotated[Filter, Query()] = "false"
) -> list[StartupFindingRead]:
    """The findings of the last starts: unknown setting names (with a suggestion when one is close), the security warnings and a directory
    that cannot be reached. ``acknowledged`` is ``false`` (the default: the unseen ones, what the window shows), ``true`` or ``any``. A
    finding that did not change is the same one at every start. Never a value of a secret, only names."""
    return [StartupFindingRead.of(row) for row in await service.read(acknowledged)]


@router.post(
    "/acknowledge",
    response_model=StartupFindingsAcknowledged,
    summary="Acknowledge findings of the start (the application window only)",
    dependencies=[Depends(browser_only)],
    responses=errors(422, write=True, body=True),
)
async def acknowledge_startup_findings(
    payload: StartupFindingsAcknowledge, service: ServiceDep
) -> StartupFindingsAcknowledged:
    """Mark findings as seen: the ones in ``ids``, or ``all`` that were not acknowledged yet. An acknowledged finding is not shown again, in
    any browser, unless it changes. Asking twice marks nothing more. Refused with ``403`` when the request carries a Bearer header: only the
    application window acknowledges."""
    marked = await service.acknowledge(payload.ids)
    return StartupFindingsAcknowledged(acknowledged=len(marked), ids=marked)
