"""Reading the change log of a definition, newest first, in pages (ADR-126)."""

from __future__ import annotations

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.activity.service import decode_cursor, encode_cursor
from openartifact.changes.schemas import PAGE_DEFAULT, PAGE_MAX, ChangePage, ChangeRead
from openartifact.models import DefinitionChange


async def page(
    session: AsyncSession,
    object_type: str,
    object_id: str,
    limit: int = PAGE_DEFAULT,
    before: str | None = None,
) -> ChangePage:
    """Up to ``limit`` entries of the object older than the ``before`` cursor (422 for a cursor that is not one)."""
    limit = max(1, min(limit, PAGE_MAX))
    query = select(DefinitionChange).where(
        DefinitionChange.object_type == object_type, DefinitionChange.object_id == object_id
    )
    if before is not None:
        moment, row_id = decode_cursor(before)
        query = query.where(
            or_(
                DefinitionChange.created_at < moment,
                and_(DefinitionChange.created_at == moment, DefinitionChange.id < row_id),
            )
        )
    rows = list(
        await session.scalars(
            query.order_by(DefinitionChange.created_at.desc(), DefinitionChange.id.desc()).limit(
                limit + 1
            )
        )
    )
    more = len(rows) > limit
    rows = rows[:limit]
    return ChangePage(
        items=[ChangeRead.model_validate(r) for r in rows],
        next=encode_cursor(rows[-1].created_at, rows[-1].id) if more else None,
    )


async def has_entries(session: AsyncSession, object_type: str, object_id: str) -> bool:
    """Whether the object (maybe deleted since) has any entry."""
    found = await session.scalar(
        select(DefinitionChange.id)
        .where(DefinitionChange.object_type == object_type, DefinitionChange.object_id == object_id)
        .limit(1)
    )
    return found is not None
