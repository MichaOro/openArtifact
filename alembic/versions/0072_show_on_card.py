"""Show on card: which state values and which labels the board draws on a card (ADR-097, ADR-098 addenda).

Revision ID: 0072
Revises: 0071
Create Date: 2026-11-28

``card_states.show_on_card`` and ``card_labels.show_on_card`` are a flag per value and per label, **off** for everything that is made from now on.
What the owner saw before stays as it was: the states that are not the default (the board drew a chip for those only) and every label (the board
drew every label) get the flag on; the default value gets it off. Both columns are added with ``ADD COLUMN`` (a not null column with a constant
default, which SQLite takes without a rebuild); the downgrade drops them in a batch. The guard views stand on ``tasks`` and are made again at
every start, after the migrations; both directions drop them first (the lesson of 0066 to 0071).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0072"
down_revision: str | None = "0071"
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
        "card_states",
        sa.Column("show_on_card", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "card_labels",
        sa.Column("show_on_card", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    # what is shown today stays shown: the states that are not the default, and every label
    op.execute("UPDATE card_states SET show_on_card = 1 WHERE is_default = 0")
    op.execute("UPDATE card_labels SET show_on_card = 1")


def downgrade() -> None:
    _drop_guard_views()
    with op.batch_alter_table("card_labels") as batch:
        batch.drop_column("show_on_card")
    with op.batch_alter_table("card_states") as batch:
        batch.drop_column("show_on_card")
