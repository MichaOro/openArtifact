"""The continuation of a parked card that waits in the queue (card #653, ADR-182).

Revision ID: 0111
Revises: 0110
Create Date: 2026-12-13

``card_waits.continuing_id``: the execution of the start that continues the parked card while that start waits in the queue (a limit of runs at the same
time). The parked state is claimed only when the start begins, so until then the row still holds it; this column says that a continuation is on its way and
which one, so that a continuation that is cancelled (or ends without ever beginning) can be told from a start by hand that waits in the queue, and the waiting
of the card ends instead of the continuation being queued again at every pass. It is ``NULL`` while nothing is queued; the claim removes the parked state with
it, and a new parking clears it.

The guard views (``v_guard_*``) read none of the table, so they are no obstacle; they are dropped in both directions all the same (and made again at every
start, ``engine/guard_views.py``), as every migration since 0066 does. The downgrade drops the column (SQLite rebuilds the table for it).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0111"
down_revision: str | None = "0110"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Every view of ``engine/guard_views.VIEWS``.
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
    op.add_column("card_waits", sa.Column("continuing_id", sa.String(length=36), nullable=True))


def downgrade() -> None:
    _drop_guard_views()
    with op.batch_alter_table("card_waits", recreate="always") as batch:
        batch.drop_column("continuing_id")
