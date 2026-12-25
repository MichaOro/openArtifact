"""``GET /api/session``: does the browser's session still let it in? (ADR-194)

``204`` when it does, ``401`` when it does not. The endpoint exists for the client reaction of ADR-194 (ask when a page comes back
from the history and when a stream ends, to hide what a signed-out browser must not show). The pages ask: ``static/js/wipe.js``
``checkSession`` when the event stream of a page closes for good and when a tab becomes visible again, and the guard of ``theme.js``
when a page comes back from the back/forward cache (it sends the page's masked binding, so a different session or person answers ``409``: wipe and load again); a ``401`` wipes what the tab keeps and goes to the sign-in. When the session of an
open page is revoked the server ends its event stream (within 15 s, ``openartifact_core/events.py``), and the closed stream is what makes
the page ask. The path is one of ``security.OPEN_PATHS``: the gate's ``verify`` would note a
last use for every call, and an open tab that only asks must still reach the idle limit. So this handler reads the cookie
itself and only reads. Not to be mixed up with ``/api/sessions`` (the operator's list, ``api/sessions.py``).
"""

from __future__ import annotations

from fastapi import APIRouter, Request, Response, status
from fastapi.responses import JSONResponse

from openartifact.api.contract import errors
from openartifact.security import cookie_name, cookie_secure, unauthorized

router = APIRouter(prefix="/api", tags=["sessions"])

#: The request header with which a restored page sends the masked binding it was written with (``web/page_binding.py``).
BINDING_HEADER = "x-oa-page-binding"
MAX_BINDING_CHARS = 512

NO_CONTENT = {"description": "The session lets the browser in (also without a configured token)."}


@router.get(
    "/session",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Whether the browser session still lets it in",
    responses={204: NO_CONTENT, **errors(401), 409: {"description": "The page was written for another session or person."}},
)
async def check_session(request: Request) -> Response:
    """``204`` with a usable session, or when no token is configured (nobody signs in); ``401`` otherwise. It writes nothing.

    A restored page may send the masked binding of its first HTML in ``X-OA-Page-Binding``: ``204`` only when it belongs to this session
    and person, ``409`` (``no-store``) when it does not, so the page wipes and loads again for the person signed in now. Without the
    header (a page of open mode, which has no binding) the answer is as before."""
    settings = request.app.state.settings
    if not settings.api_token:
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    sessions = request.app.state.sessions
    value = request.cookies.get(cookie_name(cookie_secure(settings, request.url.scheme)))
    session_id = await sessions.identify(value)
    if session_id is not None and await sessions.usable(session_id):
        masked = request.headers.get(BINDING_HEADER)
        if masked is not None:
            who = await sessions.whose(value)
            if (
                who is None
                or len(masked) > MAX_BINDING_CHARS
                or not sessions.binding_matches(masked, *who)
            ):
                return JSONResponse(
                    {"detail": "The page belongs to another session"},
                    status_code=status.HTTP_409_CONFLICT,
                    headers={"Cache-Control": "no-store"},
                )
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    return unauthorized("Sign in or send the API token as 'Authorization: Bearer <token>'")
