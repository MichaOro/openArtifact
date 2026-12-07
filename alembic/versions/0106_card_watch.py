"""The watch of a card and what was missed on watched cards (ADR-149).

Revision ID: 0106
Revises: 0105
Create Date: 2026-12-07

Two new tables, no rebuild of an existing one (so the guard views, which read none of them, are no obstacle):

``card_watches`` holds one row per person and watched card with the chosen types (a JSON list). ``missed_notifications`` holds what happened to a
watched card while no page was connected, until the person has seen it. Both are bound to the acting person (``person``, ADR-131) and to the card
(a foreign key that cascades: a deleted card takes its rows with it). Neither holds any text of a card or a comment: the card, the type, the
time and a short hint.

The downgrade drops both tables with what they hold: a watch is only a wish, and what was missed is only a hint to look at the history.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0106"
down_revision: str | None = "0105"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "card_watches",
        sa.Column("person", sa.String(length=24), nullable=False),
        sa.Column("task_id", sa.String(length=36), nullable=False),
        sa.Column("types", sa.Text(), server_default="[]", nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("person", "task_id"),
    )
    op.create_index("ix_card_watches_task", "card_watches", ["task_id"])
    op.create_table(
        "missed_notifications",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("person", sa.String(length=24), nullable=False),
        sa.Column("task_id", sa.String(length=36), nullable=False),
        sa.Column("type", sa.String(length=16), nullable=False),
        sa.Column("actor_kind", sa.String(length=16), nullable=False),
        sa.Column("hint", sa.String(length=64), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_missed_notifications_person_created",
        "missed_notifications",
        ["person", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_missed_notifications_person_created", table_name="missed_notifications")
    op.drop_table("missed_notifications")
    op.drop_index("ix_card_watches_task", table_name="card_watches")
    op.drop_table("card_watches")
