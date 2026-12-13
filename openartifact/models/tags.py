"""The tags of the management pages (card #633, ADR-176): one pool of tags per page and the tags an element carries.

A tag belongs to exactly one page (``agents``, ``guards``, ``pipelines``, ``actions``): the same name on two pages is two tags. Its name is
unique on its page ignoring case. Which tags an agent, a guard, a pipeline or an action carries is a row of :class:`PageTagLink` each, with a
foreign key to the element that cascades, so a deleted element or a deleted tag takes its rows with it.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from openartifact.database import Base

#: The pages that have a pool of tags, as stored in ``page_tags.page``.
PAGES = ("agents", "guards", "pipelines", "actions")


class PageTag(Base):
    """A tag of the pool of one management page (migration 0107).

    Attributes:
        page: ``agents``, ``guards``, ``pipelines`` or ``actions``.
        name: 1 to 32 characters, unique on its page ignoring case (the index uses ``NOCASE``; the service compares with ``casefold``, which
            also folds letters beyond ASCII). The id never changes and survives a rename.
    """

    __tablename__ = "page_tags"
    __table_args__ = (
        Index("ux_page_tags_page_name", "page", "name", unique=True),
        CheckConstraint(
            "page IN ('agents', 'guards', 'pipelines', 'actions')", name="ck_page_tags_page"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    page: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(32, collation="NOCASE"))
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(UTC))


class PageTagLink(Base):
    """An element carries a tag (migration 0107). Exactly one of ``agent_id``, ``guard_id`` and ``graph_id`` is set (a check says so); each
    is a foreign key that cascades, as does ``tag_id``. ``position`` keeps the order the tags were given in (the first one is the one a
    card shows). That the tag is of the element's page is the service's rule (``page_tags.service``)."""

    __tablename__ = "page_tag_links"
    __table_args__ = (
        Index("ux_page_tag_links_agent", "agent_id", "tag_id", unique=True),
        Index("ux_page_tag_links_guard", "guard_id", "tag_id", unique=True),
        Index("ux_page_tag_links_graph", "graph_id", "tag_id", unique=True),
        Index("ix_page_tag_links_tag", "tag_id"),
        CheckConstraint(
            "(agent_id IS NOT NULL) + (guard_id IS NOT NULL) + (graph_id IS NOT NULL) = 1",
            name="ck_page_tag_links_one_element",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tag_id: Mapped[str] = mapped_column(String(36), ForeignKey("page_tags.id", ondelete="CASCADE"))
    agent_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("agents.id", ondelete="CASCADE"), nullable=True, default=None
    )
    guard_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("guard_definitions.id", ondelete="CASCADE"),
        nullable=True,
        default=None,
    )
    graph_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("graphs.id", ondelete="CASCADE"), nullable=True, default=None
    )
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
