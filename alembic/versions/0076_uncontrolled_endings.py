"""Executions know how the system ended them, and whether the owner has seen it (ADR-106).

Revision ID: 0076
Revises: 0074
Create Date: 2026-11-28

``executions.end_cause`` says that the SYSTEM ended the execution without a stop by a user, the API or MCP and without the pipeline's own
result: ``restart`` (the application was restarted while it ran), ``lost`` (an execution that no run pointed to any more) or ``crash`` (an
unexpected internal error); ``NULL`` for everything else. ``executions.acknowledged_at`` is when the owner acknowledged it in the overlay
(``NULL``: not yet). Both columns are added with ``ADD COLUMN`` (nullable, no default, which SQLite takes without a rebuild).

BACKFILL: the executions that an earlier restart ended ('Interrupted by restart') get ``end_cause = 'restart'`` and ``acknowledged_at`` = now, so
that no old row pops up in the overlay. The guard views stand on ``tasks`` and are made again at every start; both directions drop them first.

The revision before this one is 0074 in the branch where it was made; where an 0075 exists the chain is re-pointed at the merge.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0076"
down_revision: str | None = "0075"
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
    op.add_column("executions", sa.Column("end_cause", sa.String(16), nullable=True))
    op.add_column("executions", sa.Column("acknowledged_at", sa.DateTime(), nullable=True))
    op.add_column("executions", sa.Column("acknowledged_by", sa.String(64), nullable=True))
    op.execute(
        "UPDATE executions SET end_cause = 'restart', acknowledged_at = CURRENT_TIMESTAMP "
        "WHERE note = 'Interrupted by restart'"
    )
    op.create_index("ix_executions_end_cause", "executions", ["end_cause", "acknowledged_at"])


def downgrade() -> None:
    _drop_guard_views()
    op.drop_index("ix_executions_end_cause", table_name="executions")
    with op.batch_alter_table("executions") as batch:
        batch.drop_column("acknowledged_by")
        batch.drop_column("acknowledged_at")
        batch.drop_column("end_cause")
