"""The kind of a stored node is open: the check ``ck_graph_nodes_kind`` is removed (ADR-131, addendum 7, A5).

Revision ID: 0103
Revises: 0102
Create Date: 2026-12-04

A distribution adds kinds of nodes through the node-kind slots, so the database can no longer list them. The check of ``graph_nodes.kind`` is
dropped; the application decides what is written: a node is stored only if its kind is registered in the running registry (the same answer for
the kinds of distribution 0 and for the kinds of any other distribution), and a stored node whose kind is not registered (a distribution was
removed later) is read as an unknown kind and kept as it is.

The guard views (``v_guard_*``) are dropped in both directions and made again at every start, after the migrations (``engine/guard_views.py``):
a view blocks the rebuild of a table it stands on (the lesson of 0066 to 0072 and 0080).

The downgrade puts the check back with the kinds of distribution 0 as they are at this revision. It deletes nothing: if a node of another kind
is stored, it refuses with the list of the kinds and the migration stays at 0103 (remove the nodes or add the distribution back first).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0103"
down_revision: str | None = "0102"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GUARD_VIEWS = (
    "v_guard_runs",
    "v_guard_steps",
    "v_guard_tool_calls",
    "v_guard_artifacts",
    "v_guard_lanes",
)
KINDS = (
    "trigger",
    "stage",
    "action",
    "complete",
    "output",
    "timer",
    "pipeline",
    "code",
    "http",
    "if",
    "switch",
    "agent",
    "set",
    "mcp_tool",
    "http_tool",
    "code_tool",
    "github",
    "postgres",
    "postgres_tool",
    "artifact",
    "github_tool",
    "sqlite",
    "sqlite_tool",
    "context",
    "handover_tool",
    "openartifact_tool",
    "tavily_tool",
    "keenable_search",
    "script",
    "split_list",
    "join_list",
    "for_each",
    "repeat",
    "workbench",
)
CHECK = "ck_graph_nodes_kind"


def _drop_guard_views() -> None:
    for view in GUARD_VIEWS:
        op.execute(f"DROP VIEW IF EXISTS {view}")


def upgrade() -> None:
    _drop_guard_views()
    with op.batch_alter_table("graph_nodes", recreate="always") as batch:
        batch.drop_constraint(CHECK, type_="check")


def downgrade() -> None:
    _drop_guard_views()
    listed = ", ".join(f"'{k}'" for k in KINDS)
    foreign = [
        row[0]
        for row in op.get_bind().exec_driver_sql(
            f"SELECT DISTINCT kind FROM graph_nodes WHERE kind NOT IN ({listed}) ORDER BY kind"
        )
    ]
    if foreign:
        raise RuntimeError(
            "Cannot go back to 0102: graph_nodes holds nodes of kinds the old check does not allow "
            f"({', '.join(foreign)}). Nothing was deleted. Remove those nodes, or keep the distribution "
            "that adds the kinds and stay at 0103."
        )
    with op.batch_alter_table("graph_nodes", recreate="always") as batch:
        batch.create_check_constraint(CHECK, f"kind IN ({listed})")
