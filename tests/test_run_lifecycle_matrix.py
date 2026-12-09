"""The lifecycle of a run as a matrix: who ends it (the shutdown, the verdict of a guard, a stop), at which point of its job, and what is left in the
database and in the memory of the engine afterwards.

Every cell holds the job of the run at one point with an ``asyncio.Event`` (the first node, a node, the failure or the pause before and after the
commit that saves the end, the removal of the files, the end action), lets one of the three act, and then asserts the same things: the run row and
the execution say the same, the end action was applied once or not at all as the rule says, and no owner of the engine holds anything of the run
(no job, no tail, no mark, no place in the weighted quota, no open execution, no entry). The tests after the matrix are about what it cannot show:
an error in the end action, several starts and stops of one card, the place in the weighted quota across every kind of end, and a new engine on the
database an old one left (the run, the waiting run, the queued start and the end action that is not stored). Nothing is decided by a sleep.
"""

from __future__ import annotations

import asyncio
import sqlite3
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from openartifact import database
from openartifact.engine import executors, quota, runner
from openartifact.engine.executors import EXECUTORS, Registered
from openartifact.engine.results import NodeResult
from openartifact.engine.runner import RunEngine
from openartifact.exceptions import ArtifactError
from openartifact.guards.monitor import Verdict
from openartifact.models import NodeKind
from tests import test_start_cancel as base
from tests.engine_owner_support import _engine, _quota_settings
from tests.helpers import build_definition, build_pipeline, connect, link, make_task, node
from tests.test_start_cancel import (
    Ending,
    Hold,
    _executions,
    _flow,
    _held_action,
    _on_loop,
    _recorded_ends,
    _rows,
)

#: The fixtures of the start tests (a running application with a held action), used by name.
api = base.api
hold = base.hold

#: The turns of the loop after which a shutdown that has something to wait for is still running.
TURNS = 30

#: The end action every run of this file asks for.
_ARCHIVE = "archive"


async def _turns() -> None:
    for _ in range(TURNS):
        await asyncio.sleep(0)


def _id_of(run: Any) -> str:
    """The execution a start answered with."""
    assert run.execution_id is not None
    return str(run.execution_id)


def _left_over(engine: RunEngine, task_id: str, execution_id: str | None = None) -> dict[str, Any]:
    """What the owners of the engine still hold for the card or the execution (empty: nothing). One place reads the private owners."""
    slots, quota_gate, mirror = engine._slots, engine._quota_gate, engine._queue_mirror
    found: dict[str, Any] = {
        "jobs": dict(slots.jobs),
        "tails": slots.tails_snapshot(),
        "saved": set(slots.saved),
        "starting": set(slots.starting),
        "stopping": set(slots.stopping),
        "taken": set(slots.taken),
        "held_back": set(slots.held_back),
        "parked": dict(slots.parked),
        "places": quota_gate.used(),
        "place of the card": quota_gate.has(task_id),
        "monitors": dict(engine.monitors),
        "end action": engine.deferred(task_id),
        "open execution": execution_id is not None and engine._ends.is_open(execution_id),
        "queued": dict(mirror.queued),
        "waiting": dict(mirror.waiting),
        "queuing": set(mirror.queuing),
    }
    return {name: value for name, value in found.items() if value}


def _kinds_of_activity(client: TestClient, task: dict[str, Any]) -> list[str]:
    return [e["kind"] for e in client.get(f"/api/tasks/{task['id']}/activity").json()["items"]]


@dataclass
class Rig:
    """One run of one card, started and held at the point a phase names."""

    api: TestClient
    hold: Hold
    patch: pytest.MonkeyPatch
    task: dict[str, Any] = field(init=False)
    pipeline: dict[str, Any] = field(init=False)
    engine: RunEngine = field(init=False)
    applied: list[tuple[str, str]] = field(init=False)
    execution_id: str = ""
    job: asyncio.Task[None] | None = None
    hooks: Any = None
    closing: asyncio.Future[None] | None = None
    #: The events that hold the job, set by :meth:`let_go`; the ones the test must let go in any case are given to ``_on_loop`` too.
    held: list[asyncio.Event] = field(default_factory=list)
    reached: asyncio.Event = field(default_factory=asyncio.Event)
    #: What the phase that holds the job at the walk lets go of.
    gate: asyncio.Event = field(default_factory=asyncio.Event)
    monitored: asyncio.Event = field(default_factory=asyncio.Event)

    def __post_init__(self) -> None:
        self.task, self.pipeline, self.engine = (
            make_task(self.api),
            _flow(self.api),
            _engine(self.api),
        )
        self.applied = _recorded_ends(self.engine)
        self.held.append(self.hold.finish)
        real = self.engine._monitor

        def monitor(walk: Any) -> Any:
            made = real(walk)
            self.hooks = made.hooks  # what an interval guard calls, kept for a verdict after the monitor has left the engine
            self.monitored.set()
            return made

        self.patch.setattr(self.engine, "_monitor", monitor)

    async def begin(self) -> None:
        """Start the card, ask for its end action and wait until the job has made its guard monitor (every phase is after that)."""
        started = await self.engine.start(self.task["id"], self.pipeline["id"])
        self.execution_id = _id_of(started)
        self.engine.defer_to_end(self.task["id"], self.execution_id, _ARCHIVE)
        self.job = self.engine._slots.jobs[self.task["id"]]
        await self.monitored.wait()

    def let_go(self) -> None:
        for event in self.held:
            event.set()


# ── the points of a job at which it is held ──────────────────────────


async def _before_the_first_node(rig: Rig) -> None:
    real = rig.engine._walk

    async def walk(*args: Any) -> None:
        rig.reached.set()
        await rig.gate.wait()
        await real(*args)

    rig.held.append(rig.gate)
    rig.patch.setattr(rig.engine, "_walk", walk)
    await rig.begin()
    await rig.reached.wait()


async def _in_a_node(rig: Rig) -> None:
    in_action = _held_action(rig.hold, rig.patch)
    await rig.begin()
    await in_action.wait()


def _in_the_end_of(how: str, mode: str) -> Callable[[Rig], Awaitable[None]]:
    """The walk fails or is paused, and the write that ends the run is held ahead of its commit (``before``) or right behind it (``after``)."""

    async def phase(rig: Rig) -> None:
        ending = Ending(rig.engine, rig.patch, how, mode)
        rig.held.extend(ending.events)
        await rig.begin()
        await ending.in_walk.wait()
        ending.go.set()
        await ending.reached.wait()

    return phase


def _held_drop(rig: Rig) -> tuple[asyncio.Event, asyncio.Event]:
    """The removal of the files of the execution (a step of the end of every run) waits for the test, for its first call only."""
    reached, release = asyncio.Event(), asyncio.Event()
    original, held = rig.engine._drop_files, [False]

    async def drop_files(execution_id: str) -> None:
        if not held[0]:
            held[0] = True
            reached.set()
            await release.wait()
        await original(execution_id)

    rig.patch.setattr(rig.engine, "_drop_files", drop_files)
    rig.held.append(release)
    return reached, release


async def _in_the_removal_of_the_files_of_a_run_that_ended_by_itself(rig: Rig) -> None:
    in_action = _held_action(rig.hold, rig.patch)
    dropping, _ = _held_drop(rig)
    await rig.begin()
    await in_action.wait()
    rig.hold.finish.set()  # the run ends by itself: done is saved, its card is free, its task goes on with its last steps
    await dropping.wait()


async def _in_the_removal_of_the_files_of_a_paused_run(rig: Rig) -> None:
    ending = Ending(rig.engine, rig.patch, "paused", "after")
    rig.held.extend(ending.events)
    dropping, _ = _held_drop(rig)
    await rig.begin()
    await ending.in_walk.wait()
    ending.go.set()
    await ending.reached.wait()
    ending.release.set()  # the pause is saved, the job (which keeps its place until its last steps) goes on into them
    await dropping.wait()


async def _in_the_end_action(rig: Rig) -> None:
    in_action = _held_action(rig.hold, rig.patch)
    release = asyncio.Event()
    rig.held.append(release)

    async def on_run_end(task_id: str, action: str, actor: Any) -> None:
        rig.reached.set()
        await release.wait()
        rig.applied.append((task_id, action))

    rig.engine.on_run_end = on_run_end
    await rig.begin()
    await in_action.wait()
    rig.hold.finish.set()  # the run ends by itself and applies its end action, which is held
    await rig.reached.wait()


PHASES: dict[str, Callable[[Rig], Awaitable[None]]] = {
    "before the first node": _before_the_first_node,
    "in a node": _in_a_node,
    "in the failure before its commit": _in_the_end_of("failed", "before"),
    "in the failure after its commit": _in_the_end_of("failed", "after"),
    "in the pause before its commit": _in_the_end_of("paused", "before"),
    "in the pause after its commit": _in_the_end_of("paused", "after"),
    "in the removal of the files of a run that ended by itself": _in_the_removal_of_the_files_of_a_run_that_ended_by_itself,
    "in the removal of the files of a paused run": _in_the_removal_of_the_files_of_a_paused_run,
    "while the end action runs": _in_the_end_action,
}


# ── who ends it ──────────────────────────────────────────────────────


async def _shutdown(rig: Rig) -> str:
    rig.closing = asyncio.ensure_future(rig.engine.shutdown())
    await _turns()
    return WAITS if not rig.closing.done() else "returned"


def _verdict(kind: str) -> Callable[[Rig], Awaitable[str]]:
    async def act(rig: Rig) -> str:
        await rig.hooks.interrupt(Verdict(kind, "the guard ends it"))
        return "verdict given"

    return act


async def _stop(rig: Rig) -> str:
    try:
        return str((await rig.engine.stop(rig.task["id"])).status)
    except ArtifactError as refused:
        return f"{refused.status} {refused.message}"


CANCELLERS: dict[str, Callable[[Rig], Awaitable[str]]] = {
    "shutdown": _shutdown,
    "guard abort": _verdict("abort"),
    "guard pause": _verdict("pause"),
    "stop": _stop,
}

NOT_PROCESSED = "409 The artifact is not being processed"


@dataclass(frozen=True)
class Cell:
    """What a cell must come to: the run row and its execution, how often the end action was applied, and what the one who ended it was told. The
    shutdown of a job it cancels is told nothing (``-``: the time the job needs to end is not the question); the shutdown of a job it must wait for
    is still waiting after a number of turns."""

    status: str
    applied: int
    answer: str


#: A verdict that comes once the run is ending changes nothing: the run ends as it was ending.
IGNORED = "verdict given"
WAITS = "still waiting"


def _cell_of(status: str, answer: str = IGNORED) -> Cell:
    return Cell(status, 1, answer)


MATRIX: dict[tuple[str, str], Cell] = {}
for _phase in ("before the first node", "in a node"):
    MATRIX[_phase, "shutdown"] = Cell("running", 0, "-")
    MATRIX[_phase, "guard abort"] = _cell_of("failed")
    MATRIX[_phase, "guard pause"] = _cell_of("stopped")
    MATRIX[_phase, "stop"] = _cell_of("stopped", "stopped")
for _how, _status in (("failure", "failed"), ("pause", "stopped")):
    _before, _after = f"in the {_how} before its commit", f"in the {_how} after its commit"
    MATRIX[_before, "shutdown"] = Cell("running", 0, "-")
    MATRIX[_before, "guard abort"] = _cell_of(_status)
    MATRIX[_before, "guard pause"] = _cell_of(_status)
    MATRIX[_before, "stop"] = _cell_of("stopped", "stopped")
    MATRIX[_after, "shutdown"] = Cell(_status, 1, WAITS)
    MATRIX[_after, "guard abort"] = _cell_of(_status)
    MATRIX[_after, "guard pause"] = _cell_of(_status)
    # a failed run has left its job when its end is saved (its card is free): nothing to stop; a paused run keeps its job until its last steps
    MATRIX[_after, "stop"] = _cell_of(_status, NOT_PROCESSED)
for _phase, _status in (
    ("in the removal of the files of a run that ended by itself", "done"),
    ("in the removal of the files of a paused run", "stopped"),
    ("while the end action runs", "done"),
):
    MATRIX[_phase, "shutdown"] = Cell(_status, 1, WAITS)
    MATRIX[_phase, "guard abort"] = _cell_of(_status)
    MATRIX[_phase, "guard pause"] = _cell_of(_status)
    MATRIX[_phase, "stop"] = _cell_of(_status, NOT_PROCESSED)

CELLS = [
    pytest.param(phase, who, cell, id=f"{who} {phase}") for (phase, who), cell in MATRIX.items()
]


@pytest.mark.parametrize(("phase", "who", "cell"), CELLS)
def test_whoever_ends_a_run_at_any_point_of_its_job_leaves_the_database_and_the_memory_consistent(
    api: TestClient,
    hold: Hold,
    monkeypatch: pytest.MonkeyPatch,
    phase: str,
    who: str,
    cell: Cell,
) -> None:
    rig = Rig(api, hold, monkeypatch)
    seen: dict[str, Any] = {}

    async def race() -> None:
        await PHASES[phase](rig)
        seen["answer"] = await CANCELLERS[who](rig)
        rig.let_go()
        if rig.closing is not None:
            await asyncio.wait_for(rig.closing, 10)
            await asyncio.wait_for(
                rig.engine.shutdown(), 10
            )  # a second shutdown has nothing left to do
        assert rig.job is not None
        await asyncio.wait_for(asyncio.gather(rig.job, return_exceptions=True), 10)

    _on_loop(api, race, *rig.held)
    engine, task = rig.engine, rig.task
    assert [status for status, _ in _rows(api, task)] == [cell.status]
    assert _executions(api, task) == [cell.status]  # the row and its execution say the same
    assert len(rig.applied) == cell.applied
    assert rig.applied == [(task["id"], _ARCHIVE)] * cell.applied
    assert "end_action" not in _kinds_of_activity(
        api, task
    )  # nothing was applied that failed, nothing was refused
    if cell.answer != "-":
        assert seen["answer"] == cell.answer
    assert _left_over(engine, task["id"], rig.execution_id) == {}


# ── an error in the end action ───────────────────────────────────────


def _end_entries(client: TestClient, task: dict[str, Any]) -> list[dict[str, Any]]:
    items = client.get(f"/api/tasks/{task['id']}/activity").json()["items"]
    return [e for e in items if e["kind"] == "end_action"]


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (ArtifactError(409, "the card is locked"), "the card is locked"),
        (RuntimeError("a secret in a traceback"), "internal error, see the log"),
    ],
    ids=["a refusal", "an unexpected error"],
)
@pytest.mark.parametrize("ender", ["the run itself", "a stop"])
def test_an_error_in_the_end_action_is_noted_once_on_the_card_and_leaves_the_run_ended_and_nothing_held(
    api: TestClient,
    hold: Hold,
    monkeypatch: pytest.MonkeyPatch,
    ender: str,
    error: Exception,
    reason: str,
) -> None:
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    in_action = _held_action(hold, monkeypatch)
    asked: list[str] = []

    async def on_run_end(task_id: str, action: str, actor: Any) -> None:
        asked.append(action)
        raise error

    engine.on_run_end = on_run_end

    async def race() -> str:
        started = await engine.start(task["id"], pipeline["id"])
        engine.defer_to_end(task["id"], _id_of(started), _ARCHIVE)
        await in_action.wait()
        job = engine._slots.jobs[task["id"]]
        if ender == "a stop":
            await engine.stop(task["id"])
        else:
            hold.finish.set()
        await asyncio.wait_for(asyncio.gather(job, return_exceptions=True), 10)
        await engine.apply_end(
            task["id"], _id_of(started)
        )  # nothing is left to apply a second time
        return _id_of(started)

    execution_id = _on_loop(api, race, hold.finish)
    ended = "stopped" if ender == "a stop" else "done"
    assert [status for status, _ in _rows(api, task)] == [
        ended
    ]  # the run is over whatever the action did
    assert _executions(api, task) == [ended]
    assert asked == [_ARCHIVE]
    (entry,) = _end_entries(api, task)
    assert (entry["data"]["action"], entry["data"]["outcome"]) == (_ARCHIVE, "failed")
    assert (entry["data"]["reason"], entry["execution_id"]) == (reason, execution_id)
    assert _left_over(engine, task["id"], execution_id) == {}
    assert api.get(f"/api/tasks/{task['id']}").status_code == 200  # the card is still there
    started = api.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]})
    assert started.status_code == 201  # and free to run again


# ── several starts and stops of one card ─────────────────────────────


def test_parallel_starts_of_one_card_make_one_run_one_job_and_take_one_place(
    api: TestClient, hold: Hold
) -> None:
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)

    async def race() -> tuple[list[Any], dict[str, Any]]:
        results = await asyncio.gather(
            *(engine.start(task["id"], pipeline["id"]) for _ in range(5)), return_exceptions=True
        )
        marks = {
            "jobs": set(engine._slots.jobs),
            "starting": set(engine._slots.starting),
            "queued": dict(engine._queue_mirror.queued),
            "used": engine._quota_gate.used(),
            "weight": engine._quota_gate.weights[quota.CLAUDE_CODE],
        }
        return results, marks

    results, marks = _on_loop(api, race, hold.finish)
    refused = [r for r in results if isinstance(r, ArtifactError)]
    assert len(results) - len(refused) == 1
    assert [(r.status, r.message) for r in refused] == [
        (409, "The artifact is already being processed")
    ] * 4
    assert [status for status, _ in _rows(api, task)] == ["running"]
    assert _executions(api, task) == ["running"]
    assert marks["jobs"] == {task["id"]} and marks["starting"] == set() and marks["queued"] == {}
    assert marks["used"] == marks["weight"]  # one place, not five


def test_parallel_stops_of_one_card_end_its_run_once_and_apply_its_end_action_once(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch
) -> None:
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    in_action = _held_action(hold, monkeypatch)
    applied = _recorded_ends(engine)

    async def race() -> tuple[list[Any], str]:
        started = await engine.start(task["id"], pipeline["id"])
        engine.defer_to_end(task["id"], _id_of(started), _ARCHIVE)
        await in_action.wait()
        results = await asyncio.gather(
            *(engine.stop(task["id"]) for _ in range(5)), return_exceptions=True
        )
        return results, _id_of(started)

    results, execution_id = _on_loop(api, race, hold.finish)
    refused = [r for r in results if isinstance(r, ArtifactError)]
    assert len(results) - len(refused) == 1  # one stop ended the run
    assert [(r.status, r.message) for r in refused] == [
        (409, "The artifact is already being stopped")
    ] * 4
    assert [status for status, _ in _rows(api, task)] == ["stopped"]
    assert _executions(api, task) == ["stopped"]
    assert applied == [(task["id"], _ARCHIVE)]
    assert _left_over(engine, task["id"], execution_id) == {}


@pytest.mark.parametrize("order", ["start first", "stop first"])
def test_a_start_and_a_stop_of_one_card_in_the_same_turn_leave_the_card_in_one_consistent_state(
    api: TestClient, hold: Hold, order: str
) -> None:
    """A start that comes first marks the card, so the stop is refused and the run goes on; a stop that comes first marks the card, so the start
    is refused and nothing is made. Either way no mark is left."""
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)

    async def race() -> list[Any]:
        calls = [engine.start(task["id"], pipeline["id"]), engine.stop(task["id"])]
        return list(
            await asyncio.gather(
                *(calls if order == "start first" else calls[::-1]), return_exceptions=True
            )
        )

    results = _on_loop(api, race, hold.finish)
    errors = {type(r).__name__: r for r in results}
    assert all(isinstance(r, ArtifactError) or r.status == "running" for r in results)
    if order == "start first":
        assert [status for status, _ in _rows(api, task)] == ["running"]
        assert errors["ArtifactError"].message == "The artifact is just being started"
        assert set(engine._slots.jobs) == {task["id"]}
    else:
        assert _rows(api, task) == []
        assert all(isinstance(r, ArtifactError) for r in results)
        assert engine._slots.jobs == {}
        assert engine._quota_gate.used() == 0
    slots = engine._slots
    assert (slots.starting, slots.stopping, slots.taken, slots.held_back) == (
        set(),
        set(),
        set(),
        set(),
    )


# ── idempotence ──────────────────────────────────────────────────────


def test_a_second_stop_and_a_second_apply_of_the_end_action_change_nothing(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch
) -> None:
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    in_action = _held_action(hold, monkeypatch)
    applied = _recorded_ends(engine)
    seen: dict[str, Any] = {}

    async def race() -> None:
        started = await engine.start(task["id"], pipeline["id"])
        engine.defer_to_end(task["id"], _id_of(started), _ARCHIVE)
        await in_action.wait()
        await engine.stop(task["id"])
        seen["before"] = _rows(api, task), _executions(api, task)
        with pytest.raises(ArtifactError, match="not being processed"):
            await engine.stop(task["id"])
        await engine.apply_end(task["id"], _id_of(started))
        await engine.apply_end(task["id"], _id_of(started))
        seen["after"] = _rows(api, task), _executions(api, task)

    _on_loop(api, race, hold.finish)
    assert seen["before"] == seen["after"]
    assert seen["after"][1] == ["stopped"]
    assert applied == [(task["id"], _ARCHIVE)]
    assert _left_over(engine, task["id"]) == {}


# ── the place in the weighted quota ──────────────────────────────────

HEAVY, PLAIN = "Heavy", "Plain"


class Gates:
    """Every timer node waits for a permit of its card: the test decides when an action ends, and says when an action has begun."""

    def __init__(self) -> None:
        self._permits: dict[str, asyncio.Semaphore] = {}
        self._entries: dict[tuple[str, int], asyncio.Event] = {}
        self._count: Counter[str] = Counter()
        self.breaks: set[str] = set()

    def _permit_of(self, task_id: str) -> asyncio.Semaphore:
        return self._permits.setdefault(task_id, asyncio.Semaphore(0))

    def permit(self, task: dict[str, Any]) -> None:
        self._permit_of(task["id"]).release()

    def entry(self, task: dict[str, Any], number: int) -> asyncio.Event:
        """Set when the ``number``-th timer node of the card has begun (the nodes of its runs are counted together)."""
        return self._entries.setdefault((task["id"], number), asyncio.Event())

    async def timer(self, node: dict[str, Any], limits: Any, view: Any = None) -> NodeResult:
        task_id = view.task_id if view is not None else ""
        self._count[task_id] += 1
        self._entries.setdefault((task_id, self._count[task_id]), asyncio.Event()).set()
        await self._permit_of(task_id).acquire()
        if task_id in self.breaks:
            raise RuntimeError("the action broke")
        return NodeResult("pass")


@pytest.fixture
def gates(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> Gates:
    found = Gates()
    monkeypatch.setitem(EXECUTORS, NodeKind.TIMER, Registered(found.timer, False))
    return found


def _two_stage_flow(client: TestClient) -> dict[str, Any]:
    """A pipeline whose first action has no agent and whose second one holds a place of Claude Code (the ``hold`` fixture says which)."""
    pipeline = build_pipeline(client, stages=2, stage_name="Stage {}")
    link(client, pipeline, pipeline["stages"][0][1], build_definition(client, PLAIN, seconds=1))
    link(client, pipeline, pipeline["stages"][1][1], build_definition(client, HEAVY, seconds=1))
    return pipeline


@dataclass
class Ledgers:
    """How often a place was taken and given back (a release that found nothing to give back is not counted), by card."""

    taken: Counter[str] = field(default_factory=Counter)
    given: Counter[str] = field(default_factory=Counter)


def _count_places(engine: RunEngine, patch: pytest.MonkeyPatch) -> Ledgers:
    counts, gate = Ledgers(), engine._quota_gate
    real_reserve, real_release = gate.reserve, gate.release

    def reserve(key: str, action_id: str, kind: str, weight: Decimal) -> bool:
        found = real_reserve(key, action_id, kind, weight)
        if found and weight > 0:
            counts.taken[key] += 1
        return found

    def release(key: str) -> bool:
        found = real_release(key)
        if found:
            counts.given[key] += 1
        return found

    patch.setattr(gate, "reserve", reserve)
    patch.setattr(gate, "release", release)
    return counts


ENDERS = {
    "the run is done": ("done", "done"),
    "a node of the run fails": ("failed", "failed"),
    "a guard aborts the run": ("failed", "failed"),
    "a guard pauses the run": ("stopped", "stopped"),
    "the run is stopped": ("stopped", "stopped"),
    "the engine shuts down": ("running", "running"),
}


@pytest.mark.parametrize("how", list(ENDERS))
def test_the_place_of_a_run_in_the_quota_goes_back_exactly_once_and_never_takes_the_place_of_another_card(
    api: TestClient, hold: Hold, gates: Gates, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    first, other, pipeline, engine = make_task(api), make_task(api), _flow(api), _engine(api)
    gate, counts = engine._quota_gate, _count_places(engine, monkeypatch)
    hooks: dict[str, Any] = {}
    real_monitor = engine._monitor

    def monitor(walk: Any) -> Any:
        made = real_monitor(walk)
        hooks[walk.task_id] = made.hooks
        return made

    monkeypatch.setattr(engine, "_monitor", monitor)
    seen: dict[str, Any] = {}

    async def race() -> None:
        await engine.start(first["id"], pipeline["id"])
        await engine.start(other["id"], pipeline["id"])
        await gates.entry(first, 1).wait()
        await gates.entry(other, 1).wait()
        weight = Decimal(str(gate.weights[quota.CLAUDE_CODE]))
        seen["both held"] = gate.used() == 2 * weight
        job_first, job_other = engine._slots.jobs[first["id"]], engine._slots.jobs[other["id"]]
        if how == "the run is done":
            gates.permit(first)
        elif how == "a node of the run fails":
            gates.breaks.add(first["id"])
            gates.permit(first)
        elif how in ("a guard aborts the run", "a guard pauses the run"):
            kind = "abort" if how == "a guard aborts the run" else "pause"
            await hooks[first["id"]].interrupt(Verdict(kind, "the guard ends it"))
        elif how == "the run is stopped":
            await engine.stop(first["id"])
        else:
            await engine.shutdown()
        ended = [job_first, job_other] if how == "the engine shuts down" else [job_first]
        await asyncio.wait_for(asyncio.gather(*ended, return_exceptions=True), 10)
        seen["after the first"] = (
            dict(counts.given),
            gate.used() == (0 if how == "the engine shuts down" else weight),
            gate.has(other["id"]),
        )
        if how != "the engine shuts down":
            gates.permit(other)
            await asyncio.wait_for(asyncio.gather(job_other, return_exceptions=True), 10)

    _on_loop(api, race, hold.finish)
    assert seen["both held"]
    if how == "the engine shuts down":
        assert seen["after the first"] == ({first["id"]: 1, other["id"]: 1}, True, False)
    else:
        assert seen["after the first"] == (
            {first["id"]: 1},
            True,
            True,
        )  # the other card keeps its place
    assert dict(counts.taken) == {first["id"]: 1, other["id"]: 1}
    assert dict(counts.given) == {
        first["id"]: 1,
        other["id"]: 1,
    }  # every place taken went back once
    assert engine._quota_gate.used() == 0
    assert [status for status, _ in _rows(api, first)] == [ENDERS[how][0]]
    assert _executions(api, first) == [ENDERS[how][1]]
    assert _left_over(engine, first["id"]) == {}


# ── a new engine on the same database (the process was restarted) ────


def _new_engine(client: TestClient) -> RunEngine:
    """The engine of a process that starts on the database the old one left: nothing of the old memory, and no wake-up until it is asked for."""
    bus = client.app.state.event_bus  # type: ignore[attr-defined]
    return RunEngine(bus, database.new_session, max_runs=8)


def _table(client: TestClient, table: str) -> list[tuple[Any, ...]]:
    """Every column of every row of a table, in a fixed order (what a second look must find unchanged)."""
    settings = client.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        return list(db.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall())


def _ended_as(client: TestClient, execution_id: str) -> tuple[Any, ...]:
    settings = client.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        row = db.execute(
            "SELECT e.status, e.end_cause, r.status, r.note FROM executions e "
            "JOIN pipeline_runs r ON r.execution_id = e.id WHERE e.id = ?",
            (execution_id,),
        ).fetchone()
    return tuple(row)


async def _job_of(
    engine: RunEngine, task: dict[str, Any], begun: asyncio.Event
) -> asyncio.Task[None]:
    """The job of the card once its next action has begun."""
    await asyncio.wait_for(begun.wait(), 10)
    return engine._slots.jobs[task["id"]]


def _uncontrolled(events: Any) -> list[list[str]]:
    """The ids the system announced as ended without a stop, one list per announcement, since the last time this was read."""
    found = []
    while not events.empty():
        event = events.get_nowait()
        if event is not None and event.type == "executions.uncontrolled":
            found.append(event.data["ids"])
    return found


def test_a_run_that_was_running_when_the_process_ended_is_interrupted_by_the_next_engine_and_recover_does_it_once(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The old process ends while a run works (the shutdown cancels its job; a kill leaves the database the same way): the row says ``running``
    and the end action asked for was only in memory. The new engine ends the run as interrupted, knows no end action, and a second ``recover`` finds
    nothing to do."""
    task, pipeline, old = make_task(api), _flow(api), _engine(api)
    in_action = _held_action(hold, monkeypatch)
    old_applied = _recorded_ends(old)
    events = api.app.state.event_bus.subscribe()  # type: ignore[attr-defined]
    seen: dict[str, Any] = {}

    async def race() -> None:
        started = await old.start(task["id"], pipeline["id"])
        old.defer_to_end(task["id"], _id_of(started), "delete")
        await in_action.wait()
        await old.shutdown()
        seen["execution"] = _id_of(started)
        seen["left by the old process"] = _ended_as(api, seen["execution"])
        _uncontrolled(events)
        new = _new_engine(api)
        seen["new applied"] = _recorded_ends(new)
        await new.recover()
        seen["after the first recover"] = _ended_as(api, seen["execution"])
        seen["tables after the first recover"] = (
            _table(api, "pipeline_runs"),
            _table(api, "executions"),
        )
        seen["announced first"] = _uncontrolled(events)
        await new.recover()
        seen["tables after the second recover"] = (
            _table(api, "pipeline_runs"),
            _table(api, "executions"),
        )
        seen["announced second"] = _uncontrolled(events)
        seen["new engine"] = (
            new.deferred(task["id"]),
            _left_over(new, task["id"], seen["execution"]),
        )
        seen["a new run is possible"] = (await new.start(task["id"], pipeline["id"])).status
        await new.shutdown()

    _on_loop(api, race, hold.finish)
    assert seen["left by the old process"][:3] == ("running", None, "running")
    assert seen["after the first recover"] == (
        "stopped",
        "restart",
        "stopped",
        "Interrupted by restart",
    )
    assert seen["announced first"] == [[seen["execution"]]]
    assert seen["tables after the second recover"] == seen["tables after the first recover"]
    assert seen["announced second"] == []
    assert seen["new engine"] == (None, {})
    assert (old_applied, seen["new applied"]) == (
        [],
        [],
    )  # the end action was in memory and is gone with it
    assert seen["a new run is possible"] == "running"
    assert api.get(f"/api/tasks/{task['id']}").status_code == 200  # the card stays


def test_a_new_engine_leaves_a_run_whose_end_was_saved_as_it_is_and_applies_no_end_action_of_it(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The window between the saved end and the applied action: the old process ends (at the deadline of its shutdown) while the end action has
    not been done. The run is ``done`` and stays so, the entry is not stored, so the new engine has nothing to apply."""
    task, pipeline, old = make_task(api), _flow(api), _engine(api)
    in_action = _held_action(hold, monkeypatch)
    release, reached = asyncio.Event(), asyncio.Event()
    monkeypatch.setattr(runner, "_START_WAIT_SECONDS", 0.05)
    applied: list[str] = []

    async def on_run_end(task_id: str, action: str, actor: Any) -> None:
        reached.set()
        await release.wait()
        applied.append(action)

    old.on_run_end = on_run_end
    seen: dict[str, Any] = {}

    async def race() -> None:
        started = await old.start(task["id"], pipeline["id"])
        old.defer_to_end(task["id"], _id_of(started), "delete")
        await in_action.wait()
        job = old._slots.jobs[task["id"]]
        hold.finish.set()
        await reached.wait()  # done is saved, the end action is being done
        await old.shutdown()  # returns at its deadline, the task is still in its last step
        seen["before"] = _table(api, "pipeline_runs"), _table(api, "executions")
        new = _new_engine(api)
        seen["new applied"] = _recorded_ends(new)
        await new.recover()
        seen["after"] = _table(api, "pipeline_runs"), _table(api, "executions")
        seen["new engine"] = (new.deferred(task["id"]), _left_over(new, task["id"]))
        release.set()
        await asyncio.wait_for(asyncio.gather(job, return_exceptions=True), 10)
        await new.shutdown()

    _on_loop(api, race, release, hold.finish)
    assert seen["before"] == seen["after"]
    assert [status for status, _ in _rows(api, task)] == ["done"]
    assert seen["new applied"] == []
    assert seen["new engine"] == (None, {})


def test_a_restart_ends_what_ran_keeps_what_waited_and_the_new_engine_goes_on_with_it_without_the_end_action(
    api: TestClient, hold: Hold, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three cards: a run that holds the place of the quota, a run that waits for it in the middle of its pipeline, and a start that waits in the
    queue behind it. After the restart the first is interrupted; the other two are in the memory of the new engine before any wake-up, and the
    first wake-up lets the waiting run go on as the same execution and then the queued start. The end action the waiting run had asked for is gone."""
    holder, waiter, queued = (
        make_task(api, "Holder"),
        make_task(api, "Waiter"),
        make_task(api, "Queued"),
    )
    one, two, old = _flow(api), _two_stage_flow(api), _engine(api)
    old.set_quota(_quota_settings(1.0, 0.75, 0.75, 0.25))
    stored, old_applied = asyncio.Event(), _recorded_ends(old)
    real_store = old._store_waiting

    async def store_waiting(*args: Any, **kwargs: Any) -> None:
        await real_store(*args, **kwargs)
        stored.set()

    monkeypatch.setattr(old, "_store_waiting", store_waiting)
    seen: dict[str, Any] = {}

    async def race() -> None:
        held_run = await old.start(holder["id"], one["id"])
        await gates.entry(holder, 1).wait()
        wait_run = await old.start(waiter["id"], two["id"])
        old.defer_to_end(waiter["id"], _id_of(wait_run), "delete")
        await gates.entry(waiter, 1).wait()
        gates.permit(
            waiter
        )  # its first action has no agent and ends: its second needs a place that is not free
        await stored.wait()
        queue_run = await old.start(queued["id"], one["id"])
        seen["queued"] = queue_run.status
        await old.shutdown()
        seen["rows of the old process"] = [_ended_as(api, _id_of(wait_run))]
        new = _new_engine(api)
        seen["new applied"] = _recorded_ends(new)
        await new.recover()
        seen["after recover"] = (
            _ended_as(api, _id_of(wait_run)),
            _executions(api, waiter),
            _executions(api, queued),
        )
        seen["memory"] = (
            dict(new._queue_mirror.waiting) == {waiter["id"]: _id_of(wait_run)},
            dict(new._queue_mirror.queued) == {queued["id"]: _id_of(queue_run)},
            dict(new._slots.jobs),
            new._quota_gate.used(),
            new.deferred(waiter["id"]),
        )
        new.set_quota(
            _quota_settings(1.0, 0.75, 0.75, 0.25)
        )  # the quota is read after the recovery; it asks for the first wake-up
        job_waiter = await _job_of(
            new, waiter, gates.entry(waiter, 2)
        )  # the waiting run goes on and begins its second action
        seen["going on"] = (
            set(new._slots.jobs) == {waiter["id"]},
            dict(new._queue_mirror.waiting),
            dict(new._queue_mirror.queued) == {queued["id"]: _id_of(queue_run)},
            new._quota_gate.used(),
        )
        gates.permit(waiter)
        await asyncio.wait_for(asyncio.gather(job_waiter, return_exceptions=True), 10)
        job_queued = await _job_of(
            new, queued, gates.entry(queued, 1)
        )  # the place went back: the wake-up that follows lets it go
        gates.permit(queued)
        await asyncio.wait_for(asyncio.gather(job_queued, return_exceptions=True), 10)
        seen["end"] = (_left_over(new, waiter["id"]), _left_over(new, queued["id"]))
        await new.shutdown()
        seen["ids"] = (
            _id_of(wait_run),
            _id_of(queue_run),
            _id_of(held_run),
        )

    _on_loop(api, race, hold.finish)
    waiting_id, queued_id, held_id = seen["ids"]
    assert seen["queued"] == "queued"
    assert seen["rows of the old process"][0][:3] == (
        "waiting",
        None,
        "running",
    )  # the run row stays running while it waits
    assert seen["after recover"] == (
        ("waiting", None, "running", None),
        ["waiting"],
        ["queued"],
    )
    assert seen["memory"] == (True, True, {}, Decimal(0), None)
    assert seen["going on"] == (True, {}, True, Decimal("0.75"))
    assert _ended_as(api, held_id) == ("stopped", "restart", "stopped", "Interrupted by restart")
    assert (_ended_as(api, waiting_id)[0], _ended_as(api, queued_id)[0]) == ("done", "done")
    assert (
        len(_executions(api, waiter)) == 1
    )  # the waiting run went on as the same execution, it did not start a second one
    assert (old_applied, seen["new applied"]) == (
        [],
        [],
    )  # the delete the waiting run asked for was not stored
    assert api.get(f"/api/tasks/{waiter['id']}").status_code == 200  # its card stays
    assert seen["end"] == ({}, {})


def test_a_wake_up_of_a_waiting_run_that_fails_keeps_its_entry_and_gives_its_place_back_once(
    api: TestClient, hold: Hold, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    holder, waiter, one, two, engine = (
        make_task(api, "Holder"),
        make_task(api, "Waiter"),
        _flow(api),
        _two_stage_flow(api),
        _engine(api),
    )
    engine.set_quota(_quota_settings(1.0, 0.75, 0.75, 0.25))
    counts, stored, failed = _count_places(engine, monkeypatch), asyncio.Event(), asyncio.Event()
    real_store, real_resume, tries = engine._store_waiting, engine._resume, []
    seen: dict[str, Any] = {}

    async def store_waiting(*args: Any, **kwargs: Any) -> None:
        await real_store(*args, **kwargs)
        stored.set()

    async def resume(entry: Any) -> None:
        tries.append(entry.execution_id)
        if len(tries) == 1:
            failed.set()
            raise RuntimeError("the database did not answer")
        # the second try: the first one gave its place back, and this one has taken it again
        seen["at the second try"] = (
            dict(counts.given),
            dict(counts.taken),
            dict(engine._queue_mirror.waiting),
        )
        await real_resume(entry)

    monkeypatch.setattr(engine, "_store_waiting", store_waiting)
    monkeypatch.setattr(engine, "_resume", resume)

    async def race() -> None:
        await engine.start(holder["id"], one["id"])
        await gates.entry(holder, 1).wait()
        waiting = await engine.start(waiter["id"], two["id"])
        await gates.entry(waiter, 1).wait()
        gates.permit(waiter)
        await stored.wait()
        seen["execution"] = _id_of(waiting)
        gates.permit(
            holder
        )  # the place goes back and the wake-up that follows tries the waiting run, which fails
        await failed.wait()
        await engine.wake()  # waits for that wake-up to end (one at a time), then tries again
        job = await _job_of(engine, waiter, gates.entry(waiter, 2))
        gates.permit(waiter)
        await asyncio.wait_for(asyncio.gather(job, return_exceptions=True), 10)

    _on_loop(api, race, hold.finish)
    assert tries == [seen["execution"]] * 2
    assert seen["at the second try"] == (
        {holder["id"]: 1, waiter["id"]: 1},
        {holder["id"]: 1, waiter["id"]: 2},
        {waiter["id"]: seen["execution"]},  # the entry stayed
    )
    assert dict(counts.given) == {holder["id"]: 1, waiter["id"]: 2}
    assert [status for status, _ in _rows(api, waiter)] == ["done"]
    assert _rows(api, waiter)[0][1] == seen["execution"]  # the same execution, not a second one
    assert _left_over(engine, waiter["id"]) == {}


# ── what a stop that takes a job in its last steps leaves behind ─────


def test_a_stop_that_takes_the_job_of_a_paused_run_in_its_last_steps_wakes_the_queue_for_the_place_it_frees(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig, waiting = Rig(api, hold, monkeypatch), make_task(api)
    assert api.put("/api/settings/personal", json={"max_parallel_executions": 1}).status_code == 200
    begun, waker = asyncio.Event(), rig.engine._waker
    real_start_entry = waker._start_entry

    async def start_entry(entry: Any) -> Any:
        begun.set()
        return await real_start_entry(entry)

    monkeypatch.setattr(waker, "_start_entry", start_entry)
    seen: dict[str, Any] = {}

    async def race() -> None:
        await _in_the_removal_of_the_files_of_a_paused_run(rig)
        seen["queued"] = (await rig.engine.start(waiting["id"], rig.pipeline["id"])).status
        await asyncio.gather(
            *waker.wakes
        )  # the wake-up the queueing asked for finds no place and leaves the entry
        seen["before the stop"] = begun.is_set()
        seen["answer"] = await _stop(
            rig
        )  # takes the job out of its last steps, before it gave its place back or woke anybody
        # the queue is woken by the stop, not by the check every 30 seconds: that one has run at the start of the application only
        await asyncio.wait_for(begun.wait(), 5)
        rig.let_go()
        assert rig.job is not None
        await asyncio.wait_for(asyncio.gather(rig.job, return_exceptions=True), 10)

    _on_loop(api, race, *rig.held)
    assert (seen["queued"], seen["before the stop"]) == ("queued", False)
    assert seen["answer"] == NOT_PROCESSED


def _read_locked_once(engine: RunEngine, patch: pytest.MonkeyPatch) -> list[int]:
    """The next ``read`` of the engine finds the database locked, the ones after it do not; the list counts the calls."""
    calls: list[int] = []
    real = engine.read

    async def read(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == 1:
            raise OperationalError(
                "SELECT pipeline_runs", {}, sqlite3.OperationalError("database is locked")
            )
        return await real(*args, **kwargs)

    patch.setattr(engine, "read", read)
    return calls


def _published(engine: RunEngine, patch: pytest.MonkeyPatch) -> list[str]:
    """The names of the events the engine sends from now on."""
    names: list[str] = []
    real = engine._bus.publish

    def publish(name: str, *args: Any, **kwargs: Any) -> Any:
        names.append(name)
        return real(name, *args, **kwargs)

    patch.setattr(engine._bus, "publish", publish)
    return names


def test_a_stop_whose_answer_could_not_be_read_is_not_repeated_and_is_not_refused(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(api, hold, monkeypatch)
    seen: dict[str, Any] = {}
    monkeypatch.setattr(runner, "_STOP_WRITE_PAUSE_SECONDS", 0)

    async def race() -> None:
        await _in_a_node(rig)
        seen["calls"] = _read_locked_once(rig.engine, monkeypatch)
        seen["events"] = _published(rig.engine, monkeypatch)
        seen["answer"] = str((await rig.engine.stop(rig.task["id"])).status)
        rig.let_go()
        assert rig.job is not None
        await asyncio.wait_for(asyncio.gather(rig.job, return_exceptions=True), 10)

    _on_loop(api, race, *rig.held)
    assert seen["answer"] == "stopped"
    assert "run.updated" in seen["events"]
    assert rig.applied == [(rig.task["id"], _ARCHIVE)]
    assert [status for status, _ in _rows(api, rig.task)] == ["stopped"]
    assert _left_over(rig.engine, rig.task["id"], rig.execution_id) == {}


def test_a_stop_of_a_waiting_run_whose_answer_could_not_be_read_still_applies_its_end_action(
    api: TestClient, hold: Hold, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    holder, waiter, one, two, engine = (
        make_task(api, "Holder"),
        make_task(api, "Waiter"),
        _flow(api),
        _two_stage_flow(api),
        _engine(api),
    )
    engine.set_quota(_quota_settings(1.0, 0.75, 0.75, 0.25))
    applied, stored = _recorded_ends(engine), asyncio.Event()
    seen: dict[str, Any] = {}
    real_store = engine._store_waiting
    monkeypatch.setattr(runner, "_STOP_WRITE_PAUSE_SECONDS", 0)

    async def store_waiting(*args: Any, **kwargs: Any) -> None:
        await real_store(*args, **kwargs)
        stored.set()

    monkeypatch.setattr(engine, "_store_waiting", store_waiting)

    async def race() -> None:
        await engine.start(holder["id"], one["id"])
        await gates.entry(holder, 1).wait()
        waiting = await engine.start(waiter["id"], two["id"])
        engine.defer_to_end(waiter["id"], _id_of(waiting), _ARCHIVE)
        await gates.entry(waiter, 1).wait()
        gates.permit(waiter)
        await stored.wait()
        seen["calls"] = _read_locked_once(engine, monkeypatch)
        seen["events"] = _published(engine, monkeypatch)
        seen["answer"] = str((await engine.stop(waiter["id"])).status)
        seen["end action left"] = engine._ends.is_open(_id_of(waiting))
        gates.permit(holder)

    _on_loop(api, race, hold.finish)
    assert seen["answer"] == "stopped"
    assert "run.updated" in seen["events"]
    assert applied == [(waiter["id"], _ARCHIVE)]
    assert seen["end action left"] is False
    assert [status for status, _ in _rows(api, waiter)] == ["stopped"]


def test_the_emergency_stop_leaves_a_paused_run_whose_end_is_saved_to_finish_its_last_steps(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(api, hold, monkeypatch)
    dropped: list[str] = []
    seen: dict[str, Any] = {}
    real_drop = rig.engine._drop_files

    async def record_drop(execution_id: str) -> None:
        await real_drop(execution_id)
        dropped.append(execution_id)

    monkeypatch.setattr(rig.engine, "_drop_files", record_drop)

    async def race() -> None:
        await _in_the_removal_of_the_files_of_a_paused_run(rig)
        seen["aborted"] = await rig.engine.set_stop(True)
        rig.let_go()
        assert rig.job is not None
        await asyncio.wait_for(asyncio.gather(rig.job, return_exceptions=True), 10)
        seen["cancelled"] = rig.job.cancelled()
        await rig.engine.set_stop(False)

    _on_loop(api, race, *rig.held)
    assert seen == {"aborted": 0, "cancelled": False}
    assert dropped == [rig.execution_id]  # its last steps were done, not cut off
    assert rig.applied == [(rig.task["id"], _ARCHIVE)]
    assert [status for status, _ in _rows(api, rig.task)] == ["stopped"]
    assert _left_over(rig.engine, rig.task["id"], rig.execution_id) == {}


def test_the_stop_of_a_new_run_does_not_take_the_end_action_of_the_earlier_run_of_the_card_that_is_still_finishing(
    api: TestClient, hold: Hold, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    applied = _recorded_ends(engine)
    reached = [asyncio.Event(), asyncio.Event()]
    release = [asyncio.Event(), asyncio.Event()]
    calls: list[int] = []
    real_drop = engine._drop_files

    async def drop_files(execution_id: str) -> None:
        number = len(calls)
        calls.append(number)
        if number < 2:  # the first call is the earlier run's, the second the cancelled new run's
            reached[number].set()
            await release[number].wait()
        await real_drop(execution_id)

    monkeypatch.setattr(engine, "_drop_files", drop_files)
    seen: dict[str, Any] = {}

    async def race() -> None:
        earlier = await engine.start(task["id"], pipeline["id"])
        engine.defer_to_end(task["id"], _id_of(earlier), _ARCHIVE)
        await gates.entry(task, 1).wait()
        gates.permit(
            task
        )  # the earlier run ends by itself: its end is saved, its card is free, its last steps wait
        await reached[0].wait()
        earlier_job = engine._slots.tails_snapshot()
        await engine.start(task["id"], pipeline["id"])
        await gates.entry(task, 2).wait()
        stopping = asyncio.ensure_future(
            engine.stop(task["id"])
        )  # takes the new run's job, which waits in its last steps
        await reached[1].wait()
        release[0].set()  # the earlier run goes on while the stop of the new one is on its way
        await asyncio.wait_for(asyncio.gather(*earlier_job), 10)
        seen["applied while the stop is on its way"] = list(applied)
        release[1].set()
        await asyncio.wait_for(stopping, 10)

    _on_loop(api, race, hold.finish, *release)
    assert seen["applied while the stop is on its way"] == [(task["id"], _ARCHIVE)]
    assert applied == [(task["id"], _ARCHIVE)]
    assert _left_over(engine, task["id"]) == {}


# ── a stop during the wait of a Timer of a pipeline (ADR-168) ────────

#: Where the Timer sits: between the actions of a stage, or on the line between the stages.
WAIT_PLACES = ["in a stage", "between the stages"]


def _a_pipeline_that_waits(client: TestClient, place: str) -> dict[str, Any]:
    """Two stages with a Timer of a day, in the first stage or between the stages: a run that waits as long as nobody stops it."""
    pipeline = build_pipeline(client, stages=2)
    (first, action), (second, _) = pipeline["stages"]
    if place == "in a stage":
        wait = node(client, pipeline, "timer", seconds=86400, stage_id=first["id"], x=220, y=48)
        connect(client, pipeline, action, "pass", wait, "in")
        connect(client, pipeline, wait, "out", first, "end")
    else:
        wait = node(client, pipeline, "timer", seconds=86400, x=400, y=40)
        connect(client, pipeline, first, "end", wait, "in")
        connect(client, pipeline, wait, "out", second, "start")
    return pipeline


def _the_real_timer(patch: pytest.MonkeyPatch) -> asyncio.Event:
    """The real wait of the Timer (the ``hold`` fixture replaces it); the event says that the run is in it."""
    waiting = asyncio.Event()

    async def timer(node: dict[str, Any], limits: Any, view: Any = None) -> NodeResult:
        waiting.set()
        return await executors._timer(node, limits, view)

    patch.setitem(EXECUTORS, NodeKind.TIMER, Registered(timer, False))
    return waiting


@pytest.mark.parametrize("how", ["stop", "emergency stop"])
@pytest.mark.parametrize("place", WAIT_PLACES)
def test_a_stop_during_the_wait_of_a_timer_of_a_pipeline_ends_the_wait_at_once(
    api: TestClient, monkeypatch: pytest.MonkeyPatch, place: str, how: str
) -> None:
    task, engine = make_task(api), _engine(api)
    pipeline = _a_pipeline_that_waits(api, place)
    waiting = _the_real_timer(monkeypatch)
    seen: dict[str, Any] = {}

    async def race() -> str:
        started = await engine.start(task["id"], pipeline["id"])
        await asyncio.wait_for(waiting.wait(), 10)
        seen["at the wait"] = _rows(api, task)
        job = engine._slots.jobs[task["id"]]
        began = asyncio.get_running_loop().time()
        if how == "stop":
            await engine.stop(task["id"])
        else:
            seen["aborted"] = await engine.set_stop(True)
        seen["seconds"] = asyncio.get_running_loop().time() - began
        seen["job done"] = job.done()
        if how != "stop":
            await engine.set_stop(False)
        return _id_of(started)

    execution_id = _on_loop(api, race)
    assert seen["at the wait"] == [("running", execution_id)]
    assert seen["seconds"] < 5, "a wait of a day ended with the stop, not after it"
    assert seen["job done"] is True
    assert seen.get("aborted", 1) == 1
    assert [status for status, _ in _rows(api, task)] == ["stopped"]
    assert _executions(api, task) == ["stopped"]
    run = api.get("/api/runs").json()[0]
    assert run["stage_name"] == "Stage 1", "a Timer on the line shows the stage before it"
    assert _left_over(engine, task["id"], execution_id) == {}
