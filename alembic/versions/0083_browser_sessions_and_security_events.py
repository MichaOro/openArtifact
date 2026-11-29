"""Browser sessions kept on the server (SA-03) and the security events (SA-05): security remediation WP-05 and WP-06.

Revision ID: 0083
Revises: 0082
Create Date: 2026-11-29

``browser_sessions`` replaces the signed cookie ``<issued>.<signature>``: the cookie now carries a random secret whose SHA-256
is a row here, so a session can be revoked one by one, a logout ends a copied cookie, an idle session ends, and an SSO session
knows who signed in. Every browser signs in once more after this revision. ``security_events`` holds sign-ins, sign-outs,
refused tokens, changes of credentials and settings and the runs of code, without any value. New tables only: no rebuild, no
view stands on them.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0083"
down_revision: str | None = "0082"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "browser_sessions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("secret_hash", sa.String(length=64), nullable=False),
        sa.Column("binding", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("username", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("email", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("groups", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("agent", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_browser_sessions_secret_hash", "browser_sessions", ["secret_hash"], unique=True
    )
    op.create_table(
        "security_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("at", sa.DateTime(), nullable=False),
        sa.Column("actor", sa.String(length=160), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("target", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False, server_default="{}"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_security_events_at", "security_events", ["at"])


def downgrade() -> None:
    op.drop_index("ix_security_events_at", table_name="security_events")
    op.drop_table("security_events")
    op.drop_index("ix_browser_sessions_secret_hash", table_name="browser_sessions")
    op.drop_table("browser_sessions")
