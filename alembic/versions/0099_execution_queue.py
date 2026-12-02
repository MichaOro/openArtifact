"""The queue of executions: ``execution_queue`` and ``executions.queued_at`` (card #366, ADR-129).

Revision ID: 0099
Revises: 0098
Create Date: 2026-12-02

A start that meets a limit is kept as an execution with the status ``queued`` (``executions.status`` is a free string of 16 characters, no
check constraint, so the new value needs no change of the column) and one row in ``execution_queue`` that holds what the start was asked
with. ``executions.queued_at`` is when the start was queued (``NULL``: it started at once), added with ``ADD COLUMN`` (nullable, no default,
which SQLite takes without a rebuild). No existing table is rebuilt; the guard views (``v_guard_*``) stand on ``executions`` and are made
again at every start, so both directions drop them first, as the other migrations that change ``executions`` do.

The downgrade turns every queued execution into a stopped one ("Cancelled while queued", ``finished_at`` set) before it drops the table, so an
older version never meets a status it does not know and nothing waits for ever. The queued times are lost with the column.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0099"
down_revision: str | None = "0098"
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
    op.add_column("executions", sa.Column("queued_at", sa.DateTime(), nullable=True))
    op.create_table(
        "execution_queue",
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("execution_id", sa.String(length=36), nullable=False),
        sa.Column("task_id", sa.String(length=36), nullable=False),
        sa.Column("request", sa.Text(), nullable=False),
        sa.Column("queued_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["execution_id"], ["executions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("seq"),
        sa.UniqueConstraint("execution_id"),
        sa.UniqueConstraint("task_id"),
    )


def downgrade() -> None:
    _drop_guard_views()
    op.drop_table("execution_queue")
    op.execute(
        "UPDATE executions SET status = 'stopped', note = 'Cancelled while queued', "
        "finished_at = CURRENT_TIMESTAMP WHERE status = 'queued'"
    )
    with op.batch_alter_table("executions") as batch:
        batch.drop_column("queued_at")
