"""The sessions of the assistant and their messages (card #258, ADR-127)."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from openartifact.database import Base


class AssistantSession(Base):
    """One conversation of the assistant (migration 0094). It belongs to no card and no execution.

    Attributes:
        status: ``running``, ``done``, ``stopped``, ``failed`` or ``limit``.
        origin: Where it came from, the word ``assistant`` (the author kind of what it writes elsewhere).
        title: A short text cut from the first message.
        definition: The frozen definition as JSON text: provider NAME and model, limits, enabled tools. Never a secret.
        tokens_in, tokens_out: Totals of the session.
        error: A short text when the session failed or hit a limit.
    """

    __tablename__ = "assistant_sessions"
    __table_args__ = (Index("ix_assistant_sessions_started", "started_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(UTC))
    ended_at: Mapped[datetime | None] = mapped_column(nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="running", server_default="running")
    origin: Mapped[str] = mapped_column(String(16), default="assistant", server_default="assistant")
    title: Mapped[str] = mapped_column(String(80), default="", server_default="")
    definition: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")
    tokens_in: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    tokens_out: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(String(200), nullable=True)


class AssistantMessage(Base):
    """One message of a session: what the user wrote, what the model answered or what a tool returned.

    Attributes:
        seq: The place in the session, from 1; unique within it.
        role: ``user``, ``assistant`` or ``tool``.
        text: The text, cut to a limit with a marker.
        tool_calls: JSON text, a list of ``{name, arguments, ok}``; the arguments are cut and hide secrets.
        tokens: The tokens of the round an assistant message belongs to (prompt and completion together).
        prompt_tokens, completion_tokens: The split of ``tokens`` (migration 0105); ``None`` for a message of before, for a message that is no
            round and when the provider did not say.
    """

    __tablename__ = "assistant_messages"
    __table_args__ = (
        UniqueConstraint("session_id", "seq", name="uq_assistant_messages_session_seq"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("assistant_sessions.id", ondelete="CASCADE")
    )
    seq: Mapped[int] = mapped_column(Integer)
    role: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text, default="", server_default="")
    tool_calls: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")
    tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(UTC))
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
