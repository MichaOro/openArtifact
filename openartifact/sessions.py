"""Browser sessions kept on the server (SA-03, security remediation WP-05).

A sign-in (the token's or SSO's) makes a row in ``browser_sessions`` and gives the browser a random secret as its cookie; only
the secret's SHA-256 is stored. A request with the cookie is let in while the session

* is not revoked (a logout revokes it, so a copied cookie ends with it; the operator can revoke any one),
* is not older than ``session_max_days`` and not idle longer than ``session_idle_minutes`` (0: no idle limit),
* is bound to the current token and secret key (``binding``: rotating either ends every session, as before), and
* for SSO: the person is still on the list of who may sign in (a change of ``OPENARTIFACT_OIDC_ALLOWED_*`` takes effect at the
  next request; a lock at the provider does not, there is no refresh).

There is no pre-sign-in cookie, so there is nothing to fix a session to; every sign-in makes a new secret.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select, update

from openartifact.config import Settings
from openartifact.database import SessionOpener
from openartifact.models import BrowserSession
from openartifact.oidc import Identity
from openartifact.schemas_common import UtcDateTime

#: A session's last use is written at most this often (not on every request).
SEEN_EVERY = timedelta(minutes=1)


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8", "replace")).hexdigest()


@dataclass(frozen=True)
class SessionInfo:
    """The session a request came with: its id and, for SSO, who it is."""

    id: str
    kind: str
    subject: str


class SessionRead(BaseModel):
    """A session as the operator lists it: never its secret."""

    id: str
    kind: str
    subject: str
    username: str
    email: str
    agent: str
    created_at: UtcDateTime
    last_seen_at: UtcDateTime
    expires_at: UtcDateTime
    current: bool = False


class SessionService:
    def __init__(
        self,
        session: SessionOpener,
        settings: Settings,
        allowed: Callable[[Identity], bool] | None = None,
    ) -> None:
        self._session = session
        self._settings = settings
        #: Whether an SSO identity may still come in (``Oidc.allowed``); ``None``: SSO is not configured, no SSO session is valid.
        self._allowed = allowed

    def _binding(self) -> str:
        """Ties a session to the current token and secret key: a new one of either ends every session."""
        key = self._settings.secret_key.encode()
        return hmac.new(
            key, f"session-binding:{self._settings.api_token}".encode(), hashlib.sha256
        ).hexdigest()

    @property
    def max_age_seconds(self) -> int:
        return self._settings.session_max_days * 24 * 3600

    async def create(
        self,
        kind: Literal["token", "sso"],
        identity: Identity | None = None,
        agent: str = "",
        id_token_hint: str | None = None,
    ) -> tuple[str, str]:
        """A new session; ``(cookie value, session id)``. The value is shown to the browser only."""
        secret = secrets.token_urlsafe(32)
        now = _now()
        row = BrowserSession(
            id=str(uuid.uuid4()),
            secret_hash=_hash(secret),
            binding=self._binding(),
            kind=kind,
            subject=(identity.subject if identity else "")[:255],
            username=((identity.username or "") if identity else "")[:255],
            email=((identity.email or "") if identity else "")[:255],
            groups=json.dumps(list(identity.groups) if identity else []),
            agent=agent[:120],
            id_token_hint=id_token_hint or None,
            created_at=now,
            last_seen_at=now,
            expires_at=now + timedelta(seconds=self.max_age_seconds),
        )
        async with self._session() as session:
            session.add(row)
            await session.commit()
        return secret, row.id

    def _usable(self, row: BrowserSession, now: datetime) -> bool:
        idle = self._settings.session_idle_minutes
        if row.revoked_at is not None or row.expires_at <= now:
            return False
        if idle and now - row.last_seen_at > timedelta(minutes=idle):
            return False
        if not hmac.compare_digest(row.binding, self._binding()):
            return False
        if row.kind == "sso":
            if self._allowed is None:
                return False
            try:
                groups = tuple(g for g in json.loads(row.groups) if isinstance(g, str))
            except ValueError:
                groups = ()
            identity = Identity(row.subject, row.email or None, row.username or None, groups)
            return self._allowed(identity)
        return row.kind == "token"

    async def verify(self, value: str | None) -> SessionInfo | None:
        """The session of a cookie value, if it lets the request in now; its last use is noted (at most once a minute)."""
        if not value or len(value) > 200:
            return None
        async with self._session() as session:
            row = await session.scalar(
                select(BrowserSession).where(BrowserSession.secret_hash == _hash(value))
            )
            now = _now()
            if row is None or not self._usable(row, now):
                return None
            if now - row.last_seen_at > SEEN_EVERY:
                row.last_seen_at = now
                await session.commit()
            return SessionInfo(row.id, row.kind, row.subject)

    async def identify(self, value: str | None) -> str | None:
        """The id of the session a cookie value belongs to, whatever its state; read only (``usable`` says whether it still counts)."""
        if not value or len(value) > 200:
            return None
        async with self._session() as session:
            return await session.scalar(
                select(BrowserSession.id).where(BrowserSession.secret_hash == _hash(value))
            )

    async def usable(self, session_id: str) -> bool:
        """Whether the session with this id would let a request in now. Read only: it reads the row afresh on every call, writes
        nothing and never touches ``last_seen_at`` (an open tab that only asks must still reach the idle limit)."""
        async with self._session() as session:
            row = await session.get(BrowserSession, session_id)
            return row is not None and self._usable(row, _now())

    async def kind_of(self, value: str | None) -> str | None:
        """``token`` or ``sso`` for the session of a cookie value, whatever its state; ``None`` when there is none."""
        if not value or len(value) > 200:
            return None
        async with self._session() as session:
            return await session.scalar(
                select(BrowserSession.kind).where(BrowserSession.secret_hash == _hash(value))
            )

    async def end_value(self, value: str | None) -> tuple[str | None, str | None]:
        """Revoke the session of a cookie value (a logout); ``(its id or None, its ID token or None)``. The token is read
        before it is cleared from the row, and only a session that was still active hands it out."""
        if not value or len(value) > 200:
            return None, None
        async with self._session() as session:
            row = await session.scalar(
                select(BrowserSession).where(BrowserSession.secret_hash == _hash(value))
            )
            if row is None:
                return None, None
            hint = row.id_token_hint if row.revoked_at is None else None
            if row.revoked_at is None:
                row.revoked_at = _now()
            row.id_token_hint = None
            await session.commit()
            return row.id, hint

    async def revoke_value(self, value: str | None) -> str | None:
        """Revoke the session of a cookie value (a logout); its id, or ``None`` when there was none."""
        return (await self.end_value(value))[0]

    async def revoke(self, session_id: str) -> bool:
        """Revoke one session by id; whether there was such an active one."""
        async with self._session() as session:
            done = await session.execute(
                update(BrowserSession)
                .where(BrowserSession.id == session_id, BrowserSession.revoked_at.is_(None))
                .values(revoked_at=_now(), id_token_hint=None)
            )
            await session.commit()
            return bool(done.rowcount)  # type: ignore[attr-defined]

    async def revoke_all(self, keep: str | None = None) -> int:
        """Revoke every active session but ``keep`` (the operator's own); how many."""
        async with self._session() as session:
            query = update(BrowserSession).where(BrowserSession.revoked_at.is_(None))
            if keep:
                query = query.where(BrowserSession.id != keep)
            done = await session.execute(query.values(revoked_at=_now(), id_token_hint=None))
            await session.commit()
            return int(done.rowcount)  # type: ignore[attr-defined]

    async def active(self, current: str | None = None) -> list[SessionRead]:
        """The sessions that would let a request in now, newest use first."""
        now = _now()
        async with self._session() as session:
            rows = list(
                await session.scalars(
                    select(BrowserSession)
                    .where(BrowserSession.revoked_at.is_(None), BrowserSession.expires_at > now)
                    .order_by(BrowserSession.last_seen_at.desc())
                )
            )
        return [
            SessionRead(
                id=r.id,
                kind=r.kind,
                subject=r.subject,
                username=r.username,
                email=r.email,
                agent=r.agent,
                created_at=r.created_at,
                last_seen_at=r.last_seen_at,
                expires_at=r.expires_at,
                current=r.id == current,
            )
            for r in rows
            if self._usable(r, now)
        ]
