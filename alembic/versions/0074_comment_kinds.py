"""Comments have a kind and an answer points at its question (ADR-103).

Revision ID: 0074
Revises: 0073
Create Date: 2026-11-28

``task_comments.kind`` is ``comment`` (every comment before this migration and every normal one), ``question`` (the Artifact node's
*Ask the user*, or a person) or ``answer``; ``task_comments.answers_id`` is the id of the question an answer answers (no foreign key: a
deleted question leaves its answer as a plain note, like ``execution_id``). A question is open while no answer points at it. Both
columns are added with ``ADD COLUMN`` (SQLite takes a constant default without a rebuild); the guard views stand on ``tasks`` and are made
again at every start, so both directions drop them first (the lesson of 0066 to 0073).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0074"
down_revision: str | None = "0073"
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
        "task_comments",
        sa.Column("kind", sa.String(16), nullable=False, server_default="comment"),
    )
    op.add_column("task_comments", sa.Column("answers_id", sa.String(36), nullable=True))
    op.create_index("ix_task_comments_answers_id", "task_comments", ["answers_id"])


def downgrade() -> None:
    _drop_guard_views()
    op.drop_index("ix_task_comments_answers_id", table_name="task_comments")
    with op.batch_alter_table("task_comments") as batch:
        batch.drop_column("answers_id")
        batch.drop_column("kind")
