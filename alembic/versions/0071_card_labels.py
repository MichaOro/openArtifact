"""Card labels: the labels the user defines and which of them a card carries (ADR-098).

Revision ID: 0071
Revises: 0070
Create Date: 2026-11-28

``card_labels`` holds the labels (``id`` a uuid that never changes, ``name`` unique ignoring case, ``tone``, ``position``); ``task_labels`` says which
cards carry which label (a composite key, both columns foreign keys with ``ON DELETE CASCADE``, an index on ``label_id`` for "the cards with this label").
Both are new tables: ``tasks`` is not touched, so there is no rebuild. The guard views stand on ``tasks`` and are made again at every start, after the
migrations; both directions drop them first (the lesson of 0066 to 0070), so a table that is created or dropped here never meets them.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0071"
down_revision: str | None = "0070"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GUARD_VIEWS = (
    "v_guard_runs",
    "v_guard_steps",
    "v_guard_tool_calls",
    "v_guard_artifacts",
    "v_guard_lanes",
)


def _drop_guard_views() -> None:
    for view in GUARD_VIEWS:
        op.execute(f"DROP VIEW IF EXISTS {view}")


def upgrade() -> None:
    _drop_guard_views()
    op.create_table(
        "card_labels",
        sa.Column("id", sa.String(length=36), primary_key=True, nullable=False),
        sa.Column("name", sa.String(length=24, collation="NOCASE"), nullable=False),
        sa.Column("tone", sa.String(length=16), nullable=False, server_default="neutral"),
        sa.Column("position", sa.Integer(), nullable=False),
    )
    op.create_index("ux_card_labels_name", "card_labels", ["name"], unique=True)
    op.create_table(
        "task_labels",
        sa.Column(
            "task_id",
            sa.String(length=36),
            sa.ForeignKey("tasks.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "label_id",
            sa.String(length=36),
            sa.ForeignKey("card_labels.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
    )
    op.create_index("ix_task_labels_label_id", "task_labels", ["label_id"])


def downgrade() -> None:
    _drop_guard_views()
    op.drop_index("ix_task_labels_label_id", table_name="task_labels")
    op.drop_table("task_labels")
    op.drop_index("ux_card_labels_name", table_name="card_labels")
    op.drop_table("card_labels")
