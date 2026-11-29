"""A lane can be collapsed: ``lanes.collapsed`` (card #213, ADR-115).

Revision ID: 0084
Revises: 0083
Create Date: 2026-11-29

The board folds a collapsed lane to a strip of number icons. The state belongs to the lane (so every device shows the same) and is a view:
no card changes. One column with a default, added in place: no rebuild of the table, no view stands in the way.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0084"
down_revision: str | None = "0083"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "lanes", sa.Column("collapsed", sa.Boolean(), nullable=False, server_default=sa.false())
    )


def downgrade() -> None:
    op.drop_column("lanes", "collapsed")
