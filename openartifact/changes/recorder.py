"""Writing the change log of a definition: one row per real change, at most ``MAX_PER_OBJECT`` rows per object (ADR-124).

Same shape as :func:`openartifact.activity.recorder.record`: it writes in the caller's transaction and the caller publishes
``definition.changed`` after its commit (:func:`announce`). The entry holds NAMES (nodes, fields), never values: :func:`clean` cuts every
text to ``SHORT`` characters, keeps the first ``LIST_MAX`` items of a list and replaces the value under a key that names a secret.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.activity.recorder import SHORT, short
from openartifact.changes.schemas import OBJECT_TYPES, ChangeRead
from openartifact.comments.schemas import AUTHOR_MAX_LENGTH, Author
from openartifact.events import EventBus
from openartifact.models import DefinitionChange

#: The oldest entries beyond this many per object are removed when a new one is written.
MAX_PER_OBJECT = 500
KIND_MAX = 32
LIST_MAX = 50
DEPTH_MAX = 3
HIDDEN = "***"
#: The event published after the commit: ``{"object_type", "object_id", "kind", "actor_kind", "actor_name"}``.
DEFINITION_CHANGED = "definition.changed"
#: A key whose value is never stored, whatever it holds.
_SECRET_WORDS = (
    "secret",
    "password",
    "passwd",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "credential",
    "private_key",
)


def clean(value: Any, depth: int = 0) -> Any:
    """``value`` as it may be stored: texts cut to ``SHORT``, lists to ``LIST_MAX`` items, nesting to ``DEPTH_MAX``, secrets hidden."""
    if isinstance(value, dict):
        if depth >= DEPTH_MAX:
            return sorted(str(k)[:SHORT] for k in value)[:LIST_MAX]
        return {
            str(key)[:SHORT]: HIDDEN
            if any(word in str(key).lower() for word in _SECRET_WORDS)
            else clean(item, depth + 1)
            for key, item in list(value.items())[:LIST_MAX]
        }
    if isinstance(value, list | tuple | set | frozenset):
        items = sorted(value, key=str) if isinstance(value, set | frozenset) else list(value)
        return [clean(item, depth + 1) for item in items[:LIST_MAX]]
    if value is None or isinstance(value, bool | int | float):
        return value
    return short(value)


async def record(
    session: AsyncSession,
    object_type: str,
    object_id: str,
    kind: str,
    actor: Author,
    data: dict[str, Any] | None = None,
    *,
    at: datetime | None = None,
) -> ChangeRead:
    """Add an entry in the caller's transaction (not committed) and keep the object within its cap.

    Raises ``ValueError`` for an unknown ``object_type`` or an empty or too long ``kind``. The caller publishes ``definition.changed``
    with :func:`announce` after its commit.
    """
    if object_type not in OBJECT_TYPES:
        raise ValueError(f"unknown object type {object_type!r}, expected one of {OBJECT_TYPES}")
    if not kind or len(kind) > KIND_MAX:
        raise ValueError(f"the kind must be 1 to {KIND_MAX} characters, got {kind!r}")
    row = DefinitionChange(
        id=str(uuid.uuid4()),
        object_type=object_type,
        object_id=object_id,
        kind=kind,
        actor_kind=actor.kind,
        actor_name=actor.name[:AUTHOR_MAX_LENGTH],
        data=json.dumps(clean(data or {}), ensure_ascii=False),
        created_at=at or datetime.now(UTC),
    )
    session.add(row)
    await session.flush()
    await _prune(session, object_type, object_id)
    return ChangeRead.model_validate(row)


def announce(bus: EventBus, change: ChangeRead) -> None:
    """Publish ``definition.changed`` for an entry, after the caller's commit (no ``data``, so no values)."""
    bus.publish(
        DEFINITION_CHANGED,
        {
            "object_type": change.object_type,
            "object_id": change.object_id,
            "kind": change.kind,
            "actor_kind": change.actor_kind,
            "actor_name": change.actor_name,
        },
    )


async def _prune(session: AsyncSession, object_type: str, object_id: str) -> None:
    """Delete the oldest entries beyond ``MAX_PER_OBJECT``."""
    where = (DefinitionChange.object_type == object_type, DefinitionChange.object_id == object_id)
    total = await session.scalar(select(func.count()).select_from(DefinitionChange).where(*where))
    excess = (total or 0) - MAX_PER_OBJECT
    if excess <= 0:
        return
    oldest = (
        select(DefinitionChange.id)
        .where(*where)
        .order_by(DefinitionChange.created_at, DefinitionChange.id)
        .limit(excess)
    )
    await session.execute(delete(DefinitionChange).where(DefinitionChange.id.in_(oldest)))
