"""The rounds of an agent step are written while the agent works (card #430, ADR-135).

Revision ID: 0102
Revises: 0100
Create Date: 2026-12-02

``run_agent_turns`` holds one row per round of an agent step, written when the round is made (the step itself is written when it ends). A
new table only: no rebuild of an existing one. The guard views read it (``v_guard_agent_turns``, ``v_guard_agent_calls``, and
``v_guard_tool_calls`` for the steps whose rounds are kept here), and they are made again at every start, so both directions drop them first
(the downgrade drops the table the views stand on; a view left standing on a missing table blocks the next rebuild of a table it touches).

The downgrade drops the table with the rounds it holds: the finished steps that point at them (``detail.turns_visit``) show no rounds then.
This revision follows 0100; the number 0101 is left to a parallel branch (the merge puts them in order).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0102"
down_revision: str | None = "0100"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GUARD_VIEWS = (
    "v_guard_runs",
    "v_guard_steps",
    "v_guard_tool_calls",
    "v_guard_agent_turns",
    "v_guard_agent_calls",
    "v_guard_outside_agent_content",
    "v_guard_decisions",
    "v_guard_artifacts",
    "v_guard_lanes",
)


def _drop_guard_views() -> None:
    for view in GUARD_VIEWS:
        op.execute(f"DROP VIEW IF EXISTS {view}")


def upgrade() -> None:
    _drop_guard_views()
    op.create_table(
        "run_agent_turns",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("execution_id", sa.String(length=36), nullable=False),
        sa.Column("node_id", sa.String(length=36), nullable=False),
        sa.Column("visit", sa.Integer(), nullable=False),
        sa.Column("turn", sa.Integer(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("size", sa.Integer(), server_default="0", nullable=False),
        # what the guard views read, and all they read: no argument and no result of a tool (ADR-135)
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("is_error", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("finish_reason", sa.String(length=32), nullable=True),
        sa.Column("wrap_up", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("tokens", sa.Integer(), nullable=True),
        sa.Column("prompt_tokens", sa.Integer(), nullable=True),
        sa.Column("completion_tokens", sa.Integer(), nullable=True),
        sa.Column("cached_tokens", sa.Integer(), nullable=True),
        sa.Column("text_chars", sa.Integer(), server_default="0", nullable=False),
        sa.Column("said", sa.Text(), nullable=True),
        sa.Column("omitted", sa.String(length=16), nullable=True),
        sa.Column("calls", sa.JSON(), server_default="[]", nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["execution_id"], ["executions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ux_run_agent_turns_round",
        "run_agent_turns",
        ["execution_id", "node_id", "visit", "turn"],
        unique=True,
    )


def downgrade() -> None:
    _drop_guard_views()
    op.drop_index("ux_run_agent_turns_round", table_name="run_agent_turns")
    op.drop_table("run_agent_turns")
