"""Files a user uploads to the Workbench of a card (card #368, ADR-123 addendum).

Revision ID: 0101
Revises: 0100
Create Date: 2026-12-02

A file the user uploads belongs to the card, to no execution. ``workbench_files`` gains ``source`` (``node``: written by a Workbench node, as
before; ``upload``: put there by the user in the browser) and ``execution_id`` may be empty, and is empty exactly for an upload (a check says
so, ``ck_workbench_files_owner``). The rows of the nodes are unchanged: they get ``source = 'node'``. No row is made in ``executions``, so
nothing that counts, lists or cleans executions can touch an upload.

SQLite cannot loosen a column, so the table is rebuilt (``batch_alter_table``, ``recreate="always"``; the indexes and the foreign keys stay).
The guard views (``v_guard_*``) are dropped in both directions and made again at every start, after the migrations (``engine/guard_views.py``):
a view blocks the rebuild of a table it stands on (the lesson of 0066 to 0072 and 0080). The downgrade deletes the uploads (the code of before
needs an execution for every file) and gives the column its old rule back.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0101"
down_revision: str | None = "0100"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GUARD_VIEWS = (
    "v_guard_runs",
    "v_guard_steps",
    "v_guard_tool_calls",
    "v_guard_artifacts",
    "v_guard_lanes",
)
SOURCE_CHECK = "ck_workbench_files_source"
OWNER_CHECK = "ck_workbench_files_owner"


def _drop_guard_views() -> None:
    for view in GUARD_VIEWS:
        op.execute(f"DROP VIEW IF EXISTS {view}")


def upgrade() -> None:
    _drop_guard_views()
    op.add_column(
        "workbench_files",
        sa.Column("source", sa.String(length=16), nullable=False, server_default="node"),
    )
    with op.batch_alter_table("workbench_files", recreate="always") as batch:
        batch.alter_column("execution_id", existing_type=sa.String(length=36), nullable=True)
        batch.create_check_constraint(SOURCE_CHECK, "source IN ('node', 'upload')")
        batch.create_check_constraint(
            OWNER_CHECK,
            "(source = 'node' AND execution_id IS NOT NULL) OR (source = 'upload' AND execution_id IS NULL)",
        )


def downgrade() -> None:
    _drop_guard_views()
    op.execute("DELETE FROM workbench_files WHERE source = 'upload'")
    with op.batch_alter_table("workbench_files", recreate="always") as batch:
        batch.drop_constraint(OWNER_CHECK, type_="check")
        batch.drop_constraint(SOURCE_CHECK, type_="check")
        batch.alter_column("execution_id", existing_type=sa.String(length=36), nullable=False)
        batch.drop_column("source")
