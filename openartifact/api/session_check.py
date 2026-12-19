"""``GET /api/session``: does the browser's session still let it in? (ADR-194)

``204`` when it does, ``401`` when it does not. The endpoint exists for the client reaction of ADR-194 (ask when a page comes back
from the history and when a stream ends, to hide what a signed-out browser must not show). That reaction follows in a later change:
no page calls the endpoint yet. Today, when the session of an open page is revoked, the server ends its event stream (within 15 s,
``openartifact_core/events.py``); the stream closes and the page keeps what it shows until its next navigation or API call, which
``http.js`` sends to the sign-in page on the ``401``. The path is one of ``security.OPEN_PATHS``: the gate's ``verify`` would note a
last use for every call, and an open tab that only asks must still reach the idle limit. So this handler reads the cookie
itself and only reads. Not to be mixed up with ``/api/sessions`` (the operator's list, ``api/sessions.py``).
"""

from __future__ import annotations

from fastapi import APIRouter, Request, Response, status

from openartifact.api.contract import errors
from openartifact.security import cookie_name, cookie_secure, unauthorized

router = APIRouter(prefix="/api", tags=["sessions"])

NO_CONTENT = {"description": "The session lets the browser in (also without a configured token)."}


@router.get(
    "/session",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Whether the browser session still lets it in",
    responses={204: NO_CONTENT, **errors(401)},
)
async def check_session(request: Request) -> Response:
    """``204`` with a usable session, or when no token is configured (nobody signs in); ``401`` otherwise. It writes nothing."""
    settings = request.app.state.settings
    if not settings.api_token:
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    sessions = request.app.state.sessions
    value = request.cookies.get(cookie_name(cookie_secure(settings, request.url.scheme)))
    session_id = await sessions.identify(value)
    if session_id is not None and await sessions.usable(session_id):
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    return unauthorized("Sign in or send the API token as 'Authorization: Bearer <token>'")
