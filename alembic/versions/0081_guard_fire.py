"""A guard can fire every time its condition holds or only the first time in a run (ADR-110 addendum).

Revision ID: 0081
Revises: 0080
Create Date: 2026-11-28

``guard_definitions.fire`` is ``every`` (the default: every existing guard keeps what it did) or ``once``. The column is added with ``ADD COLUMN``
(SQLite takes a ``NOT NULL`` column with a constant default without a rebuild). The guard views stand on other tables and are made again at every start;
both directions drop them first, because a table rebuild (the downgrade's ``drop_column``) is blocked while a view stands on a table it touches.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0081"
down_revision: str | None = "0080"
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
    op.add_column(
        "guard_definitions",
        sa.Column("fire", sa.String(length=8), nullable=False, server_default="every"),
    )


def downgrade() -> None:
    _drop_guard_views()
    with op.batch_alter_table("guard_definitions") as batch:
        batch.drop_column("fire")
