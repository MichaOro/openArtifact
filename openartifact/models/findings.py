"""What the start found that was wrong or weak, kept until the user has seen it (card #295, migration 0098)."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from openartifact.database import Base


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class StartupFinding(Base):
    """One finding of the start (``startup_findings.Finding``): what kind (``code``), how serious (``severity``), what it is about
    (``subject``: a setting's name or a path, never a value), the English sentence and, for an unknown setting, the known name that is close.

    ``fingerprint`` is the SHA-256 of the kind and the sentence: the same finding at the next start is the same row (``last_seen_at``
    moves, ``acknowledged_at`` stays), a changed one is a new row. Written only by ``startup_findings_service``."""

    __tablename__ = "startup_findings"
    __table_args__ = (Index("ix_startup_findings_fingerprint", "fingerprint", unique=True),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    code: Mapped[str] = mapped_column(String(32))
    severity: Mapped[str] = mapped_column(String(16))
    subject: Mapped[str] = mapped_column(String(255), default="", server_default="")
    suggestion: Mapped[str | None] = mapped_column(String(255), nullable=True, default=None)
    message: Mapped[str] = mapped_column(Text)
    first_seen_at: Mapped[datetime] = mapped_column(default=_now)
    last_seen_at: Mapped[datetime] = mapped_column(default=_now)
    acknowledged_at: Mapped[datetime | None] = mapped_column(nullable=True, default=None)
