"""A file of a run the user persisted in the Workbench of a card (card #631, ADR-179).

Revision ID: 0109
Revises: 0108
Create Date: 2026-12-12

The user can detach a file an execution wrote from that execution: it becomes the user's, like an upload, and stays until the user deletes it or
the card is deleted (or the days after archiving, as for every file of the card). ``workbench_files.source`` gains a third value ``persisted``,
which, like ``upload``, has no ``execution_id`` (``ck_workbench_files_source`` and ``ck_workbench_files_owner`` say so), so deleting executions
(``ON DELETE CASCADE`` follows the execution id) and the rules that clean executions never reach it. Two columns keep where it came from:
``origin_number`` (the number of the execution that wrote it) and ``persisted_at`` (when the user persisted it); ``node_id`` and ``node_name``
stay as they were. Every existing row keeps its values and gets the two columns empty.

SQLite cannot change a check, so the table is rebuilt (``batch_alter_table``, ``recreate="always"``; the indexes and the foreign keys stay). The
guard views (``v_guard_*``) are dropped in both directions and made again at every start, after the migrations (``engine/guard_views.py``): a
view blocks the rebuild of a table it stands on (the lesson of 0066 to 0072 and 0080). The downgrade keeps what the user persisted as uploads
(the code of before knows a file of the card without an execution only as an upload) and drops the two columns.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0109"
down_revision: str | None = "0108"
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
SOURCE_CHECK = "ck_workbench_files_source"
OWNER_CHECK = "ck_workbench_files_owner"
OLD_SOURCE = "source IN ('node', 'upload')"
OLD_OWNER = (
    "(source = 'node' AND execution_id IS NOT NULL) OR (source = 'upload' AND execution_id IS NULL)"
)
NEW_SOURCE = "source IN ('node', 'upload', 'persisted')"
NEW_OWNER = (
    "(source = 'node' AND execution_id IS NOT NULL) "
    "OR (source IN ('upload', 'persisted') AND execution_id IS NULL)"
)


def _drop_guard_views() -> None:
    for view in GUARD_VIEWS:
        op.execute(f"DROP VIEW IF EXISTS {view}")


def upgrade() -> None:
    _drop_guard_views()
    with op.batch_alter_table("workbench_files", recreate="always") as batch:
        batch.add_column(sa.Column("origin_number", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("persisted_at", sa.DateTime(), nullable=True))
        batch.drop_constraint(OWNER_CHECK, type_="check")
        batch.drop_constraint(SOURCE_CHECK, type_="check")
        batch.create_check_constraint(SOURCE_CHECK, NEW_SOURCE)
        batch.create_check_constraint(OWNER_CHECK, NEW_OWNER)


def downgrade() -> None:
    _drop_guard_views()
    op.execute("UPDATE workbench_files SET source = 'upload' WHERE source = 'persisted'")
    with op.batch_alter_table("workbench_files", recreate="always") as batch:
        batch.drop_constraint(OWNER_CHECK, type_="check")
        batch.drop_constraint(SOURCE_CHECK, type_="check")
        batch.drop_column("persisted_at")
        batch.drop_column("origin_number")
        batch.create_check_constraint(SOURCE_CHECK, OLD_SOURCE)
        batch.create_check_constraint(OWNER_CHECK, OLD_OWNER)
