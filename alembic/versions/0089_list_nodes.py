"""The list nodes (kinds ``split_list`` and ``join_list``): a text becomes a list, a list becomes a text (card #237, ADR-120).

Revision ID: 0089
Revises: 0087
Create Date: 2026-12-01

``down_revision`` is ``0087`` because migration 0088 belongs to card #236, which is built on another branch; it is set to ``0088`` when
this branch is merged after card 236.

The kind check of ``graph_nodes`` gains ``split_list`` and ``join_list``; without it the database refused every new node of these kinds
(the "+" menu offers them, the insert failed on ``ck_graph_nodes_kind``). Their settings live in ``config``. The downgrade deletes the
nodes of these kinds with their edges (the code of before does not know them). The guard views (``v_guard_*``) stand on ``run_node_results``,
not on ``graph_nodes``, so they do not block this rebuild (as in 0086 and 0087).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0089"
down_revision: str | None = "0087"  # "0088" when merged after card 236
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_KINDS = (
    "'trigger', 'stage', 'action', 'complete', 'output', 'timer', 'pipeline', 'code', 'http', "
    "'if', 'switch', 'agent', 'set', 'mcp_tool', 'http_tool', 'code_tool', 'github', 'postgres', "
    "'postgres_tool', 'artifact', 'github_tool', 'sqlite', 'sqlite_tool', 'context', 'handover_tool', "
    "'openartifact_tool', 'tavily_tool', 'keenable_search', 'script'"
)
NEW_KINDS = f"{OLD_KINDS}, 'split_list', 'join_list'"
CHECK = "ck_graph_nodes_kind"


def upgrade() -> None:
    with op.batch_alter_table("graph_nodes", recreate="always") as batch:
        batch.drop_constraint(CHECK, type_="check")
        batch.create_check_constraint(CHECK, f"kind IN ({NEW_KINDS})")


def downgrade() -> None:
    gone = "SELECT id FROM graph_nodes WHERE kind IN ('split_list', 'join_list')"
    op.execute(
        sa.text(f"DELETE FROM graph_edges WHERE source_id IN ({gone}) OR target_id IN ({gone})")
    )
    op.execute(sa.text("DELETE FROM graph_nodes WHERE kind IN ('split_list', 'join_list')"))
    with op.batch_alter_table("graph_nodes", recreate="always") as batch:
        batch.drop_constraint(CHECK, type_="check")
        batch.create_check_constraint(CHECK, f"kind IN ({OLD_KINDS})")
