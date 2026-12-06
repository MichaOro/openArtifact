"""The security events (SA-05, security remediation WP-06): who did what security-relevant, when, and how it ended.

Every event is written twice: as a row of ``security_events`` (the operator reads it at ``GET /api/security-events``) and as one
JSON line on the logger ``openartifact.security`` (stdout in the container, for a collector outside). The second copy is the
one to trust after an incident: the table belongs to the database, and whoever can write the database (the application
itself, or code in the unsandboxed runtime) can change it. Code of the sandbox runtime cannot reach either.

What is recorded: sign-ins and failed sign-ins (token and SSO), sign-outs, refused tokens, the end of sessions, every change of
a credential or a secret, LLM providers, run limits, retention, storage cleaning, the emergency stop, and every run of code
(runtime, language, network, workspace, how many secrets, how it ended). Never a value, a token, a hash or the code: ``detail``
holds names, counts and booleans, and every text in it is cut short.

Refusals (wrong tokens, failed sign-ins) are written to the table at most :data:`REFUSALS_PER_MINUTE` times a minute, so that a
flood of wrong tokens cannot fill the disk; the log line is written every time. A source that can repeat a refusal of a known actor
(the refused tool calls of the assistant, ``assistant/audit.py``) names a budget of its own with ``throttle=``.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.exc import OperationalError

from openartifact.database import SessionOpener
from openartifact.models import SecurityEvent
from openartifact.schemas_common import UtcDateTime
from openartifact.security import actor

logger = logging.getLogger("openartifact.security")

Outcome = Literal["ok", "refused", "failed"]
REFUSALS_PER_MINUTE = 30
#: The events that are a sign-in being turned away (a wrong or unknown bearer token or session, a wrong token at the sign-in page, a
#: refused or failed single sign-on). Unlike the table, the counter of them in :meth:`SecurityLog.refusals` counts every one.
SIGN_IN_REFUSALS = frozenset({"auth.refused", "login.token", "login.sso"})
#: Texts in ``detail`` are cut to this many characters; more keys than this are dropped.
DETAIL_TEXT = 120
DETAIL_KEYS = 16


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def clean_detail(detail: Mapping[str, Any] | None) -> dict[str, Any]:
    """Only names, numbers and booleans, short: a caller cannot put a whole value into an event by mistake."""
    found: dict[str, Any] = {}
    for key, value in list((detail or {}).items())[:DETAIL_KEYS]:
        if isinstance(value, bool | int | float) or value is None:
            found[str(key)[:40]] = value
        else:
            found[str(key)[:40]] = str(value)[:DETAIL_TEXT]
    return found


class SecurityEventRead(BaseModel):
    id: str
    at: UtcDateTime
    actor: str
    action: str
    target: str
    outcome: str
    detail: dict[str, Any]


class RefusalsRead(BaseModel):
    """How many sign-ins were turned away since the application started, by kind of event."""

    since: UtcDateTime
    total: int
    by_action: dict[str, int]
    last_at: UtcDateTime | None


class SecurityLog:
    """Writes and reads the security events."""

    def __init__(self, session: SessionOpener, keep_days: int = 365) -> None:
        self._session = session
        self.keep_days = keep_days
        self._written = 0
        #: Per budget (``anonymous``, or the ``throttle`` name of a source): the minute, the refusals in it, and the refusals not
        #: stored since the last summary (the next stored refusal of that budget says how many).
        self._window: dict[str, int] = {}
        self._refusals: dict[str, int] = {}
        self._dropped: dict[str, int] = {}
        #: Every turned-away sign-in since the start, by action; kept in memory only (a restart starts at zero, as does the log of a container).
        self._started = _now()
        self._sign_in_refusals: dict[str, int] = {}
        self._last_refusal: datetime | None = None

    def _budget(self, outcome: Outcome, who: str, throttle: str | None) -> str | None:
        """The budget a refusal is counted in. Refusals of nobody known (a wrong token, a failed sign-in) share ``anonymous``; a source
        that can repeat a refusal of a known actor (the assistant's tool calls) names its own budget with ``throttle``. A refusal of a
        known actor without one (a managed token's 403) is always stored."""
        if outcome != "refused":
            return None
        if throttle:
            return throttle
        return "anonymous" if who == "anonymous" else None

    def _counts(self, budget: str | None) -> bool:
        """Whether a refusal of this budget still goes into the table this minute."""
        if budget is None:
            return True
        minute = int(time.time() // 60)
        if minute != self._window.get(budget):
            self._window[budget], self._refusals[budget] = minute, 0
        self._refusals[budget] += 1
        if self._refusals[budget] > REFUSALS_PER_MINUTE:
            self._dropped[budget] = self._dropped.get(budget, 0) + 1
            return False
        return True

    async def record(
        self,
        action: str,
        outcome: Outcome = "ok",
        target: str = "",
        detail: Mapping[str, Any] | None = None,
        *,
        who: str | None = None,
        throttle: str | None = None,
    ) -> None:
        """One event. Never raises: a failed write is logged, the request it belongs to goes on. ``throttle`` names the budget of a
        source whose refusals can repeat (they are written to the table at most :data:`REFUSALS_PER_MINUTE` times a minute)."""
        row = SecurityEvent(
            id=str(uuid.uuid4()),
            at=_now(),
            actor=(who or actor())[:160],
            action=action[:64],
            target=target[:255],
            outcome=outcome,
            detail=json.dumps(clean_detail(detail), ensure_ascii=False),
        )
        logger.info(
            "%s",
            json.dumps(
                {
                    "security_event": row.action,
                    "actor": row.actor,
                    "target": row.target,
                    "outcome": row.outcome,
                    "detail": json.loads(row.detail),
                },
                ensure_ascii=False,
            ),
        )
        if row.action in SIGN_IN_REFUSALS and outcome != "ok":
            self._sign_in_refusals[row.action] = self._sign_in_refusals.get(row.action, 0) + 1
            self._last_refusal = row.at
        budget = self._budget(outcome, row.actor, throttle)
        if not self._counts(budget):
            return
        # The summary comes with the next stored event of the same budget; for nobody known that is any event of nobody known (a sign-in
        # that worked too), as before the budgets of other sources existed.
        flush = (
            budget if budget is not None else ("anonymous" if row.actor == "anonymous" else None)
        )
        if flush is not None and self._dropped.get(flush):
            dropped = self._dropped.pop(flush)
            summary: dict[str, Any] = {"refusals_not_stored": dropped}
            if flush != "anonymous":
                summary["source"] = flush
            await self.record("events.suppressed", "ok", "", summary, who="system")
        try:
            async with self._session() as session:
                session.add(row)
                await session.commit()
        except Exception:  # an event must never break the request it describes
            logger.exception("A security event could not be stored")
            return
        self._written += 1
        if self._written % 1000 == 0:
            await self.prune()

    def refusals(self) -> RefusalsRead:
        """The turned-away sign-ins since the start: every one, also those the table did not store (a proxy or an alarm reads this)."""
        return RefusalsRead(
            since=self._started,
            total=sum(self._sign_in_refusals.values()),
            by_action=dict(sorted(self._sign_in_refusals.items())),
            last_at=self._last_refusal,
        )

    async def prune(self) -> int:
        """Delete the events older than ``keep_days``; how many."""
        border = _now() - timedelta(days=self.keep_days)
        try:
            async with self._session() as session:
                done = await session.execute(delete(SecurityEvent).where(SecurityEvent.at < border))
                await session.commit()
                return int(done.rowcount)  # type: ignore[attr-defined]
        except OperationalError:  # the database is not migrated yet (the start says so itself)
            return 0
        except Exception:
            logger.exception("Old security events could not be deleted")
            return 0

    async def list(
        self, limit: int = 100, before: datetime | None = None
    ) -> list[SecurityEventRead]:
        """The newest events first; ``before`` pages back (the ``at`` of the last one shown)."""
        query = (
            select(SecurityEvent)
            .order_by(SecurityEvent.at.desc(), SecurityEvent.id.desc())
            .limit(limit)
        )
        if before is not None:
            border = before.astimezone(UTC).replace(tzinfo=None) if before.tzinfo else before
            query = query.where(SecurityEvent.at < border)
        async with self._session() as session:
            rows = list(await session.scalars(query))
        return [
            SecurityEventRead(
                id=r.id,
                at=r.at,
                actor=r.actor,
                action=r.action,
                target=r.target,
                outcome=r.outcome,
                detail=json.loads(r.detail or "{}"),
            )
            for r in rows
        ]
