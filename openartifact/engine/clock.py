"""The clock the engine reads (card #448): ``${now}`` asks it, and a test replaces :func:`utcnow` to fix the time.

Nothing else in the engine should call ``datetime.now`` for a value a node can read, so that a test never depends on the real time.
"""

from __future__ import annotations

from datetime import UTC, datetime


def utcnow() -> datetime:
    """The current time, timezone-aware, UTC. The one function a test replaces (``monkeypatch.setattr(clock, "utcnow", ...)``)."""
    return datetime.now(UTC)


def now_text() -> str:
    """The current time as ``${now}`` shows it: UTC, ISO 8601 to the second, with ``Z`` (``2026-12-03T09:15:00Z``)."""
    return utcnow().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
