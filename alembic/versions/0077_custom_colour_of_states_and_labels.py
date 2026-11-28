"""A status value and a label can have a colour of the owner's own (ADR-097 / ADR-098, addendum).

Revision ID: 0077
Revises: 0076
Create Date: 2026-11-28

``card_states.colour`` and ``card_labels.colour`` hold the hex colour (``#RRGGBB``, upper case) while ``tone`` is ``custom``; ``NULL`` for every
other row, so an existing row keeps its tone. Both columns are added with ``ADD COLUMN`` (nullable, no default, which SQLite takes without a
rebuild). The guard views stand on ``tasks`` and are made again at every start; both directions drop them first, because a table rebuild (the
downgrade's ``drop_column``) is blocked while a view stands on a table it touches.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0077"
down_revision: str | None = "0076"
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
    op.add_column("card_states", sa.Column("colour", sa.String(7), nullable=True))
    op.add_column("card_labels", sa.Column("colour", sa.String(7), nullable=True))


def downgrade() -> None:
    _drop_guard_views()
    # a custom row goes back to the neutral tone: the old schema knows no other value
    op.execute("UPDATE card_states SET tone = 'neutral' WHERE tone = 'custom'")
    op.execute("UPDATE card_labels SET tone = 'neutral' WHERE tone = 'custom'")
    with op.batch_alter_table("card_labels") as batch:
        batch.drop_column("colour")
    with op.batch_alter_table("card_states") as batch:
        batch.drop_column("colour")
