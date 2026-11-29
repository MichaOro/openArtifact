"""The browser sessions (``/api/sessions``, security remediation WP-05): the operator lists them and ends any one.

Only the operator (the environment token or a signed-in browser) may; a managed token gets ``403``. A session's secret never
leaves the server: the list shows who, from which browser, since when and until when.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from openartifact.api.contract import GATED, errors
from openartifact.exceptions import ArtifactError
from openartifact.security import current_session, require_operator
from openartifact.sessions import SessionRead, SessionService

router = APIRouter(
    prefix="/api/sessions",
    tags=["sessions"],
    responses=GATED | errors(403),
    dependencies=[Depends(require_operator)],
)


def get_sessions(request: Request) -> SessionService:
    service: SessionService = request.app.state.sessions
    return service


SessionsDep = Annotated[SessionService, Depends(get_sessions)]


@router.get("", response_model=list[SessionRead], summary="The active browser sessions")
async def list_sessions(sessions: SessionsDep) -> list[SessionRead]:
    """Every session that would let a browser in now, the newest use first; ``current`` marks the one of this request."""
    return await sessions.active(current_session.get())


@router.delete(
    "/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="End one browser session",
    responses=errors(404, 422, write=True),
)
async def revoke_session(session_id: str, sessions: SessionsDep) -> Response:
    """The browser of that session is signed out at its next request."""
    if not await sessions.revoke(session_id):
        raise ArtifactError(404, "There is no active session with this id")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="End every other browser session",
    responses=errors(write=True),
)
async def revoke_other_sessions(sessions: SessionsDep) -> Response:
    """Every session but the one of this request (with the environment token: every session)."""
    await sessions.revoke_all(keep=current_session.get())
    return Response(status_code=status.HTTP_204_NO_CONTENT)
