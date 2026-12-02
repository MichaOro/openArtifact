"""The dead handbook settings go: the rows an older build left in ``app_settings`` (card #283, ADR-124).

Revision ID: 0097
Revises: 0096
Create Date: 2026-12-02

The source of the handbook is a constant in the code (``SOURCE_REPOSITORY``, ``SOURCE_REF``); the first version kept it in ``app_settings``
and nothing reads or writes those rows any more. This deletes them: ``handbook.settings`` and the keys ``handbook.repository``,
``handbook.ref`` and ``handbook.host`` (never written by a release, removed in case a build did). The living keys ``handbook.last_sync``
and ``handbook.etag`` are not touched.

Only ``DELETE``: no table is rebuilt and the guard views (``v_guard_*``) are not touched.

Downgrade: **no change to the data.** The values were dead and are not kept, so there is nothing to bring back.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0097"
down_revision: str | None = "0096"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DEAD_KEYS = ("handbook.settings", "handbook.repository", "handbook.ref", "handbook.host")


def upgrade() -> None:
    op.get_bind().execute(
        sa.text("DELETE FROM app_settings WHERE key IN (:a, :b, :c, :d)"),
        dict(zip("abcd", DEAD_KEYS, strict=True)),
    )


def downgrade() -> None:
    """The data stays as it is: the dead rows were not kept (see the module text)."""
