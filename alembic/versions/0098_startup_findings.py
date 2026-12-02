"""What the start found that was wrong or weak: ``startup_findings`` (card #295).

Revision ID: 0098
Revises: 0097
Create Date: 2026-12-02

Only ``CREATE``: no existing table is rebuilt, so the guard views (``v_guard_*``) are not touched. The table is empty until a start finds
something (an unknown setting name, a weak security setting, a directory that cannot be reached). ``fingerprint`` (unique) is the SHA-256
of the kind and the sentence, so the same finding at a later start is the same row and a changed one is a new row; ``acknowledged_at`` is
set when the user acknowledged it in the window. The downgrade drops the table with what it holds (the findings are made again by the next
start; only the acknowledgements are lost).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0098"
down_revision: str | None = "0097"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "startup_findings",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("subject", sa.String(length=255), server_default="", nullable=False),
        sa.Column("suggestion", sa.String(length=255), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_startup_findings_fingerprint", "startup_findings", ["fingerprint"], unique=True
    )


def downgrade() -> None:
    op.drop_index("ix_startup_findings_fingerprint", table_name="startup_findings")
    op.drop_table("startup_findings")
