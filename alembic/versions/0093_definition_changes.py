"""The change log of the definitions: the table ``definition_changes`` (card #253, ADR-126).

Revision ID: 0093
Revises: 0092
Create Date: 2026-12-01

Only ``CREATE TABLE``: who changed a pipeline, an action, a guard or an agent, and what (node and field names, never values). There is no
foreign key to the object, so the entries stay when it is deleted. No existing table is rebuilt, so the guard views (``v_guard_*``) are
not touched: a view blocks the rebuild of a table it stands on, and this migration rebuilds none. The downgrade drops the table with what
it kept.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0093"
down_revision: str | None = "0092"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "definition_changes",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("object_type", sa.String(length=16), nullable=False),
        sa.Column("object_id", sa.String(length=36), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("actor_kind", sa.String(length=16), nullable=False),
        sa.Column("actor_name", sa.String(length=64), nullable=False),
        sa.Column("data", sa.Text(), server_default="{}", nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_definition_changes_object_created",
        "definition_changes",
        ["object_type", "object_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_definition_changes_object_created", table_name="definition_changes")
    op.drop_table("definition_changes")
