"""The interfaces a provider offers (card #665, ADR-184).

Revision ID: 0112
Revises: 0111
Create Date: 2026-12-13

``llm_providers.interfaces``: JSON text, ``{}`` by default. Each entry is ``name: {"base_url": ..., "key_header": "bearer" | "x-api-key"}`` for an
interface the owner states besides the one every provider has (``anthropic_messages`` is the first). The interface ``openai_chat`` is implied by the
provider's own ``base_url`` and is never stored, so every provider that is stored keeps working with no change of its data.

The column is added with ``ALTER TABLE ... ADD COLUMN`` (a default that is not empty makes ``NOT NULL`` possible), so the table is not rebuilt. The guard
views (``v_guard_*``) read none of it, so they are no obstacle for the upgrade; they are dropped in both directions all the same (and made again at every
start, ``engine/guard_views.py``), as every migration since 0066 does: the downgrade drops the column, which SQLite does by rebuilding the table, and a
view blocks that.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0112"
down_revision: str | None = "0111"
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
    op.add_column(
        "llm_providers",
        sa.Column("interfaces", sa.Text(), nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    _drop_guard_views()
    with op.batch_alter_table("llm_providers", recreate="always") as batch:
        batch.drop_column("interfaces")
