"""The error kind of a failed step (ADR-111).

Revision ID: 0080
Revises: 0079
Create Date: 2026-11-28

``run_node_results.error_kind`` is the keyword of ``engine/error_kinds.py`` that says why a node failed (``result_missing``, ``timeout``,
``not_found`` ...): empty for every step that exists (a step that passed, and every step recorded before this migration). The column is added with ``ADD COLUMN`` (a not null column with a constant default, which SQLite
takes without a rebuild); the guard views stand on ``run_node_results`` and are made again at every start, after the migrations; both
directions drop them first (the lesson of 0066 to 0072: a view blocks a table rebuild, and the downgrade rebuilds the table).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0080"
down_revision: str | None = "0079"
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
        "run_node_results",
        sa.Column("error_kind", sa.String(24), nullable=False, server_default=""),
    )


def downgrade() -> None:
    _drop_guard_views()
    with op.batch_alter_table("run_node_results") as batch:
        batch.drop_column("error_kind")
