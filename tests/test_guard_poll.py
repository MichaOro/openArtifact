"""The poll task of an interval guard runs next to the job of its run and must not touch what the job owns.

A guard action walks a definition of its own on a copy of the run's context, and its steps are not recorded; what it cannot do is write the
state of the run that is walking at the same time (the error kind of the last failed node, the question the run waits for). The persisted
state of a guard is written by whoever asks last, so an older dump never replaces a newer one. A guard that interrupts cancels the job of
its own run, not the job that a later run of the same card has registered. Each interleaving is held with an ``asyncio.Event``.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import sqlite3
from collections.abc import Callable, Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine.executors import EXECUTORS, Registered
from openartifact.engine.results import NodeResult, failed
from openartifact.engine.runner import _GuardHooks, _RunWaitingError, _Walk
from openartifact.graph.node_types import Ports
from openartifact.guards.monitor import GuardSettings, Verdict
from openartifact.models import NodeKind
from tests.agent_support import HEADERS, SECURE
from tests.helpers import (
    build_definition,
    build_pipeline,
    link,
    make_task,
    post,
    wait_for_run,
    wait_until,
)


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    with TestClient(_create_app(migrated_settings.model_copy(update=SECURE)), headers=HEADERS) as c:
        yield c


def _engine(client: TestClient) -> Any:
    return client.app.state.engine  # type: ignore[attr-defined]


def _on_loop(client: TestClient, race: Callable[[], Any], *held: asyncio.Event) -> Any:
    """Run ``race`` in the loop of the application; every held coroutine is let go afterwards, also when an assertion failed."""

    async def guarded() -> Any:
        try:
            return await race()
        finally:
            for event in held:
                event.set()

    assert client.portal is not None
    return client.portal.call(guarded)


def _edge(source: str, port: str, target: str, target_port: str) -> dict[str, str]:
    return {
        "id": f"{source}-{port}-{target}",
        "source_id": source,
        "source_port": port,
        "target_id": target,
        "target_port": target_port,
    }


def _node(ident: str, kind: str, name: str) -> dict[str, Any]:
    return {"id": ident, "kind": kind, "name": name, "config": {}}


GUARD = {"id": "g1", "name": "Watcher", "definition_id": "body"}


def _walk_with(*steps: tuple[str, str, str]) -> _Walk:
    """A walk whose snapshot holds the guard action ``body``: trigger, then the given nodes one after the other (kind, id, name), then the
    output. A failing node leaves by its fail output, which is wired to the next node."""
    nodes = [_node("trigger", NodeKind.TRIGGER, "Start")]
    nodes += [_node(ident, kind, name) for kind, ident, name in steps]
    nodes.append(_node("output", NodeKind.OUTPUT, "End"))
    edges = []
    for before, after in itertools.pairwise(nodes):
        edges.append(_edge(before["id"], Ports.OUT, after["id"], Ports.IN))
        edges.append(_edge(before["id"], Ports.PASS, after["id"], Ports.PASS))
        edges.append(_edge(before["id"], Ports.FAIL, after["id"], Ports.NEXT))
    definition = {"name": "Body", "nodes": nodes, "edges": edges}
    return _Walk("card", None, {"id": "pipe", "guard_definitions": {"body": definition}})


def test_a_guard_action_leaves_the_error_kind_of_the_run_alone(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The job failed a node with ``timeout``; the guard action's own node fails with ``unavailable``. The run's error kind stays what the job
    wrote, and a loop node of the guard action still reads the kind of the guard's own failure."""
    seen: list[str] = []

    async def probe(node: dict[str, Any], limits: Any, view: Any = None) -> NodeResult:
        return failed("the probe failed", kind="unavailable")

    async def each(node: dict[str, Any], limits: Any, view: Any = None) -> NodeResult:
        seen.append(view.arrival.error_kind)
        return NodeResult("pass")

    monkeypatch.setitem(EXECUTORS, NodeKind.TIMER, Registered(probe, True))
    monkeypatch.setitem(EXECUTORS, NodeKind.FOR_EACH, Registered(each, True))
    walk = _walk_with((NodeKind.TIMER, "probe", "Probe"), (NodeKind.FOR_EACH, "each", "Each"))
    walk.last_error_kind = "timeout"  # what the job's own node wrote

    passed, _reason = _on_loop(api, lambda: _GuardHooks(_engine(api), walk).run_body(GUARD, {}))

    assert passed is True
    assert seen == ["unavailable"]
    assert walk.last_error_kind == "timeout"


def test_a_guard_action_does_not_end_the_run_that_waits_for_an_answer(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The job's node has asked its question and set ``waiting``; the run ends after the step it is in. A guard action that finishes a node in
    that moment is not that step: it ends with its own result, and the run still waits."""

    async def step(node: dict[str, Any], limits: Any, view: Any = None) -> NodeResult:
        return NodeResult("pass", output="checked")

    monkeypatch.setitem(EXECUTORS, NodeKind.TIMER, Registered(step, True))
    walk = _walk_with((NodeKind.TIMER, "step", "Step"))
    walk.waiting = True

    async def body() -> tuple[bool, str]:
        return await _GuardHooks(_engine(api), walk).run_body(GUARD, {})

    try:
        result = _on_loop(api, body)
    except _RunWaitingError as error:
        pytest.fail(f"the guard action ended with the question of the run: {error}")

    assert result[0] is True
    assert walk.waiting is True


def _state_of(client: TestClient, execution_id: str) -> dict[str, Any]:
    settings = client.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        row = db.execute(
            "SELECT guard_state FROM executions WHERE id = ?", (execution_id,)
        ).fetchone()
    return json.loads(row[0]) if row and row[0] else {}


class Hold:
    """The node of a run waits for ``finish``; one session waits for ``release`` once the test has seen it ``reached``."""

    def __init__(self) -> None:
        self.finish = asyncio.Event()
        self.reached = asyncio.Event()
        self.release = asyncio.Event()

    async def timer(self, node: dict[str, Any], limits: Any, view: Any = None) -> NodeResult:
        await self.finish.wait()
        return NodeResult("pass")


@pytest.fixture
def hold(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> Generator[Hold, None, None]:
    found = Hold()
    monkeypatch.setitem(EXECUTORS, NodeKind.TIMER, Registered(found.timer, False))
    yield found
    found.finish.set()
    for task in api.get("/api/tasks").json():
        api.post(f"/api/tasks/{task['id']}/run/stop")
    wait_until(lambda: len(_engine(api)._slots.jobs), lambda n: n == 0, timeout=15)


def _running(client: TestClient) -> tuple[dict[str, Any], dict[str, Any]]:
    """A card whose run is on its only action, which waits: (the card, the run as it was started)."""
    pipeline = build_pipeline(client, stages=1, stage_name="Stage {}")
    link(client, pipeline, pipeline["stages"][0][1], build_definition(client, "Wait", seconds=1))
    task = make_task(client)
    started = post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_until(lambda: started["execution_id"] in _engine(client).monitors, bool)
    return task, started


class _Holding:
    """A session opener whose first session of one task waits for the test before it opens: the write of that task is on its way, with the
    state it has taken, and has not reached the database."""

    def __init__(self, engine: Any, hold: Hold, who: dict[str, Any]) -> None:
        self._opener = engine._session
        self._hold = hold
        self._who = who

    def __call__(self) -> Any:
        return _HeldSession(self._opener(), self._hold, self._who)


class _HeldSession:
    def __init__(self, inner: Any, hold: Hold, who: dict[str, Any]) -> None:
        self._inner, self._hold, self._who = inner, hold, who

    async def __aenter__(self) -> Any:
        if asyncio.current_task() is self._who.get("task") and not self._hold.reached.is_set():
            self._hold.reached.set()
            await self._hold.release.wait()
        return await self._inner.__aenter__()

    async def __aexit__(self, *error: Any) -> Any:
        return await self._inner.__aexit__(*error)


def test_the_later_heartbeat_is_the_state_that_stays_when_two_writes_overlap(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first heartbeat has taken its state and waits on its way to the database; the second heartbeat runs through. When the first one
    goes on, the stored state is still the second one's: an older state never replaces a newer one."""
    _task, started = _running(api)
    execution_id, engine = started["execution_id"], _engine(api)
    engine.guard_settings = GuardSettings(heartbeat_spacing_seconds=0)
    who: dict[str, Any] = {}
    monkeypatch.setattr(engine, "_session", _Holding(engine, hold, who))

    async def race() -> None:
        first = asyncio.create_task(engine.heartbeat(execution_id, "first"))
        who["task"] = first
        await hold.reached.wait()
        second = asyncio.create_task(engine.heartbeat(execution_id, "second"))
        await asyncio.wait({second}, timeout=1)  # it is through, or it waits for the first one
        hold.release.set()
        await asyncio.gather(first, second)

    _on_loop(api, race, hold.release)

    assert _state_of(api, execution_id)["heartbeat"]["note"] == "second"
    assert _state_of(api, execution_id)["heartbeat"]["count"] == 2


def test_a_firing_does_not_write_a_state_older_than_a_heartbeat_that_came_after_it(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A guard has fired and waits on its way to the database with the state of that moment; a heartbeat comes after it and is stored. The
    firing goes on: the stored state is the heartbeat's, not the older one of the firing."""
    _task, started = _running(api)
    execution_id, engine = started["execution_id"], _engine(api)
    engine.guard_settings = GuardSettings(heartbeat_spacing_seconds=0)
    monitor = engine.monitors[execution_id][1]
    who: dict[str, Any] = {}
    monkeypatch.setattr(engine, "_session", _Holding(engine, hold, who))
    firing = {"guard": "Watcher", "guard_id": "g1", "at": "2026-12-05T10:00:00+00:00"}

    async def race() -> None:
        fired = asyncio.create_task(monitor.hooks.fired(firing, monitor.dump()))
        who["task"] = fired
        await hold.reached.wait()
        beat = asyncio.create_task(engine.heartbeat(execution_id, "after"))
        await asyncio.wait({beat}, timeout=1)  # it is through, or it waits for the firing
        hold.release.set()
        await asyncio.gather(fired, beat)

    _on_loop(api, race, hold.release)

    assert (_state_of(api, execution_id)["heartbeat"] or {}).get("note") == "after"


def test_the_guard_of_an_old_run_does_not_cancel_the_job_of_the_next_run_of_the_card(
    api: TestClient, hold: Hold
) -> None:
    """The run was stopped; a check of its interval guard is still on its way and ends with a verdict that stops, after the next run of the same
    card has its job. The verdict reaches the old run's walk only: the new job goes on and the new run ends as done."""
    task, first = _running(api)
    engine = _engine(api)
    old = engine.monitors[first["execution_id"]][1].hooks
    assert api.post(f"/api/tasks/{task['id']}/run/stop").status_code == 200
    wait_until(lambda: len(engine._slots.jobs), lambda n: n == 0, timeout=15)
    second = post(api, f"/api/tasks/{task['id']}/run", pipeline_id=first["pipeline_id"])
    wait_until(lambda: second["execution_id"] in engine.monitors, bool)
    job = engine._slots.jobs[task["id"]]

    _on_loop(api, lambda: old.interrupt(Verdict("pause", "the old guard stops it")))

    assert job.cancelling() == 0
    hold.finish.set()
    run = wait_for_run(api, task, "done")
    assert run["execution_id"] == second["execution_id"]
