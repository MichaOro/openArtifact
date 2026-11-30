"""Files of an execution: the carrier of the files a Code node returns (ADR-119).

Revision ID: 0088
Revises: 0087
Create Date: 2026-12-01

``run_files`` holds, for the time one execution runs, the text files its nodes made (compressed, never run, never encrypted), so that a later
node of the same execution can read them. The rows are removed when the execution ends and cascade with the execution. A new table only: no
rebuild, no view stands on it. The downgrade drops the table (what it held lives for one execution only).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0088"
down_revision: str | None = "0087"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "run_files",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("execution_id", sa.String(length=36), nullable=False),
        sa.Column("node_id", sa.String(length=36), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("path", sa.String(length=255), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["execution_id"], ["executions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ux_run_files_execution_node_path",
        "run_files",
        ["execution_id", "node_id", "path"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ux_run_files_execution_node_path", table_name="run_files")
    op.drop_table("run_files")
