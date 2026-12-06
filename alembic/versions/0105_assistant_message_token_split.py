"""A message of the assistant keeps the prompt and completion tokens of its round (ADR-141).

Revision ID: 0105
Revises: 0104
Create Date: 2026-12-06

``assistant_messages.tokens`` holds the total of a round; the split is two more columns, ``prompt_tokens`` and ``completion_tokens``, added with
``ADD COLUMN`` (nullable, no default, which SQLite takes without a rebuild of the table). A message written before this keeps ``NULL`` in both:
the numbers are not made up afterwards, and a message that is no round (the user's, a tool's) has none either.

The guard views (``v_guard_*``) do not read the table, but they are made again at every start and the downgrade rebuilds the table to drop the
columns, so both directions drop them first (a view left standing on a table that is renamed blocks the rebuild).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0105"
down_revision: str | None = "0104"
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
    op.add_column("assistant_messages", sa.Column("prompt_tokens", sa.Integer(), nullable=True))
    op.add_column("assistant_messages", sa.Column("completion_tokens", sa.Integer(), nullable=True))


def downgrade() -> None:
    _drop_guard_views()
    with op.batch_alter_table("assistant_messages") as batch:
        batch.drop_column("completion_tokens")
        batch.drop_column("prompt_tokens")
