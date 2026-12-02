"""Pieces the read models share."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from pydantic import PlainSerializer

#: The longest text the system writes for one card body, one comment and one message to the assistant (the owner's decision of
#: 2026-11-29: 10,000 had cut long audit specs off; card #429: the assistant's input is the same). ONE value: ``tasks/schemas.py``,
#: ``comments/schemas.py`` and ``api/assistant_chat.py`` import it, and the page reads it from the assistant's options.
BODY_MAX_LENGTH = 100_000


def as_utc(value: datetime) -> datetime:
    """The datetime as timezone-aware UTC (SQLite returns naive ones; they are always UTC)."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def utc_iso(value: datetime) -> str:
    """ISO-8601 in UTC with a ``Z`` suffix. SQLite returns naive datetimes; they are always UTC."""
    return as_utc(value).isoformat().replace("+00:00", "Z")


#: A datetime that is written as ``utc_iso`` says, in every read model.
UtcDateTime = Annotated[datetime, PlainSerializer(utc_iso, return_type=str)]
