"""The browser sessions (SA-03) and the security events (SA-05) of the security remediation (migration 0083)."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from openartifact.database import Base


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class BrowserSession(Base):
    """One signed-in browser. The cookie carries a random secret; only its SHA-256 is kept here.

    A session is valid while it is not revoked, not past ``expires_at``, not idle longer than the instance allows and bound to
    the current token and secret key (``binding``: rotating either ends every session). An SSO session keeps who signed in, so
    that a person taken off the list of who may sign in is refused at the next request."""

    __tablename__ = "browser_sessions"
    __table_args__ = (Index("ix_browser_sessions_secret_hash", "secret_hash", unique=True),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    secret_hash: Mapped[str] = mapped_column(String(64))
    binding: Mapped[str] = mapped_column(String(64))
    #: ``token`` (signed in with the API token) or ``sso``.
    kind: Mapped[str] = mapped_column(String(8))
    #: The SSO subject, user name, verified e-mail and groups (JSON list); empty for a token sign-in.
    subject: Mapped[str] = mapped_column(String(255), default="", server_default="")
    username: Mapped[str] = mapped_column(String(255), default="", server_default="")
    email: Mapped[str] = mapped_column(String(255), default="", server_default="")
    groups: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")
    #: A short form of the browser's User-Agent, for the list of sessions.
    agent: Mapped[str] = mapped_column(String(120), default="", server_default="")
    #: The ID token of an SSO sign-in, for the provider's sign-out (``id_token_hint``). Server side only: never in a cookie, a page, a
    #: response body or a log; cleared when the session ends.
    id_token_hint: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(default=_now)
    last_seen_at: Mapped[datetime] = mapped_column(default=_now)
    expires_at: Mapped[datetime] = mapped_column()
    revoked_at: Mapped[datetime | None] = mapped_column(nullable=True, default=None)


class SecurityEvent(Base):
    """One security-relevant event: who (``actor``), what (``action``), on what (``target``), how it ended (``outcome``).

    Never a secret, a token or a value: ``detail`` is a small JSON object of names and counts. Rows are only added by
    ``security_events.record``; nothing changes or deletes them but the retention."""

    __tablename__ = "security_events"
    __table_args__ = (Index("ix_security_events_at", "at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    at: Mapped[datetime] = mapped_column(default=_now)
    actor: Mapped[str] = mapped_column(String(160))
    action: Mapped[str] = mapped_column(String(64))
    target: Mapped[str] = mapped_column(String(255), default="", server_default="")
    outcome: Mapped[str] = mapped_column(String(16))
    detail: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")
