"""The ID token of a single-sign-on session, kept for the provider's sign-out (ADR-194, 5.5).

Revision ID: 0113
Revises: 0112
Create Date: 2026-12-20

``browser_sessions.id_token_hint``: nullable text, empty for every row that exists (a token sign-in has none). It is read only by the
sign-out, as ``id_token_hint`` of the redirect to the provider, and cleared when the session ends. The column is added with
``ALTER TABLE ... ADD COLUMN``; the downgrade drops it (a rebuild of the table in SQLite). The guard views are dropped in both directions, as
every migration since 0066 does (they are made again at every start, ``engine/guard_views.py``), because a view blocks the rebuild.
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
    op.add_column("browser_sessions", sa.Column("id_token_hint", sa.Text(), nullable=True))


def downgrade() -> None:
    _drop_guard_views()
    with op.batch_alter_table("browser_sessions", recreate="always") as batch:
        batch.drop_column("id_token_hint")
