"""Stores what the start found, tells the log and the security events about it, and keeps it until the user has acknowledged it (card #295).

The logic of the acknowledgement is the one of the executions the system ended (ADR-106): a finding is *unseen* until ``acknowledged_at`` is
set on the server, so it holds in every browser and tab, and an acknowledged one does not come back. What differs: it is information only
(nothing to open, rerun or choose), only the browser acknowledges (``api/startup_findings.py``), and the finding is identified by its
**fingerprint**, so that the next start does not make a new one out of the same thing: an unchanged finding keeps its row and its
acknowledgement, a changed one is a new row, and one that is gone (the mistake was fixed) is deleted unless it was acknowledged.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import delete, select, update

from openartifact.database import SessionOpener
from openartifact.events import EventBus
from openartifact.models import StartupFinding
from openartifact.security_events import SecurityLog
from openartifact.startup_findings import Finding

logger = logging.getLogger("openartifact.startup")

#: How many acknowledged findings are kept (the newest by the last start that saw them); older ones are deleted. A finding that comes back
#: after it was deleted is shown again, which is what "changed" would mean for one nobody remembers.
KEEP_ACKNOWLEDGED = 200
ACKNOWLEDGED = "startup_findings.acknowledged"

Filter = Literal["false", "true", "any"]


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class StartupFindings:
    """Records the findings of a start and reads and acknowledges the stored ones."""

    def __init__(self, session: SessionOpener, security: SecurityLog, events: EventBus) -> None:
        self._session = session
        self._security = security
        self._events = events

    async def record(self, findings: Sequence[Finding]) -> list[Finding]:
        """Write the findings of this start. Every finding goes to the log (stdout); one that was not known by its fingerprint is stored as
        unseen and written to the security events (``startup.finding``, by ``system``). Stored ones that this start did not find are
        deleted when nobody acknowledged them, and the acknowledged ones are capped. Returns the new ones."""
        for finding in findings:
            level = logging.WARNING if finding.severity == "warning" else logging.INFO
            logger.log(level, "Startup finding (%s): %s", finding.severity, finding.message)
        now = _now()
        fresh: list[Finding] = []
        async with self._session() as session:
            stored = {row.fingerprint: row for row in await session.scalars(select(StartupFinding))}
            current = {f.fingerprint: f for f in findings}
            for fingerprint, finding in current.items():
                row = stored.get(fingerprint)
                if row is not None:
                    row.last_seen_at = now
                    continue
                fresh.append(finding)
                session.add(
                    StartupFinding(
                        id=str(uuid.uuid4()),
                        fingerprint=fingerprint,
                        code=finding.code,
                        severity=finding.severity,
                        subject=finding.subject[:255],
                        suggestion=finding.suggestion,
                        message=finding.message,
                        first_seen_at=now,
                        last_seen_at=now,
                    )
                )
            gone = [
                row.id
                for fingerprint, row in stored.items()
                if fingerprint not in current and row.acknowledged_at is None
            ]
            if gone:
                await session.execute(delete(StartupFinding).where(StartupFinding.id.in_(gone)))
            await session.flush()
            kept = list(
                await session.scalars(
                    select(StartupFinding.id)
                    .where(StartupFinding.acknowledged_at.is_not(None))
                    .order_by(StartupFinding.last_seen_at.desc(), StartupFinding.id)
                )
            )
            if len(kept) > KEEP_ACKNOWLEDGED:
                await session.execute(
                    delete(StartupFinding).where(StartupFinding.id.in_(kept[KEEP_ACKNOWLEDGED:]))
                )
            await session.commit()
        for finding in fresh:
            await self._security.record(
                "startup.finding",
                "ok",
                finding.subject,
                {
                    "code": finding.code,
                    "severity": finding.severity,
                    "suggestion": finding.suggestion,
                },
                who="system",
            )
        return fresh

    async def read(self, acknowledged: Filter = "false") -> list[StartupFinding]:
        """The stored findings, the serious ones first and then by name: the unseen ones (``false``), the acknowledged ones (``true``)
        or both (``any``)."""
        query = select(StartupFinding).order_by(
            StartupFinding.severity.desc(), StartupFinding.subject, StartupFinding.id
        )
        if acknowledged == "false":
            query = query.where(StartupFinding.acknowledged_at.is_(None))
        elif acknowledged == "true":
            query = query.where(StartupFinding.acknowledged_at.is_not(None))
        async with self._session() as session:
            return list(await session.scalars(query))

    async def acknowledge(self, ids: Sequence[str] | None) -> list[str]:
        """Mark these (``None``: every unseen) as seen; the ids that were marked now. Asking twice, or for an id that does not exist, marks
        nothing. Other tabs hear it through the event ``startup_findings.acknowledged``."""
        async with self._session() as session:
            query = select(StartupFinding.id).where(StartupFinding.acknowledged_at.is_(None))
            if ids is not None:
                query = query.where(StartupFinding.id.in_(list(ids)))
            marked = sorted(await session.scalars(query))
            if marked:
                await session.execute(
                    update(StartupFinding)
                    .where(StartupFinding.id.in_(marked))
                    .values(acknowledged_at=_now())
                )
                await session.commit()
        if marked:
            self._events.publish(ACKNOWLEDGED, {"ids": marked})
        return marked
