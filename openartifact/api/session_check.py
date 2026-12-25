"""``GET /api/session``: does the browser's session still let it in? (ADR-194)

``204`` when it does, ``401`` when it does not. The endpoint exists for the client reaction of ADR-194 (ask when a page comes back
from the history and when a stream ends, to hide what a signed-out browser must not show). The pages ask: ``static/js/wipe.js``
``checkSession`` when the event stream of a page closes for good and when a tab becomes visible again, and the guard of ``theme.js``
when a page comes back from the back/forward cache (it is shown again after any ``204``: the endpoint does not say who is signed in, so
a change of the signed-in person is noticed through the page binding: see below); a ``401`` wipes what the tab keeps and goes to the sign-in. When the session of an
open page is revoked the server ends its event stream (within 15 s, ``openartifact_core/events.py``), and the closed stream is what makes
the page ask. The path is one of ``security.OPEN_PATHS``: the gate's ``verify`` would note a
last use for every call, and an open tab that only asks must still reach the idle limit. So this handler reads the cookie
itself and only reads. Not to be mixed up with ``/api/sessions`` (the operator's list, ``api/sessions.py``).

The page binding (``session_binding.py``): a page of a signed-in browser carries a masked value bound to its session and person. The guard
sends it in ``X-OA-Binding``; ``204`` says it belongs to the session and person of this request, ``409`` that it does not (another person or
another sign-in: the page must be wiped and loaded again). Without the header (a page of open mode, a caller that only asks whether the
session lives) the answer is as before. Neither a session id nor an unmasked value is in the request, the answer or a log.
"""

from __future__ import annotations

from fastapi import APIRouter, Request, Response, status

from openartifact import identity, session_binding
from openartifact.api.contract import errors
from openartifact.security import cookie_name, cookie_secure, unauthorized

router = APIRouter(prefix="/api", tags=["sessions"])

NO_CONTENT = {
    "description": "The session lets the browser in (also without a configured token), and the page binding, if sent, belongs to it."
}
CONFLICT = {
    "description": "The session is good, but the page binding sent in X-OA-Binding was made for another session or person."
}


@router.get(
    "/session",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Whether the browser session still lets it in",
    responses={204: NO_CONTENT, 409: CONFLICT, **errors(401)},
)
async def check_session(request: Request) -> Response:
    """``204`` with a usable session, or when no token is configured (nobody signs in); ``401`` otherwise; ``409`` when a page binding is sent and is not this session's and person's. It writes nothing."""
    settings = request.app.state.settings
    if not settings.api_token:
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    sessions = request.app.state.sessions
    value = request.cookies.get(cookie_name(cookie_secure(settings, request.url.scheme)))
    info = await sessions.peek(value)
    if info is None:
        return unauthorized("Sign in or send the API token as 'Authorization: Bearer <token>'")
    masked = request.headers.get(session_binding.HEADER)
    if masked is None:
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    person = await identity.resolve(
        identity.Evidence(
            access="session",
            subject=info.subject or None,
            headers={k.lower(): v for k, v in request.headers.items()},
        )
    )
    if session_binding.belongs(settings.secret_key, info.id, person.id if person else "", masked):
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    return Response(status_code=status.HTTP_409_CONFLICT)
