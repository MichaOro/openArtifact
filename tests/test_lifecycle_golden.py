"""The exact order of what the application does at start and stop (ADR-131, addendum 6), and what happens when a start step raises.

Written before the lifespan became a slot of the core and unchanged by it: the golden list is the contract. Every call is recorded
and passed on to the real thing, except the two endless loops (the storage pass and the queue watch) and the MCP lifespan, which are
replaced by stand-ins that record when they begin and when the cancellation reaches them.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, contextmanager
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

import openartifact.database as db_mod
from openartifact import process_lock
from openartifact.app import _create_app
from openartifact.assistant import session as assistant_session
from openartifact.config import Settings
from openartifact.engine import guard_views
from openartifact.handbook import store as handbook_store

#: Start, then stop, as ``app.py`` ran them before the lifespan became a slot.
GOLDEN = [
    "lock.acquire",
    "database.build_engine",
    "security_log.prune",
    "startup_findings.record",
    "engine.recover",
    "assistant_session.recover",
    "engine.refresh_parallel_limit",
    "engine.refresh_quota",
    "guard_views.install",
    "handbook.bind(path)",
    "storage.loop begins",
    "engine.watch_queue begins",
    "mcp.enter",
    "-- serving --",
    "mcp.exit",
    "storage.loop cancelled",
    "engine.watch_queue cancelled",
    "handbook.bind(None)",
    "assistant_session.shutdown",
    "engine.shutdown",
    "event_bus.close",
    "database.dispose_engine",
    "lock.release",
]


class Recorder:
    def __init__(self, monkeypatch: pytest.MonkeyPatch, app: FastAPI) -> None:
        self.calls: list[str] = []
        self.mp = monkeypatch
        self.app = app

    def wrap(self, owner: object, name: str, label: str | None = None) -> None:
        real = getattr(owner, name)
        label = label or f"{type(owner).__name__}.{name}"
        calls = self.calls

        if asyncio.iscoroutinefunction(real):

            async def awrapped(*args: Any, **kwargs: Any) -> Any:
                calls.append(label)
                return await real(*args, **kwargs)

            self.mp.setattr(owner, name, awrapped)
        else:

            def wrapped(*args: Any, **kwargs: Any) -> Any:
                calls.append(label)
                return real(*args, **kwargs)

            self.mp.setattr(owner, name, wrapped)

    def loop(self, owner: object, name: str, label: str) -> None:
        """The loop is created (``begins``, at the call, before its task exists) and ends with the cancellation that reaches it."""
        calls = self.calls

        async def forever() -> None:
            try:
                await asyncio.sleep(3600)
            except asyncio.CancelledError:
                calls.append(f"{label} cancelled")
                raise

        def create(*args: Any, **kwargs: Any) -> Any:
            calls.append(f"{label} begins")
            return forever()

        self.mp.setattr(owner, name, create)


@pytest.fixture
def recorded(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> tuple[FastAPI, Recorder]:
    app = _create_app(migrated_settings)
    rec = Recorder(monkeypatch, app)
    calls = rec.calls
    state = app.state

    @contextmanager
    def hold(data_dir: object) -> Any:
        calls.append("lock.acquire")
        try:
            yield
        finally:
            calls.append("lock.release")

    monkeypatch.setattr(process_lock, "hold", hold)
    real_bind = handbook_store.bind

    def bind(path: Any) -> None:
        calls.append("handbook.bind(path)" if path is not None else "handbook.bind(None)")
        real_bind(path)

    monkeypatch.setattr(handbook_store, "bind", bind)
    rec.wrap(db_mod, "build_engine", "database.build_engine")
    rec.wrap(db_mod, "dispose_engine", "database.dispose_engine")
    rec.wrap(state.security_log, "prune", "security_log.prune")
    rec.wrap(state.startup_findings, "record", "startup_findings.record")
    rec.wrap(state.engine, "recover", "engine.recover")
    rec.wrap(state.engine, "refresh_parallel_limit", "engine.refresh_parallel_limit")
    rec.wrap(state.engine, "refresh_quota", "engine.refresh_quota")
    rec.wrap(state.engine, "shutdown", "engine.shutdown")
    rec.wrap(state.event_bus, "close", "event_bus.close")
    rec.wrap(assistant_session, "recover", "assistant_session.recover")
    rec.wrap(assistant_session, "shutdown", "assistant_session.shutdown")
    rec.wrap(guard_views, "install", "guard_views.install")
    rec.loop(state.storage, "loop", "storage.loop")
    rec.loop(state.engine, "watch_queue", "engine.watch_queue")

    class FakeRouter:
        @asynccontextmanager
        async def lifespan_context(self, _app: object) -> AsyncIterator[None]:
            calls.append("mcp.enter")
            yield
            calls.append("mcp.exit")

    class FakeMcp:
        router = FakeRouter()

    state.mcp_app = FakeMcp()
    return app, rec


def run(app: FastAPI, rec: Recorder) -> None:
    with TestClient(app) as client:
        client.get("/health")  # the loops run once the service answers
        rec.calls.append("-- serving --")


def test_start_and_stop_follow_the_golden_order(recorded: tuple[FastAPI, Recorder]) -> None:
    app, rec = recorded
    run(app, rec)
    assert rec.calls == GOLDEN
    assert db_mod._engine is None


def test_a_recover_step_that_meets_an_unmigrated_database_is_skipped_and_the_start_goes_on(
    recorded: tuple[FastAPI, Recorder],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    app, rec = recorded

    async def unmigrated() -> None:
        rec.calls.append("engine.recover")
        raise OperationalError("select", {}, Exception("no such table"))

    monkeypatch.setattr(app.state.engine, "recover", unmigrated)
    with caplog.at_level(logging.WARNING):
        run(app, rec)
    expected = list(GOLDEN)
    for skipped in (
        "assistant_session.recover",
        "engine.refresh_parallel_limit",
        "engine.refresh_quota",
    ):
        expected.remove(skipped)
    assert rec.calls == expected
    assert "Run recovery skipped: the database is not migrated yet" in caplog.text


def test_a_failing_start_step_cleans_nothing_up_and_only_the_lock_is_released(
    recorded: tuple[FastAPI, Recorder], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Today nothing runs after a failed start but the release of the lock: no stop of the steps before, no disposal of the database."""
    app, rec = recorded

    def refuse(path: Any) -> None:
        rec.calls.append("handbook.bind(path)")
        raise RuntimeError("the handbook cannot be bound")

    monkeypatch.setattr(handbook_store, "bind", refuse)
    with pytest.raises(RuntimeError, match="the handbook cannot be bound"), TestClient(app):
        pytest.fail("the application must not serve")  # pragma: no cover
    assert rec.calls == [*GOLDEN[: GOLDEN.index("handbook.bind(path)") + 1], "lock.release"]
    assert db_mod._engine is not None  # not disposed
    asyncio.run(db_mod.dispose_engine())


def test_a_failing_database_stops_the_start_before_anything_else(
    recorded: tuple[FastAPI, Recorder], monkeypatch: pytest.MonkeyPatch
) -> None:
    app, rec = recorded
    from openartifact.exceptions import ConfigurationError

    def broken(settings: object) -> None:
        rec.calls.append("database.build_engine")
        raise RuntimeError("boom")

    monkeypatch.setattr(db_mod, "build_engine", broken)
    with (
        pytest.raises(ConfigurationError, match="Cannot connect to database: boom"),
        TestClient(app),
    ):
        pytest.fail("the application must not serve")  # pragma: no cover
    assert rec.calls == ["lock.acquire", "database.build_engine", "lock.release"]
