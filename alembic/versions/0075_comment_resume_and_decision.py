"""A question can carry what a later run needs, an answer says approved or rejected (ADR-105).

Revision ID: 0075
Revises: 0074
Create Date: 2026-11-28

``task_comments.resume`` is the small block of the Artifact node's *Ask yes or no* (JSON text, ``NULL`` for every other comment): where the question was
asked (pipeline, stage, action, node) and the results of the earlier nodes that later nodes refer to, so that the answer can start a NEW run that goes on
after that node. ``task_comments.decision`` is ``approved`` or ``rejected`` on the answer to such a question (``NULL`` otherwise). Both columns are added with
``ADD COLUMN``; the guard views stand on ``tasks`` and are made again at every start, so both directions drop them first (the lesson of 0066 to 0074).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0075"
down_revision: str | None = "0074"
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
    op.add_column("task_comments", sa.Column("resume", sa.Text(), nullable=True))
    op.add_column("task_comments", sa.Column("decision", sa.String(16), nullable=True))


def downgrade() -> None:
    _drop_guard_views()
    with op.batch_alter_table("task_comments") as batch:
        batch.drop_column("decision")
        batch.drop_column("resume")
