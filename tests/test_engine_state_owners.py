"""Who owns which state of the run engine: each state that mirrors the database has one owner, and ``RunEngine`` reaches
it only through that owner. The engine keeps the old private name as a property for the tests that read or set it."""

from __future__ import annotations

import ast
import asyncio
import inspect
import sys
from collections.abc import Generator
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import quota, runner, stop_switch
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


# ── QuotaGate: the weighted quota, its weights and what the running actions hold ──


def _quota_settings(
    total: object, claude: object = None, opencode: object = None, internal: object = None
) -> dict[str, object]:
    """The personal settings of the quota under their real names (``None``: the field is empty)."""
    return {
        quota.SETTING_QUOTA: total,
        quota.SETTING_WEIGHT[quota.CLAUDE_CODE]: claude,
        quota.SETTING_WEIGHT[quota.OPENCODE]: opencode,
        quota.SETTING_WEIGHT[quota.INTERNAL]: internal,
    }


def _agent_snapshot(*runtimes: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """A frozen snapshot whose action runs one agent per runtime, and that action."""
    agents = [
        {"kind": "agent", "id": f"n{i}", "agent": {"id": f"a{i}", "runtime": runtime}}
        for i, runtime in enumerate(runtimes)
    ]
    snapshot = {"definitions": {"d1": {"nodes": [{"kind": "timer", "id": "t"}, *agents]}}}
    return snapshot, {"id": "act", "kind": "action", "definition_id": "d1"}


def test_the_quota_gate_alone_starts_off_with_the_default_weights_and_holds_nothing() -> None:
    gate = quota.QuotaGate()
    assert gate.total is None
    assert gate.on() is False
    assert gate.weights == {
        quota.CLAUDE_CODE: Decimal("1.0"),
        quota.OPENCODE: Decimal("0.9"),
        quota.INTERNAL: Decimal("0.2"),
    }
    assert (
        gate.weights is not quota.DEFAULT_WEIGHTS
    )  # its own copy: a change of the mirror never reaches the defaults
    assert isinstance(gate.ledger, quota.Ledger)
    assert gate.used() == Decimal(0)
    assert gate.has("card") is False


def test_configure_takes_the_quota_and_the_weights_of_the_personal_settings() -> None:
    gate = quota.QuotaGate()
    gate.configure(_quota_settings(2.0, claude=0.75, opencode=0.5, internal=0.25))
    assert gate.on() is True
    assert gate.total == Decimal("2.0")
    assert gate.weights == {
        quota.CLAUDE_CODE: Decimal("0.75"),
        quota.OPENCODE: Decimal("0.5"),
        quota.INTERNAL: Decimal("0.25"),
    }
    gate.configure(
        _quota_settings(None)
    )  # an empty field: off, and the weights fall back to the defaults
    assert gate.on() is False
    assert gate.total is None
    assert gate.weights == quota.DEFAULT_WEIGHTS
    gate.configure(_quota_settings(0))  # 0 is no quota either
    assert gate.on() is False
    assert gate.total is None


def test_the_quota_gate_reserves_with_its_own_quota_and_gives_back_once() -> None:
    gate = quota.QuotaGate()
    gate.configure(_quota_settings(1.5))
    assert gate.reserve("a", "act-a", quota.CLAUDE_CODE, Decimal("1.0")) is True
    assert gate.used() == Decimal("1.0")
    assert gate.reserve("b", "act-b", quota.OPENCODE, Decimal("0.9")) is False  # 1.9 > 1.5
    assert gate.used() == Decimal("1.0")  # a refusal changes nothing
    assert gate.has("b") is False
    assert (
        gate.reserve("b", "act-b", quota.INTERNAL, Decimal("0.5")) is True
    )  # exactly at the quota fits
    assert gate.used() == Decimal("1.5")
    assert gate.holds("a", "act-a") is True
    assert gate.holds("a", "act-b") is False
    assert gate.has("a") is True
    assert gate.release("a") is True
    assert gate.release("a") is False  # given back once only
    assert gate.has("a") is False
    assert gate.used() == Decimal("0.5")
    gate.configure(_quota_settings(0.75))  # a lower quota is used by the next reservation at once
    assert gate.reserve("c", "act-c", quota.INTERNAL, Decimal("0.5")) is False
    assert gate.used() == Decimal("0.5")
    gate.clear()
    assert gate.used() == Decimal(0)
    assert gate.has("b") is False
    gate.configure(_quota_settings(None))  # off: everything fits
    assert gate.reserve("d", "act-d", quota.CLAUDE_CODE, Decimal("5")) is True
    assert gate.used() == Decimal("5")


def test_the_quota_gate_picks_the_heaviest_kind_under_its_configured_weights() -> None:
    gate = quota.QuotaGate()
    snapshot, action = _agent_snapshot(quota.INTERNAL, quota.OPENCODE)
    assert gate.kind_of(snapshot, action) == quota.OPENCODE  # 0.9 over 0.2 by default
    gate.configure(_quota_settings(2.0, opencode=0.5, internal=1.5))
    assert gate.kind_of(snapshot, action) == quota.INTERNAL
    plain, plain_action = _agent_snapshot()
    assert gate.kind_of(plain, plain_action) is None  # an action without an agent has no kind


def test_the_quota_gate_decides_synchronously() -> None:
    assert inspect.iscoroutinefunction(quota.QuotaGate.configure) is False
    assert inspect.iscoroutinefunction(quota.QuotaGate.on) is False
    assert inspect.iscoroutinefunction(quota.QuotaGate.kind_of) is False
    assert inspect.iscoroutinefunction(quota.QuotaGate.reserve) is False
    assert inspect.iscoroutinefunction(quota.QuotaGate.release) is False
    assert inspect.iscoroutinefunction(quota.QuotaGate.has) is False
    assert inspect.iscoroutinefunction(quota.QuotaGate.holds) is False
    assert inspect.iscoroutinefunction(quota.QuotaGate.used) is False
    assert inspect.iscoroutinefunction(quota.QuotaGate.clear) is False


def test_the_engine_reads_its_old_ledger_name_through_the_gate(api: TestClient) -> None:
    engine = _engine(api)
    gate = engine._quota_gate
    assert isinstance(gate, quota.QuotaGate)
    assert engine._ledger is gate.ledger  # the gate's own ledger, not a copy
    assert gate.reserve("owner-test", "act", quota.CLAUDE_CODE, Decimal("1.0")) is True
    assert engine._ledger.used() == Decimal(
        "1.0"
    )  # a reservation at the gate is seen through the old name
    assert engine._ledger.release("owner-test") is True
    assert gate.used() == Decimal(0)  # a release through the old name is seen at the gate
    assert "_ledger" not in vars(engine)
    assert "_quota" not in vars(engine)
    assert "_weights" not in vars(engine)


def test_set_quota_arrives_at_the_gate_before_the_wake_up(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _engine(api)
    gate = engine._quota_gate
    seen: list[tuple[Decimal | None, dict[str, Decimal]]] = []
    monkeypatch.setattr(engine, "wake_soon", lambda: seen.append((gate.total, dict(gate.weights))))
    assert api.portal is not None
    api.portal.call(
        engine.set_quota, _quota_settings(2.0, claude=0.75, opencode=0.5, internal=0.25)
    )
    assert seen == [
        (
            Decimal("2.0"),
            {
                quota.CLAUDE_CODE: Decimal("0.75"),
                quota.OPENCODE: Decimal("0.5"),
                quota.INTERNAL: Decimal("0.25"),
            },
        )
    ]  # one wake-up, and it already sees the new numbers
    assert gate.on() is True


def test_the_run_engine_holds_the_quota_only_through_its_gate() -> None:
    cls = _runner_class()
    init = next(
        node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "__init__"
    )
    assigned = [
        target.attr
        for node in ast.walk(init)
        if isinstance(node, ast.Assign | ast.AnnAssign)
        for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        if isinstance(target, ast.Attribute)
        and target.attr in {"_ledger", "_quota", "_weights"}
        and isinstance(target.value, ast.Name)
        and target.value.id == "self"
    ]
    assert assigned == []
    assert [node.lineno for node in _self_attribute_nodes(cls, "_quota")] == []
    assert [node.lineno for node in _self_attribute_nodes(cls, "_weights")] == []
    forwarding = _forwarding_property_nodes(cls, "_ledger")
    assert len(forwarding) == 1  # the getter only: no test assigns the ledger
    inside = {id(node) for function in forwarding for node in ast.walk(function)}
    outside = [
        node.lineno for node in _self_attribute_nodes(cls, "_ledger") if id(node) not in inside
    ]
    assert outside == []
    prop = inspect.getattr_static(RunEngine, "_ledger")
    assert isinstance(prop, property)
    assert prop.fget is not None and prop.fset is None


def test_the_quota_module_imports_only_the_standard_library() -> None:
    tree = ast.parse(Path(inspect.getfile(quota)).read_text(encoding="utf-8"))
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "a relative import reaches into the application"
            modules.append(node.module or "")
    assert modules  # the walk found the imports
    assert [name for name in modules if name.split(".")[0] not in sys.stdlib_module_names] == []


def test_refresh_quota_reads_the_operators_settings_into_the_gate(api: TestClient) -> None:
    engine = _engine(api)
    gate = engine._quota_gate
    saved = api.put(
        "/api/settings/personal",
        json={
            quota.SETTING_QUOTA: 2.5,
            quota.SETTING_WEIGHT[quota.CLAUDE_CODE]: 0.75,
            quota.SETTING_WEIGHT[quota.OPENCODE]: 0.5,
            quota.SETTING_WEIGHT[quota.INTERNAL]: 0.25,
        },
    )
    assert saved.status_code == 200, saved.text
    gate.configure({})  # forget them: only the database still has them
    assert gate.total is None
    assert gate.weights == quota.DEFAULT_WEIGHTS
    assert api.portal is not None
    api.portal.call(engine.refresh_quota)
    assert gate.total == Decimal("2.5")
    assert gate.weights == {
        quota.CLAUDE_CODE: Decimal("0.75"),
        quota.OPENCODE: Decimal("0.5"),
        quota.INTERNAL: Decimal("0.25"),
    }
