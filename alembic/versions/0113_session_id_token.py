"""The ID token of an SSO sign-in, kept on the server for the logout at the identity provider (ADR-194 5.5).

Revision ID: 0113
Revises: 0112
Create Date: 2026-12-20

``browser_sessions.id_token``: nullable text, ``NULL`` for a token sign-in and for every session that exists before the upgrade. It is read only by
the logout (as ``id_token_hint``) and cleared when the session ends. The guard views read none of it; they are dropped in both directions as in
every migration since 0066.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0113"
down_revision: str | None = "0112"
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
    op.add_column("browser_sessions", sa.Column("id_token", sa.Text(), nullable=True))


def downgrade() -> None:
    _drop_guard_views()
    with op.batch_alter_table("browser_sessions", recreate="always") as batch:
        batch.drop_column("id_token")
