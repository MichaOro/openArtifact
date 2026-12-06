"""The emergency stop as this process last saw it: ``StopGate`` works without an engine, and the engine holds the one it reads.

Part of the tests of who owns which state of the run engine: each state that mirrors the database has one owner, and ``RunEngine`` reaches it
only through that owner."""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Generator
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import stop_switch
from openartifact.engine.history import utcnow
from openartifact.models.settings import AppSetting
from tests.engine_owner_support import (
    HEADERS,
    STOPPED,
    TOKEN,
    _engine,
    _refusal,
)
from tests.helpers import make_task, slow_pipeline


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


def _write_stop_row(client: TestClient, active: bool | None) -> None:
    """Put the row of the emergency stop into the database behind the engine's back: on, off, or no row (``None``)."""
    sessions = _engine(client)._session

    async def write() -> None:
        async with sessions() as session:
            if active is None:
                row = await session.get(AppSetting, stop_switch.KEY)
                if row is not None:
                    await session.delete(row)
            else:
                await stop_switch.store(session, active, utcnow())
            await session.commit()

    assert client.portal is not None
    client.portal.call(write)


class _NoDatabase:
    """A session that must not be used: any read fails the test."""

    async def get(self, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the database was read")


def test_the_stop_gate_alone_starts_off_and_remembers_what_it_is_told() -> None:
    gate = stop_switch.StopGate()
    assert gate.active is False
    gate.remember(True)
    assert gate.active is True
    gate.remember(False)
    assert gate.active is False


def test_the_stop_gate_refresh_reads_the_database_and_remembers_it(api: TestClient) -> None:
    sessions = _engine(api)._session
    gate = stop_switch.StopGate()

    async def refresh() -> bool:
        async with sessions() as session:
            return await gate.refresh(session)

    assert api.portal is not None
    _write_stop_row(api, True)
    assert api.portal.call(refresh) is True
    assert gate.active is True
    _write_stop_row(api, False)
    assert api.portal.call(refresh) is False
    assert gate.active is False
    gate.remember(True)
    _write_stop_row(api, None)  # no row is off
    assert api.portal.call(refresh) is False
    assert gate.active is False


def test_the_stop_gate_blocks_without_the_database_when_it_remembers_on() -> None:
    gate = stop_switch.StopGate()
    gate.remember(True)
    assert asyncio.run(gate.blocks(cast(AsyncSession, _NoDatabase()))) is True
    assert gate.active is True


def test_the_stop_gate_reads_the_database_when_it_remembers_off_and_does_not_remember_that_read(
    api: TestClient,
) -> None:
    sessions = _engine(api)._session
    gate = stop_switch.StopGate()

    async def blocks() -> bool:
        async with sessions() as session:
            return await gate.blocks(session)

    assert api.portal is not None
    _write_stop_row(api, True)
    assert api.portal.call(blocks) is True
    assert gate.active is False  # the read decides this start only; the memory stays as it was
    _write_stop_row(api, False)
    assert api.portal.call(blocks) is False
    _write_stop_row(api, None)
    assert api.portal.call(blocks) is False


def test_the_stop_gate_answers_from_memory_synchronously_and_reads_the_database_as_coroutines() -> (
    None
):
    gate = stop_switch.StopGate()
    assert inspect.iscoroutinefunction(stop_switch.StopGate.remember) is False
    gate.remember(True)
    assert gate.active is True  # taken at once, with nothing to await
    assert type(gate.active) is bool  # reading it is a plain value, not a coroutine
    assert inspect.iscoroutinefunction(stop_switch.StopGate.refresh) is True
    assert inspect.iscoroutinefunction(stop_switch.StopGate.blocks) is True


def test_the_engine_holds_one_stop_gate_and_the_admission_reads_the_same_one(
    api: TestClient,
) -> None:
    engine = _engine(api)
    gate = engine._stop_gate
    assert isinstance(gate, stop_switch.StopGate)
    assert gate.active is False
    assert engine._admission.stop_gate is gate
    gate.remember(True)
    try:
        assert gate.active is True
        assert (
            _refusal(engine._admission, "owner-test") == STOPPED
        )  # a change at the gate is seen by the decision
    finally:
        gate.remember(False)
    assert _refusal(engine._admission, "owner-test") is None


def test_remembering_the_stop_at_the_gate_refuses_a_start_and_clearing_it_lets_one_through(
    api: TestClient,
) -> None:
    engine = _engine(api)
    pipeline, task = slow_pipeline(api), make_task(api)
    engine._stop_gate.remember(True)
    assert engine._stop_gate.active is True
    refused = api.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]})
    assert refused.status_code == 409
    assert refused.json()["code"] == stop_switch.CODE
    assert refused.json()["detail"] == stop_switch.MESSAGE
    engine._stop_gate.remember(False)
    assert engine._stop_gate.active is False
    started = api.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]})
    assert started.status_code == 201, started.text
    assert api.post(f"/api/tasks/{task['id']}/run/stop").status_code == 200


def test_stop_active_returns_what_the_database_says_and_the_gate_remembers_it(
    api: TestClient,
) -> None:
    engine = _engine(api)
    assert api.portal is not None
    _write_stop_row(api, True)
    assert engine._stop_gate.active is False  # the row was written behind the engine's back
    assert api.portal.call(engine.stop_active) is True
    assert engine._stop_gate.active is True
    _write_stop_row(api, False)
    assert api.portal.call(engine.stop_active) is False
    assert engine._stop_gate.active is False


def test_set_stop_writes_the_database_and_the_gate_remembers_it(api: TestClient) -> None:
    engine = _engine(api)
    sessions = engine._session

    async def stored() -> bool:
        async with sessions() as session:
            return (await stop_switch.load(session))[0]

    assert api.portal is not None
    assert api.portal.call(engine.set_stop, True) == 0  # nothing ran, nothing was aborted
    assert engine._stop_gate.active is True
    assert api.portal.call(stored) is True
    assert api.portal.call(engine.set_stop, False) == 0
    assert engine._stop_gate.active is False
    assert api.portal.call(stored) is False


@pytest.mark.parametrize(("remembered", "read"), [(False, True), (True, False)])
def test_a_refresh_with_nothing_remembered_during_its_read_takes_what_it_read(
    monkeypatch: pytest.MonkeyPatch, remembered: bool, read: bool
) -> None:
    async def load(session: AsyncSession) -> tuple[bool, None]:
        return read, None

    monkeypatch.setattr(stop_switch, "load", load)
    gate = stop_switch.StopGate()
    gate.remember(remembered)
    assert asyncio.run(gate.refresh(cast(AsyncSession, _NoDatabase()))) is read
    assert gate.active is read


def test_a_refresh_does_not_overwrite_what_was_remembered_while_it_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def scenario() -> tuple[bool, bool]:
        reading, release = asyncio.Event(), asyncio.Event()

        async def held_load(session: AsyncSession) -> tuple[bool, None]:
            reading.set()
            await release.wait()
            return True, None  # what the row said when the read began: on

        monkeypatch.setattr(stop_switch, "load", held_load)
        gate = stop_switch.StopGate()
        gate.remember(True)
        refresh = asyncio.ensure_future(gate.refresh(cast(AsyncSession, _NoDatabase())))
        await reading.wait()
        gate.remember(False)  # switched off and committed while the read was on its way
        release.set()
        returned = await refresh
        return returned, gate.active

    returned, active = asyncio.run(scenario())
    assert active is False
    assert returned is False
