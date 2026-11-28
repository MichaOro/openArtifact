"""Card states: the values of a card's state and the state of every card (ADR-097).

Revision ID: 0070
Revises: 0069
Create Date: 2026-11-28

``card_states`` holds the values the user defines (``id`` a uuid that never changes, ``name`` unique ignoring case, ``tone``, ``position``,
``is_default``); one row, ``Open``, is seeded as the default. ``tasks.state_id`` points at a value (no ``ON DELETE`` action: the database refuses to
delete a value that a card has) and every card that exists gets the default. The column is added with a plain ``ADD COLUMN`` (a foreign key with a NULL
default is allowed there), never a rebuild of ``tasks``: ``tasks.status`` and ``tasks.parent_id`` point at other tables and the guard views
stand on ``tasks``. The views are made again at every start, after the migrations; both directions drop them first (the lesson of 0066 to 0069).

The downgrade rebuilds ``tasks`` without the column (SQLite cannot drop a column that is part of a foreign key) and drops ``card_states``.
"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0070"
down_revision: str | None = "0069"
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
        "card_states",
        sa.Column("id", sa.String(length=36), primary_key=True, nullable=False),
        sa.Column("name", sa.String(length=40, collation="NOCASE"), nullable=False),
        sa.Column("tone", sa.String(length=16), nullable=False, server_default="neutral"),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("0")),
    )
    op.create_index("ux_card_states_name", "card_states", ["name"], unique=True)
    default_id = str(uuid.uuid4())
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "INSERT INTO card_states (id, name, tone, position, is_default) VALUES (:id, 'Open', 'neutral', 0, 1)"
        ),
        {"id": default_id},
    )
    op.execute("ALTER TABLE tasks ADD COLUMN state_id VARCHAR(36) REFERENCES card_states (id)")
    bind.execute(sa.text("UPDATE tasks SET state_id = :id"), {"id": default_id})


def downgrade() -> None:
    _drop_guard_views()
    with op.batch_alter_table("tasks", recreate="always") as batch:
        batch.drop_column("state_id")  # the reflected foreign key of the column goes with it
    op.drop_index("ux_card_states_name", table_name="card_states")
    op.drop_table("card_states")
