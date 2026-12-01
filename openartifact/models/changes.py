"""The change log of the definitions (card #253, ADR-124): who changed a pipeline, an action, a guard or an agent, and what."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from openartifact.database import Base


class DefinitionChange(Base):
    """One entry of the change log of a definition (migration 0093).

    There is deliberately NO foreign key to the object: ``object_id`` is the id of a graph (``pipeline`` or ``action``), a guard
    definition or an agent, and the entries stay when the object is deleted (the log says what happened to it).

    Attributes:
        object_type: ``pipeline``, ``action``, ``guard`` or ``agent``.
        kind: What kind of change (a short word the writer chooses, at most 32 characters).
        actor_kind, actor_name: Who, as for comments (ADR-055): ``user``, ``api``, ``mcp``, ``run``, ``system`` or ``assistant``.
        data: A small JSON object: node and field NAMES, never values, secrets or long texts.
    """

    __tablename__ = "definition_changes"
    __table_args__ = (
        Index("ix_definition_changes_object_created", "object_type", "object_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    object_type: Mapped[str] = mapped_column(String(16))
    object_id: Mapped[str] = mapped_column(String(36))
    kind: Mapped[str] = mapped_column(String(32))
    actor_kind: Mapped[str] = mapped_column(String(16))
    actor_name: Mapped[str] = mapped_column(String(64))
    data: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(UTC))
