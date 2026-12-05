"""Who owns which state of the run engine: each state that mirrors the database has one owner, and ``RunEngine`` reaches
it only through that owner. The engine keeps the old private name as a property for the tests that read or set it."""

from __future__ import annotations

import ast
import asyncio
import inspect
from collections.abc import Generator
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import runner, stop_switch
from openartifact.engine.history import utcnow
from openartifact.engine.runner import RunEngine
from openartifact.models.settings import AppSetting
from tests.helpers import make_task, slow_pipeline

TOKEN = "owner-token-" + "x" * 30
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json, text/event-stream"}


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


def _engine(client: TestClient) -> RunEngine:
    return client.app.state.engine  # type: ignore[attr-defined,no-any-return]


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


def _runner_class() -> ast.ClassDef:
    tree = ast.parse(Path(inspect.getfile(runner)).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "RunEngine":
            return node
    raise AssertionError("RunEngine is not in runner.py")


def _self_attribute_nodes(tree: ast.AST, name: str) -> list[ast.Attribute]:
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and node.attr == name
        and isinstance(node.value, ast.Name)
        and node.value.id == "self"
    ]


def _forwarding_property_nodes(cls: ast.ClassDef, name: str) -> list[ast.FunctionDef]:
    """The getter and the setter of the property ``name`` in the class body."""
    found: list[ast.FunctionDef] = []
    for node in cls.body:
        if not isinstance(node, ast.FunctionDef) or node.name != name:
            continue
        for decorator in node.decorator_list:
            if (isinstance(decorator, ast.Name) and decorator.id == "property") or (
                isinstance(decorator, ast.Attribute)
                and decorator.attr == "setter"
                and isinstance(decorator.value, ast.Name)
                and decorator.value.id == name
            ):
                found.append(node)
    return found


# ── StopGate: the emergency stop as this process last saw it ─────────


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


def test_the_engine_reads_and_sets_its_old_stop_name_through_the_gate(api: TestClient) -> None:
    engine = _engine(api)
    gate = engine._stop_gate
    assert isinstance(gate, stop_switch.StopGate)
    assert engine._stopped is False
    gate.remember(True)
    assert engine._stopped is True  # a change at the gate is seen through the old name
    engine._stopped = False
    assert gate.active is False  # an assignment to the old name arrives at the gate
    assert "_stopped" not in vars(engine)  # no instance attribute shadows the gate


def test_setting_the_old_stop_name_refuses_a_start_and_clearing_it_lets_one_through(
    api: TestClient,
) -> None:
    engine = _engine(api)
    pipeline, task = slow_pipeline(api), make_task(api)
    engine._stopped = True
    assert engine._stop_gate.active is True
    refused = api.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]})
    assert refused.status_code == 409
    assert refused.json()["code"] == stop_switch.CODE
    assert refused.json()["detail"] == stop_switch.MESSAGE
    engine._stopped = False
    assert engine._stop_gate.active is False
    started = api.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]})
    assert started.status_code == 201, started.text
    assert api.post(f"/api/tasks/{task['id']}/run/stop").status_code == 200


def test_the_run_engine_holds_the_stop_only_through_its_gate() -> None:
    cls = _runner_class()
    init = next(
        node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "__init__"
    )
    assigned = [
        target
        for node in ast.walk(init)
        if isinstance(node, ast.Assign | ast.AnnAssign)
        for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        if isinstance(target, ast.Attribute)
        and target.attr == "_stopped"
        and isinstance(target.value, ast.Name)
        and target.value.id == "self"
    ]
    assert assigned == []
    forwarding = _forwarding_property_nodes(cls, "_stopped")
    assert len(forwarding) == 2  # the getter and the setter
    inside = {id(node) for function in forwarding for node in ast.walk(function)}
    outside = [
        node.lineno for node in _self_attribute_nodes(cls, "_stopped") if id(node) not in inside
    ]
    assert outside == []
    prop = inspect.getattr_static(RunEngine, "_stopped")
    assert isinstance(prop, property)
    assert prop.fget is not None and prop.fset is not None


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
