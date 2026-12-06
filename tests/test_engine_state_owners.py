"""Who owns which state of the run engine: each state that mirrors the database has one owner, and ``RunEngine`` reaches
it only through that owner. The engine has no second name for the state: the tests reach it through the owner as well."""

from __future__ import annotations

import ast
import asyncio
import enum
import gc
import inspect
import sys
import warnings
from collections.abc import Callable, Coroutine, Generator
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import admission, end_actions, quota, runner, slots, stop_switch, waker
from openartifact.engine import queue as run_queue
from openartifact.engine.history import utcnow
from openartifact.engine.runner import RunEngine
from openartifact.exceptions import ArtifactError
from openartifact.models import NodeKind, RunStatus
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


def _asynchronous_methods(owner: type) -> list[str]:
    """The functions defined in the class of an owner that are coroutine functions (an owner decides synchronously: there are none)."""
    return sorted(
        name
        for name, member in vars(owner).items()
        if inspect.isfunction(member) and inspect.iscoroutinefunction(member)
    )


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
    assert inspect.iscoroutinefunction(quota.QuotaGate.weight_for) is False


def test_the_engine_holds_its_ledger_in_the_gate(api: TestClient) -> None:
    engine = _engine(api)
    gate = engine._quota_gate
    assert isinstance(gate, quota.QuotaGate)
    assert engine._admission.quota_gate is gate
    assert gate.reserve("owner-test", "act", quota.CLAUDE_CODE, Decimal("1.0")) is True
    assert gate.ledger.used() == Decimal("1.0")  # a reservation at the gate is in the gate's ledger
    assert gate.ledger.release("owner-test") is True
    assert gate.used() == Decimal(0)  # a release at the ledger is seen at the gate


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
    assert (
        _asynchronous_methods(slots.RunSlots) == []
    )  # no method, new ones included, that could hide an await
    for name in (
        "begin_start",
        "begin_stop",
        "end_start",
        "has_job",
        "register_job",
        "parked_future",
        "any_starting",
        "job_ids",
        "anything_runs",
        "jobs_snapshot",
        "forget_job",
        "set_parallel_limit",
    ):
        assert inspect.iscoroutinefunction(getattr(slots.RunSlots, name)) is False, name


def test_the_marks_of_a_stop_are_synchronous() -> None:
    assert inspect.iscoroutinefunction(slots.RunSlots.being_stopped) is False
    assert inspect.iscoroutinefunction(slots.RunSlots.end_stop) is False


def test_a_card_being_stopped_is_marked_until_its_stop_ends_and_takes_no_place() -> None:
    owner = slots.RunSlots(1)
    owner.stopping.add("c")
    assert (owner.being_stopped("c"), owner.being_stopped("other")) == (True, False)
    assert owner.busy("c") is False and owner.has_room() is True  # the mark is not a place
    assert owner.end_stop("c") is False  # no wake-up stopped at it
    assert owner.being_stopped("c") is False and owner.stopping == set()


def test_the_end_of_a_stop_says_whether_a_wake_up_stopped_at_the_card() -> None:
    owner = slots.RunSlots(1)
    owner.stopping.update({"c", "d"})
    owner.held_back.update({"c", "d"})
    assert owner.end_stop("c") is True
    assert (owner.stopping, owner.held_back) == ({"d"}, {"d"})  # the other card keeps its marks
    assert owner.end_stop("c") is False  # once only


def test_only_a_job_the_stop_took_leaves_its_end_action_to_the_stop() -> None:
    assert inspect.iscoroutinefunction(slots.RunSlots.take_job) is False
    assert inspect.iscoroutinefunction(slots.RunSlots.took_job) is False
    owner = slots.RunSlots(2)
    job = _fake_job()
    owner.jobs["c"] = job
    owner.stopping.add("c")
    assert owner.took_job("c") is False  # being stopped is not having its job taken
    assert owner.take_job("c") is job
    assert "c" not in owner.jobs and owner.took_job("c") is True
    assert (
        owner.take_job("idle") is None and owner.took_job("idle") is False
    )  # no job: nothing taken
    owner.end_stop("c")
    assert owner.took_job("c") is False and owner.taken == set()


def test_a_stop_that_took_a_parked_job_does_not_free_a_place_before_the_parked_entry_goes() -> None:
    """The entry of a parked run goes in the finally of its own job, after the stop cancelled it. Until then the job is taken out of the
    registry while the entry still stands: the count must not take one running job for that."""
    owner = _admission(max_runs=3)
    owner.slots.set_parallel_limit(1)
    owner.slots.jobs["running"] = _fake_job()
    owner.slots.jobs["inner"] = _fake_job()
    owner.enter_wait("inner", "e-inner", _fake_parked())
    assert owner.has_room() is False  # 2 jobs - 1 parked == 1 == the user's limit
    assert owner.slots.take_job("inner") is not None
    assert (
        owner.has_room() is False
    )  # one job runs: the taken job's entry must not count in its place
    owner.unpark("e-inner")  # the cancelled job's finally
    assert owner.has_room() is False  # 1 job, nothing parked
    owner.slots.end_stop("inner")
    assert owner.has_room() is False
    owner.slots.jobs.pop("running")
    assert owner.has_room() is True


def test_the_admission_refuses_a_start_of_a_card_being_stopped_as_already_being_processed() -> None:
    owner = _admission()
    owner.slots.stopping.add("c")
    assert _refusal(owner, "c") == BUSY
    assert _refusal(owner, "other") is None
    owner.stop_gate.remember(True)
    assert _refusal(owner, "c") == STOPPED  # the emergency stop is still asked first
    owner.stop_gate.remember(False)
    owner.slots.end_stop("c")
    assert _refusal(owner, "c") is None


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


def test_the_engine_holds_the_slots_through_its_owner_and_the_admission_reads_the_same_ones(
    api: TestClient,
) -> None:
    engine = _engine(api)
    owner = engine._slots
    assert isinstance(owner, slots.RunSlots)
    assert owner.max_runs == api.app.state.settings.max_concurrent_runs  # type: ignore[attr-defined]
    assert engine._admission.slots is owner
    assert engine._slots.jobs is engine._admission.slots.jobs
    assert engine._slots.starting is engine._admission.slots.starting
    assert engine._slots.parked is engine._admission.slots.parked
    owner.starting.add("owner-test")
    assert (
        "owner-test" in engine._admission.slots.starting
    )  # a change at the owner is seen by the decisions
    owner.starting.discard("owner-test")
    owner.parked["owner-execution"] = _fake_parked()
    assert "owner-execution" in engine._admission.slots.parked
    del owner.parked["owner-execution"]


def test_a_job_put_in_the_slots_changes_the_room(api: TestClient) -> None:
    engine = _engine(api)
    owner = engine._slots
    owner.parallel_limit = 2
    assert engine._admission.has_room() is True
    engine._slots.jobs["one"] = _fake_job()
    engine._slots.jobs["two"] = _fake_job()
    try:
        assert owner.jobs["two"] is engine._admission.slots.jobs["two"]
        assert owner.has_room() is False  # 2 == the user's limit
        assert engine._admission.has_room() is False
        assert engine._must_wait() is True
        del engine._slots.jobs["two"]
        assert owner.has_room() is True
        assert engine._admission.has_room() is True
    finally:
        engine._slots.jobs.pop("one", None)
        engine._slots.jobs.pop("two", None)


def test_setting_the_limit_at_the_slots_stores_it_without_a_wake_up(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _engine(api)
    owner = engine._slots
    woken: list[int | None] = []
    monkeypatch.setattr(engine, "wake_soon", lambda: woken.append(owner.parallel_limit))
    owner.set_parallel_limit(2)
    assert owner.parallel_limit == 2
    assert woken == []  # the owner only stores
    owner.set_parallel_limit(None)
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
    assert (
        _asynchronous_methods(run_queue.QueueMirror) == []
    )  # no method, new ones included, that could hide an await
    for name in (
        "begin_queuing",
        "end_queuing",
        "note_queued",
        "drop_queued",
        "drop_waiting",
        "drop_all_queued",
    ):
        assert inspect.iscoroutinefunction(getattr(run_queue.QueueMirror, name)) is False, name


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


def test_the_engine_holds_the_queue_copies_in_its_mirror_and_the_admission_reads_the_same_ones(
    api: TestClient,
) -> None:
    engine = _engine(api)
    mirror = engine._queue_mirror
    assert isinstance(mirror, run_queue.QueueMirror)
    assert engine._admission.queue_mirror is mirror
    assert engine._queue_mirror.queued is engine._admission.queue_mirror.queued
    assert engine._queue_mirror.waiting is engine._admission.queue_mirror.waiting
    mirror.queued["owner-test"] = "e1"
    assert (
        engine._admission.queue_mirror.queued["owner-test"] == "e1"
    )  # a change at the owner is seen by the decisions
    del mirror.queued["owner-test"]


@pytest.mark.parametrize("container", ["queued", "waiting"])
def test_a_card_in_the_mirror_makes_a_new_start_wait(api: TestClient, container: str) -> None:
    engine = _engine(api)
    mirror = engine._queue_mirror
    assert engine._admission.has_room() is True
    assert engine._must_wait() is False
    getattr(mirror, container)["owner-test"] = "e1"
    try:
        assert engine._admission.has_room() is True  # the places are free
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
        async with engine._waker.lock:  # no wake-up of the application runs its own read meanwhile
            mirror.queued["gone"] = "e-gone"
            mirror.waiting["gone-waiting"] = "e-gone-waiting"
            mirror.queuing.add("being-queued")
            await engine._waker.sync_queued()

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
    assert (
        _asynchronous_methods(admission.Admission) == []
    )  # no method, new ones included, that could hide an await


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
            owner.has_room(),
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
        (True, (False, False), (standing, standing), (None, None)),
        (True, (True, True), (standing, standing), (QUEUED, QUEUED)),
        (False, (True, True), (standing, standing), (None, None)),
        (True, (False, False), (standing, standing), (STOPPED, STOPPED)),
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


# ── Waker: one wake-up at a time works on the queue ──────────────────


class _QuietWakes:
    """The quiet wake-up a waker is given: counts its calls; each wake-up says when it began and waits for ``release``."""

    def __init__(self) -> None:
        self.calls = 0
        self.began: asyncio.Event | None = None
        self.release: asyncio.Event | None = None
        self.ended = False
        #: Called when a wake-up is cancelled, before it ends.
        self.on_cancel: Callable[[], None] | None = None

    def __call__(self) -> Coroutine[Any, Any, None]:
        self.calls += 1
        return self._wake()

    def events(self) -> tuple[asyncio.Event, asyncio.Event]:
        """The two events, made inside the running loop of the test."""
        self.began, self.release = asyncio.Event(), asyncio.Event()
        return self.began, self.release

    async def _wake(self) -> None:
        assert self.began is not None and self.release is not None
        self.began.set()
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            if self.on_cancel is not None:
                self.on_cancel()
            raise
        self.ended = True


def _no_engine(*args: Any) -> Any:
    raise AssertionError("the waker called back into the engine")


def _waker(quiet: _QuietWakes) -> waker.Waker:
    """A waker over an admission of four fresh owners, without an engine and without a database."""
    return waker.Waker(
        _admission(),
        open_session=_no_engine,
        publish_places=_no_engine,
        start_entry=_no_engine,
        wake_waiting=_no_engine,
        quiet_wake=quiet,
    )


def test_wake_soon_keeps_its_wake_up_while_it_runs_and_drops_it_when_it_is_done() -> None:
    quiet = _QuietWakes()
    owner = _waker(quiet)

    async def scenario() -> None:
        began, release = quiet.events()
        owner.wake_soon()
        assert quiet.calls == 1
        (task,) = owner.wakes
        await began.wait()
        assert owner.wakes == {task} and task.done() is False
        release.set()
        await task
        assert owner.wakes == set()
        assert quiet.ended is True

    asyncio.run(scenario())
    assert quiet.calls == 1


def test_wake_soon_while_closing_does_not_call_the_quiet_wake_up() -> None:
    quiet = _QuietWakes()
    owner = _waker(quiet)
    owner.state.closing = True

    async def scenario() -> None:
        owner.wake_soon()
        assert owner.wakes == set()

    asyncio.run(scenario())
    assert quiet.calls == 0


def test_wake_soon_without_a_running_loop_does_nothing_and_leaves_no_coroutine_behind() -> None:
    quiet = _QuietWakes()
    owner = _waker(quiet)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        owner.wake_soon()
        gc.collect()  # a coroutine made without a loop would warn here that it was never awaited
    assert quiet.calls == 0
    assert owner.wakes == set()
    assert [str(warning.message) for warning in caught] == []


def test_close_sets_closing_first_cancels_the_held_wake_up_and_waits_for_it() -> None:
    quiet = _QuietWakes()
    owner = _waker(quiet)
    quiet.on_cancel = (
        owner.wake_soon
    )  # a wake-up that is cancelled asks for another one: closing is set already

    async def scenario() -> None:
        began, _release = quiet.events()
        owner.wake_soon()
        (task,) = owner.wakes
        await began.wait()
        await owner.close()
        assert owner.state.closing is True
        assert task.cancelled() is True and quiet.ended is False
        assert owner.wakes == set()
        owner.wake_soon()
        assert owner.wakes == set()

    asyncio.run(scenario())
    assert quiet.calls == 1


def test_the_waker_asks_synchronously_and_works_on_the_queue_as_coroutines() -> None:
    assert inspect.iscoroutinefunction(waker.Waker.__init__) is False
    assert inspect.iscoroutinefunction(waker.Waker.wake_soon) is False
    assert inspect.iscoroutinefunction(waker.Waker.wake) is True
    assert inspect.iscoroutinefunction(waker.Waker.sync_queued) is True
    assert inspect.iscoroutinefunction(waker.Waker.close) is True
    methods = sorted(
        name
        for name, member in vars(waker.Waker).items()
        if inspect.isfunction(member) and not name.startswith("__")
    )
    assert methods == ["close", "sync_queued", "wake", "wake_soon"]
    assert inspect.iscoroutinefunction(RunEngine.wake_soon) is False
    assert inspect.iscoroutinefunction(RunEngine.wake) is True


def test_the_engine_holds_the_wake_ups_only_through_its_waker(api: TestClient) -> None:
    engine = _engine(api)
    owner = engine._waker
    assert isinstance(owner, waker.Waker)
    assert owner.admission is engine._admission
    assert isinstance(owner.lock, asyncio.Lock)


def test_after_shutdown_the_waker_is_closing_and_no_wake_up_is_scheduled(api: TestClient) -> None:
    engine = _engine(api)

    async def scenario() -> tuple[bool, set[asyncio.Task[Any]]]:
        await engine.shutdown()
        engine.wake_soon()
        return engine._state.closing, set(engine._waker.wakes)

    assert api.portal is not None
    assert api.portal.call(scenario) == (True, set())


class _CountingSession:
    """A session of the engine that awaits ``enter`` before it opens the real one (to count who opened it, or to hold it there)."""

    def __init__(self, inner: AsyncSession, enter: Callable[[], Coroutine[Any, Any, None]]) -> None:
        self._inner = inner
        self._enter = enter

    async def __aenter__(self) -> Any:
        await self._enter()
        return await self._inner.__aenter__()

    async def __aexit__(self, *exc: Any) -> Any:
        return await self._inner.__aexit__(*exc)


def test_wake_opens_its_sessions_through_the_session_put_on_the_engine_after_it_was_built(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _engine(api)
    real_session = engine._session
    entered: list[asyncio.Task[Any] | None] = []

    async def enter() -> None:
        entered.append(asyncio.current_task())

    monkeypatch.setattr(engine, "_session", lambda: _CountingSession(real_session(), enter))

    async def wake() -> tuple[int, int]:
        started = await engine.wake()
        return started, entered.count(asyncio.current_task())

    assert api.portal is not None
    # the empty queue: the read of the queue, the places and the head, each in its own session
    assert api.portal.call(wake) == (0, 3)


def test_wake_hands_a_queued_start_to_the_start_put_on_the_engine_after_it_was_built(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _engine(api)
    pipeline = slow_pipeline(api)
    task = make_task(api)
    engine._slots.parallel_limit = 0  # no place, in memory only: the start is queued
    queued = api.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]})
    assert queued.status_code == 202, queued.text
    execution_id = engine._queue_mirror.queued[task["id"]]
    mine: list[asyncio.Task[Any] | None] = []
    handed: list[tuple[str, str | None, bool]] = []

    async def recorder(
        task_id: str, *args: Any, queued_execution_id: str | None = None, **kwargs: Any
    ) -> None:
        handed.append((task_id, queued_execution_id, asyncio.current_task() in mine))
        # the answer of a start during the emergency stop: the entry stays queued and the wake-up ends
        raise ArtifactError(409, stop_switch.MESSAGE, stop_switch.CODE)

    monkeypatch.setattr(engine, "_start", recorder)
    engine._slots.parallel_limit = None  # a place is free; nothing is woken

    async def wake() -> int:
        mine.append(asyncio.current_task())
        return await engine.wake()

    assert api.portal is not None
    try:
        assert api.portal.call(wake) == 0
        assert [seen for seen in handed if seen[2]] == [(task["id"], execution_id, True)]
        assert engine._queue_mirror.queued == {task["id"]: execution_id}
    finally:
        assert api.post(f"/api/tasks/{task['id']}/run/stop").status_code < 300


def test_a_second_wake_up_waits_for_the_first_before_it_reads_anything(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _engine(api)
    real_session = engine._session
    names: dict[asyncio.Task[Any], str] = {}
    entries = {"first": 0, "second": 0}
    events: dict[str, asyncio.Event] = {}

    async def enter() -> None:
        current = asyncio.current_task()
        name = names.get(current) if current is not None else None
        if name is None:
            return  # a session of another task of the application
        entries[name] += 1
        if name == "first" and entries["first"] == 1:
            events["held"].set()
            await events["release"].wait()

    monkeypatch.setattr(engine, "_session", lambda: _CountingSession(real_session(), enter))

    async def scenario() -> tuple[dict[str, int], bool, list[int], dict[str, int]]:
        for name in ("held", "release", "second began"):
            events[name] = asyncio.Event()

        async def first() -> int:
            names[cast(asyncio.Task[Any], asyncio.current_task())] = "first"
            return await engine.wake()

        async def second() -> int:
            names[cast(asyncio.Task[Any], asyncio.current_task())] = "second"
            events["second began"].set()
            return (
                await engine.wake()
            )  # runs on until it waits for the lock: nothing in between awaits

        one = asyncio.create_task(first())
        await events["held"].wait()  # the first holds the lock, inside its first session
        two = asyncio.create_task(second())
        await events["second began"].wait()
        seen = dict(entries)
        locked = engine._waker.lock.locked()
        events["release"].set()
        results = list(await asyncio.gather(one, two))
        return seen, locked, results, dict(entries)

    assert api.portal is not None
    assert api.portal.call(scenario) == (
        {"first": 1, "second": 0},
        True,
        [0, 0],
        {"first": 3, "second": 3},
    )


def _waker_class() -> ast.ClassDef:
    tree = ast.parse(Path(inspect.getfile(waker)).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "Waker":
            return node
    raise AssertionError("Waker is not in waker.py")


def test_the_run_engine_holds_the_wake_ups_only_through_its_waker() -> None:
    cls = _class_named(_module_tree(), "RunEngine")
    init = next(
        node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "__init__"
    )
    built = [
        node.value
        for node in ast.walk(init)
        if isinstance(node, ast.Assign)
        and [ast.unparse(target) for target in node.targets] == ["self._waker"]
    ]
    assert len(built) == 1 and isinstance(built[0], ast.Call)
    call = built[0]
    assert ast.unparse(call.func) == "waker.Waker"
    assert [ast.unparse(arg) for arg in call.args] == ["self._admission"]
    # every callback is a lambda that looks the engine's attribute up when it is called, never a bound method
    assert all(isinstance(keyword.value, ast.Lambda) for keyword in call.keywords)
    assert {keyword.arg: ast.unparse(keyword.value) for keyword in call.keywords} == {
        "open_session": "lambda: self._session()",
        "publish_places": "lambda: self._publish_places()",
        "start_entry": "lambda entry: self._start_entry(entry)",
        "wake_waiting": "lambda entry: self._wake_waiting(entry)",
        "quiet_wake": "lambda: self._wake_quietly()",
    }
    methods = {
        node.name: node
        for node in cls.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and node.name in ("wake_soon", "wake", "shutdown")
    }
    assert {
        name: bool(_self_attribute_nodes(node, "_waker")) for name, node in methods.items()
    } == {
        "wake_soon": True,
        "wake": True,
        "shutdown": True,
    }
    shutdown = methods["shutdown"]
    statements = [
        node
        for node in shutdown.body
        if not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))
    ]
    assert (
        ast.unparse(statements[0]) == "await self._waker.close()"
    )  # the wake-ups end before the jobs are cancelled


def test_the_waker_module_imports_neither_the_engine_nor_the_application() -> None:
    imported = _imports(waker)
    assert "openartifact.engine.admission" in imported  # the walk found the imports
    forbidden = [
        name
        for name in imported
        if name == "openartifact.engine.runner"
        or name.split(".")[:2]
        in (["openartifact", "api"], ["openartifact", "tasks"], ["openartifact", "web"])
    ]
    assert forbidden == []
    for module in (admission, run_queue, quota, slots, stop_switch):
        assert [name for name in _imports(module) if "waker" in name] == [], module.__name__


# ── the start path calls named operations of the owners ──────────────


def test_the_slots_mark_a_start_on_its_way_and_let_it_go_again() -> None:
    owner = slots.RunSlots(3)
    owner.begin_start("card")
    assert owner.starting == {"card"} and owner.busy("card") is True
    owner.begin_start("card")  # a second mark of the same card is the same mark
    assert owner.starting == {"card"}
    owner.end_start("card")
    assert owner.starting == set() and owner.busy("card") is False
    owner.end_start("card")  # a mark that is gone is not an error
    owner.end_start("never-marked")
    assert owner.starting == set()


def test_the_slots_register_a_job_the_engine_made_and_tell_whether_a_card_has_one() -> None:
    async def scenario() -> None:
        owner = slots.RunSlots(3)
        job_a = asyncio.create_task(asyncio.sleep(0))
        job_b = asyncio.create_task(asyncio.sleep(0))
        assert owner.has_job("card") is False
        owner.register_job("card", job_a)
        assert owner.has_job("card") is True and owner.jobs == {"card": job_a}
        assert owner.has_job("other") is False
        owner.register_job("card", job_b)  # an assignment: the new job replaces the old
        assert owner.jobs == {"card": job_b}
        assert owner.jobs["card"] is job_b
        await asyncio.gather(job_a, job_b)

    asyncio.run(scenario())


def test_the_slots_return_the_future_of_a_parked_run_or_none() -> None:
    async def scenario() -> None:
        owner = slots.RunSlots(3)
        assert owner.parked_future("e1") is None
        future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        owner.parked["e1"] = future
        assert owner.parked_future("e1") is future  # the very object, not a copy
        assert owner.parked_future("e2") is None
        del owner.parked["e1"]
        assert (
            owner.parked_future("e1") is None
        )  # a read only: what was read stays valid for its caller
        assert future.done() is False

    asyncio.run(scenario())


def test_the_slots_register_and_mark_on_the_container_the_tests_hold() -> None:
    async def scenario() -> None:
        owner = slots.RunSlots(3)
        jobs, starting = owner.jobs, owner.starting
        job = asyncio.create_task(asyncio.sleep(0))
        owner.begin_start("card")
        owner.register_job("card", job)
        assert jobs is owner.jobs and starting is owner.starting
        assert jobs == {"card": job} and starting == {"card"}
        await job

    asyncio.run(scenario())


def test_the_queue_mirror_marks_a_start_that_is_being_queued_until_its_row_is_committed() -> None:
    mirror = run_queue.QueueMirror()
    mirror.begin_queuing("card")
    assert mirror.queuing == {"card"} and mirror.is_queued("card") is True
    assert (
        mirror.anyone_waits() is False
    )  # a start being queued is not counted among those that wait
    mirror.end_queuing("card")
    assert mirror.queuing == set() and mirror.is_queued("card") is False
    mirror.end_queuing("card")  # a mark that is gone is not an error
    assert mirror.queuing == set()


def test_the_queue_mirror_notes_a_queued_card_and_drops_it_with_the_answer_whether_it_was_there() -> (
    None
):
    mirror = run_queue.QueueMirror()
    queued = mirror.queued
    mirror.note_queued("card", "e1")
    assert queued is mirror.queued and queued == {"card": "e1"}
    mirror.note_queued("card", "e2")  # a second note of the card is the newer execution
    assert mirror.queued == {"card": "e2"}
    mirror.note_queued("other", "e3")
    assert mirror.drop_queued("card") is True
    assert mirror.queued == {"other": "e3"}
    assert mirror.drop_queued("card") is False  # it was not there
    assert mirror.drop_queued("never") is False
    assert mirror.queued == {"other": "e3"}


def test_the_queue_mirror_drops_a_waiting_run_with_the_answer_whether_it_was_there() -> None:
    mirror = run_queue.QueueMirror()
    mirror.waiting.update({"card": "e1", "other": "e2"})
    mirror.queued["card"] = "e9"  # the other copy is not touched
    assert mirror.drop_waiting("card") is True
    assert mirror.waiting == {"other": "e2"} and mirror.queued == {"card": "e9"}
    assert mirror.drop_waiting("card") is False
    assert mirror.drop_waiting("never") is False
    assert mirror.waiting == {"other": "e2"}


def test_the_queue_mirror_answers_true_for_a_card_whose_noted_execution_is_an_empty_text() -> None:
    mirror = run_queue.QueueMirror()
    mirror.queued["card"] = ""
    mirror.waiting["card"] = ""
    assert (
        mirror.drop_queued("card") is True
    )  # whether the card was noted, not whether its value is
    assert mirror.drop_waiting("card") is True


def test_the_quota_gate_gives_the_weight_of_a_kind_and_zero_for_an_unknown_one() -> None:
    gate = quota.QuotaGate()
    assert gate.weight_for(quota.CLAUDE_CODE) == Decimal("1.0")
    assert gate.weight_for(quota.OPENCODE) == Decimal("0.9")
    assert gate.weight_for(quota.INTERNAL) == Decimal("0.2")
    assert gate.weight_for(None) == Decimal(0)  # a run whose kind is not known yet
    assert gate.weight_for("") == Decimal(0)
    assert gate.weight_for("no-such-kind") == Decimal(0)
    assert type(gate.weight_for(None)) is Decimal
    gate.configure(_quota_settings(2.0, opencode=0.5, internal=0))
    assert gate.weight_for(quota.OPENCODE) == Decimal("0.5")
    assert gate.weight_for(quota.INTERNAL) == Decimal(0)
    assert gate.reserve("card", "a", quota.OPENCODE, gate.weight_for(quota.OPENCODE)) is True
    assert (
        gate.weights is gate.weights
    )  # the weights are read, never copied or changed by the lookup


# ── the operations that make the admission one step ──────────────────


def test_park_keeps_the_future_and_the_card_of_a_parked_run_and_unpark_takes_both_away() -> None:
    owner = slots.RunSlots(3)
    first, second = _fake_parked(), _fake_parked()
    owner.park("e1", "c1", first)
    owner.park("e2", "c2", second)
    assert owner.parked == {"e1": first, "e2": second}
    assert owner.parked_cards == {"e1": "c1", "e2": "c2"}
    assert owner.parked_future("e1") is first
    owner.unpark("e1")
    assert owner.parked == {"e2": second} and owner.parked_cards == {"e2": "c2"}
    owner.unpark("e1")  # once is enough, twice does no harm
    owner.unpark("never-parked")
    assert owner.parked == {"e2": second} and owner.parked_cards == {"e2": "c2"}
    owner.unpark("e2")
    assert owner.parked == {} and owner.parked_cards == {}


def test_a_run_parked_by_the_owner_does_not_count_until_it_is_unparked() -> None:
    owner = slots.RunSlots(1)
    owner.register_job("c1", _fake_job())
    assert owner.has_room() is False
    owner.park("e1", "c1", _fake_parked())
    assert owner.has_room() is True
    owner.unpark("e1")
    assert owner.has_room() is False


def test_hold_back_notes_a_card_and_release_hold_says_whether_it_was_noted() -> None:
    owner = slots.RunSlots(1)
    assert owner.release_hold("c") is False
    owner.hold_back("c")
    owner.hold_back("c")  # noted once
    assert owner.held_back == {"c"}
    assert owner.release_hold("c") is True
    assert owner.held_back == set()
    assert owner.release_hold("c") is False


def test_the_end_of_a_stop_releases_the_hold_of_the_card_and_of_no_other() -> None:
    owner = slots.RunSlots(1)
    owner.hold_back("c")
    owner.hold_back("d")
    assert owner.end_stop("c") is True
    assert owner.held_back == {"d"}
    assert owner.end_stop("c") is False


def test_the_mirror_says_whether_a_run_waits_mid_pipeline_and_not_whether_a_start_waits() -> None:
    mirror = run_queue.QueueMirror()
    assert mirror.anyone_waits_mid_pipeline() is False
    mirror.note_queued("q", "e1")
    mirror.begin_queuing("b")
    assert (
        mirror.anyone_waits_mid_pipeline() is False
    )  # a queued start and a start being queued are no run that waits
    mirror.note_waiting("w", "e2")
    assert mirror.anyone_waits_mid_pipeline() is True
    mirror.drop_waiting("w")
    assert mirror.anyone_waits_mid_pipeline() is False


def test_note_waiting_notes_the_run_of_the_card_and_drop_waiting_takes_it_away() -> None:
    mirror = run_queue.QueueMirror()
    mirror.note_waiting("c", "e1")
    assert mirror.waiting == {"c": "e1"} and mirror.queued == {} and mirror.queuing == set()
    assert mirror.is_waiting("c") is True and mirror.anyone_waits() is True
    mirror.note_waiting("c", "e2")  # a later run of the card replaces the note
    assert mirror.waiting == {"c": "e2"}
    assert mirror.drop_waiting("c") is True
    assert mirror.waiting == {} and mirror.anyone_waits() is False
    assert mirror.drop_waiting("c") is False


def _refusal_text(error: ArtifactError | None) -> tuple[int, str, str | None] | None:
    return None if error is None else (error.status, error.message, error.code)


def _checked(owner: admission.Admission, task_id: str) -> tuple[int, str, str | None] | None:
    """What ``check_can_start`` raises for the card, as plain values."""
    try:
        owner.check_can_start(task_id)
    except ArtifactError as error:
        return _refusal_text(error)
    return None


def test_a_refusal_is_answered_with_the_error_it_always_was() -> None:
    assert _refusal_text(admission.refusal_error(admission.StartRefusal.STOPPED)) == STOPPED
    assert _refusal_text(admission.refusal_error(admission.StartRefusal.PROCESSING)) == BUSY
    assert _refusal_text(admission.refusal_error(admission.StartRefusal.QUEUED)) == QUEUED
    with pytest.raises(ValueError, match="must queue is not refused"):
        admission.refusal_error(admission.StartRefusal.MUST_QUEUE)


def test_try_begin_start_marks_the_card_as_having_a_start_on_its_way_and_a_second_start_is_refused() -> (
    None
):
    owner = _admission()
    assert owner.try_begin_start("c") is None
    assert owner.slots.starting == {"c"} and owner.queue_mirror.queuing == set()
    assert owner.try_begin_start("c") is admission.StartRefusal.PROCESSING
    assert owner.slots.starting == {"c"}  # a refusal marks nothing more
    assert owner.try_begin_start("d") is None
    assert owner.slots.starting == {"c", "d"}
    assert owner.try_begin_start("e") is admission.StartRefusal.MUST_QUEUE  # two places, both taken


def _held(owner: admission.Admission, how: str, task_id: str = "c") -> None:
    """Bring the owners into the state that refuses a start of the card for the reason ``how``."""
    if how == "stopped":
        owner.stop_gate.remember(True)
    elif how == "job":
        owner.slots.register_job(task_id, _fake_job())
    elif how == "starting":
        owner.slots.begin_start(task_id)
    elif how == "being stopped":
        owner.slots.stopping.add(task_id)
    elif how == "waiting":
        owner.queue_mirror.note_waiting(task_id, "e1")
    elif how == "queued":
        owner.queue_mirror.note_queued(task_id, "e1")
    elif how == "queuing":
        owner.queue_mirror.begin_queuing(task_id)
    else:
        raise AssertionError(how)


@pytest.mark.parametrize(
    ("how", "refusal", "error"),
    [
        ("stopped", admission.StartRefusal.STOPPED, STOPPED),
        ("job", admission.StartRefusal.PROCESSING, BUSY),
        ("starting", admission.StartRefusal.PROCESSING, BUSY),
        ("being stopped", admission.StartRefusal.PROCESSING, BUSY),
        ("waiting", admission.StartRefusal.PROCESSING, BUSY),
        ("queued", admission.StartRefusal.QUEUED, QUEUED),
        ("queuing", admission.StartRefusal.QUEUED, QUEUED),
    ],
)
def test_try_begin_start_refuses_for_the_reasons_the_check_names_and_marks_nothing(
    how: str, refusal: admission.StartRefusal, error: tuple[int, str, str | None]
) -> None:
    owner = _admission()
    _held(owner, how)
    before = (
        set(owner.slots.starting),
        set(owner.queue_mirror.queuing),
        set(owner.slots.held_back),
    )
    assert owner.try_begin_start("c") is refusal
    assert (
        owner.try_begin_start("c", dry_run=True) is refusal
    )  # a dry run is refused for the same reasons
    assert _refusal_text(admission.refusal_error(refusal)) == error == _checked(owner, "c")
    assert (
        set(owner.slots.starting),
        set(owner.queue_mirror.queuing),
        set(owner.slots.held_back),
    ) == before


def test_try_begin_start_names_the_first_reason_in_the_order_stop_card_waiting_queued() -> None:
    owner = _admission()
    for how in ("queuing", "waiting", "job", "stopped"):
        _held(owner, how)
    assert owner.try_begin_start("c") is admission.StartRefusal.STOPPED
    owner.stop_gate.remember(False)
    assert owner.try_begin_start("c") is admission.StartRefusal.PROCESSING
    owner.slots.jobs.clear()
    assert owner.try_begin_start("c") is admission.StartRefusal.PROCESSING  # waiting before queued
    owner.queue_mirror.drop_waiting("c")
    assert owner.try_begin_start("c") is admission.StartRefusal.QUEUED


def test_try_begin_start_queues_a_real_start_that_finds_no_place_and_marks_it_as_being_queued() -> (
    None
):
    owner = _admission(max_runs=1)
    owner.slots.register_job("other", _fake_job())
    assert owner.try_begin_start("c") is admission.StartRefusal.MUST_QUEUE
    assert owner.queue_mirror.queuing == {"c"} and owner.slots.starting == set()
    assert owner.try_begin_start("c") is admission.StartRefusal.QUEUED  # now it is being queued


def test_try_begin_start_queues_a_real_start_behind_a_card_that_waits_although_a_place_is_free() -> (
    None
):
    owner = _admission(max_runs=3)
    owner.queue_mirror.note_queued("first", "e1")
    assert owner.try_begin_start("c") is admission.StartRefusal.MUST_QUEUE
    assert owner.queue_mirror.queuing == {"c"} and owner.slots.starting == set()


def test_try_begin_start_never_queues_a_dry_run() -> None:
    owner = _admission(max_runs=1)
    owner.slots.register_job("other", _fake_job())
    owner.queue_mirror.note_queued("first", "e1")
    assert owner.try_begin_start("c", dry_run=True) is None
    assert owner.slots.starting == {"c"} and owner.queue_mirror.queuing == set()


def _queued_entry(
    task_id: str = "c", *, waiting: bool = False, parked: bool = False
) -> run_queue.Entry:
    return run_queue.Entry(
        1,
        f"e-{task_id}",
        task_id,
        {"parked": True} if parked else {},
        RunStatus.WAITING.value if waiting else RunStatus.QUEUED.value,
    )


def test_try_begin_queued_marks_the_card_as_having_a_start_on_its_way_when_a_place_is_free() -> (
    None
):
    owner = _admission()
    assert owner.try_begin_queued(_queued_entry()) is None
    assert owner.slots.starting == {"c"} and owner.slots.held_back == set()
    owner.end_start("c")
    assert owner.slots.starting == set()
    owner.end_start("c")  # a mark that is gone is not an error
    assert owner.slots.starting == set()


def test_try_begin_queued_holds_the_entry_when_no_place_is_free_and_marks_nothing() -> None:
    owner = _admission(max_runs=1)
    owner.slots.register_job("other", _fake_job())
    assert owner.try_begin_queued(_queued_entry()) is admission.WakeHold.NO_ROOM
    assert owner.try_begin_queued(_queued_entry(waiting=True)) is admission.WakeHold.NO_ROOM
    assert owner.slots.starting == set() and owner.slots.held_back == set()


@pytest.mark.parametrize("how", ["job", "starting"])
@pytest.mark.parametrize("waiting", [False, True])
def test_try_begin_queued_holds_an_entry_whose_card_has_a_job_or_a_start_on_its_way(
    how: str, waiting: bool
) -> None:
    owner = _admission()
    _held(owner, how)
    before = set(owner.slots.starting)
    assert owner.try_begin_queued(_queued_entry(waiting=waiting)) is admission.WakeHold.BUSY
    assert set(owner.slots.starting) == before and owner.slots.held_back == set()


def test_try_begin_queued_holds_an_entry_whose_card_is_being_stopped_and_notes_the_hold() -> None:
    owner = _admission()
    _held(owner, "being stopped")
    assert owner.try_begin_queued(_queued_entry()) is admission.WakeHold.STOPPING
    assert owner.slots.starting == set() and owner.slots.held_back == {"c"}
    assert owner.slots.end_stop("c") is True  # its stop asks for the next wake-up


def test_try_begin_queued_asks_for_a_place_before_the_card_and_the_job_before_the_stop() -> None:
    owner = _admission(max_runs=1)
    _held(owner, "job")
    _held(owner, "being stopped")
    assert owner.try_begin_queued(_queued_entry()) is admission.WakeHold.NO_ROOM
    owner.slots.max_runs = 2
    assert owner.try_begin_queued(_queued_entry()) is admission.WakeHold.BUSY
    assert owner.slots.held_back == set()  # the stop is noted only when nothing else held the entry
    owner.slots.jobs.clear()
    assert owner.try_begin_queued(_queued_entry()) is admission.WakeHold.STOPPING
    assert owner.slots.held_back == {"c"}


def test_try_begin_queued_lets_a_parked_run_go_on_without_a_place_and_with_its_job() -> None:
    owner = _admission(max_runs=1)
    owner.slots.register_job("c", _fake_job())
    parked = _queued_entry(waiting=True, parked=True)
    assert owner.try_begin_queued(parked) is None
    assert owner.slots.starting == {"c"}


def test_try_begin_queued_holds_a_parked_run_whose_card_is_being_stopped() -> None:
    owner = _admission(max_runs=1)
    owner.slots.register_job("c", _fake_job())
    _held(owner, "being stopped")
    assert owner.try_begin_queued(_queued_entry(waiting=True, parked=True)) is (
        admission.WakeHold.STOPPING
    )
    assert owner.slots.starting == set() and owner.slots.held_back == {"c"}


def test_a_waiting_entry_that_is_not_parked_needs_a_place_and_a_card_without_a_job() -> None:
    owner = _admission(max_runs=1)
    entry = _queued_entry(waiting=True)
    owner.slots.register_job("c", _fake_job())
    assert owner.try_begin_queued(entry) is admission.WakeHold.NO_ROOM
    owner.slots.max_runs = 2
    assert owner.try_begin_queued(entry) is admission.WakeHold.BUSY
    owner.slots.jobs.clear()
    assert owner.try_begin_queued(entry) is None


def test_the_admission_says_whether_the_emergency_stop_is_on() -> None:
    owner = _admission()
    assert owner.stopped() is False
    owner.stop_gate.remember(True)
    assert owner.stopped() is True


def test_the_snapshot_of_the_queue_leaves_out_a_waiting_run_that_still_has_its_job() -> None:
    owner = _admission()
    owner.queue_mirror.note_queued("q", "e-q")
    owner.queue_mirror.note_waiting("w1", "e-w1")
    owner.queue_mirror.note_waiting("w2", "e-w2")
    owner.slots.register_job("w2", _fake_job())
    assert owner.queue_snapshot() == (frozenset({"q"}), frozenset({"w1"}))
    owner.slots.jobs.clear()
    assert owner.queue_snapshot() == (frozenset({"q"}), frozenset({"w1", "w2"}))


def test_reconciling_the_queue_through_the_admission_is_what_the_mirror_does() -> None:
    owner = _admission()
    owner.queue_mirror.note_queued("gone", "e-gone")
    owner.queue_mirror.note_queued("stays", "e-stays")
    owner.queue_mirror.note_waiting("w", "e-w")
    before = owner.queue_snapshot()
    owner.reconcile_queue(
        before,
        {
            "stays": ("e-stays", RunStatus.QUEUED.value),
            "new": ("e-new", RunStatus.QUEUED.value),
        },
    )
    assert owner.queue_mirror.queued == {"stays": "e-stays", "new": "e-new"}
    assert owner.queue_mirror.waiting == {}  # the wait is gone from the database and has no job


def test_an_extra_rule_of_the_card_holds_back_an_api_start_and_a_queue_start_alike(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The rule of the card is made once and both ways to begin ask it: a rule added there needs no second place."""
    owner = _admission()
    real = admission.Admission._card_hold

    def extra_rule(
        self: admission.Admission, task_id: str, *, own_job: bool = False
    ) -> admission.WakeHold | None:
        if task_id == "frozen":
            return admission.WakeHold.BUSY
        return real(self, task_id, own_job=own_job)

    monkeypatch.setattr(admission.Admission, "_card_hold", extra_rule)
    assert owner.try_begin_start("frozen") is admission.StartRefusal.PROCESSING
    assert owner.try_begin_queued(_queued_entry("frozen")) is admission.WakeHold.BUSY
    assert owner.slots.starting == set()
    assert owner.try_begin_start("free") is None
    assert owner.try_begin_queued(_queued_entry("other")) is None
    assert owner.slots.starting == {"free", "other"}


# ── the start path: structure ────────────────────────────────────────

#: The methods of ``RunEngine`` that start a run, queue a start, let a waiting run go on or end an entry of the queue. None of them writes
#: or reads a container of an owner (``RunSlots``, ``QueueMirror``, ``QuotaGate``, ``StopGate``): each calls a named operation.
_START_PATH = (
    "start",
    "_enqueue_guarded",
    "_enqueue",
    "_start_entry",
    "_wake_waiting",
    "_end_lost",
    "_end_unstarted",
    "_start",
    "_start_run",
    "_begin_job",
    "_resume",
    "_unpark",
)
_OWNERS = {
    "_slots": slots.RunSlots,
    "_queue_mirror": run_queue.QueueMirror,
    "_quota_gate": quota.QuotaGate,
    "_stop_gate": stop_switch.StopGate,
}


def _engine_method(name: str) -> ast.FunctionDef | ast.AsyncFunctionDef:
    cls = _class_named(_module_tree(), "RunEngine")
    for node in cls.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == name:
            return node
    raise AssertionError(f"RunEngine.{name} is not in runner.py")


def _awaits(nodes: list[ast.stmt]) -> list[str]:
    return [
        ast.unparse(node)
        for step in nodes
        for node in ast.walk(step)
        if isinstance(node, ast.Await)
    ]


def _lines(nodes: list[ast.stmt]) -> list[str]:
    return [ast.unparse(node) for node in nodes]


def _index_of(body: list[ast.stmt], text: str) -> int:
    found = [i for i, node in enumerate(body) if ast.unparse(node) == text]
    assert len(found) == 1, (text, [ast.unparse(node)[:60] for node in body])
    return found[0]


def test_the_methods_of_the_start_path_touch_the_owners_only_by_calling_their_operations() -> None:
    """A statement such as ``self._slots.jobs[task_id] = ...`` or ``self._queue_mirror.queued.pop(...)`` reaches into a container of an owner.
    Allowed is an attribute of an owner that is called and names a public plain function of the owner's class."""
    forbidden: list[str] = []
    for name in _START_PATH:
        method = _engine_method(name)
        parents = {
            id(child): node for node in ast.walk(method) for child in ast.iter_child_nodes(node)
        }
        for node in ast.walk(method):
            if not (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Attribute)
                and isinstance(node.value.value, ast.Name)
                and node.value.value.id == "self"
                and node.value.attr in _OWNERS
            ):
                continue
            owner = _OWNERS[node.value.attr]
            call = parents[id(node)]
            operation = vars(owner).get(node.attr)
            if not (
                inspect.isfunction(operation)
                and not node.attr.startswith("_")
                and isinstance(call, ast.Call)
                and call.func is node
            ):
                forbidden.append(f"{name}: {ast.unparse(node)}")
    assert forbidden == []


def test_the_start_path_names_the_operations_it_calls() -> None:
    """The scan above would also pass for a method that did nothing: the operations are called where the statements were."""
    calls = {
        name: {
            ast.unparse(node.func)
            for node in ast.walk(_engine_method(name))
            if isinstance(node, ast.Call)
        }
        for name in _START_PATH
    }
    assert {
        "self._admission.try_begin_start",
        "self._slots.end_start",
        "self._queue_mirror.begin_queuing",
        "self._queue_mirror.end_queuing",
    } <= calls["start"]
    assert "self._queue_mirror.end_queuing" in calls["_enqueue_guarded"]
    assert "self._queue_mirror.note_queued" in calls["_enqueue"]
    assert "self._queue_mirror.drop_queued" in calls["_start_entry"]
    assert "self._quota_gate.weight_for" in calls["_wake_waiting"]
    assert "self._queue_mirror.drop_waiting" in calls["_end_lost"]
    assert "self._queue_mirror.drop_queued" in calls["_end_unstarted"]
    assert "self._slots.has_job" in calls["_start"]
    assert "self._slots.has_job" in calls["_start_run"]
    assert {"self._slots.register_job", "self._queue_mirror.drop_queued"} <= calls["_begin_job"]
    assert {"self._slots.register_job", "self._queue_mirror.drop_waiting"} <= calls["_resume"]
    assert {"self._slots.parked_future", "self._queue_mirror.drop_waiting"} <= calls["_unpark"]


def test_a_start_that_committed_registers_its_job_and_drops_the_queued_copy_in_that_order() -> None:
    method = _engine_method("_begin_job")
    assert isinstance(method, ast.FunctionDef)  # a plain function: no await anywhere in it
    (guarded,) = [step for step in method.body if isinstance(step, ast.Try)]
    assert _lines(guarded.finalbody) == [
        "self._slots.register_job(task_id, asyncio.create_task(self._execute(task_id, execution_id)))",
        "self._queue_mirror.drop_queued(task_id)",
    ]
    assert _awaits(method.body) == []
    run = _engine_method("_start_run")
    guards = [
        node
        for node in ast.walk(run)
        if isinstance(node, ast.If) and ast.unparse(node.test).startswith("execution_id and")
    ]
    assert [ast.unparse(node.test) for node in guards] == [
        "execution_id and (not self._slots.has_job(task_id))"
    ]
    assert _lines(guards[0].body) == ["self._begin_job(task_id, execution_id, changes, result)"]
    outer = _engine_method("_start")
    (try_node,) = [step for step in outer.body if isinstance(step, ast.Try)]
    (handler,) = try_node.handlers
    assert ast.unparse(cast(ast.expr, handler.type)) == "BaseException"
    assert _lines(handler.body) == [
        "if not self._slots.has_job(task_id):\n    self._quota_gate.release(task_id)",
        "raise",
    ]


def test_a_waiting_run_that_goes_on_leaves_the_queue_copy_then_registers_its_job_last_without_an_await() -> (
    None
):
    body = _engine_method("_resume").body
    (block,) = [step for step in body if isinstance(step, ast.AsyncWith)]
    after = body[body.index(block) + 1 :]
    assert _lines(after) == [
        "self._queue_mirror.drop_waiting(task_id)",
        "self._bus.publish('run.updated', result.model_dump(mode='json'))",
        "self.history.publish(changes)",
        "self._slots.register_job(task_id, asyncio.create_task(self._execute(task_id, execution_id, elapsed=float(request.get('elapsed') or 0.0), steps=int(request.get('steps') or 0), seq=int(request.get('seq') or 0))))",
    ]
    assert _awaits(after) == []  # the memory follows the database in one step


def test_a_run_that_waits_in_a_called_pipeline_captures_its_future_before_its_session_awaits() -> (
    None
):
    body = _engine_method("_unpark").body
    (block,) = [step for step in body if isinstance(step, ast.AsyncWith)]
    capture = _index_of(body, "parked = self._slots.parked_future(execution_id)")
    assert capture < body.index(block)
    assert _awaits(body[: body.index(block)]) == []
    after = body[body.index(block) + 1 :]
    assert _lines(after[:3]) == [
        "self._queue_mirror.drop_waiting(entry.task_id)",
        "self.history.publish(changes)",
        "await self._publish(entry.task_id)",
    ]


def test_a_waiting_run_reads_its_weight_and_reserves_it_with_no_await_between() -> None:
    body = _engine_method("_wake_waiting").body
    weight = _index_of(body, "weight = self._quota_gate.weight_for(kind)")
    guard = next(
        i
        for i, step in enumerate(body)
        if isinstance(step, ast.If) and ast.unparse(step.test).startswith("self._quota_on()")
    )
    assert weight < guard
    assert _awaits(body[weight : guard + 1]) == []
    reserve = [
        ast.unparse(node)
        for node in ast.walk(body[guard])
        if isinstance(node, ast.Call) and ast.unparse(node.func) == "self._quota_gate.reserve"
    ]
    assert reserve == ["self._quota_gate.reserve(task_id, action_id, kind, weight)"]


def test_the_memory_follows_the_database_in_the_queue_methods_of_the_start_path() -> None:
    enqueue = _engine_method("_enqueue").body
    (block,) = [step for step in enqueue if isinstance(step, ast.AsyncWith)]
    assert _lines(enqueue[enqueue.index(block) + 1 :]) == [
        "self._queue_mirror.note_queued(task_id, execution.id)",
        "self.history.publish(changes)",
        "self.wake_soon()",
        "return result",
    ]
    unstarted = _engine_method("_end_unstarted").body
    (guarded,) = [step for step in unstarted if isinstance(step, ast.Try)]
    assert _lines(unstarted[unstarted.index(guarded) + 1 :]) == [
        "self._queue_mirror.drop_queued(entry.task_id)",
        "self.history.publish(changes)",
        "return 'gone'",
    ]
    assert (
        _lines(guarded.handlers[0].body)[-1] == "return 'kept'"
    )  # the path that keeps the entry never reaches the drop
    lost = _engine_method("_end_lost").body
    assert _lines(lost[1:2]) == [
        "self._queue_mirror.drop_waiting(entry.task_id)"
    ]  # after the docstring: before every await
    entry = _engine_method("_start_entry").body
    (guarded_start,) = [step for step in entry if isinstance(step, ast.Try)]
    gone = next(
        handler
        for handler in guarded_start.handlers
        if ast.unparse(cast(ast.expr, handler.type)) == "_QueueEntryGoneError"
    )
    assert _lines(gone.body) == ["self._queue_mirror.drop_queued(entry.task_id)", "return 'gone'"]


# ── stop and cancel: the operations ──────────────────────────────────


def test_a_stop_is_refused_in_the_order_start_on_its_way_then_stop_on_its_way_then_own_job() -> (
    None
):
    """``begin_stop`` is one synchronous step: the first refusal that applies is the answer and nothing is marked then."""
    assert issubclass(slots.StopRefusal, enum.Enum)
    assert [member.name for member in slots.StopRefusal] == ["STARTING", "STOPPING", "OWN_JOB"]

    async def scenario() -> None:
        owner = slots.RunSlots(8)
        me = asyncio.current_task()
        assert me is not None
        owner.jobs["c"] = cast("asyncio.Task[None]", me)  # the caller is the card's own job
        owner.stopping.add("c")
        owner.starting.add("c")
        assert owner.begin_stop("c") is slots.StopRefusal.STARTING
        owner.starting.discard("c")
        assert owner.begin_stop("c") is slots.StopRefusal.STOPPING
        owner.stopping.discard("c")
        assert owner.begin_stop("c") is slots.StopRefusal.OWN_JOB
        assert owner.stopping == set()  # a refusal marks nothing

    asyncio.run(scenario())


def test_a_stop_that_is_let_through_marks_the_card_in_the_same_step() -> None:
    async def scenario() -> None:
        owner = slots.RunSlots(8)
        assert owner.begin_stop("c") is None  # no start, no stop, no job
        assert owner.stopping == {"c"}
        assert owner.being_stopped("c") is True
        assert owner.begin_stop("c") is slots.StopRefusal.STOPPING  # the mark refuses a second stop
        assert owner.stopping == {"c"}
        # the job of the card is another task than the caller: the stop of it goes on
        job = asyncio.create_task(asyncio.sleep(10))
        owner.jobs["d"] = job
        assert owner.begin_stop("d") is None
        assert owner.stopping == {"c", "d"}
        assert owner.jobs == {"d": job}  # taking the job is a later step (take_job)
        job.cancel()
        await asyncio.gather(job, return_exceptions=True)

    asyncio.run(scenario())


def test_the_queue_mirror_drops_every_queued_card_in_place_and_nothing_else() -> None:
    mirror = run_queue.QueueMirror()
    queued = mirror.queued
    mirror.queued.update({"a": "e1", "b": "e2"})
    mirror.queuing.add("c")
    mirror.waiting["d"] = "e3"
    mirror.drop_all_queued()
    assert mirror.queued is queued and queued == {}  # the same container, emptied
    assert mirror.queuing == {"c"} and mirror.waiting == {"d": "e3"}
    mirror.drop_all_queued()  # nothing queued: nothing happens
    assert queued == {}


def test_forgetting_a_deleted_card_wakes_the_queue_only_when_it_was_queued(api: TestClient) -> None:
    engine = _engine(api)
    woken: list[str] = []
    engine.wake_soon = lambda: woken.append("wake")  # type: ignore[method-assign]
    engine.forget_queued("unknown")
    assert woken == []
    engine._queue_mirror.queued["card"] = "execution"
    engine.forget_queued("card")
    assert woken == ["wake"] and engine._queue_mirror.queued == {}


# ── stop and cancel: structure ───────────────────────────────────────

#: The methods of ``RunEngine`` that stop a run, cancel a queued start or forget one: none of them writes or reads a container of an owner.
_STOP_PATH = ("stop", "cancel_queued", "_cancel_all_queued", "forget_queued", "stop_active")


#: Reads of one scalar of an owner that stay as they are, each with its reason (a read of a number or a flag is no container).
_SCALAR_READS = {
    "self._stop_gate.active": "the emergency stop as the gate remembers it: one flag, read",
    "self._slots.parallel_limit": "the user's limit: one number, read",
}


def _owner_touches(names: tuple[str, ...]) -> list[str]:
    """Every attribute of an owner (``self._slots`` and the others) in these methods of ``RunEngine`` that is not a call of a public plain
    function of the owner's class."""
    forbidden: list[str] = []
    for name in names:
        method = _engine_method(name)
        parents = {
            id(child): node for node in ast.walk(method) for child in ast.iter_child_nodes(node)
        }
        for node in ast.walk(method):
            if not (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Attribute)
                and isinstance(node.value.value, ast.Name)
                and node.value.value.id == "self"
                and node.value.attr in _OWNERS
            ):
                continue
            if isinstance(node.ctx, ast.Load) and ast.unparse(node) in _SCALAR_READS:
                continue
            call = parents[id(node)]
            operation = vars(_OWNERS[node.value.attr]).get(node.attr)
            if not (
                inspect.isfunction(operation)
                and not node.attr.startswith("_")
                and isinstance(call, ast.Call)
                and call.func is node
            ):
                forbidden.append(f"{name}: {ast.unparse(node)}")
    return forbidden


def test_the_methods_that_stop_and_cancel_touch_the_owners_only_by_calling_their_operations() -> (
    None
):
    assert _owner_touches(_STOP_PATH) == []


def test_the_methods_that_stop_and_cancel_name_the_operations_they_call() -> None:
    calls = {
        name: [
            ast.unparse(node.func)
            for node in ast.walk(_engine_method(name))
            if isinstance(node, ast.Call)
        ]
        for name in _STOP_PATH
    }
    assert {
        "self._slots.begin_stop",
        "self._slots.has_job",
        "self._slots.take_job",
        "self._slots.end_stop",
        "self._queue_mirror.drop_waiting",
        "self._quota_gate.release",
    } <= set(calls["stop"])
    assert "self._queue_mirror.drop_queued" in calls["cancel_queued"]
    assert "self._queue_mirror.drop_all_queued" in calls["_cancel_all_queued"]
    assert "self._queue_mirror.drop_queued" in calls["forget_queued"]
    assert "self._stop_gate.refresh" in calls["stop_active"]


def test_a_stop_marks_the_card_before_its_first_await_and_raises_the_refusal_it_was_given() -> None:
    body = _engine_method("stop").body
    mark = next(
        i for i, step in enumerate(body) if ast.unparse(step).startswith("refusal = self._slots")
    )
    assert _lines(body[mark : mark + 2]) == [
        "refusal = self._slots.begin_stop(task_id)",
        "if refusal is not None:\n    raise ArtifactError(409, _STOP_REFUSED[refusal])",
    ]
    assert _awaits(body[: mark + 2]) == []  # check and mark are one step: no await before them
    first_await = next(
        i
        for i, step in enumerate(body)
        if any(isinstance(node, ast.Await) for node in ast.walk(step))
    )
    assert first_await > mark + 1
    assert isinstance(body[first_await], ast.Try)


def test_a_refused_stop_says_what_it_said_before() -> None:
    from openartifact.engine.runner import _STOP_REFUSED

    assert _STOP_REFUSED == {
        slots.StopRefusal.STARTING: "The artifact is just being started",
        slots.StopRefusal.STOPPING: "The artifact is already being stopped",
        slots.StopRefusal.OWN_JOB: "A run cannot stop its own card",
    }


def test_the_end_of_a_stop_keeps_its_order_and_its_conditions() -> None:
    body = _engine_method("stop").body
    (guarded,) = [step for step in body if isinstance(step, ast.Try)]
    assert _lines(guarded.finalbody) == [
        "if self._slots.end_stop(task_id) and (not wakes_itself):\n    self.wake_soon()",
        "if owed is not None:\n    await self._apply_end(task_id, owed)",
    ]
    after = body[body.index(guarded) + 1 :]
    # skipped when the try raises: the memory of a run that waited is dropped only for a stop that went through
    assert _lines(after[:3]) == [
        "self._queue_mirror.drop_waiting(task_id)",
        "self._quota_gate.release(task_id)",
        "if waiting:\n    self.wake_soon()",
    ]
    cancel = _engine_method("stop").body
    (inner,) = [step for step in cancel if isinstance(step, ast.Try)]
    assert ast.unparse(inner.body[0]).startswith("if not self._slots.has_job(task_id):")


def test_the_cancel_methods_drop_the_queued_copy_after_the_commit_and_before_they_publish() -> None:
    single = _engine_method("cancel_queued").body
    (block,) = [step for step in single if isinstance(step, ast.AsyncWith)]
    assert _lines(single[single.index(block) + 1 :]) == [
        "self._queue_mirror.drop_queued(task_id)",
        "self.history.publish(changes)",
        "return result",
    ]
    every = _engine_method("_cancel_all_queued").body
    (block,) = [step for step in every if isinstance(step, ast.AsyncWith)]
    assert _lines(every[every.index(block) + 1 :]) == [
        "self._queue_mirror.drop_all_queued()",
        "self.history.publish(changes)",
        "return len(ids)",
    ]
    forget = _engine_method("forget_queued").body
    assert _lines(forget[-1:]) == [
        "if self._queue_mirror.drop_queued(task_id):\n    self.wake_soon()"
    ]


# ── the emergency stop, the shutdown and the limits: the operations ──


def test_the_slots_say_whether_a_start_is_on_its_way_or_anything_runs() -> None:
    owner = slots.RunSlots(4)
    assert (owner.any_starting(), owner.anything_runs()) == (False, False)
    owner.starting.add("a")
    assert (owner.any_starting(), owner.anything_runs()) == (True, True)
    owner.starting.clear()
    owner.jobs["b"] = cast("asyncio.Task[None]", object())
    assert (owner.any_starting(), owner.anything_runs()) == (False, True)
    owner.jobs.clear()
    assert (owner.any_starting(), owner.anything_runs()) == (False, False)
    owner.stopping.add("c")
    owner.parked["e"] = cast("asyncio.Future[None]", object())
    assert (
        owner.anything_runs() is False
    )  # a mark of a stop and a parked future are no start and no job


def test_the_slots_give_the_jobs_as_copies_that_do_not_follow_later_changes() -> None:
    owner = slots.RunSlots(4)
    first = cast("asyncio.Task[None]", object())
    owner.jobs["a"] = first
    ids = owner.job_ids()
    snapshot = owner.jobs_snapshot()
    assert ids == {"a"} and snapshot == {"a": first}
    assert snapshot is not owner.jobs and ids is not owner.job_ids()
    owner.jobs["b"] = cast("asyncio.Task[None]", object())
    assert ids == {"a"} and snapshot == {"a": first}  # copies: the registry changed after them
    snapshot["z"] = first
    assert "z" not in owner.jobs  # and a change of the copy does not reach the registry


def test_a_job_is_forgotten_only_when_it_is_the_one_that_was_asked_for() -> None:
    owner = slots.RunSlots(4)
    job = cast("asyncio.Task[None]", object())
    other = cast("asyncio.Task[None]", object())
    owner.jobs["a"] = job
    assert owner.forget_job("a", other) is False  # a run that replaced the job keeps its entry
    assert owner.jobs == {"a": job}
    assert owner.forget_job("missing", job) is False  # nothing to forget
    assert owner.forget_job("a", job) is True
    assert owner.jobs == {}
    assert owner.forget_job("a", job) is False  # already gone: no error


def test_the_slots_store_the_users_limit_and_a_limit_of_none_removes_it() -> None:
    owner = slots.RunSlots(4)
    owner.set_parallel_limit(2)
    assert owner.parallel_limit == 2
    owner.starting.update({"a", "b"})
    assert owner.has_room() is False  # the limit is the one has_room reads
    owner.set_parallel_limit(None)
    assert owner.parallel_limit is None and owner.has_room() is True


# ── the emergency stop, the shutdown and the limits, and recover: structure ──

_LIFECYCLE = ("set_stop", "shutdown", "set_parallel_limit", "refresh_parallel_limit")


def _engine_methods_named(name: str) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    cls = _class_named(_module_tree(), "RunEngine")
    found = [
        node
        for node in cls.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == name
    ]
    assert found, f"RunEngine.{name} is not in runner.py"
    return found


def test_the_emergency_stop_the_shutdown_and_the_limits_touch_the_owners_only_by_calling_operations() -> (
    None
):
    assert _owner_touches(_LIFECYCLE) == []


def test_the_emergency_stop_re_reads_the_starts_each_turn_and_takes_the_jobs_after_the_database() -> (
    None
):
    body = _engine_method("set_stop").body
    (loop,) = [step for step in body if isinstance(step, ast.While)]
    assert ast.unparse(loop.test) == "self._slots.any_starting() and time.monotonic() < deadline"
    (read,) = [step for step in body if isinstance(step, ast.AsyncFor | ast.For)]
    assert ast.unparse(read.iter) == "sorted(running | self._slots.job_ids())"
    # the jobs are read after the last await that reads the database, in the loop's header: once, when the loop begins
    block = [step for step in body if isinstance(step, ast.AsyncWith)][-1]
    assert body.index(block) < body.index(read)
    assert _awaits(body[body.index(block) + 1 : body.index(read)]) == []


def test_the_shutdown_reads_the_registry_afresh_each_turn_and_forgets_a_job_in_a_step_without_await() -> (
    None
):
    body = _engine_method("shutdown").body
    (loop,) = [step for step in body if isinstance(step, ast.While)]
    assert ast.unparse(loop.test) == "self._slots.anything_runs()"
    assert _lines(loop.body[:1]) == ["jobs = self._slots.jobs_snapshot()"]
    forget = loop.body[-1]
    assert isinstance(forget, ast.For)
    assert _lines(forget.body) == ["self._slots.forget_job(task_id, job)"]
    assert _awaits([forget]) == []
    assert _lines(loop.body[-2:-1]) == [
        "await asyncio.gather(*jobs.values(), return_exceptions=True)"
    ]


def test_the_limit_is_stored_by_the_owner_and_a_raise_wakes_the_queue_after_it() -> None:
    body = _engine_method("set_parallel_limit").body
    assert _lines(body[-2:]) == ["self._slots.set_parallel_limit(limit)", "self.wake_soon()"]
    refresh = _engine_method("refresh_parallel_limit").body
    block = next(step for step in refresh if isinstance(step, ast.AsyncWith))
    assert _lines(refresh[refresh.index(block) + 1 :]) == [
        "self._slots.set_parallel_limit(value if isinstance(value, int) else None)",
        "return self._slots.parallel_limit",
    ]


#: What ``recover`` restores, by owner, in this order. Each is a call or a step in the body of ``recover``.
_RECOVER_STEPS = (
    "await asyncio.to_thread(code_registry.cleanup_leftovers)",
    "self._quota_gate.clear()",
    "self._recover_waiting_entries(session)",
    "self._recover_runs(session, kept)",
    "self._recover_orphans(session)",
    "run_files.sweep(session)",
    "session.commit()",
    "self._waker.sync_queued()",
    "self._bus.publish('executions.uncontrolled', {'ids': uncontrolled})",
    "self.stop_active()",
)


def test_recover_reads_as_the_steps_in_which_each_owner_restores_its_part() -> None:
    method = _engine_method("recover")
    doc = ast.get_docstring(method)
    assert doc is not None and "Each owner restores its part, in this order" in doc
    source = ast.unparse(method)
    where = [source.find(step) for step in _RECOVER_STEPS]
    assert all(place >= 0 for place in where), dict(zip(_RECOVER_STEPS, where, strict=True))
    assert where == sorted(where)  # the steps stand in the body in the order of the list


def test_the_steps_of_recover_hold_the_awaits_it_had_and_no_container_of_an_owner() -> None:
    assert _owner_touches(("recover",)) == []
    helpers = ("_recover_waiting_entries", "_recover_runs", "_recover_orphans")
    assert _owner_touches(helpers) == []
    body = _engine_method("recover").body
    (block,) = [step for step in body if isinstance(step, ast.AsyncWith)]
    assert _awaits(block.body) == [
        "await self._recover_waiting_entries(session)",
        "await self._recover_runs(session, kept)",
        "await self._recover_orphans(session)",
        "await run_files.sweep(session)",
        "await session.commit()",
    ]  # a step that is awaited adds no turn of the loop that the body did not have
    assert _awaits(body[body.index(block) + 1 :]) == [
        "await self._waker.sync_queued()",
        "await self.stop_active()",
    ]
    assert _awaits(_engine_method("_recover_waiting_entries").body) == [
        "await session.execute(select(ExecutionQueue.execution_id, ExecutionQueue.request).join(Execution, Execution.id == ExecutionQueue.execution_id).where(Execution.status == RunStatus.WAITING))",
        "await session.execute(delete(ExecutionQueue).where(ExecutionQueue.execution_id.in_(lost)))",
    ]


# ── EndActions: what a run asked to do to its own card when it ends ──


def test_the_end_actions_alone_hold_nothing_and_remember_what_a_run_asked() -> None:
    owner = end_actions.EndActions()
    assert owner.deferred("card") is None
    owner.defer("card", "run-1", "archive", "who")
    assert owner.deferred("card") == "archive"
    assert owner.deferred("other") is None


def test_a_delete_of_the_same_run_wins_over_an_archive_in_either_order() -> None:
    owner = end_actions.EndActions()
    owner.defer("card", "run-1", "archive", "a")
    owner.defer("card", "run-1", "delete", "d")
    assert owner.deferred("card") == "delete"
    owner.defer("card", "run-1", "archive", "a2")
    assert (
        owner.deferred("card") == "delete"
    )  # an archive after a delete of the same run changes nothing
    assert owner.take("card", "run-1") == (
        "delete",
        "d",
    )  # and it kept the one who asked for the delete


def test_a_later_run_of_the_card_replaces_the_entry_of_an_earlier_one_even_over_a_delete() -> None:
    owner = end_actions.EndActions()
    owner.defer("card", "run-1", "delete", "d")
    owner.defer("card", "run-2", "archive", "a")
    assert owner.deferred("card") == "archive"
    assert owner.take("card", "run-1") is None  # the first run no longer has an entry


def test_take_gives_the_entry_of_the_run_once_and_leaves_the_entry_of_another_run() -> None:
    owner = end_actions.EndActions()
    owner.defer("card", "run-2", "archive", "who")
    assert owner.take("card", "run-1") is None
    assert owner.deferred("card") == "archive"  # not the entry of run-1: it stays
    assert owner.take("card", "run-2") == ("archive", "who")
    assert owner.deferred("card") is None
    assert owner.take("card", "run-2") is None  # taken once
    assert owner.take("never", "run-2") is None


def test_forget_clears_the_entry_of_the_run_and_says_whether_it_was_there() -> None:
    owner = end_actions.EndActions()
    owner.defer("card", "run-2", "delete", "who")
    assert owner.forget("card", "run-1") is False
    assert owner.deferred("card") == "delete"  # the entry of another run stays
    assert owner.forget("card", "run-2") is True
    assert owner.deferred("card") is None
    assert owner.forget("card", "run-2") is False
    assert owner.forget("never", "run-2") is False


def test_the_end_actions_decide_synchronously() -> None:
    methods = sorted(
        name
        for name, member in vars(end_actions.EndActions).items()
        if inspect.isfunction(member) and not name.startswith("__")
    )
    assert methods == ["close", "defer", "deferred", "forget", "is_open", "open", "take"]
    for name in ("__init__", *methods):
        assert inspect.iscoroutinefunction(getattr(end_actions.EndActions, name)) is False, name


def test_the_end_actions_alone_know_no_open_execution() -> None:
    owner = end_actions.EndActions()
    assert owner.is_open("run-1") is False
    assert owner.close("run-1") is False  # closing what was never open changes nothing


def test_an_execution_is_open_from_its_open_until_its_close_and_closing_twice_is_harmless() -> None:
    owner = end_actions.EndActions()
    owner.open("run-1")
    owner.open("run-1")  # a job that goes on after a wait opens the execution it already had
    assert (owner.is_open("run-1"), owner.is_open("run-2")) == (True, False)
    assert owner.close("run-1") is True  # one close ends it, however often it was opened
    assert owner.is_open("run-1") is False
    assert owner.close("run-1") is False


def test_defer_answers_that_the_execution_is_open_and_keeps_the_entry() -> None:
    owner = end_actions.EndActions()
    owner.open("run-1")
    assert owner.defer("card", "run-1", "archive", "who") is True
    assert owner.deferred("card") == "archive"
    assert owner.take("card", "run-1") == ("archive", "who")


def test_defer_answers_that_the_execution_has_ended_and_still_makes_the_entry() -> None:
    """An ask for an execution that is not open (it ended, or the process began again) says so, and still makes the entry: whoever takes it
    applies it, so the caller that applies it at once and an end that takes it first do it once between them."""
    owner = end_actions.EndActions()
    assert owner.defer("card", "run-1", "archive", "who") is False  # never opened
    owner.open("run-2")
    owner.close("run-2")
    assert owner.defer("other", "run-2", "delete", "who") is False  # closed
    assert (owner.deferred("card"), owner.deferred("other")) == ("archive", "delete")
    assert owner.take("card", "run-1") == ("archive", "who")
    assert owner.take("card", "run-1") is None  # applied once


def test_the_open_executions_are_by_execution_and_not_by_card() -> None:
    owner = end_actions.EndActions()
    owner.open("run-1")
    owner.open("run-2")
    assert owner.defer("card", "run-2", "archive") is True
    owner.close("run-1")  # the first run of the card ended; the second one goes on
    assert owner.defer("card", "run-2", "archive") is True
    assert owner.defer("card", "run-1", "archive") is False
    assert owner.is_open("run-2") is True


def test_taking_or_forgetting_an_entry_does_not_close_the_execution() -> None:
    """Closing is its own step of the engine: an entry that is taken (or forgotten) for a run that goes on leaves the run open."""
    owner = end_actions.EndActions()
    owner.open("run-1")
    owner.defer("card", "run-1", "archive")
    assert owner.take("card", "run-1") == ("archive", None)
    assert owner.is_open("run-1") is True
    owner.defer("card", "run-1", "archive")
    assert owner.forget("card", "run-1") is True
    assert owner.is_open("run-1") is True


def _methods_calling(call: str) -> list[str]:
    cls = _class_named(_module_tree(), "RunEngine")
    return sorted(
        node.name
        for node in cls.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        for found in ast.walk(node)
        if isinstance(found, ast.Call) and ast.unparse(found.func) == call
    )


def test_an_execution_is_opened_only_where_a_job_begins_and_closed_only_where_its_entry_is_taken_or_forgotten() -> (
    None
):
    """Every end of a run takes its entry through ``_apply_end`` (the job's last step, the stop, the wake-up that ends a lost run, the caller of
    ``apply_end``) or forgets it in the job's last step (the shutdown); each of them closes the execution, and nothing else does."""
    assert _methods_calling("self._ends.open") == ["_begin_job", "_resume"]
    assert _methods_calling("self._ends.close") == ["_apply_end", "_execute"]
    taken = _engine_method("_apply_end").body
    take = _index_of(taken, "found = self._ends.take(task_id, execution_id)")
    assert (
        _lines(taken[take : take + 2])[1] == "self._ends.close(execution_id)"
    )  # one step, no await
    forgets = [
        branch
        for node in ast.walk(_engine_method("_execute"))
        if isinstance(node, ast.If)
        for branch in (node.body,)
        if "self._ends.forget(task_id, execution_id)" in _lines(branch)
    ]
    assert [_lines(branch) for branch in forgets] == [
        ["self._ends.forget(task_id, execution_id)", "self._ends.close(execution_id)"]
    ]
    for ending in (
        "_end_lost",
        "stop",
    ):  # these two end a run without its job: they apply the end action, which closes
        assert "self._apply_end" in {
            ast.unparse(node.func)
            for node in ast.walk(_engine_method(ending))
            if isinstance(node, ast.Call)
        }


def test_the_artifact_service_does_not_look_in_the_database_for_the_end_of_a_run_it_asked_an_end_action_of() -> (
    None
):
    from openartifact.tasks import service

    assert not hasattr(service.ArtifactService, "_settle_end")


def test_the_end_actions_module_imports_only_the_standard_library() -> None:
    tree = ast.parse(Path(inspect.getfile(end_actions)).read_text(encoding="utf-8"))
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "a relative import reaches into the application"
            modules.append(node.module or "")
    assert modules  # the walk found the imports
    assert [name for name in modules if name.split(".")[0] not in sys.stdlib_module_names] == []


def test_the_engine_hands_the_end_actions_to_its_owner(api: TestClient) -> None:
    engine = _engine(api)
    assert isinstance(engine._ends, end_actions.EndActions)
    assert not hasattr(engine, "_end_actions")  # the old container is gone, there is no second copy
    engine.defer_to_end("card", "run-1", "archive", "who")
    assert engine._ends.deferred("card") == "archive"
    assert engine.deferred("card") == "archive"
    engine._ends.defer(
        "card", "run-1", "delete", None
    )  # a change through the owner is seen through the engine
    assert engine.deferred("card") == "delete"


def test_applying_an_end_action_takes_it_from_the_owner_and_hands_it_to_on_run_end(
    api: TestClient,
) -> None:
    engine = _engine(api)
    applied: list[tuple[str, str, Any]] = []

    async def on_run_end(task_id: str, action: str, actor: Any) -> None:
        applied.append((task_id, action, actor))

    engine.on_run_end = on_run_end
    engine._ends.defer("card", "run-1", "archive", "who")
    assert api.portal is not None
    api.portal.call(engine._apply_end, "card", "run-2")  # another run's end: nothing
    assert applied == [] and engine.deferred("card") == "archive"
    api.portal.call(engine._apply_end, "card", "run-1")
    assert applied == [("card", "archive", "who")]
    assert engine._ends.deferred("card") is None


def test_the_run_engine_holds_the_end_actions_only_through_its_owner() -> None:
    cls = _runner_class()
    assert _self_attribute_nodes(cls, "_end_actions") == []
    assert [ast.unparse(node) for node in _self_attribute_nodes(cls, "_ends")][:1] == ["self._ends"]
    (assign,) = [
        node
        for node in ast.walk(_engine_method("__init__"))
        if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "self._ends"
    ]
    assert ast.unparse(assign.value) == "end_actions.EndActions()"


# ── the whole class ──────────────────────────────────────────────────

#: The owners that ``runner.py`` reaches through ``self`` (or ``self._engine``), with their classes.
_WHOLE_CLASS_OWNERS = {
    **_OWNERS,
    "_ends": end_actions.EndActions,
    "_waker": waker.Waker,
    "_admission": admission.Admission,
}
#: Attributes that are read, not called, and why. Everything else of an owner must be a call of a public plain function of its class.
_NAMED_EXCEPTIONS = {
    "__init__": "construction of the owners",
}
_NAMED_SCALARS = {
    **_SCALAR_READS,
    "self._state.closing": "one flag: the application shuts down",
}


def test_runner_reaches_no_owner_except_by_calling_a_public_operation_or_in_a_named_place() -> None:
    """In every class of ``runner.py`` an attribute of ``self._slots``, ``self._queue_mirror``, ``self._quota_gate``, ``self._stop_gate``
    (and the waker and admission, also through ``self._engine``) is the function of a call of a public plain function of the owner's class,
    or it is one of the named places: the construction of the owners, the forwarding views, and the reads of one scalar."""
    forbidden: list[str] = []
    named_places = set(_NAMED_EXCEPTIONS)
    for cls in [n for n in _module_tree().body if isinstance(n, ast.ClassDef)]:
        for method in [
            m for m in cls.body if isinstance(m, ast.FunctionDef | ast.AsyncFunctionDef)
        ]:
            if cls.name == "RunEngine" and method.name in named_places:
                continue
            parents = {
                id(child): node for node in ast.walk(method) for child in ast.iter_child_nodes(node)
            }
            for node in ast.walk(method):
                if not (
                    isinstance(node, ast.Attribute)
                    and isinstance(node.value, ast.Attribute)
                    and node.value.attr in _WHOLE_CLASS_OWNERS
                    and (
                        (isinstance(node.value.value, ast.Name) and node.value.value.id == "self")
                        or ast.unparse(node.value.value) == "self._engine"
                    )
                ):
                    continue
                if isinstance(node.ctx, ast.Load) and ast.unparse(node) in _NAMED_SCALARS:
                    continue
                operation = vars(_WHOLE_CLASS_OWNERS[node.value.attr]).get(node.attr)
                call = parents[id(node)]
                if not (
                    inspect.isfunction(operation)
                    and not node.attr.startswith("_")
                    and isinstance(call, ast.Call)
                    and call.func is node
                ):
                    forbidden.append(f"{cls.name}.{method.name}: {ast.unparse(node)}")
    assert forbidden == []


def test_the_named_places_are_the_construction_only_and_the_engine_has_no_forwarding_view() -> None:
    """The only named method is the construction of the owners: a method that decides is not among them, and no property of
    ``RunEngine`` is left that could hand an owner's container to a caller."""
    cls = _class_named(_module_tree(), "RunEngine")
    properties = {
        node.name
        for node in cls.body
        if isinstance(node, ast.FunctionDef)
        and any(
            ast.unparse(d) == "property" or ast.unparse(d).endswith(".setter")
            for d in node.decorator_list
        )
    }
    assert properties == set()
    assert set(_NAMED_EXCEPTIONS) == {"__init__"}
    assert all(_NAMED_EXCEPTIONS.values())
    assert all(reason for reason in _NAMED_SCALARS.values())


#: The names the engine had for the state of its owners (forwarding views), and the delegations that only tests called.
_REMOVED_NAMES = (
    "_stopped",
    "_ledger",
    "_jobs",
    "_starting",
    "_parked",
    "_parallel_limit",
    "_queued",
    "_waiting",
    "_wake_lock",
    "_has_room",
    "_sync_queued",
    "_agent_kind",
)
#: The attributes the owners took over earlier: the engine has none of them either.
_MOVED_NAMES = (
    "_quota",
    "_weights",
    "_stopping",
    "_max_runs",
    "_queuing",
    "_wakes",
    "_closing",
)


@pytest.mark.parametrize("name", _REMOVED_NAMES + _MOVED_NAMES)
def test_the_run_engine_has_none_of_the_old_names_of_the_owners_state(name: str) -> None:
    assert not hasattr(RunEngine, name)
    assert name not in {
        node.name
        for node in _class_named(_module_tree(), "RunEngine").body
        if hasattr(node, "name")
    }


def test_no_class_of_the_runner_names_an_old_attribute_of_the_owners_state() -> None:
    """No attribute of that name is assigned or read on any object in ``runner.py``: not in ``__init__``, not by a helper class."""
    tree = _module_tree()
    classes = [node for node in tree.body if isinstance(node, ast.ClassDef)]
    assert "_GuardHooks" in {
        scope.name for scope in classes
    }  # the walk sees the helper classes too
    names = set(_REMOVED_NAMES + _MOVED_NAMES)
    touched = [
        (scope.name, node.attr, node.lineno)
        for scope in classes
        for node in ast.walk(scope)
        if isinstance(node, ast.Attribute) and node.attr in names
    ]
    assert touched == []


def test_the_live_engine_has_no_instance_attribute_of_the_old_names(api: TestClient) -> None:
    engine = _engine(api)
    assert [name for name in _REMOVED_NAMES + _MOVED_NAMES if name in vars(engine)] == []
    assert [name for name in _REMOVED_NAMES + _MOVED_NAMES if hasattr(engine, name)] == []
