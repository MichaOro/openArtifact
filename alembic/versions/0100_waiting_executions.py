"""Executions that wait in the middle of their pipeline (card #365 step B, ADR-128).

Revision ID: 0100
Revises: 0099
Create Date: 2026-12-02

A run that has to wait for the weighted quota between two actions is an execution with the status ``waiting`` and a row in ``execution_queue`` (the
table of 0099 holds both kinds of entry). ``executions.status`` is a free string of 16 characters, so the new value needs no change of the schema:
the upgrade changes nothing.

The downgrade is for the data only: an older version knows no ``waiting``, so every waiting execution becomes a stopped one ("Cancelled while
waiting", ``finished_at`` set), the run row it belongs to is stopped with it (a run row that says ``running`` for a run that nobody walks would keep
the card locked for ever), and the entries of the queue that belong to them are removed. The guard views (``v_guard_*``) stand on ``executions``
and are made again at every start, so both directions drop them first, as the other migrations that touch ``executions`` do.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0100"
down_revision: str | None = "0099"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GUARD_VIEWS = (
    "v_guard_runs",
    "v_guard_steps",
    "v_guard_tool_calls",
    "v_guard_artifacts",
    "v_guard_lanes",
)


def _drop_guard_views() -> None:
    for view in GUARD_VIEWS:
        op.execute(f"DROP VIEW IF EXISTS {view}")


def upgrade() -> None:
    _drop_guard_views()


def downgrade() -> None:
    _drop_guard_views()
    op.execute(
        "DELETE FROM execution_queue WHERE execution_id IN (SELECT id FROM executions WHERE status = 'waiting')"
    )
    op.execute(
        "UPDATE pipeline_runs SET status = 'stopped', note = 'Cancelled while waiting' "
        "WHERE execution_id IN (SELECT id FROM executions WHERE status = 'waiting')"
    )
    op.execute(
        "UPDATE executions SET status = 'stopped', note = 'Cancelled while waiting', "
        "finished_at = CURRENT_TIMESTAMP WHERE status = 'waiting'"
    )
