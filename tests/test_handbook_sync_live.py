"""Manual, opt-in: syncs the real public repository once (card #283). Skipped unless ``OA_LIVE_HANDBOOK=1``; CI never runs it.

    OA_LIVE_HANDBOOK=1 python -m pytest tests/test_handbook_sync_live.py -m live

It goes over the real network to ``codeload.github.com`` through the application's guarded request, fetches the archive of the default
branch and checks that ``docs/handbook/`` of ``main`` is a valid set (``index.md`` with ``handbook_version``). A second request with the ETag
must be ``304``. Set ``OA_LIVE_HANDBOOK_REPOSITORY`` and ``OA_LIVE_HANDBOOK_REF`` to try another repository or branch.
"""

from __future__ import annotations

import asyncio
import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing

import pytest

from openartifact.config import Settings
from openartifact.handbook.fetch import guarded_fetch
from openartifact.handbook.sync import DEFAULT_REF, DEFAULT_REPOSITORY, SyncSettings, sync

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("OA_LIVE_HANDBOOK") != "1",
        reason="fetches the real public repository over the internet; set OA_LIVE_HANDBOOK=1",
    ),
]


@pytest.fixture
def conn(migrated_settings: Settings) -> Iterator[sqlite3.Connection]:
    path = migrated_settings.data_dir / migrated_settings.database_filename
    with closing(
        sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    ) as connection:
        yield connection


def test_live_the_real_repository_is_synced_and_the_second_request_is_a_304(
    conn: sqlite3.Connection,
) -> None:
    repository = os.environ.get("OA_LIVE_HANDBOOK_REPOSITORY", DEFAULT_REPOSITORY)
    ref = os.environ.get("OA_LIVE_HANDBOOK_REF", DEFAULT_REF)
    fetch = guarded_fetch()
    first = asyncio.run(sync(conn, SyncSettings(repository, ref), fetch))
    assert first.status == "updated", first.error
    assert first.pages >= 1 and first.source_version and first.etag
    ids = {r[0] for r in conn.execute("SELECT id FROM handbook_pages")}
    assert "index" in ids
    second = asyncio.run(sync(conn, SyncSettings(repository, ref, first.etag), fetch))
    assert second.status == "up_to_date", second.error
    assert second.pages == first.pages
