"""Executions remember the version they ran with (ADR-099 addendum).

Revision ID: 0073
Revises: 0072
Create Date: 2026-11-28

``executions.pipeline_version`` is the published version number of the root graph (the pipeline, or the action run by itself) that the run
read: ``n`` for version n, ``0`` when the draft ran (a dry run that tests what is being edited, or a graph that was never published) and
``NULL`` for every execution made before this migration (the version is not known). The column is added with ``ADD COLUMN`` (nullable, no
default, which SQLite takes without a rebuild); there is no backfill. The guard views stand on ``tasks`` and are made again at every start,
after the migrations; both directions drop them first (the lesson of 0066 to 0072).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0073"
down_revision: str | None = "0072"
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
    op.add_column("executions", sa.Column("pipeline_version", sa.Integer(), nullable=True))


def downgrade() -> None:
    _drop_guard_views()
    with op.batch_alter_table("executions") as batch:
        batch.drop_column("pipeline_version")
