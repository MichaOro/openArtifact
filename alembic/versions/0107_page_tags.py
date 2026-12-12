"""The tags of the management pages: one pool per page and the tags an element carries (card #633, ADR-176).

Revision ID: 0107
Revises: 0106
Create Date: 2026-12-12

Two new tables, no rebuild of an existing one (so the guard views are no obstacle; ``graphs`` is only updated, never rebuilt):

``page_tags`` holds the pool of each page (``agents``, ``guards``, ``pipelines``, ``actions``): a name is unique on its page ignoring case.
``page_tag_links`` says which element carries which tag: exactly one of ``agent_id``, ``guard_id``, ``graph_id`` is set, each a foreign key
that cascades, and ``position`` keeps the order of the element's tags.

The tags pipelines and actions carried until now (the JSON list ``graphs.tags``, migration 0056) become tags of the pool of their page and
links: a name that two graphs of a page spell differently ("Epic", "epic") is one tag, spelt as the oldest graph spelt it, and the JSON list
of every graph is written again with the spelling of the pool (a value that is no JSON list of texts becomes ``[]``). ``graphs.tags`` stays as the list the API reads (the code keeps it equal to
the links). Agents and guards had no tags.

The downgrade writes ``graphs.tags`` of every graph from its links (so what was changed after the upgrade is kept for pipelines and actions),
then drops both tables: the tags of agents and guards are lost, the code of before has no place for them.
"""

import json
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa

from alembic import op

revision: str = "0107"
down_revision: str | None = "0106"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: The page of a graph by its kind.
_PAGE_OF_KIND = {"pipeline": "pipelines", "action": "actions"}


def _names(raw: object) -> list[str]:
    """The tags of one graph as the code of before kept them: trimmed, inner spaces made one, no empty ones, no repeats ignoring case
    (the first spelling stays). A value that is not a JSON list of texts gives no tags."""
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return []
    if not isinstance(value, list):
        return []
    clean: list[str] = []
    seen: set[str] = set()
    for item in value:
        text = " ".join(str(item).split())
        if text and text.casefold() not in seen:
            seen.add(text.casefold())
            clean.append(text)
    return clean


def _carry_over() -> None:
    bind = op.get_bind()
    # the form SQLAlchemy stores a DateTime in on SQLite
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")
    pools: dict[str, dict[str, tuple[str, str]]] = {page: {} for page in _PAGE_OF_KIND.values()}
    rows = bind.execute(
        sa.text("SELECT id, kind, tags FROM graphs ORDER BY created_at, id")
    ).fetchall()
    for graph_id, kind, raw in rows:
        page = _PAGE_OF_KIND.get(str(kind))
        names = _names(raw) if page is not None else []
        pool = pools.get(page or "", {})
        spelt: list[str] = []
        for position, name in enumerate(names):
            key = name.casefold()
            if key not in pool:
                pool[key] = (str(uuid.uuid4()), name)
                bind.execute(
                    sa.text(
                        "INSERT INTO page_tags (id, page, name, created_at) VALUES (:id, :page, :name, :at)"
                    ),
                    {"id": pool[key][0], "page": page, "name": name, "at": now},
                )
            bind.execute(
                sa.text(
                    "INSERT INTO page_tag_links (id, tag_id, graph_id, position) VALUES (:id, :tag, :graph, :position)"
                ),
                {
                    "id": str(uuid.uuid4()),
                    "tag": pool[key][0],
                    "graph": graph_id,
                    "position": position,
                },
            )
            spelt.append(pool[key][1])
        # the list keeps its place in the change order of the pages: a plain UPDATE, no ``updated_at``; a value that was no list of texts
        # (which no version of the code wrote, and which the code could not read) becomes an empty list
        if raw != json.dumps(spelt):
            bind.execute(
                sa.text("UPDATE graphs SET tags = :tags WHERE id = :id"),
                {"tags": json.dumps(spelt), "id": graph_id},
            )


def upgrade() -> None:
    op.create_table(
        "page_tags",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("page", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=32, collation="NOCASE"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "page IN ('agents', 'guards', 'pipelines', 'actions')", name="ck_page_tags_page"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ux_page_tags_page_name", "page_tags", ["page", "name"], unique=True)
    op.create_table(
        "page_tag_links",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tag_id", sa.String(length=36), nullable=False),
        sa.Column("agent_id", sa.String(length=36), nullable=True),
        sa.Column("guard_id", sa.String(length=36), nullable=True),
        sa.Column("graph_id", sa.String(length=36), nullable=True),
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
        sa.CheckConstraint(
            "(agent_id IS NOT NULL) + (guard_id IS NOT NULL) + (graph_id IS NOT NULL) = 1",
            name="ck_page_tag_links_one_element",
        ),
        sa.ForeignKeyConstraint(["tag_id"], ["page_tags.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["guard_id"], ["guard_definitions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["graph_id"], ["graphs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ux_page_tag_links_agent", "page_tag_links", ["agent_id", "tag_id"], unique=True
    )
    op.create_index(
        "ux_page_tag_links_guard", "page_tag_links", ["guard_id", "tag_id"], unique=True
    )
    op.create_index(
        "ux_page_tag_links_graph", "page_tag_links", ["graph_id", "tag_id"], unique=True
    )
    op.create_index("ix_page_tag_links_tag", "page_tag_links", ["tag_id"])
    _carry_over()


def downgrade() -> None:
    bind = op.get_bind()
    carried: dict[str, list[str]] = {}
    for graph_id, name in bind.execute(
        sa.text(
            "SELECT l.graph_id, t.name FROM page_tag_links l JOIN page_tags t ON t.id = l.tag_id "
            "WHERE l.graph_id IS NOT NULL ORDER BY l.graph_id, l.position, t.name"
        )
    ).fetchall():
        carried.setdefault(graph_id, []).append(name)
    for (graph_id,) in bind.execute(sa.text("SELECT id FROM graphs")).fetchall():
        bind.execute(
            sa.text("UPDATE graphs SET tags = :tags WHERE id = :id"),
            {"tags": json.dumps(carried.get(graph_id, [])), "id": graph_id},
        )
    op.drop_index("ix_page_tag_links_tag", table_name="page_tag_links")
    op.drop_index("ux_page_tag_links_graph", table_name="page_tag_links")
    op.drop_index("ux_page_tag_links_guard", table_name="page_tag_links")
    op.drop_index("ux_page_tag_links_agent", table_name="page_tag_links")
    op.drop_table("page_tag_links")
    op.drop_index("ux_page_tags_page_name", table_name="page_tags")
    op.drop_table("page_tags")
