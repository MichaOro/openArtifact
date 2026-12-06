"""Tests for database session management."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from openartifact.config import Settings
from openartifact.database import build_engine, get_db_session, new_session
from openartifact.exceptions import ConfigurationError
from tests.helpers import db_session_context


@pytest.fixture
async def session(settings: Settings) -> Settings:
    """Ensure engine is built."""
    return settings


async def test_get_db_session_requires_initialized_engine() -> None:
    """get_db_session raises when engine is not built."""
    with pytest.raises(ConfigurationError):
        session_obj = get_db_session()
        await session_obj.__anext__()


async def test_session_is_async_generator(settings: Settings) -> None:
    """get_db_session yields an AsyncSession."""
    build_engine(settings)
    async for session in get_db_session():
        assert session is not None


async def test_new_session_requires_initialized_engine() -> None:
    """Without an engine there is no session to open."""
    with pytest.raises(ConfigurationError):
        new_session()


async def test_new_session_uses_the_shared_engine(settings: Settings) -> None:
    """Sessions come from one session maker on the shared engine."""
    from sqlalchemy import text

    build_engine(settings)
    async with new_session() as session:
        assert (await session.execute(text("SELECT 1"))).scalar() == 1


async def test_a_request_session_does_not_commit_for_the_route(settings: Settings) -> None:
    """Whoever changes data commits: a session closed without a commit discards its changes."""
    from sqlalchemy import text

    build_engine(settings)
    async with new_session() as session:
        await session.execute(text("CREATE TABLE kept (id INTEGER)"))
        await session.commit()
    async for session in get_db_session():
        await session.execute(text("INSERT INTO kept VALUES (1)"))
    async for session in get_db_session():
        assert (await session.execute(text("SELECT COUNT(*) FROM kept"))).scalar() == 0
    async for session in get_db_session():
        await session.execute(text("INSERT INTO kept VALUES (2)"))
        await session.commit()
    async for session in get_db_session():
        assert (await session.execute(text("SELECT COUNT(*) FROM kept"))).scalar() == 1


async def test_the_test_session_context_commits_and_rolls_back(settings: Settings) -> None:
    """The helper the repository tests use: commit on success, roll back on an error."""
    from sqlalchemy import text

    async with db_session_context(settings) as session:
        await session.execute(text("CREATE TABLE rollback_test (id INTEGER)"))
        await session.execute(text("INSERT INTO rollback_test VALUES (0)"))
    with pytest.raises(ValueError):
        async with db_session_context(settings) as session:
            await session.execute(text("INSERT INTO rollback_test VALUES (42)"))
            raise ValueError("intentional error")
    async with db_session_context(settings) as session:
        assert (await session.execute(text("SELECT COUNT(*) FROM rollback_test"))).scalar() == 1


def test_build_engine_is_cached(settings: Settings) -> None:
    """A second call returns the already-built engine."""
    assert build_engine(settings) is build_engine(settings)


def test_build_engine_creates_missing_data_dir(tmp_path: Path) -> None:
    """The data directory is created when absent."""
    target = tmp_path / "nested" / "data"
    build_engine(Settings(data_dir=target, database_filename="x.db"))
    assert target.is_dir()


def test_build_engine_reports_uncreatable_data_dir(tmp_path: Path) -> None:
    """A data dir below a regular file raises ConfigurationError."""
    blocker = tmp_path / "file"
    blocker.write_text("not a directory")

    with pytest.raises(ConfigurationError, match="Cannot create database directory"):
        build_engine(Settings(data_dir=blocker / "sub", database_filename="x.db"))


async def test_dispose_engine_resets_global(settings: Settings) -> None:
    """dispose_engine clears the shared engine and is idempotent."""
    import openartifact.database as db_mod

    build_engine(settings)
    await db_mod.dispose_engine()
    assert db_mod._engine is None
    await db_mod.dispose_engine()


async def test_get_db_session_rolls_back_and_reraises(settings: Settings) -> None:
    """Errors thrown into the dependency trigger a rollback and propagate."""
    build_engine(settings)
    gen = get_db_session()
    await gen.__anext__()

    with pytest.raises(ValueError, match="oops"):
        await gen.athrow(ValueError("oops"))


async def test_a_cancel_inside_a_write_leaves_no_lock_for_the_task_that_goes_on(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A job that is cancelled while it reads inside its own write goes on in its ``finally`` and writes again. SQLAlchemy throws the
    connection away, and the read that was cut off stays open on it: the write of the job would stay locked, and the next write of the
    same job waits out the whole busy timeout for it. The connection must give its write back when it is thrown away."""
    import sqlite3

    import aiosqlite.core
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from openartifact.database import create_engine_for

    path = settings.data_dir / settings.database_filename
    with sqlite3.connect(path) as setup:
        setup.execute("CREATE TABLE held (x INTEGER)")
    engine = create_engine_for(settings)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    real: Any = aiosqlite.core.Connection._execute
    armed = [False]
    seen: dict[str, str] = {}

    async def cancelled_while_reading(self: Any, fn: Any, *args: Any, **kwargs: Any) -> Any:
        if armed[0] and args and str(args[0]).startswith("SELECT"):
            armed[0] = False
            task = asyncio.current_task()
            assert task is not None
            asyncio.get_running_loop().call_soon(
                task.cancel
            )  # arrives while the task waits for the answer of the read
        return await real(self, fn, *args, **kwargs)

    monkeypatch.setattr(aiosqlite.core.Connection, "_execute", cancelled_while_reading)

    async def job() -> None:
        try:
            async with sessions() as session:
                await session.execute(text("INSERT INTO held VALUES (1)"))  # the write begins
                armed[0] = True
                await session.execute(text("SELECT count(*) FROM held"))  # cancelled here
        except asyncio.CancelledError:
            probe = sqlite3.connect(path, timeout=0, isolation_level=None)
            try:
                probe.execute("BEGIN IMMEDIATE")  # the write the job's last steps need
                seen["write"] = "free"
            except sqlite3.OperationalError as error:
                seen["write"] = str(error)
            finally:
                probe.close()
            raise

    try:
        with pytest.raises(asyncio.CancelledError):
            await asyncio.ensure_future(job())
    finally:
        await engine.dispose()
    assert seen == {"write": "free"}
