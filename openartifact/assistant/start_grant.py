"""The user's confirmation of a start (card #271, ADR-125 addendum): a one-start token a session holds on the server.

Only code of the application grants one: :func:`grant_start` is called by the browser route of card #262 after the user's click. No tool of
the assistant grants, reads or hands out a token, so a text in a card, a file, a comment or a run output cannot make one. A token is for
exactly ONE start (:func:`consume_start` takes it), expires after :data:`TTL_SECONDS` (a click of long ago does not allow a start now) and
is dropped when the session's run ends (:func:`revoke_start`) or the application restarts (the state lives in memory only).
"""

from __future__ import annotations

import time

#: How long a granted token stays valid.
TTL_SECONDS = 600.0

_granted: dict[str, float] = {}


def _now() -> float:
    return time.monotonic()


def grant_start(session_id: str) -> None:
    """Give the session a token for one start (a second grant does not make two)."""
    _granted[session_id] = _now() + TTL_SECONDS


def has_start(session_id: str) -> bool:
    """Whether the session holds a valid token (nothing is consumed)."""
    expires = _granted.get(session_id)
    if expires is None:
        return False
    if _now() >= expires:
        _granted.pop(session_id, None)
        return False
    return True


def consume_start(session_id: str) -> bool:
    """Take the token: ``True`` once, then ``False`` until the next grant. There is no ``await`` here, so two calls cannot both get it."""
    if not has_start(session_id):
        return False
    del _granted[session_id]
    return True


def revoke_start(session_id: str) -> None:
    """The session has ended: its token is gone."""
    _granted.pop(session_id, None)
