"""A card can be pinned: it stands at the top of its lane whatever the lane's order (ADR-108).

Revision ID: 0078
Revises: 0077
Create Date: 2026-11-28

``tasks.pinned`` is a boolean, ``NOT NULL`` with the default ``0``: every existing card stays unpinned. The column is added with ``ADD COLUMN`` (SQLite takes
a ``NOT NULL`` column with a constant default without a rebuild). The guard views stand on ``tasks`` and are made again at every start; both directions drop
them first, because a table rebuild (the downgrade's ``drop_column``) is blocked while a view stands on a table it touches.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0078"
down_revision: str | None = "0077"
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
        "tasks", sa.Column("pinned", sa.Boolean(), nullable=False, server_default=sa.false())
    )


def downgrade() -> None:
    _drop_guard_views()
    with op.batch_alter_table("tasks") as batch:
        batch.drop_column("pinned")
