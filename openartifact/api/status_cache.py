"""The two status answers that cost the most to make, behind the ``TtlCache`` (ADR-192, 5.1 and the table of 5.8): the storage status and
the tools volume of the external runtimes. Each is kept for 30 seconds, loaded once however many ask at the same time, and dropped at
once by what changes it: a cleaning pass or a shrink, a saved ``storage_*`` or run-limits setting, an install or a rollback.

Who may see what: the storage status is the instance's (the cleaner's policy is the operator's, ``engine/storage.py``), the same for
everyone who may ask, so its scope is ``Global``. The tools volume is read for the operator only (``require_operator``), so its key
carries the operator as ``Person``: nothing a managed token can reach fills or reads it.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any

from openartifact import identity
from openartifact.agents.external.service import CliStatus, ToolsStatus
from openartifact.cache import GLOBAL, Person, Rendered, TtlCache, key_of
from openartifact.engine.storage import Cleaner, Report

TTL_SECONDS = 30.0
STORAGE = "settings.storage"
RUNTIMES = "settings.runtimes.tools"

StorageLoader = Callable[[], Awaitable[Rendered]]


def storage_key() -> tuple[Any, ...]:
    return key_of(STORAGE, GLOBAL)


def runtimes_key() -> tuple[Any, ...]:
    return key_of(RUNTIMES, Person(identity.OPERATOR.id))


async def cached_storage(cache: TtlCache, load: StorageLoader) -> Rendered:
    """The storage status, as ``load`` renders it, from the cache (one load for all who ask at once)."""
    return await cache.get_or_load(storage_key(), load, ttl=TTL_SECONDS)


def invalidate_storage(cache: TtlCache) -> None:
    cache.invalidate_key(storage_key())


def invalidate_runtimes(cache: TtlCache) -> None:
    cache.invalidate_key(runtimes_key())


class CachedCleaner(Cleaner):
    """The cleaner, which drops the cached storage status when a pass or a shrink is over (also the background pass, which no route sees)."""

    def __init__(self, *args: Any, cache: Callable[[], TtlCache], **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._cache = cache

    async def clean(self) -> Report:
        try:
            return await super().clean()
        finally:  # a pass that failed half way has changed what the status says as well
            invalidate_storage(self._cache())

    async def shrink(self) -> dict[str, Any]:
        try:
            return await super().shrink()
        finally:
            invalidate_storage(self._cache())


class ToolsUnreadableError(Exception):
    """The tools volume could not be read: not a value to keep, the next call reads it again."""

    def __init__(self, status: ToolsStatus) -> None:
        super().__init__(status.error)
        self.status = status


def encode_tools(status: ToolsStatus) -> Rendered:
    body = {
        "mounted": status.mounted,
        "clis": {
            name: {
                "active": cli.active,
                "previous": cli.previous,
                "versions": list(cli.versions),
                "binary_version": cli.binary_version,
                "updated_at": cli.updated_at,
            }
            for name, cli in status.clis.items()
        },
    }
    return Rendered(json.dumps(body, sort_keys=True).encode())


def decode_tools(rendered: Rendered) -> ToolsStatus:
    data = json.loads(rendered.body)
    return ToolsStatus(
        mounted=data["mounted"],
        clis={
            name: CliStatus(**{**cli, "versions": tuple(cli["versions"])})
            for name, cli in data["clis"].items()
        },
    )


def cached_tools(
    cache: TtlCache, read: Callable[[], Awaitable[ToolsStatus]]
) -> Callable[[], Awaitable[ToolsStatus]]:
    """``read`` behind the cache. A volume that could not be read is returned to the caller and not kept."""

    async def load() -> Rendered:
        status = await read()
        if status.error is not None:
            raise ToolsUnreadableError(status)
        return encode_tools(status)

    async def tools() -> ToolsStatus:
        try:
            return decode_tools(await cache.get_or_load(runtimes_key(), load, ttl=TTL_SECONDS))
        except ToolsUnreadableError as unreadable:
            return unreadable.status

    return tools
