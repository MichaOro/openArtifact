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
from openartifact.engine import admission, quota, runner, slots, stop_switch
from openartifact.engine import queue as run_queue
from openartifact.engine.history import utcnow
from openartifact.engine.runner import RunEngine
from openartifact.exceptions import ArtifactError
from openartifact.models import NodeKind
from openartifact.models.settings import AppSetting
from tests import test_weighted_quota as weighted_tests
from tests.helpers import build_pipeline, make_task, slow_pipeline, wait_for_run
from tests.test_weighted_quota import (  # the fixture whose timers wait for the test's permits
    HEAVY,
    LIGHT,
    PLAIN,
    Gates,
    gates,  # noqa: F401
)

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


# ── RunSlots: the places, the jobs and the user's limit ──────────────

_SLOT_NAMES = ("_jobs", "_starting", "_parked", "_parallel_limit", "_stopping", "_max_runs")


def _fake_job() -> asyncio.Task[None]:
    """What a running job is to the count: one entry (never run, never awaited)."""
    return cast("asyncio.Task[None]", object())


def _fake_parked() -> asyncio.Future[None]:
    return cast("asyncio.Future[None]", object())


def test_the_run_slots_alone_start_empty_without_a_limit_of_the_user() -> None:
    owner = slots.RunSlots(3)
    assert owner.max_runs == 3
    assert owner.parallel_limit is None
    assert owner.starting == set()
    assert owner.jobs == {}
    assert owner.parked == {}
    assert owner.stopping == set()
    assert owner.has_room() is True


def test_has_room_counts_starts_and_jobs_under_the_operators_cap() -> None:
    owner = slots.RunSlots(3)
    owner.starting.add("s1")
    owner.jobs["j1"] = _fake_job()
    assert owner.has_room() is True  # 2 < 3
    owner.jobs["j2"] = _fake_job()
    assert owner.has_room() is False  # 3 == 3: full
    del owner.jobs["j2"]
    owner.starting.add("s2")
    assert owner.has_room() is False  # a start on its way takes a place like a job
    owner.starting.discard("s2")
    assert owner.has_room() is True


def test_has_room_counts_under_the_users_limit_alone() -> None:
    owner = slots.RunSlots(100)
    owner.parallel_limit = 2
    owner.jobs["j1"] = _fake_job()
    assert owner.has_room() is True  # 1 < 2
    owner.starting.add("s1")
    assert owner.has_room() is False  # 2 == 2: the user's limit is reached far below the cap
    owner.parallel_limit = None
    assert owner.has_room() is True  # no limit of the user: only the cap counts


def test_has_room_takes_the_lower_of_the_cap_and_the_users_limit() -> None:
    owner = slots.RunSlots(2)
    owner.parallel_limit = 5
    owner.jobs["j1"] = _fake_job()
    owner.jobs["j2"] = _fake_job()
    assert owner.has_room() is False  # 2 == cap 2, the limit 5 does not help
    owner.max_runs = 5
    owner.parallel_limit = 1
    assert owner.has_room() is False  # 2 > limit 1
    owner.parallel_limit = 3
    assert owner.has_room() is True  # 2 < 3 and 2 < 5


def test_a_parked_job_keeps_its_job_but_is_not_counted() -> None:
    owner = slots.RunSlots(2)
    owner.jobs["j1"] = _fake_job()
    owner.jobs["j2"] = _fake_job()
    assert owner.has_room() is False  # 2 == 2
    owner.parked["e2"] = _fake_parked()
    assert owner.has_room() is True  # 2 + 0 - 1 == 1 < 2
    assert "j2" in owner.jobs  # the job stays
    owner.starting.add("s1")
    assert owner.has_room() is False  # 1 + 2 - 1 == 2
    owner.parallel_limit = 3
    owner.max_runs = 3
    assert owner.has_room() is True  # 2 < 3


def test_busy_is_a_start_on_its_way_or_a_job() -> None:
    owner = slots.RunSlots(8)
    owner.starting.add("starting")
    owner.jobs["running"] = _fake_job()
    owner.parked["running-execution"] = _fake_parked()
    owner.stopping.add("stopping")
    assert owner.busy("starting") is True
    assert owner.busy("running") is True
    assert owner.busy("idle") is False
    assert (
        owner.busy("running-execution") is False
    )  # the parked futures are by execution, not by card
    assert owner.busy("stopping") is False  # a card being stopped is busy only while it has its job


def test_release_own_removes_the_job_only_from_inside_that_job() -> None:
    owner = slots.RunSlots(8)

    async def scenario() -> None:
        registered = asyncio.Event()
        go = asyncio.Event()

        async def own() -> None:
            me = asyncio.current_task()
            assert me is not None
            owner.jobs["card"] = cast("asyncio.Task[None]", me)
            registered.set()
            await go.wait()
            owner.release_own("card")

        async def foreign() -> None:
            owner.release_own("card")

        job = asyncio.create_task(own())
        await registered.wait()
        await asyncio.create_task(foreign())  # another task: the entry stays
        assert owner.jobs["card"] is job
        owner.release_own("card")  # the test's own task is not the job either
        assert owner.jobs["card"] is job
        go.set()
        await job
        assert "card" not in owner.jobs  # the job itself let go of its entry
        before = dict(owner.jobs)
        owner.release_own("nobody")  # an unknown card: nothing happens
        assert owner.jobs == before

    asyncio.run(scenario())


def test_the_run_slots_decide_synchronously() -> None:
    assert inspect.iscoroutinefunction(slots.RunSlots.__init__) is False
    assert inspect.iscoroutinefunction(slots.RunSlots.has_room) is False
    assert inspect.iscoroutinefunction(slots.RunSlots.busy) is False
    assert inspect.iscoroutinefunction(slots.RunSlots.release_own) is False
    methods = sorted(
        name
        for name, member in vars(slots.RunSlots).items()
        if inspect.isfunction(member) and not name.startswith("__")
    )
    assert methods == [
        "busy",
        "has_room",
        "release_own",
    ]  # no other method that could hide an await


def test_the_run_slots_module_imports_only_the_standard_library() -> None:
    tree = ast.parse(Path(inspect.getfile(slots)).read_text(encoding="utf-8"))
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "a relative import reaches into the application"
            modules.append(node.module or "")
    assert modules  # the walk found the imports
    assert [name for name in modules if name.split(".")[0] not in sys.stdlib_module_names] == []


def test_the_engine_reads_its_old_slot_names_as_the_owners_own_objects(api: TestClient) -> None:
    engine = _engine(api)
    owner = engine._slots
    assert isinstance(owner, slots.RunSlots)
    assert owner.max_runs == api.app.state.settings.max_concurrent_runs  # type: ignore[attr-defined]
    assert engine._jobs is owner.jobs
    assert engine._starting is owner.starting
    assert engine._parked is owner.parked
    owner.starting.add("owner-test")
    assert "owner-test" in engine._starting  # a change at the owner is seen through the old name
    owner.starting.discard("owner-test")
    owner.parked["owner-execution"] = _fake_parked()
    assert "owner-execution" in engine._parked
    del owner.parked["owner-execution"]
    for name in _SLOT_NAMES:
        assert name not in vars(engine)  # no instance attribute shadows the owner


def test_a_job_put_in_through_the_old_name_changes_the_room(api: TestClient) -> None:
    engine = _engine(api)
    owner = engine._slots
    owner.parallel_limit = 2
    assert engine._has_room() is True
    engine._jobs["one"] = _fake_job()
    engine._jobs["two"] = _fake_job()
    try:
        assert owner.jobs["two"] is engine._jobs["two"]
        assert owner.has_room() is False  # 2 == the user's limit
        assert engine._has_room() is False
        assert engine._must_wait() is True
        del engine._jobs["two"]
        assert owner.has_room() is True
        assert engine._has_room() is True
    finally:
        engine._jobs.pop("one", None)
        engine._jobs.pop("two", None)


def test_assigning_the_old_limit_name_stores_it_without_a_wake_up(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _engine(api)
    owner = engine._slots
    woken: list[int | None] = []
    monkeypatch.setattr(engine, "wake_soon", lambda: woken.append(owner.parallel_limit))
    engine._parallel_limit = 2
    assert owner.parallel_limit == 2
    assert engine._parallel_limit == 2
    assert woken == []  # the old name only stores
    engine._parallel_limit = None
    assert owner.parallel_limit is None
    assert woken == []
    engine.set_parallel_limit(3)
    assert owner.parallel_limit == 3
    assert woken == [3]  # stored first, then one wake-up that already sees it


def test_refresh_parallel_limit_reads_the_operators_setting_into_the_owner(api: TestClient) -> None:
    engine = _engine(api)
    owner = engine._slots
    saved = api.put("/api/settings/personal", json={"max_parallel_executions": 2})
    assert saved.status_code == 200, saved.text
    assert owner.parallel_limit == 2  # saving the settings tells the engine
    owner.parallel_limit = None  # forget it: only the database still has it
    assert api.portal is not None
    assert api.portal.call(engine.refresh_parallel_limit) == 2
    assert owner.parallel_limit == 2


def _module_tree() -> ast.Module:
    return ast.parse(Path(inspect.getfile(runner)).read_text(encoding="utf-8"))


def _class_named(tree: ast.Module, name: str) -> ast.ClassDef:
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == name:
            return node
    raise AssertionError(f"{name} is not in runner.py")


def test_the_run_engine_holds_the_slots_only_through_their_owner() -> None:
    tree = _module_tree()
    cls = _class_named(tree, "RunEngine")
    hooks = _class_named(tree, "_GuardHooks")
    init = next(
        node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "__init__"
    )
    assigned = [
        target.attr
        for node in ast.walk(init)
        if isinstance(node, ast.Assign | ast.AnnAssign)
        for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        if isinstance(target, ast.Attribute)
        and target.attr in _SLOT_NAMES
        and isinstance(target.value, ast.Name)
        and target.value.id == "self"
    ]
    assert assigned == []
    getters = {name: _forwarding_property_nodes(cls, name) for name in _SLOT_NAMES}
    assert {name: len(found) for name, found in getters.items()} == {
        "_jobs": 1,
        "_starting": 1,
        "_parked": 1,
        "_parallel_limit": 2,  # the getter and the setter: tests assign the limit
        "_stopping": 0,
        "_max_runs": 0,
    }
    inside = {id(node) for found in getters.values() for f in found for node in ast.walk(f)}
    for scope in (cls, hooks):
        touched = [
            (node.attr, node.lineno)
            for node in ast.walk(scope)
            if isinstance(node, ast.Attribute)
            and node.attr in _SLOT_NAMES
            and id(node) not in inside
            and (
                (isinstance(node.value, ast.Name) and node.value.id == "self")
                or (
                    isinstance(node.value, ast.Attribute)
                    and node.value.attr == "_engine"
                    and isinstance(node.value.value, ast.Name)
                    and node.value.value.id == "self"
                )
            )
        ]
        assert touched == [], scope.name
    for name in ("_jobs", "_starting", "_parked"):
        prop = inspect.getattr_static(RunEngine, name)
        assert isinstance(prop, property), name
        assert prop.fget is not None and prop.fset is None, name
    limit = inspect.getattr_static(RunEngine, "_parallel_limit")
    assert isinstance(limit, property)
    assert limit.fget is not None and limit.fset is not None
    assert not hasattr(RunEngine, "_stopping")
    assert not hasattr(RunEngine, "_max_runs")


def test_a_job_is_registered_before_its_first_step(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The job is put into the registry in the same step that creates it: when its first statement opens a session, it is there."""
    engine = _engine(api)
    pipeline, task = build_pipeline(api, stages=1), make_task(api)
    real_session, real_publish = engine._session, engine._publish
    opened: list[tuple[asyncio.Task[Any] | None, asyncio.Task[None] | None]] = []
    publishers: list[asyncio.Task[Any] | None] = []

    def watching_session() -> Any:
        opened.append((asyncio.current_task(), engine._slots.jobs.get(task["id"])))
        return real_session()

    async def watching_publish(task_id: str) -> None:
        publishers.append(asyncio.current_task())
        await real_publish(task_id)

    monkeypatch.setattr(engine, "_session", watching_session)
    monkeypatch.setattr(engine, "_publish", watching_publish)
    started = api.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]})
    assert started.status_code == 201, started.text
    wait_for_run(api, task, "done")
    jobs = {publisher for publisher in publishers if publisher is not None}
    assert len(jobs) == 1  # the run's own events go out from its job
    job = jobs.pop()
    first = next(registered for current, registered in opened if current is job)
    assert first is job  # its first step already finds itself in the registry
    assert task["id"] not in engine._slots.jobs  # and a finished run is gone from it


# ── QueueMirror: the copies of the queue in memory ───────────────────

_QUEUE_NAMES = ("_queued", "_queuing", "_waiting")


def test_anyone_waits_looks_at_the_queued_and_the_waiting_cards_only() -> None:
    mirror = run_queue.QueueMirror()
    assert mirror.queued == {} and mirror.queuing == set() and mirror.waiting == {}
    assert mirror.anyone_waits() is False
    mirror.queuing.add("being-queued")
    assert (
        mirror.anyone_waits() is False
    )  # a start that is being written into the queue is not counted
    mirror.queuing.discard("being-queued")
    mirror.queued["queued"] = "e-queued"
    assert mirror.anyone_waits() is True
    del mirror.queued["queued"]
    mirror.waiting["waiting"] = "e-waiting"
    assert mirror.anyone_waits() is True
    del mirror.waiting["waiting"]
    assert mirror.anyone_waits() is False


def test_is_waiting_and_is_queued_name_the_container_a_card_is_in() -> None:
    mirror = run_queue.QueueMirror()
    mirror.queued["queued"] = "e1"
    mirror.queuing.add("being-queued")
    mirror.waiting["waiting"] = "e2"
    assert [mirror.is_waiting(card) for card in ("queued", "being-queued", "waiting", "none")] == [
        False,
        False,
        True,
        False,
    ]
    assert [mirror.is_queued(card) for card in ("queued", "being-queued", "waiting", "none")] == [
        True,
        True,
        False,
        False,
    ]


def test_reconcile_takes_the_database_and_keeps_what_was_added_after_the_note() -> None:
    mirror = run_queue.QueueMirror()
    mirror.queued.update({"gone": "e-gone", "moved": "e-moved", "kept": "e-old"})
    mirror.waiting.update({"gone-waiting": "e-gw"})
    mirror.queuing.add("being-queued")
    before = mirror.keys()
    mirror.queued["late"] = "e-late"  # added while the database was read
    mirror.waiting["late-waiting"] = "e-late-waiting"
    found = {
        "kept": ("e-new", "queued"),  # found again, with another execution
        "moved": ("e-moved", "waiting"),  # the database has it waiting now
        "fresh": ("e-fresh", "queued"),  # in the database only
    }
    mirror.reconcile(before, found)
    assert mirror.queued == {"kept": "e-new", "late": "e-late", "fresh": "e-fresh"}
    assert mirror.waiting == {"late-waiting": "e-late-waiting", "moved": "e-moved"}
    assert mirror.queuing == {"being-queued"}  # never touched


def test_the_note_of_the_mirror_is_a_snapshot() -> None:
    mirror = run_queue.QueueMirror()
    mirror.queued["a"] = "e-a"
    mirror.waiting["w"] = "e-w"
    before = mirror.keys()
    mirror.queued["b"] = "e-b"
    del mirror.queued["a"]
    mirror.waiting.clear()
    assert [set(keys) for keys in before] == [{"a"}, {"w"}]  # not a view of the containers


def test_the_queue_mirror_is_synchronous() -> None:
    assert inspect.iscoroutinefunction(run_queue.QueueMirror.__init__) is False
    assert inspect.iscoroutinefunction(run_queue.QueueMirror.anyone_waits) is False
    assert inspect.iscoroutinefunction(run_queue.QueueMirror.is_waiting) is False
    assert inspect.iscoroutinefunction(run_queue.QueueMirror.is_queued) is False
    assert inspect.iscoroutinefunction(run_queue.QueueMirror.keys) is False
    assert inspect.iscoroutinefunction(run_queue.QueueMirror.reconcile) is False
    methods = sorted(
        name
        for name, member in vars(run_queue.QueueMirror).items()
        if inspect.isfunction(member) and not name.startswith("__")
    )
    assert methods == ["anyone_waits", "is_queued", "is_waiting", "keys", "reconcile"]


def test_the_queue_mirror_opens_no_session_and_awaits_nothing() -> None:
    tree = ast.parse(Path(inspect.getfile(run_queue)).read_text(encoding="utf-8"))
    mirror = next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "QueueMirror"
    )
    found = [
        type(node).__name__
        for node in ast.walk(mirror)
        if isinstance(
            node, ast.Await | ast.AsyncFunctionDef | ast.AsyncWith | ast.AsyncFor | ast.Yield
        )
    ]
    assert found == []
    names = {node.id for node in ast.walk(mirror) if isinstance(node, ast.Name)}
    assert "session" not in names and "AsyncSession" not in names


def test_the_engine_reads_its_old_queue_names_as_the_mirrors_own_objects(api: TestClient) -> None:
    engine = _engine(api)
    mirror = engine._queue_mirror
    assert isinstance(mirror, run_queue.QueueMirror)
    assert engine._queued is mirror.queued
    assert engine._waiting is mirror.waiting
    mirror.queued["owner-test"] = "e1"
    assert (
        engine._queued["owner-test"] == "e1"
    )  # a change at the owner is seen through the old name
    del mirror.queued["owner-test"]
    for name in _QUEUE_NAMES:
        assert name not in vars(engine)  # no instance attribute shadows the owner


@pytest.mark.parametrize("container", ["queued", "waiting"])
def test_a_card_in_the_mirror_makes_a_new_start_wait(api: TestClient, container: str) -> None:
    engine = _engine(api)
    mirror = engine._queue_mirror
    assert engine._has_room() is True
    assert engine._must_wait() is False
    getattr(mirror, container)["owner-test"] = "e1"
    try:
        assert engine._has_room() is True  # the places are free
        assert engine._must_wait() is True  # but somebody waits already
    finally:
        getattr(mirror, container).pop("owner-test", None)
    assert engine._must_wait() is False
    mirror.queuing.add("owner-test")
    try:
        assert engine._must_wait() is False  # a start being queued does not make others wait
    finally:
        mirror.queuing.discard("owner-test")


def test_check_can_start_refuses_a_card_the_mirror_holds(api: TestClient) -> None:
    engine = _engine(api)
    mirror = engine._queue_mirror
    engine.check_can_start("owner-test")  # in no container: no answer
    answers: list[tuple[int, str, str | None]] = []

    def refusal() -> tuple[int, str, str | None]:
        with pytest.raises(ArtifactError) as refused:
            engine.check_can_start("owner-test")
        return refused.value.status, refused.value.message, refused.value.code

    mirror.waiting["owner-test"] = "e1"
    try:
        answers.append(refusal())
    finally:
        mirror.waiting.clear()
    mirror.queued["owner-test"] = "e1"
    try:
        answers.append(refusal())
    finally:
        mirror.queued.clear()
    mirror.queuing.add("owner-test")
    try:
        answers.append(refusal())
    finally:
        mirror.queuing.clear()
    assert answers == [
        (409, "The artifact is already being processed", None),
        (409, "The artifact is already queued", runner.QUEUED_CODE),
        (409, "The artifact is already queued", runner.QUEUED_CODE),
    ]
    engine.check_can_start("owner-test")


def test_the_run_engine_holds_the_queue_only_through_its_mirror() -> None:
    tree = _module_tree()
    cls = _class_named(tree, "RunEngine")
    init = next(
        node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "__init__"
    )
    assigned = [
        target.attr
        for node in ast.walk(init)
        if isinstance(node, ast.Assign | ast.AnnAssign)
        for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
        if isinstance(target, ast.Attribute)
        and target.attr in _QUEUE_NAMES
        and isinstance(target.value, ast.Name)
        and target.value.id == "self"
    ]
    assert assigned == []
    getters = {name: _forwarding_property_nodes(cls, name) for name in _QUEUE_NAMES}
    assert {name: len(found) for name, found in getters.items()} == {
        "_queued": 1,  # the getter only: no test assigns it
        "_waiting": 1,
        "_queuing": 0,  # no test uses it
    }
    inside = {id(node) for found in getters.values() for f in found for node in ast.walk(f)}
    classes = [node for node in tree.body if isinstance(node, ast.ClassDef)]
    assert "_GuardHooks" in {
        scope.name for scope in classes
    }  # the walk sees the helper classes too
    for scope in classes:
        touched = [
            (node.attr, node.lineno)
            for node in ast.walk(scope)
            if isinstance(node, ast.Attribute)
            and node.attr in _QUEUE_NAMES
            and id(node) not in inside
            and (
                (isinstance(node.value, ast.Name) and node.value.id == "self")
                or (
                    isinstance(node.value, ast.Attribute)
                    and node.value.attr == "_engine"
                    and isinstance(node.value.value, ast.Name)
                    and node.value.value.id == "self"
                )
            )
        ]
        assert touched == [], scope.name
    for name in ("_queued", "_waiting"):
        prop = inspect.getattr_static(RunEngine, name)
        assert isinstance(prop, property), name
        assert prop.fget is not None and prop.fset is None, name
    assert not hasattr(RunEngine, "_queuing")


class _ReadingSession:
    """A session of the engine whose reads run ``meanwhile`` after the database answered, before the caller sees the answer."""

    def __init__(self, inner: AsyncSession, meanwhile: Any) -> None:
        self._inner = inner
        self._meanwhile = meanwhile

    async def __aenter__(self) -> Any:
        session = await self._inner.__aenter__()
        execute = session.execute

        async def reading(*args: Any, **kwargs: Any) -> Any:
            result = await execute(*args, **kwargs)
            self._meanwhile()
            return result

        session.execute = reading  # type: ignore[method-assign]
        return session

    async def __aexit__(self, *exc: Any) -> Any:
        return await self._inner.__aexit__(*exc)


def test_a_card_queued_while_the_queue_is_read_stays_and_a_card_gone_from_the_database_goes(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _engine(api)
    mirror = engine._queue_mirror
    real_session = engine._session
    reads: list[dict[str, str]] = []
    mine: list[asyncio.Task[Any] | None] = []

    def meanwhile() -> None:
        if asyncio.current_task() not in mine:
            return  # a read of another task of the application
        reads.append(dict(mirror.queued))
        mirror.queued["late"] = (
            "e-late"  # a start committed its queue row while the read was in flight
        )

    monkeypatch.setattr(engine, "_session", lambda: _ReadingSession(real_session(), meanwhile))

    async def sync() -> None:
        mine.append(asyncio.current_task())
        async with engine._wake_lock:  # no wake-up of the application runs its own read meanwhile
            mirror.queued["gone"] = "e-gone"
            mirror.waiting["gone-waiting"] = "e-gone-waiting"
            mirror.queuing.add("being-queued")
            await engine._sync_queued()

    assert api.portal is not None
    try:
        api.portal.call(sync)
        assert reads == [{"gone": "e-gone"}]  # the hook ran once, inside the read
        assert mirror.queued == {"late": "e-late"}  # noted before: gone; added meanwhile: stays
        assert mirror.waiting == {}
        assert mirror.queuing == {"being-queued"}
    finally:
        mirror.queued.clear()
        mirror.waiting.clear()
        mirror.queuing.clear()


# ── Admission: the decisions that read the four owners together ──────

_LEAF_NAMES = ("_stop_gate", "_quota_gate", "_slots", "_queue_mirror")
#: The methods of ``RunEngine`` that reach the four owners only through the admission.
_ADMITTING = (
    "check_can_start",
    "_has_room",
    "_must_wait",
    "_standing",
    "_admit_start",
    "_admit",
    "_wait_for_room",
)
BUSY = (409, "The artifact is already being processed", None)
QUEUED = (409, "The artifact is already queued", "queued")
STOPPED = (409, stop_switch.MESSAGE, stop_switch.CODE)


def _admission(max_runs: int = 2) -> admission.Admission:
    """An admission over four fresh owners, without an engine."""
    return admission.Admission(
        stop_switch.StopGate(), quota.QuotaGate(), slots.RunSlots(max_runs), run_queue.QueueMirror()
    )


def _refusal(owner: admission.Admission, task_id: str) -> tuple[int, str, str | None] | None:
    """What ``check_can_start`` answers for the card: ``None`` when it lets it through."""
    try:
        owner.check_can_start(task_id)
    except ArtifactError as refused:
        return refused.status, refused.message, refused.code
    return None


def test_the_admission_alone_refuses_a_start_for_each_of_the_four_reasons() -> None:
    answers = []
    stopped = _admission()
    stopped.stop_gate.remember(True)
    answers.append(_refusal(stopped, "c"))
    starting = _admission()
    starting.slots.starting.add("c")
    answers.append(_refusal(starting, "c"))
    running = _admission()
    running.slots.jobs["c"] = _fake_job()
    answers.append(_refusal(running, "c"))
    waiting = _admission()
    waiting.queue_mirror.waiting["c"] = "e1"
    answers.append(_refusal(waiting, "c"))
    queued = _admission()
    queued.queue_mirror.queued["c"] = "e1"
    answers.append(_refusal(queued, "c"))
    queuing = _admission()
    queuing.queue_mirror.queuing.add("c")
    answers.append(_refusal(queuing, "c"))
    assert answers == [STOPPED, BUSY, BUSY, BUSY, QUEUED, QUEUED]
    assert _refusal(_admission(), "c") is None  # nothing holds the card
    assert _refusal(running, "other") is None  # only the card itself is refused


def test_the_admission_checks_stop_before_busy_before_waiting_before_queued() -> None:
    owner = _admission()
    owner.stop_gate.remember(True)
    owner.slots.jobs["c"] = _fake_job()
    owner.queue_mirror.waiting["c"] = "e1"
    owner.queue_mirror.queued["c"] = "e2"
    answers = [_refusal(owner, "c")]
    owner.stop_gate.remember(False)
    answers.append(_refusal(owner, "c"))
    del owner.slots.jobs["c"]
    answers.append(
        _refusal(owner, "c")
    )  # both waiting and queued: it is being processed, not queued
    del owner.queue_mirror.waiting["c"]
    answers.append(_refusal(owner, "c"))
    assert answers == [STOPPED, BUSY, BUSY, QUEUED]
    assert admission.QUEUED_CODE == "queued"


def test_the_admission_lets_a_start_go_only_with_a_free_place_and_nobody_waiting() -> None:
    owner = _admission(max_runs=1)
    assert (owner.has_room(), owner.must_wait()) == (True, False)
    owner.queue_mirror.queued["q"] = "e1"
    assert (owner.has_room(), owner.must_wait()) == (True, True)
    owner.queue_mirror.queued.clear()
    owner.queue_mirror.waiting["w"] = "e2"
    assert (owner.has_room(), owner.must_wait()) == (True, True)
    owner.queue_mirror.waiting.clear()
    owner.queue_mirror.queuing.add("being-queued")
    assert (owner.has_room(), owner.must_wait()) == (True, False)  # a start being queued: not
    owner.slots.jobs["r"] = _fake_job()
    assert (owner.has_room(), owner.must_wait()) == (False, True)  # no free place


def test_the_standing_of_the_admission_is_what_the_quota_gate_holds() -> None:
    owner = _admission()
    owner.quota_gate.configure(_quota_settings(2.0, claude=0.75))
    assert owner.quota_gate.reserve("a", "act-a", quota.CLAUDE_CODE, Decimal("0.75")) is True
    assert owner.standing() == run_queue.Standing(
        Decimal("2.0"), Decimal("0.75"), owner.quota_gate.weights
    )
    assert owner.standing().weights is owner.quota_gate.weights


def _first_action(*runtimes: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """A frozen pipeline whose stage starts at an action running one agent per runtime: the snapshot, the stage (the entry) and the action."""
    snapshot, action = _agent_snapshot(*runtimes)
    stage = {"id": "s1", "kind": NodeKind.STAGE}
    snapshot["nodes"] = [stage, action]
    return snapshot, stage, action


def test_the_first_place_of_a_start_is_needed_only_for_an_agent_with_a_weight() -> None:
    owner = _admission()
    snapshot, stage, _ = _first_action(quota.CLAUDE_CODE)
    assert owner.first_place("c", snapshot, stage, "act") is None  # the quota is off
    owner.quota_gate.configure(_quota_settings(1.0, claude=0.75))
    trigger = {"id": "t1", "kind": NodeKind.ACTION}
    assert owner.first_place("c", snapshot, trigger, "act") is None  # the entry is not a stage
    assert owner.first_place("c", snapshot, stage, None) is None  # no first action
    assert owner.first_place("c", snapshot, stage, "missing") is None  # not in the snapshot
    plain, plain_stage, _ = _first_action()
    assert owner.first_place("c", plain, plain_stage, "act") is None  # an action without an agent
    owner.quota_gate.configure(_quota_settings(1.0, claude=0))
    assert owner.first_place("c", snapshot, stage, "act") is None  # a weight of 0
    assert owner.quota_gate.used() == Decimal(0)  # none of these took a place
    assert owner.quota_gate.has("c") is False


def test_the_first_place_of_a_start_is_taken_when_it_fits_and_named_when_not() -> None:
    owner = _admission()
    owner.quota_gate.configure(_quota_settings(1.0, claude=0.75))
    snapshot, stage, _ = _first_action(quota.CLAUDE_CODE)
    assert owner.first_place("c", snapshot, stage, "act") is None
    assert owner.quota_gate.holds("c", "act") is True
    assert owner.quota_gate.used() == Decimal("0.75")
    assert owner.first_place("d", snapshot, stage, "act") == quota.CLAUDE_CODE  # 1.5 > 1
    assert owner.quota_gate.has("d") is False
    assert owner.quota_gate.used() == Decimal("0.75")  # a start that does not fit takes nothing


def test_an_action_needs_no_place_without_a_counted_agent_with_a_weight() -> None:
    owner = _admission()
    snapshot, action = _agent_snapshot(quota.CLAUDE_CODE)
    plain, plain_action = _agent_snapshot()
    none = admission.Place.NONE
    assert owner.place_for("c", "act", snapshot, action, counted=True) == (none, None)  # quota off
    owner.quota_gate.configure(_quota_settings(1.0, claude=0.75))
    assert owner.place_for("c", "act", snapshot, action, counted=False) == (
        none,
        None,
    )  # a dry run or a run without an execution
    assert owner.place_for("c", "act", plain, plain_action, counted=True) == (none, None)
    assert owner.quota_gate.used() == Decimal(0)
    owner.quota_gate.configure(_quota_settings(1.0, claude=0))
    assert owner.place_for("c", "act", snapshot, action, counted=True) == (
        none,
        quota.CLAUDE_CODE,
    )  # a weight of 0
    assert owner.quota_gate.used() == Decimal(0)
    owner.quota_gate.configure(_quota_settings(1.0, claude=0.75))
    assert owner.quota_gate.reserve("c", "act", quota.CLAUDE_CODE, Decimal("0.75")) is True
    owner.queue_mirror.waiting["w"] = "e-w"  # even with someone waiting
    assert owner.place_for("c", "act", snapshot, action, counted=True) == (
        none,
        quota.CLAUDE_CODE,
    )  # the run holds the place for this action already
    assert owner.quota_gate.used() == Decimal("0.75")  # held once, not twice


def test_an_action_takes_its_place_when_it_fits_and_nobody_waits() -> None:
    owner = _admission()
    owner.quota_gate.configure(_quota_settings(1.0, claude=0.75))
    snapshot, action = _agent_snapshot(quota.CLAUDE_CODE)
    owner.queue_mirror.queued["q"] = "e-q"  # a queued start does not hold back a run under way
    assert owner.place_for("c", "act", snapshot, action, counted=True) == (
        admission.Place.TAKEN,
        quota.CLAUDE_CODE,
    )
    assert owner.quota_gate.holds("c", "act") is True
    assert owner.place_for("d", "act", snapshot, action, counted=True) == (
        admission.Place.WAIT,
        quota.CLAUDE_CODE,
    )  # the quota is full: 1.5 > 1
    assert owner.quota_gate.has("d") is False
    assert owner.quota_gate.used() == Decimal("0.75")


def test_an_action_waits_behind_a_waiting_run_without_touching_the_ledger() -> None:
    owner = _admission()
    owner.quota_gate.configure(_quota_settings(1.0, internal=0.25))
    snapshot, action = _agent_snapshot(quota.INTERNAL)
    owner.queue_mirror.waiting["w"] = "e-w"
    assert owner.quota_gate.ledger.fits(Decimal("0.25"), Decimal("1.0"))  # there would be room
    assert owner.place_for("c", "act", snapshot, action, counted=True) == (
        admission.Place.WAIT,
        quota.INTERNAL,
    )
    assert owner.quota_gate.has("c") is False  # the reservation was not even tried
    assert owner.quota_gate.used() == Decimal(0)


def test_entering_and_leaving_the_wait_writes_the_waiting_run_and_its_parked_job() -> None:
    owner = _admission()
    owner.enter_wait("top", "e-top", None)
    assert owner.queue_mirror.waiting == {"top": "e-top"}
    assert owner.slots.parked == {}  # a run at the top of its pipeline parks nothing
    parked = _fake_parked()
    owner.enter_wait("inner", "e-inner", parked)
    assert owner.queue_mirror.waiting == {"top": "e-top", "inner": "e-inner"}
    assert owner.slots.parked == {"e-inner": parked}
    assert owner.slots.parked["e-inner"] is parked
    owner.leave_wait("inner", "e-inner")
    assert owner.queue_mirror.waiting == {"top": "e-top"}
    assert owner.slots.parked == {}
    owner.leave_wait("top", "e-top")  # only the waiting entry was there
    assert owner.queue_mirror.waiting == {}
    owner.slots.parked["e-only"] = parked
    owner.leave_wait("gone", "e-only")  # only the parked job was there
    assert owner.slots.parked == {}
    owner.slots.parked["e-done"] = parked
    owner.queue_mirror.waiting["done"] = "e-done"
    owner.unpark("e-done")
    owner.unpark("e-done")  # once is enough, twice does no harm
    assert owner.slots.parked == {}
    assert owner.queue_mirror.waiting == {"done": "e-done"}  # the waiting entry is the wake-up's


def test_the_admission_decides_synchronously() -> None:
    assert inspect.iscoroutinefunction(admission.Admission.__init__) is False
    assert inspect.iscoroutinefunction(admission.Admission.check_can_start) is False
    assert inspect.iscoroutinefunction(admission.Admission.has_room) is False
    assert inspect.iscoroutinefunction(admission.Admission.must_wait) is False
    assert inspect.iscoroutinefunction(admission.Admission.standing) is False
    assert inspect.iscoroutinefunction(admission.Admission.first_place) is False
    assert inspect.iscoroutinefunction(admission.Admission.place_for) is False
    assert inspect.iscoroutinefunction(admission.Admission.enter_wait) is False
    assert inspect.iscoroutinefunction(admission.Admission.leave_wait) is False
    assert inspect.iscoroutinefunction(admission.Admission.unpark) is False
    methods = sorted(
        name
        for name, member in vars(admission.Admission).items()
        if inspect.isfunction(member) and not name.startswith("__")
    )
    assert methods == [
        "check_can_start",
        "enter_wait",
        "first_place",
        "has_room",
        "leave_wait",
        "must_wait",
        "place_for",
        "standing",
        "unpark",
    ]  # no other method that could hide an await


def test_the_engine_admission_holds_the_engines_own_four_owners(api: TestClient) -> None:
    engine = _engine(api)
    owner = engine._admission
    assert isinstance(owner, admission.Admission)
    assert owner.stop_gate is engine._stop_gate
    assert owner.quota_gate is engine._quota_gate
    assert owner.slots is engine._slots
    assert owner.queue_mirror is engine._queue_mirror
    assert "_admission" in vars(engine)


def test_the_engine_answers_what_its_admission_answers_after_a_leaf_changed(
    api: TestClient,
) -> None:
    engine = _engine(api)
    owner = engine._admission

    def answers() -> tuple[object, ...]:
        refused: list[tuple[int, str, str | None] | None] = []
        for decide in (engine.check_can_start, owner.check_can_start):
            try:
                decide("owner-test")
                refused.append(None)
            except ArtifactError as error:
                refused.append((error.status, error.message, error.code))
        return (
            (engine._has_room(), owner.has_room()),
            (engine._must_wait(), owner.must_wait()),
            (engine._standing(), owner.standing()),
            tuple(refused),
        )

    standing = owner.standing()
    seen = [answers()]
    engine._queue_mirror.queued["owner-test"] = "e1"
    seen.append(answers())
    engine._queue_mirror.queued.clear()
    engine._slots.parallel_limit = 0
    seen.append(answers())
    engine._slots.parallel_limit = None
    engine._stop_gate.remember(True)
    try:
        seen.append(answers())
    finally:
        engine._stop_gate.remember(False)
    assert seen == [
        ((True, True), (False, False), (standing, standing), (None, None)),
        ((True, True), (True, True), (standing, standing), (QUEUED, QUEUED)),
        ((False, False), (True, True), (standing, standing), (None, None)),
        ((True, True), (False, False), (standing, standing), (STOPPED, STOPPED)),
    ]


def test_the_run_engine_reaches_the_four_owners_only_through_its_admission_where_it_decides() -> (
    None
):
    cls = _class_named(_module_tree(), "RunEngine")
    methods = {
        node.name: node
        for node in cls.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name in _ADMITTING
    }
    assert sorted(methods) == sorted(_ADMITTING)
    touched = {
        name: [
            (node.attr, node.lineno)
            for leaf in _LEAF_NAMES
            for node in _self_attribute_nodes(method, leaf)
        ]
        for name, method in methods.items()
    }
    assert touched == {name: [] for name in _ADMITTING}
    asks = {
        name: bool(_self_attribute_nodes(method, "_admission")) for name, method in methods.items()
    }
    assert asks == {name: True for name in _ADMITTING}
    init = next(
        node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "__init__"
    )
    built = [
        node.value
        for node in ast.walk(init)
        if isinstance(node, ast.Assign)
        and [ast.unparse(target) for target in node.targets] == ["self._admission"]
    ]
    assert len(built) == 1 and isinstance(built[0], ast.Call)
    assert ast.unparse(built[0].func) == "admission.Admission"
    assert [ast.unparse(arg) for arg in built[0].args] == [
        "self._stop_gate",
        "self._quota_gate",
        "self._slots",
        "self._queue_mirror",
    ]
    assert built[0].keywords == []
    assert runner.QUEUED_CODE == "queued"
    assert runner.QUEUED_CODE == admission.QUEUED_CODE


_LEAF_MODULES = ("queue", "quota", "slots", "stop_switch")


def _imports(module: object) -> list[str]:
    """The modules a module imports, in full (``from openartifact.engine import quota`` is ``openartifact.engine.quota``)."""
    tree = ast.parse(Path(inspect.getfile(cast(Any, module))).read_text(encoding="utf-8"))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "a relative import"
            if node.module == "openartifact.engine":
                found.extend(f"openartifact.engine.{alias.name}" for alias in node.names)
            else:
                found.append(node.module or "")
    return found


def test_the_admission_module_awaits_nothing_and_imports_only_the_owners_it_holds() -> None:
    tree = ast.parse(Path(inspect.getfile(admission)).read_text(encoding="utf-8"))
    found = [
        type(node).__name__
        for node in ast.walk(tree)
        if isinstance(
            node, ast.Await | ast.AsyncFunctionDef | ast.AsyncWith | ast.AsyncFor | ast.Yield
        )
    ]
    assert found == []
    allowed = {f"openartifact.engine.{name}" for name in _LEAF_MODULES} | {
        "openartifact.exceptions",
        "openartifact.models",
    }
    imported = _imports(admission)
    assert "openartifact.engine.quota" in imported  # the walk found the imports
    outside = [
        name
        for name in imported
        if name not in allowed and name.split(".")[0] not in sys.stdlib_module_names
    ]
    assert outside == []
    for leaf in (run_queue, quota, slots, stop_switch):
        assert [name for name in _imports(leaf) if "admission" in name] == [], leaf.__name__


def test_a_run_moving_on_waits_behind_a_waiting_run_although_the_quota_has_room(
    api: TestClient,
    gates: Gates,  # noqa: F811 (the fixture of the weighted quota tests, imported above)
) -> None:
    """The quota is 1: a holder holds 0.75, a run waits for 0.75 more; a run that moves on to an action of 0.25 would fit and still waits behind
    it, without taking a place. When the holder ends, both go on in their order."""
    weighted_tests._quota(api, 1.0, claude=0.75, internal=0.25)
    holder, waiter, mover = make_task(api), make_task(api), make_task(api)
    tasks = (holder, waiter, mover)
    try:
        assert weighted_tests._go(api, holder, weighted_tests._flow(api, HEAVY)).status_code == 201
        flow = weighted_tests._flow(api, PLAIN, HEAVY)
        assert weighted_tests._go(api, waiter, flow).status_code == 201
        flow = weighted_tests._flow(api, PLAIN, LIGHT)
        assert weighted_tests._go(api, mover, flow).status_code == 201
        gates.release(waiter)
        weighted_tests._until(api, waiter, "waiting")
        gates.release(mover)
        waits = weighted_tests._until(api, mover, "waiting")
        assert waits["note"].startswith("Waiting: position 2")
        assert weighted_tests._used(api) == "0.75"  # only the holder's place: the mover took none
        gates.release(holder)
        weighted_tests._until(api, waiter, "running")
        weighted_tests._until(api, mover, "running")
        assert weighted_tests._used(api) == "1"  # 0.75 + 0.25, in their order
        gates.release(waiter)
        gates.release(mover)
        for task in tasks:
            weighted_tests._until(api, task, "done")
        assert weighted_tests._used(api) == "0"
    finally:
        for task in tasks:
            weighted_tests._stop(api, task)
