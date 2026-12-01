"""The pages of the handbook and their full-text index: ``handbook_pages`` and the FTS5 table ``handbook_fts`` (card #282, ADR-124).

Revision ID: 0095
Revises: 0094
Create Date: 2026-12-01

Only ``CREATE``: no existing table is rebuilt, so the guard views (``v_guard_*``) are not touched. The table is empty until the user
updates the handbook from the repository (``source`` says where a page came from, ``tags`` is a JSON list). ``handbook_fts`` is an
external-content FTS5 table over the title, the summary and the text of ``handbook_pages``
(rows are matched by ``rowid``); the application keeps it in step in the code that writes pages. The downgrade drops both with what they
hold (the handbook is loaded again by the next update).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0095"
down_revision: str | None = "0094"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "handbook_pages",
        sa.Column("id", sa.String(length=200), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("summary", sa.String(length=500), nullable=False),
        sa.Column("order_no", sa.Integer(), nullable=False),
        sa.Column("since", sa.String(length=16), nullable=False),
        sa.Column("until", sa.String(length=16), nullable=True),
        sa.Column("tags", sa.Text(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("source_version", sa.String(length=32), nullable=True),
        sa.Column("source_ref", sa.String(length=200), nullable=False),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.execute(
        "CREATE VIRTUAL TABLE handbook_fts USING fts5("
        "title, summary, text, content='handbook_pages', content_rowid='rowid', "
        "tokenize='unicode61 remove_diacritics 2')"
    )


def downgrade() -> None:
    op.execute("DROP TABLE handbook_fts")
    op.drop_table("handbook_pages")
