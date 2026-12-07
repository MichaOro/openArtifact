"""Watching a card and what was missed on watched cards (ADR-149): the only notifications that are kept."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from openartifact.database import Base


class CardWatch(Base):
    """The watch of one card by one person (migration 0106): which kinds of change are to be told.

    There is no card text in it: the person (ADR-131: the acting person, ``identity.py``), the card and the chosen types. The row goes with
    the card (the foreign key cascades).

    Attributes:
        person: The id of the acting person who watches.
        types: A JSON list of the watch types (``openartifact.card_watch.WATCH_TYPES``), never empty: a watch without a type is deleted.
    """

    __tablename__ = "card_watches"
    __table_args__ = (Index("ix_card_watches_task", "task_id"),)

    person: Mapped[str] = mapped_column(String(24), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True
    )
    types: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(UTC))


class MissedNotification(Base):
    """Something that happened to a watched card while no page was connected (migration 0106), kept until the person has seen it.

    Only the card, the type, the time and a short hint: never the title, the description or the text of a comment. At most
    ``openartifact.card_watch.MISSED_LIMIT`` rows are kept per person; the oldest are dropped.

    Attributes:
        type: The watch type (``lane``, ``comment``, ``run`` ...).
        actor_kind: Who did it, as for the history (``api``, ``mcp``, ``run``, ``system``, ``assistant``).
        hint: At most 64 characters that say a little more, only from what the board names itself (the target lane or state, how a run
            ended); empty for the others.
    """

    __tablename__ = "missed_notifications"
    __table_args__ = (Index("ix_missed_notifications_person_created", "person", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    person: Mapped[str] = mapped_column(String(24))
    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("tasks.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(16))
    actor_kind: Mapped[str] = mapped_column(String(16))
    hint: Mapped[str] = mapped_column(String(64), default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(UTC))
