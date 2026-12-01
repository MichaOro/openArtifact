"""What the handbook sync keeps in ``app_settings`` (card #283): the repository and the branch the user chose, the ETag of the last
successful sync (with the repository and branch it belongs to) and the last result, so the page shows it after a reload."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.handbook.sync import (
    DEFAULT_REF,
    DEFAULT_REPOSITORY,
    SyncResult,
    SyncSettings,
    check_ref,
    check_repository,
)
from openartifact.models.settings import AppSetting

SETTINGS_KEY = "handbook.settings"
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


async def load_choice(session: AsyncSession) -> tuple[str, str]:
    """(repository, ref) in effect; a stored value that no longer passes the check gives the default."""
    stored = await _get(session, SETTINGS_KEY)
    try:
        repository = check_repository(str(stored.get("repository") or DEFAULT_REPOSITORY))
        ref = check_ref(str(stored.get("ref") or DEFAULT_REF))
    except ValueError:
        return DEFAULT_REPOSITORY, DEFAULT_REF
    return repository, ref


async def save_choice(session: AsyncSession, repository: str, ref: str) -> tuple[str, str]:
    """Validate and store; the caller commits. ``SettingsError`` for a value that is not accepted."""
    repository, ref = check_repository(repository), check_ref(ref)
    await _put(session, SETTINGS_KEY, {"repository": repository, "ref": ref})
    return repository, ref


async def load_settings(session: AsyncSession, base: str | None = None) -> SyncSettings:
    """The input of a sync: the choice and the ETag, which counts only for the repository and branch it was stored for."""
    repository, ref = await load_choice(session)
    kept = await _get(session, ETAG_KEY)
    etag = (
        kept.get("etag") if (kept.get("repository"), kept.get("ref")) == (repository, ref) else None
    )
    return SyncSettings(repository, ref, etag if isinstance(etag, str) and etag else None, base)


async def save_result(session: AsyncSession, settings: SyncSettings, result: SyncResult) -> None:
    """Keep the last result, and after an update the ETag; the caller commits."""
    await _put(session, LAST_KEY, result.public())
    if result.status == "updated" and result.etag:
        await _put(
            session,
            ETAG_KEY,
            {"repository": settings.repository, "ref": settings.ref, "etag": result.etag},
        )


async def load_last(session: AsyncSession) -> dict[str, Any] | None:
    return await _get(session, LAST_KEY) or None
