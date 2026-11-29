"""A request that created an artifact is remembered by its idempotency key, so the same request again makes no second artifact (ADR-111).

Revision ID: 0079
Revises: 0078
Create Date: 2026-11-28

``create_requests`` is a new table (key, digest of the request, the artifact it made, when). No view stands on it, and creating a table needs no
rebuild; the guard views are dropped first all the same, as every migration of this application does, because they are made again at every
start and the downgrade must not meet them.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0079"
down_revision: str | None = "0078"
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
    op.create_table(
        "create_requests",
        sa.Column("key", sa.String(200), primary_key=True),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column(
            "task_id",
            sa.String(36),
            sa.ForeignKey("tasks.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_create_requests_created", "create_requests", ["created_at"])


def downgrade() -> None:
    _drop_guard_views()
    op.drop_index("ix_create_requests_created", table_name="create_requests")
    op.drop_table("create_requests")
