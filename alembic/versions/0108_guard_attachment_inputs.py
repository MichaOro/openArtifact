"""The values a guard gives the inputs of its action, kept where it is attached (card #587, ADR-177).

Revision ID: 0108
Revises: 0107
Create Date: 2026-12-12

``guard_attachments.input_values`` is a JSON object ``{input name: text}``, the shape of an action node's ``input_values`` (only the filled
rows); every existing attachment gets ``{}`` (it maps nothing, as before). The column is added with ``ADD COLUMN`` (SQLite takes a
``NOT NULL`` column with a constant default without a rebuild). The guard views stand on other tables and are made again at every start
(``engine/guard_views.py``); both directions drop them first, because a table rebuild (the downgrade's ``drop_column``) is blocked while a
view stands on a table it touches (the lesson of 0066 to 0072 and 0080). The downgrade loses the mappings: the code of before has no place
for them.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0108"
down_revision: str | None = "0107"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Every view of ``engine/guard_views.VIEWS`` (those of 0102 included).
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
    op.add_column(
        "guard_attachments",
        sa.Column("input_values", sa.Text(), nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    _drop_guard_views()
    with op.batch_alter_table("guard_attachments") as batch:
        batch.drop_column("input_values")
