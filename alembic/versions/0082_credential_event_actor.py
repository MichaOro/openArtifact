"""Who changed a credential: the actor of every entry of its audit trail (SA-02, security remediation WP-02).

Revision ID: 0082
Revises: 0081
Create Date: 2026-11-29

``credential_events.actor`` names how the request that made the entry got in: ``admin`` (the environment token), ``session`` or
``session:<sso subject>`` (a signed-in browser), ``token:<name>`` (a managed token) or ``open``. Entries made before this
revision keep an empty actor: nobody can say any more who it was. ``ADD COLUMN`` with a constant default needs no rebuild; the
guard views are dropped first in both directions like in 0081 (they are made again at every start).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0082"
down_revision: str | None = "0081"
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
        "credential_events",
        sa.Column("actor", sa.String(length=160), nullable=False, server_default=""),
    )


def downgrade() -> None:
    _drop_guard_views()
    with op.batch_alter_table("credential_events") as batch:
        batch.drop_column("actor")
