"""The pages of the handbook, kept in the database (card #282, ADR-124 addendum)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from openartifact.database import Base


class HandbookPage(Base):
    """One page of the handbook (migration 0095). The table is empty until the user updates the handbook from the repository. The full-text
    index ``handbook_fts`` (FTS5, made by the migration, not a model) is kept in step by ``openartifact.handbook.store.replace_all``, the
    only code that writes this table.

    Attributes:
        id: The page id (kebab-case, the file name without ``.md``).
        summary: One sentence.
        order_no: The place in the handbook (the cover page ``index`` has 0).
        since, until: The versions the page applies from and until (``until`` is empty for a page that still applies).
        tags: A JSON list of words, or empty.
        text: The page without its front matter.
        source: Where the set came from (``repository``).
        source_version: The ``handbook_version`` of the page ``index`` (the newest application version the handbook describes), if known.
        source_ref: The branch or tag the set was fetched from.
        fetched_at: When the set was written (UTC).
        sha256: The hex SHA-256 of ``text`` (UTF-8).
    """

    __tablename__ = "handbook_pages"

    id: Mapped[str] = mapped_column(String(200), primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    summary: Mapped[str] = mapped_column(String(500))
    order_no: Mapped[int] = mapped_column(Integer)
    since: Mapped[str] = mapped_column(String(16))
    until: Mapped[str | None] = mapped_column(String(16), nullable=True)
    tags: Mapped[str | None] = mapped_column(Text, nullable=True)
    text: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(16))
    source_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_ref: Mapped[str] = mapped_column(String(200))
    fetched_at: Mapped[datetime]
    sha256: Mapped[str] = mapped_column(String(64))
