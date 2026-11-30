"""The Code node (kind ``script``): Python without commands, in a job of the sandbox (ADR-118).

Revision ID: 0087
Revises: 0086
Create Date: 2026-11-30

The kind check of ``graph_nodes`` gains ``script``; without it the database refused every new node of this kind (the "+" menu offers it, the
insert failed on ``ck_graph_nodes_kind``). Its settings live in ``config``. The downgrade deletes the nodes of this kind with their edges
(the code of before does not know the kind).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0087"
down_revision: str | None = "0086"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_KINDS = (
    "'trigger', 'stage', 'action', 'complete', 'output', 'timer', 'pipeline', 'code', 'http', "
    "'if', 'switch', 'agent', 'set', 'mcp_tool', 'http_tool', 'code_tool', 'github', 'postgres', "
    "'postgres_tool', 'artifact', 'github_tool', 'sqlite', 'sqlite_tool', 'context', 'handover_tool', "
    "'openartifact_tool', 'tavily_tool', 'keenable_search'"
)
NEW_KINDS = f"{OLD_KINDS}, 'script'"
CHECK = "ck_graph_nodes_kind"


def upgrade() -> None:
    with op.batch_alter_table("graph_nodes", recreate="always") as batch:
        batch.drop_constraint(CHECK, type_="check")
        batch.create_check_constraint(CHECK, f"kind IN ({NEW_KINDS})")


def downgrade() -> None:
    gone = "SELECT id FROM graph_nodes WHERE kind = 'script'"
    op.execute(
        sa.text(f"DELETE FROM graph_edges WHERE source_id IN ({gone}) OR target_id IN ({gone})")
    )
    op.execute(sa.text("DELETE FROM graph_nodes WHERE kind = 'script'"))
    with op.batch_alter_table("graph_nodes", recreate="always") as batch:
        batch.drop_constraint(CHECK, type_="check")
        batch.create_check_constraint(CHECK, f"kind IN ({OLD_KINDS})")
