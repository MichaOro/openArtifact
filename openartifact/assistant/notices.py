"""Small notices for the assistant window (card #290): a fact the user should see that is not part of an answer.

The first notice is ``github_rate_limit``: GitHub's limit for calls without a token is reached and the reading GitHub tools cannot act
until ``resets_at``. A tool only *posts* the fact here; what is shown, and where, is decided by the reader of the board (today the
assistant window reads the active notices with a session, ``GET /api/assistant/sessions/{id}``; the event ``assistant.notice`` is
published when one is posted). A later notification system reads the same fact from the same place; no tool changes for that.

The board lives in the memory of the process (one user, one process): a notice ends when its time has passed, or one hour after it
was posted when the time is not known, and a restart forgets it (GitHub's own answer brings it back at the next call).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from openartifact.events import EventBus

GITHUB_RATE_LIMIT = "github_rate_limit"
#: How long a notice without a known end is kept.
UNKNOWN_HOURS = 1


def stamp(moment: datetime) -> str:
    """``2026-12-02T14:00:00Z``: the form every notice carries a time in."""
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class Notice:
    kind: str
    #: When the thing noticed ends (the tools work again); ``None``: not known.
    resets_at: datetime | None
    #: Whether a token was in use (the limit of the token) or not (the limit of the public interface).
    token: bool
    expires: datetime

    def public(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "resets_at": stamp(self.resets_at) if self.resets_at else None,
            "token": self.token,
        }


class NoticeBoard:
    """The notices that are in force now, one per kind (a newer one replaces the older)."""

    def __init__(
        self, bus: EventBus | None = None, now: Callable[[], datetime] | None = None
    ) -> None:
        self._bus = bus
        self._now = now or (lambda: datetime.now(UTC))
        self._notices: dict[str, Notice] = {}

    def post(self, kind: str, *, resets_at: datetime | None, token: bool) -> None:
        now = self._now()
        known = resets_at is not None and resets_at > now
        expires = resets_at if known and resets_at else now + timedelta(hours=UNKNOWN_HOURS)
        notice = Notice(kind, resets_at, token, expires)
        self._notices[kind] = notice
        if self._bus is not None:
            self._bus.publish("assistant.notice", notice.public())

    def active(self) -> list[dict[str, Any]]:
        now = self._now()
        self._notices = {k: n for k, n in self._notices.items() if n.expires > now}
        return [n.public() for n in self._notices.values()]


__all__ = ["GITHUB_RATE_LIMIT", "Notice", "NoticeBoard", "stamp"]
