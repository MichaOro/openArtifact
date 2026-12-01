"""The Workbench node (kind ``workbench``) and the table ``workbench_files`` (card #241, ADR-123).

Revision ID: 0092
Revises: 0091
Create Date: 2026-12-01

Two changes. The kind check of ``graph_nodes`` gains ``workbench`` (without it the database refused every new Workbench node on
``ck_graph_nodes_kind``), and ``workbench_files`` is created: the text files a user chose to keep with a Workbench node, one row per file of a
card (``task_id`` and the lower-cased path are unique), owned by the execution that wrote them (``execution_id``: the rows go with the execution
and with the card, ``ON DELETE CASCADE``). The table is separate from ``run_files`` (the short store of one running execution, ADR-119).

The guard views (``v_guard_*``) are dropped in both directions and made again at every start, after the migrations (``engine/guard_views.py``):
a view blocks the rebuild of a table it stands on (the lesson of 0066 to 0072 and 0080). They do not stand on ``graph_nodes``; they are dropped
anyway, so a rebuild of ``graph_nodes`` can never be held up by them. The downgrade deletes the Workbench nodes with their edges (the code of
before does not know the kind) and drops the table with what it kept.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0092"
down_revision: str | None = "0091"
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
    "'for_each', 'repeat'"
)
NEW_KINDS = f"{OLD_KINDS}, 'workbench'"
CHECK = "ck_graph_nodes_kind"


def _drop_guard_views() -> None:
    for view in GUARD_VIEWS:
        op.execute(f"DROP VIEW IF EXISTS {view}")


def upgrade() -> None:
    _drop_guard_views()
    with op.batch_alter_table("graph_nodes", recreate="always") as batch:
        batch.drop_constraint(CHECK, type_="check")
        batch.create_check_constraint(CHECK, f"kind IN ({NEW_KINDS})")
    op.create_table(
        "workbench_files",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("task_id", sa.String(length=36), nullable=False),
        sa.Column("execution_id", sa.String(length=36), nullable=False),
        sa.Column("node_id", sa.String(length=36), nullable=False),
        sa.Column("node_name", sa.String(length=255), nullable=False),
        sa.Column("path", sa.String(length=255), nullable=False),
        sa.Column("path_key", sa.String(length=255), nullable=False),
        sa.Column("format", sa.String(length=32), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("modified_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["execution_id"], ["executions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ux_workbench_files_task_path", "workbench_files", ["task_id", "path_key"], unique=True
    )
    op.create_index("ix_workbench_files_execution", "workbench_files", ["execution_id"])


def downgrade() -> None:
    _drop_guard_views()
    op.drop_index("ix_workbench_files_execution", table_name="workbench_files")
    op.drop_index("ux_workbench_files_task_path", table_name="workbench_files")
    op.drop_table("workbench_files")
    gone = "SELECT id FROM graph_nodes WHERE kind = 'workbench'"
    op.execute(
        sa.text(f"DELETE FROM graph_edges WHERE source_id IN ({gone}) OR target_id IN ({gone})")
    )
    op.execute(sa.text("DELETE FROM graph_nodes WHERE kind = 'workbench'"))
    with op.batch_alter_table("graph_nodes", recreate="always") as batch:
        batch.drop_constraint(CHECK, type_="check")
        batch.create_check_constraint(CHECK, f"kind IN ({OLD_KINDS})")
