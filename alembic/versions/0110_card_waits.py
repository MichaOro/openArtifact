"""A card that waits for its children, and the wakes that were remembered for it (card #653, ADR-182).

Revision ID: 0110
Revises: 0109
Create Date: 2026-12-13

One new table, no rebuild of an existing one: ``card_waits`` has one row per card, with the resume block of the node that parked the card (``block``,
``mode``, ``execution_id``, ``parked_at``; all ``NULL`` while nothing is parked) and the wakes that were remembered for it (``wake_count``,
``wake_from``, ``wake_at`` for plain wakes, ``wake_place`` for the first wake that named a place). The row goes with its card (the foreign key
cascades). A row exists only while it holds something.

The guard views (``v_guard_*``) read none of the new table, so they are no obstacle to creating it; they are dropped in both directions all the same
(and made again at every start, ``engine/guard_views.py``), as every migration since 0066 does, so that this one cannot be the one that breaks the
rule by a later edit.

The downgrade drops the table with what it holds: a parked card then waits for ever in the older version, which knows no waiting node. (The downgrade of
0103 refuses while a node of a kind added after it, such as the one that parks a card, is stored.)
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0110"
down_revision: str | None = "0109"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Every view of ``engine/guard_views.VIEWS``.
GUARD_VIEWS = (
    "v_guard_runs",
    "v_guard_steps",
    "v_guard_tool_calls",
    "v_guard_agent_turns",
    "v_guard_agent_calls",
    "v_guard_outside_agent_content",
    "v_guard_decisions",
    "v_guard_artifacts",
    "v_guard_lanes",
)


def _drop_guard_views() -> None:
    for view in GUARD_VIEWS:
        op.execute(f"DROP VIEW IF EXISTS {view}")


def upgrade() -> None:
    _drop_guard_views()
    op.create_table(
        "card_waits",
        sa.Column("task_id", sa.String(length=36), nullable=False),
        sa.Column("block", sa.Text(), nullable=True),
        sa.Column("mode", sa.String(length=16), nullable=True),
        sa.Column("execution_id", sa.String(length=36), nullable=True),
        sa.Column("parked_at", sa.DateTime(), nullable=True),
        sa.Column("wake_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("wake_from", sa.Integer(), nullable=True),
        sa.Column("wake_at", sa.DateTime(), nullable=True),
        sa.Column("wake_place", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("task_id"),
    )


def downgrade() -> None:
    _drop_guard_views()
    op.drop_table("card_waits")
