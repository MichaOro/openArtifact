"""The binding of a page to the browser session and the person it was written for (ADR-194).

A page the browser restores from its back/forward cache shows what it showed, whoever is signed in now. ``GET /api/session`` alone says only
that *some* session is usable, so a page of person A would be shown to person B who signed in on the same browser. Every HTML page of a
signed-in browser session therefore carries ``<meta name="oa-page-binding">``: an HMAC of the session id and the person with the secret
key (``SessionService.page_binding``), written **masked** with a fresh random pad for each response (``mask_binding``), so a compressed page
never shows a per-session constant beside reflected text (BREACH). The guard in ``static/js/theme.js`` sends the masked value in
``X-OA-Page-Binding`` to ``GET /api/session``; ``409`` means another session or person (wipe, load again).

No binding in open mode (nobody signs in), for the operator's bearer token (no browser session) and on the sign-in page. Every sign-in makes a
new session, so a page of an earlier sign-in of the same person is also loaded again once (harmless). The token sign-in has one operator
(an empty person), so its binding is that of the session only. The value is in no log and no URL; a page is ``no-store``.
"""

from __future__ import annotations

from typing import Any

from fastapi import Request

from openartifact.security import current_session, session_identity


def context_processor(request: Request) -> dict[str, Any]:
    """``page_binding`` for the template: the masked binding of this response, or ``""`` when the request has no browser session."""
    session_id = current_session.get()
    sessions = getattr(request.app.state, "sessions", None)
    if not session_id or sessions is None:
        return {"page_binding": ""}
    return {"page_binding": sessions.mask_binding(session_id, session_identity.get() or "")}
