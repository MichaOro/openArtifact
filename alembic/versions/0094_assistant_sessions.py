"""The sessions of the assistant and their messages: the tables ``assistant_sessions`` and ``assistant_messages`` (card #258, ADR-127).

Revision ID: 0094
Revises: 0093
Create Date: 2026-12-01

Only ``CREATE TABLE``: no existing table is rebuilt, so the guard views (``v_guard_*``) are not touched. A message belongs to its session
(``ON DELETE CASCADE``), and the pair ``(session_id, seq)`` is unique. The downgrade drops both tables with what they kept.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0094"
down_revision: str | None = "0093"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "assistant_sessions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("ended_at", sa.DateTime(), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="running", nullable=False),
        sa.Column("origin", sa.String(length=16), server_default="assistant", nullable=False),
        sa.Column("title", sa.String(length=80), server_default="", nullable=False),
        sa.Column("definition", sa.Text(), server_default="{}", nullable=False),
        sa.Column("tokens_in", sa.Integer(), server_default="0", nullable=False),
        sa.Column("tokens_out", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error", sa.String(length=200), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_assistant_sessions_started", "assistant_sessions", ["started_at"])
    op.create_table(
        "assistant_messages",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("text", sa.Text(), server_default="", nullable=False),
        sa.Column("tool_calls", sa.Text(), server_default="[]", nullable=False),
        sa.Column("tokens", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["assistant_sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id", "seq", name="uq_assistant_messages_session_seq"),
    )


def downgrade() -> None:
    op.drop_table("assistant_messages")
    op.drop_index("ix_assistant_sessions_started", table_name="assistant_sessions")
    op.drop_table("assistant_sessions")
