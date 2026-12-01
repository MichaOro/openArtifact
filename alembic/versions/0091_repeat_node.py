"""The Repeat node (kind ``repeat``) and the round of a step (card #239, ADR-122).

Revision ID: 0091
Revises: 0090
Create Date: 2026-12-01

Two changes. The kind check of ``graph_nodes`` gains ``repeat`` (without it the database refused every new Repeat node: the "+" menu offers it,
the insert failed on ``ck_graph_nodes_kind``), and ``run_node_results`` gains ``round``, the round of a Repeat a step ran in (counted from 1,
null for every step that exists and every step outside a Repeat).

``round`` is added with ``ADD COLUMN`` (a nullable column, which SQLite takes without a rebuild). The guard views (``v_guard_*``) stand on
``run_node_results`` and are made again at every start, after the migrations (``engine/guard_views.py``); both directions drop them first (the
lesson of 0066 to 0072 and 0080: a view blocks a table rebuild, and the downgrade rebuilds the table to drop the column). The rebuild of
``graph_nodes`` is not held up by them (they do not stand on it), as in 0086, 0087, 0089 and 0090.

The downgrade deletes the Repeat nodes with their edges (the code of before does not know the kind) and drops the column.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0091"
down_revision: str | None = "0090"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GUARD_VIEWS = (
    "v_guard_runs",
    "v_guard_steps",
    "v_guard_tool_calls",
    "v_guard_artifacts",
    "v_guard_lanes",
)
OLD_KINDS = (
    "'trigger', 'stage', 'action', 'complete', 'output', 'timer', 'pipeline', 'code', 'http', "
    "'if', 'switch', 'agent', 'set', 'mcp_tool', 'http_tool', 'code_tool', 'github', 'postgres', "
    "'postgres_tool', 'artifact', 'github_tool', 'sqlite', 'sqlite_tool', 'context', 'handover_tool', "
    "'openartifact_tool', 'tavily_tool', 'keenable_search', 'script', 'split_list', 'join_list', "
    "'for_each'"
)
NEW_KINDS = f"{OLD_KINDS}, 'repeat'"
CHECK = "ck_graph_nodes_kind"


def _drop_guard_views() -> None:
    for view in GUARD_VIEWS:
        op.execute(f"DROP VIEW IF EXISTS {view}")


def upgrade() -> None:
    _drop_guard_views()
    with op.batch_alter_table("graph_nodes", recreate="always") as batch:
        batch.drop_constraint(CHECK, type_="check")
        batch.create_check_constraint(CHECK, f"kind IN ({NEW_KINDS})")
    op.add_column("run_node_results", sa.Column("round", sa.Integer(), nullable=True))


def downgrade() -> None:
    _drop_guard_views()
    gone = "SELECT id FROM graph_nodes WHERE kind = 'repeat'"
    op.execute(
        sa.text(f"DELETE FROM graph_edges WHERE source_id IN ({gone}) OR target_id IN ({gone})")
    )
    op.execute(sa.text("DELETE FROM graph_nodes WHERE kind = 'repeat'"))
    with op.batch_alter_table("graph_nodes", recreate="always") as batch:
        batch.drop_constraint(CHECK, type_="check")
        batch.create_check_constraint(CHECK, f"kind IN ({OLD_KINDS})")
    with op.batch_alter_table("run_node_results") as batch:
        batch.drop_column("round")
