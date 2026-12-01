"""What the handbook sync keeps in ``app_settings`` (card #283): the ETag of the last successful sync (with the fixed
repository and branch it belongs to) and the last result, so the page shows it after a reload."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.handbook.sync import SOURCE_REF, SOURCE_REPOSITORY, SyncResult, SyncSettings
from openartifact.models.settings import AppSetting

ETAG_KEY = "handbook.etag"
LAST_KEY = "handbook.last_sync"


async def _get(session: AsyncSession, key: str) -> dict[str, Any]:
    row = await session.get(AppSetting, key)
    if row is None:
        return {}
    try:
        value = json.loads(row.value)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


async def _put(session: AsyncSession, key: str, value: dict[str, Any]) -> None:
    stored = json.dumps(value, ensure_ascii=False)
    row = await session.get(AppSetting, key)
    if row is None:
        session.add(AppSetting(key=key, value=stored))
    else:
        row.value = stored


async def load_settings(session: AsyncSession, base: str | None = None) -> SyncSettings:
    """The input of a sync: the ETag, which counts only for the fixed source it was stored with (a later change of the constants
    never matches an old ETag). Nothing here is chosen by the user."""
    kept = await _get(session, ETAG_KEY)
    etag = (
        kept.get("etag")
        if (kept.get("repository"), kept.get("ref")) == (SOURCE_REPOSITORY, SOURCE_REF)
        else None
    )
    return SyncSettings(etag if isinstance(etag, str) and etag else None, base)


async def save_result(session: AsyncSession, result: SyncResult) -> None:
    """Keep the last result, and after an update the ETag; the caller commits."""
    await _put(session, LAST_KEY, result.public())
    if result.status == "updated" and result.etag:
        await _put(
            session,
            ETAG_KEY,
            {"repository": SOURCE_REPOSITORY, "ref": SOURCE_REF, "etag": result.etag},
        )


async def load_last(session: AsyncSession) -> dict[str, Any] | None:
    return await _get(session, LAST_KEY) or None
