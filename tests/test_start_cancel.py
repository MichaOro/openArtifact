"""A start whose caller is cancelled (the time limit of an agent tool, the stop of the assistant, the shutdown of a wake-up).

Once the start has committed, the run row says ``running`` and the start is complete: its job is made and registered whatever happens to the
caller, so a cancel there behaves like a cancel a moment later. Before the commit nothing is written, so a cancel leaves nothing behind: no run,
no job, no start on its way and no place in the weighted quota. The calls are held with an ``asyncio.Event`` at the place under test.
"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Callable, Generator, Mapping
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import quota
from openartifact.engine.executors import EXECUTORS, Registered
from openartifact.engine.results import NodeResult
from openartifact.exceptions import ArtifactError
from openartifact.guards.monitor import Monitor, Verdict
from openartifact.models import NodeKind
from tests.agent_support import HEADERS, SECURE
from tests.helpers import (
    build_definition,
    build_pipeline,
    link,
    make_task,
    run_of,
    wait_until,
)

HEAVY = "Heavy"


class Hold:
    """The action of the run waits for ``finish``; a start's await waits for ``release`` once the test has seen it ``reached``."""

    def __init__(self) -> None:
        self.finish = asyncio.Event()
        self.reached = asyncio.Event()
        self.release = asyncio.Event()

    async def timer(self, node: dict[str, Any], limits: Any, view: Any = None) -> NodeResult:
        await self.finish.wait()
        return NodeResult("pass")


@pytest.fixture
def hold(monkeypatch: pytest.MonkeyPatch) -> Hold:
    found = Hold()
    monkeypatch.setitem(EXECUTORS, NodeKind.TIMER, Registered(found.timer, False))

    def kinds_of_action(snapshot: Mapping[str, Any], node: Mapping[str, Any]) -> set[str]:
        definition = (snapshot.get("definitions") or {}).get(node.get("definition_id") or "")
        return {quota.CLAUDE_CODE} if definition and definition["name"] == HEAVY else set()

    monkeypatch.setattr(quota, "kinds_of_action", kinds_of_action)
    return found


@pytest.fixture
def api(migrated_settings: Settings, hold: Hold) -> Generator[TestClient, None, None]:
    with TestClient(
        _create_app(migrated_settings.model_copy(update=SECURE)), headers=HEADERS
    ) as client:
        assert (
            client.put(
                "/api/settings/personal",
                json={
                    "execution_quota": 2.0,
                    "quota_weight_claude_code": 0.75,
                    "quota_weight_opencode": 0.75,
                    "quota_weight_internal": 0.25,
                },
            ).status_code
            == 200
        )
        yield client
        engine = _engine(client)
        hold.finish.set()
        for task in client.get("/api/tasks").json():
            client.post(f"/api/tasks/{task['id']}/run/stop")
        wait_until(lambda: len(engine._slots.jobs), lambda n: n == 0, timeout=15)


def _engine(client: TestClient) -> Any:
    return client.app.state.engine  # type: ignore[attr-defined]


def _flow(client: TestClient) -> dict[str, Any]:
    """A pipeline with one action that runs a Heavy definition: its first action takes a place in the weighted quota."""
    pipeline = build_pipeline(client, stages=1, stage_name="Stage {}")
    link(client, pipeline, pipeline["stages"][0][1], build_definition(client, HEAVY, seconds=1))
    return pipeline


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


def _rows(client: TestClient, task: dict[str, Any]) -> list[tuple[str, str | None]]:
    """The run rows of the card (status, execution) and nothing else is read from the database."""
    settings = client.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        return [
            (r[0], r[1])
            for r in db.execute(
                "SELECT status, execution_id FROM pipeline_runs WHERE task_id = ?", (task["id"],)
            )
        ]


def _executions(client: TestClient, task: dict[str, Any]) -> list[str]:
    settings = client.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        return [
            r[0]
            for r in db.execute("SELECT status FROM executions WHERE task_id = ?", (task["id"],))
        ]


def _held_read(
    engine: Any, hold: Hold, monkeypatch: pytest.MonkeyPatch, starter: Callable[[], Any]
) -> None:
    """The read of the answer, which follows the commit, waits for the test (for the task that started only)."""
    real = engine.read

    async def read(session: Any, run: Any) -> Any:
        if asyncio.current_task() is starter():
            hold.reached.set()
            await hold.release.wait()
        return await real(session, run)

    monkeypatch.setattr(engine, "read", read)


def _held_close(
    engine: Any, hold: Hold, monkeypatch: pytest.MonkeyPatch, starter: Callable[[], Any]
) -> None:
    """The close of the session, which follows the read, waits for the test (for the task that started only)."""
    real_read, real_session = engine.read, engine._session
    answered = False

    async def read(session: Any, run: Any) -> Any:
        nonlocal answered
        found = await real_read(session, run)
        answered = asyncio.current_task() is starter()
        return found

    class Held:
        def __init__(self) -> None:
            self.inner = real_session()

        async def __aenter__(self) -> Any:
            return await self.inner.__aenter__()

        async def __aexit__(self, *error: Any) -> Any:
            if answered and asyncio.current_task() is starter():
                hold.reached.set()
                try:
                    await hold.release.wait()
                except asyncio.CancelledError:
                    await self.inner.__aexit__(
                        *error
                    )  # what the cancelled close left open is closed
                    raise
            return await self.inner.__aexit__(*error)

    monkeypatch.setattr(engine, "read", read)
    monkeypatch.setattr(engine, "_session", lambda: Held())


HOLDS = pytest.mark.parametrize(
    "where",
    [_held_read, _held_close],
    ids=["at the read of the answer", "at the close of the session"],
)


async def _cancelled_start(
    engine: Any,
    hold: Hold,
    task: dict[str, Any],
    pipeline: dict[str, Any],
    where: Any,
    patch: pytest.MonkeyPatch,
) -> asyncio.Future[Any]:
    """Start the card, cancel the caller where ``where`` holds it, and wait until the cancelled caller is done."""
    starter: asyncio.Future[Any] | None = None
    where(engine, hold, patch, lambda: starter)
    starter = asyncio.ensure_future(engine.start(task["id"], pipeline["id"]))
    await hold.reached.wait()
    starter.cancel()
    hold.release.set()
    await asyncio.wait([starter])
    return starter


@HOLDS
def test_a_start_cancelled_after_its_commit_still_gets_its_job_and_the_run_goes_on_to_its_end(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch, where: Any
) -> None:
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    events = api.app.state.event_bus.subscribe()  # type: ignore[attr-defined]

    async def race() -> tuple[bool, bool, set[str], list[str]]:
        starter = await _cancelled_start(engine, hold, task, pipeline, where, monkeypatch)
        seen = []
        while not events.empty():
            event = events.get_nowait()
            if event is not None and event.type == "execution.updated":
                seen.append(event.data["execution"]["status"])
        return (
            starter.cancelled(),
            task["id"] in engine._slots.jobs,
            set(engine._slots.starting),
            seen,
        )

    cancelled, has_job, starting, seen = _on_loop(api, race, hold.release)
    assert cancelled is True
    assert _rows(api, task)[0][0] == "running"
    assert has_job, "the run row says running and no job is registered"
    assert starting == set()
    assert "running" in seen  # the execution that was committed was announced
    assert engine._quota_gate.has(task["id"])  # the place of its first action is held by the job
    hold.finish.set()
    wait_until(lambda: task["id"] in engine._slots.jobs, lambda held: not held)
    ended = _rows(api, task)
    assert [status for status, _ in ended] == ["done"]
    assert _executions(api, task) == ["done"]
    assert run_of(api, task)["execution_id"] == ended[0][1]
    assert engine._quota_gate.has(task["id"]) is False  # the place goes back when the run ends


@HOLDS
def test_a_run_whose_start_was_cancelled_is_refused_a_second_start_and_can_be_stopped(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch, where: Any
) -> None:
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)

    async def race() -> tuple[bool, int, str, bool]:
        await _cancelled_start(engine, hold, task, pipeline, where, monkeypatch)
        had_job = task["id"] in engine._slots.jobs
        with pytest.raises(ArtifactError, match="already being processed") as refused:
            await engine.start(task["id"], pipeline["id"])
        stopped = await engine.stop(task["id"])
        return had_job, refused.value.status, str(stopped.status), task["id"] in engine._slots.jobs

    had_job, code, status, has_job = _on_loop(api, race, hold.release)
    assert had_job, "the run row says running and no job is registered"
    assert (code, status, has_job) == (409, "stopped", False)
    assert [s for s, _ in _rows(api, task)] == ["stopped"]
    assert _executions(api, task) == ["stopped"]
    assert engine._quota_gate.has(task["id"]) is False


def test_a_start_cancelled_before_its_commit_leaves_nothing_behind(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The last word before the commit is the read of the emergency stop; a cancel held there rolls the transaction back."""
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    real = engine._stop_gate.blocks
    starter: asyncio.Future[Any] | None = None

    async def blocks(session: Any) -> bool:
        if asyncio.current_task() is starter:
            hold.reached.set()
            await hold.release.wait()
        return bool(await real(session))

    monkeypatch.setattr(engine._stop_gate, "blocks", blocks)

    async def race() -> tuple[bool, bool, set[str], bool]:
        nonlocal starter
        starter = asyncio.ensure_future(engine.start(task["id"], pipeline["id"]))
        await hold.reached.wait()
        assert engine._quota_gate.has(task["id"])  # the place was taken before anything was written
        starter.cancel()
        await asyncio.wait([starter])
        return (
            starter.cancelled(),
            task["id"] in engine._slots.jobs,
            set(engine._slots.starting),
            engine._quota_gate.has(task["id"]),
        )

    cancelled, has_job, starting, has_place = _on_loop(api, race, hold.release)
    assert (cancelled, has_job, starting, has_place) == (True, False, set(), False)
    assert _rows(api, task) == []
    assert _executions(api, task) == []
    started = api.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]})
    assert started.status_code == 201  # the card can be started at once


def test_a_start_that_has_committed_when_the_engine_shuts_down_does_not_leave_a_job_running(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A start is held after its commit (it has no job yet) while the engine shuts down: the shutdown waits for it, and the job it makes is
    cancelled and waited for as well, so no job is left when the shutdown is over."""
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    made: list[asyncio.Task[None]] = []
    real_begin = engine._begin_job

    def begin_job(*args: Any) -> None:
        real_begin(*args)
        made.append(engine._slots.jobs[task["id"]])

    monkeypatch.setattr(engine, "_begin_job", begin_job)
    starter: asyncio.Future[Any] | None = None
    _held_read(engine, hold, monkeypatch, lambda: starter)

    async def race() -> tuple[bool, bool]:
        nonlocal starter
        starter = asyncio.ensure_future(engine.start(task["id"], pipeline["id"]))
        await hold.reached.wait()
        closing = asyncio.ensure_future(engine.shutdown())
        for _ in range(20):  # the shutdown runs as far as it goes while the start is held
            await asyncio.sleep(0)
        hold.release.set()
        await asyncio.wait([starter, closing], timeout=15)
        assert closing.done(), "the shutdown did not end"
        await asyncio.gather(starter, closing, return_exceptions=True)
        return bool(made) and all(job.done() for job in made), bool(engine._slots.jobs)

    all_ended, has_jobs = _on_loop(api, race, hold.release)
    assert made, "the start did not make its job"
    assert (all_ended, has_jobs) == (True, False)


def test_a_start_is_refused_once_the_engine_shuts_down(api: TestClient) -> None:
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)

    async def race() -> int:
        await engine.shutdown()
        with pytest.raises(ArtifactError, match="shutting down") as refused:
            await engine.start(task["id"], pipeline["id"])
        return int(refused.value.status)

    assert _on_loop(api, race) == 409
    assert _rows(api, task) == []
    assert _executions(api, task) == []
    assert engine._slots.jobs == {}


def test_a_new_run_of_a_card_keeps_its_place_while_the_failed_run_before_it_is_still_closing(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first run fails before its action begins, holding the place of that action. Its card is free from the moment the failure is saved;
    its job is then held in the last step of its end (the close of its guard monitor) while the card is started again. When the old job is let
    go, the place of the new run must still be held, and the ledger must be empty when the new run is over."""
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    failing, closing, old_may_close, in_action = (
        [True],
        asyncio.Event(),
        asyncio.Event(),
        asyncio.Event(),
    )
    jobs: list[asyncio.Task[None]] = []
    real_save, real_begin, real_close = engine._save, engine._begin_job, Monitor.close

    async def save(task_id: str, **changes: Any) -> None:
        if failing and "action_id" in changes:
            failing.clear()  # the first run only: its action cannot be recorded
            raise RuntimeError("the action could not be recorded")
        await real_save(task_id, **changes)

    def begin_job(*args: Any) -> None:
        real_begin(*args)
        jobs.append(engine._slots.jobs[task["id"]])

    async def close(self: Monitor) -> None:
        if len(jobs) == 1:  # the old job: held until the test lets it go
            closing.set()
            await old_may_close.wait()
        await real_close(self)

    async def timer(node: dict[str, Any], limits: Any, view: Any = None) -> NodeResult:
        in_action.set()
        await hold.finish.wait()
        return NodeResult("pass")

    monkeypatch.setattr(engine, "_save", save)
    monkeypatch.setattr(engine, "_begin_job", begin_job)
    monkeypatch.setattr(Monitor, "close", close)
    monkeypatch.setitem(EXECUTORS, NodeKind.TIMER, Registered(timer, False))

    async def race() -> tuple[bool, Decimal, Decimal]:
        await engine.start(task["id"], pipeline["id"])
        await closing.wait()
        assert task["id"] not in engine._slots.jobs, "the failed run's card is not free yet"
        await engine.start(task["id"], pipeline["id"])
        await in_action.wait()  # the new run is in its action and holds the place of it
        old_may_close.set()
        await asyncio.wait([jobs[0]])
        return (
            engine._quota_gate.has(task["id"]),
            engine._quota_gate.used(),
            Decimal(str(engine._quota_gate.weights[quota.CLAUDE_CODE])),
        )

    holds_place, used, weight = _on_loop(api, race, old_may_close)
    assert (holds_place, used) == (True, weight), "the old run's end took the place of the new run"
    hold.finish.set()
    wait_until(lambda: task["id"] in engine._slots.jobs, lambda held: not held)
    assert [status for status, _ in _rows(api, task)] == [
        "done"
    ]  # the card has one row, the second run took it
    assert sorted(_executions(api, task)) == ["done", "failed"]
    assert engine._quota_gate.has(task["id"]) is False
    assert engine._quota_gate.used() == 0


@pytest.mark.parametrize(
    ("verdict", "ended"), [("pause", "stopped"), ("abort", "failed")], ids=["pause", "abort"]
)
def test_a_stop_in_the_same_turn_as_the_interrupt_of_a_guard_leaves_the_run_ended_and_nothing_held(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch, verdict: str, ended: str
) -> None:
    """A guard stops the run and the stop of the card cancels its job in the same turn of the loop: the job takes both for the guard's, ends the
    run as the guard decided and the stop answers that the artifact is not being processed. What is left is consistent: the row and the
    execution are ended, there is no job, no mark of a stop, no place in the quota, and the end action is done once."""
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    in_action, done = asyncio.Event(), []

    async def timer(node: dict[str, Any], limits: Any, view: Any = None) -> NodeResult:
        in_action.set()
        await hold.finish.wait()
        return NodeResult("pass")

    async def on_run_end(task_id: str, action: str, actor: Any) -> None:
        done.append((task_id, action))

    monkeypatch.setitem(EXECUTORS, NodeKind.TIMER, Registered(timer, False))
    engine.on_run_end = on_run_end

    async def race() -> tuple[int, str]:
        started = await engine.start(task["id"], pipeline["id"])
        engine.defer_to_end(task["id"], started.execution_id, "archive")
        await in_action.wait()
        hooks = engine.monitors[started.execution_id][1].hooks
        stopping = asyncio.ensure_future(
            engine.stop(task["id"])
        )  # its first step comes before the job's
        await hooks.interrupt(Verdict(verdict, "the guard ends it"))
        with pytest.raises(ArtifactError, match="not being processed") as refused:
            await stopping
        return refused.value.status, started.execution_id

    status, execution_id = _on_loop(api, race, hold.finish)
    assert status == 409
    assert [s for s, _ in _rows(api, task)] == [ended]
    assert _executions(api, task) == [ended]
    slots = engine._slots
    assert (slots.jobs, slots.stopping, slots.taken, slots.held_back, slots.starting) == (
        {},
        set(),
        set(),
        set(),
        set(),
    )
    assert engine._quota_gate.has(task["id"]) is False
    assert engine._quota_gate.used() == 0
    assert done == [(task["id"], "archive")]
    assert execution_id not in engine.monitors
    started = api.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]})
    assert started.status_code == 201  # the card can be started again


# ── the end action of a run whose job is cancelled ───────────────────


def _held_action(
    hold: Hold, monkeypatch: pytest.MonkeyPatch, outcome: str = "pass"
) -> asyncio.Event:
    """The action of the run waits for ``hold.finish``, then ends as ``outcome`` says (``pass`` or ``raise``). The event says it is running."""
    in_action = asyncio.Event()

    async def timer(node: dict[str, Any], limits: Any, view: Any = None) -> NodeResult:
        in_action.set()
        await hold.finish.wait()
        if outcome == "raise":
            raise RuntimeError("the action broke")
        return NodeResult("pass")

    monkeypatch.setitem(EXECUTORS, NodeKind.TIMER, Registered(timer, False))
    return in_action


def _recorded_ends(engine: Any) -> list[tuple[str, str]]:
    applied: list[tuple[str, str]] = []

    async def on_run_end(task_id: str, action: str, actor: Any) -> None:
        applied.append((task_id, action))

    engine.on_run_end = on_run_end
    return applied


@pytest.mark.parametrize("action", ["archive", "delete"])
def test_a_run_aborted_by_the_shutdown_does_not_apply_its_end_action(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    """The shutdown cancels the job of a run that asked to archive or delete its card: the run is interrupted, the card is left as it is
    (the next start ends the run as interrupted) and the entry is forgotten, so nothing is applied later either."""
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    in_action = _held_action(hold, monkeypatch)
    applied = _recorded_ends(engine)

    async def race() -> str:
        started = await engine.start(task["id"], pipeline["id"])
        engine.defer_to_end(task["id"], started.execution_id, action)
        await in_action.wait()
        await engine.shutdown()
        return str(started.execution_id)

    execution_id = _on_loop(api, race, hold.finish)
    assert applied == []
    assert engine.deferred(task["id"]) is None
    assert engine._ends.take(task["id"], execution_id) is None
    assert _rows(api, task) == [("running", execution_id)]
    assert engine._slots.jobs == {}
    assert engine._quota_gate.has(task["id"]) is False


@pytest.mark.parametrize(
    ("outcome", "ended"), [("pass", "done"), ("raise", "failed")], ids=["done", "failed"]
)
def test_a_run_that_ends_by_itself_applies_its_end_action(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch, outcome: str, ended: str
) -> None:
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    in_action = _held_action(hold, monkeypatch, outcome)
    applied = _recorded_ends(engine)

    async def race() -> None:
        started = await engine.start(task["id"], pipeline["id"])
        engine.defer_to_end(task["id"], started.execution_id, "delete")
        await in_action.wait()
        job = engine._slots.jobs[task["id"]]
        hold.finish.set()
        await asyncio.gather(job)

    _on_loop(api, race, hold.finish)
    assert [status for status, _ in _rows(api, task)] == [ended]
    assert applied == [(task["id"], "delete")]
    assert engine.deferred(task["id"]) is None


def test_a_stop_of_a_run_applies_its_end_action_although_the_shutdown_follows(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stop took the job and ended the run: it applies the end action, once; a shutdown after it has nothing to apply or forget."""
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    in_action = _held_action(hold, monkeypatch)
    applied = _recorded_ends(engine)

    async def race() -> None:
        started = await engine.start(task["id"], pipeline["id"])
        engine.defer_to_end(task["id"], started.execution_id, "archive")
        await in_action.wait()
        await engine.stop(task["id"])
        await engine.shutdown()

    _on_loop(api, race, hold.finish)
    assert [status for status, _ in _rows(api, task)] == ["stopped"]
    assert applied == [(task["id"], "archive")]
    assert engine.deferred(task["id"]) is None


# ── a run that is ending when it is cancelled ────────────────────────


class Ending:
    """A run whose walk ends as ``how`` says (``internal``, ``failed`` or ``paused``) and whose closing write is held: in ``before`` mode the
    job waits ahead of the write that ends the run, in ``after`` mode right behind it (the end is saved). ``reached`` says the job is held."""

    def __init__(
        self, engine: Any, monkeypatch: pytest.MonkeyPatch, how: str, mode: str = "before"
    ) -> None:
        from openartifact.engine import runner
        from openartifact.models import RunStatus

        self.in_walk, self.go = asyncio.Event(), asyncio.Event()
        self.reached, self.release = asyncio.Event(), asyncio.Event()
        raised: dict[str, Callable[[], Exception]] = {
            "internal": lambda: RuntimeError("the walk broke"),
            "failed": lambda: runner._RunFailedError("the run fails"),
            "paused": lambda: runner._RunPausedError("the run pauses"),
        }

        async def walk(*args: Any) -> None:
            self.in_walk.set()
            await self.go.wait()
            raise raised[how]()

        async def held(real: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
            if mode == "before":
                self.reached.set()
                await self.release.wait()
            await real(*args, **kwargs)
            if mode == "after":
                self.reached.set()
                await self.release.wait()

        real_save, real_pause = engine._save, engine._pause

        async def save(task_id: str, **kwargs: Any) -> None:
            if kwargs.get("status") == RunStatus.FAILED:
                await held(real_save, task_id, **kwargs)
            else:
                await real_save(task_id, **kwargs)

        async def pause(task_id: str, note: str) -> None:
            await held(real_pause, task_id, note)

        monkeypatch.setattr(engine, "_walk", walk)
        monkeypatch.setattr(engine, "_save", save)
        monkeypatch.setattr(engine, "_pause", pause)

    @property
    def events(self) -> tuple[asyncio.Event, ...]:
        return self.go, self.release


ENDINGS = [("internal", "failed"), ("failed", "failed"), ("paused", "stopped")]


def _refusing_service(engine: Any) -> list[tuple[str, str]]:
    """The end action as the service does it for a card whose run is still running: it refuses."""
    applied: list[tuple[str, str]] = []

    async def on_run_end(task_id: str, action: str, actor: Any) -> None:
        applied.append((task_id, action))
        raise ArtifactError(409, "The artifact is being processed")

    engine.on_run_end = on_run_end
    return applied


@pytest.mark.parametrize("action", ["archive", "delete"])
@pytest.mark.parametrize(("how", "ended"), ENDINGS, ids=[how for how, _ in ENDINGS])
def test_a_run_that_the_shutdown_cancels_while_it_ends_but_has_not_saved_its_end_forgets_its_end_action(
    api: TestClient,
    hold: Hold,
    monkeypatch: pytest.MonkeyPatch,
    how: str,
    ended: str,
    action: str,
) -> None:
    """The job is in the error handling (the failure, the pause) when the shutdown cancels it, ahead of the write that ends the run: the run is
    still ``running`` (the next start ends it as interrupted), so its end action is forgotten, not applied and not noted as failed."""
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    ending, applied = Ending(engine, monkeypatch, how), _refusing_service(engine)

    async def race() -> str:
        started = await engine.start(task["id"], pipeline["id"])
        engine.defer_to_end(task["id"], started.execution_id, action)
        await ending.in_walk.wait()
        ending.go.set()
        await ending.reached.wait()
        await engine.shutdown()
        return str(started.execution_id)

    execution_id = _on_loop(api, race, *ending.events)
    assert applied == []
    assert engine.deferred(task["id"]) is None
    assert engine._ends.take(task["id"], execution_id) is None
    assert _rows(api, task) == [("running", execution_id)]
    kinds = [e["kind"] for e in api.get(f"/api/tasks/{task['id']}/activity").json()["items"]]
    assert "end_action" not in kinds
    assert engine._slots.jobs == {}
    assert engine._quota_gate.has(task["id"]) is False
    assert engine._quota_gate.used() == 0


@pytest.mark.parametrize("action", ["archive", "delete"])
@pytest.mark.parametrize(("how", "ended"), ENDINGS, ids=[how for how, _ in ENDINGS])
def test_a_run_whose_end_is_saved_applies_its_end_action_although_the_shutdown_cancels_its_job(
    api: TestClient,
    hold: Hold,
    monkeypatch: pytest.MonkeyPatch,
    how: str,
    ended: str,
    action: str,
) -> None:
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    ending, applied = Ending(engine, monkeypatch, how, "after"), _recorded_ends(engine)

    async def race() -> None:
        started = await engine.start(task["id"], pipeline["id"])
        engine.defer_to_end(task["id"], started.execution_id, action)
        job = engine._slots.jobs[task["id"]]
        await ending.in_walk.wait()
        ending.go.set()
        await ending.reached.wait()
        await (
            engine._waker.close()
        )  # the shutdown has begun, its cancel reaches the job after the end was saved
        job.cancel()
        await asyncio.gather(job, return_exceptions=True)

    _on_loop(api, race, *ending.events)
    assert [status for status, _ in _rows(api, task)] == [ended]
    assert applied == [(task["id"], action)]
    assert engine.deferred(task["id"]) is None
    assert engine._slots.jobs == {}
    assert engine._quota_gate.has(task["id"]) is False
    assert engine._quota_gate.used() == 0


@pytest.mark.parametrize(("how", "ended"), ENDINGS, ids=[how for how, _ in ENDINGS])
def test_a_verdict_of_a_guard_that_comes_while_the_run_ends_does_not_cancel_its_job(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch, how: str, ended: str
) -> None:
    """An interval guard decides while the job is in the error handling of the run: the run ends as it was ending, it is not left ``running``
    without a job, and the card can be started again."""
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    ending, applied = Ending(engine, monkeypatch, how), _recorded_ends(engine)

    async def race() -> str:
        started = await engine.start(task["id"], pipeline["id"])
        engine.defer_to_end(task["id"], started.execution_id, "archive")
        job = engine._slots.jobs[task["id"]]
        await ending.in_walk.wait()
        hooks = engine.monitors[started.execution_id][1].hooks
        ending.go.set()
        await ending.reached.wait()
        await hooks.interrupt(Verdict("abort", "the guard ends it"))
        assert not job.cancelling()
        ending.release.set()
        await asyncio.gather(job)
        return str(started.execution_id)

    execution_id = _on_loop(api, race, *ending.events)
    assert _rows(api, task) == [(ended, execution_id)]
    assert _executions(api, task) == [ended]
    assert applied == [(task["id"], "archive")]
    assert engine._slots.jobs == {}
    assert engine._quota_gate.has(task["id"]) is False
    assert engine._quota_gate.used() == 0
    started = api.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]})
    assert started.status_code == 201


# ── the executions that are open: who asks for an end action knows whether the run's end takes it ──


@pytest.mark.parametrize(
    ("outcome", "ended"), [("pass", "done"), ("raise", "failed")], ids=["done", "failed"]
)
def test_an_end_action_asked_while_the_run_is_open_is_kept_for_its_end_and_applied_once(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch, outcome: str, ended: str
) -> None:
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    in_action = _held_action(hold, monkeypatch, outcome)
    applied = _recorded_ends(engine)

    async def race() -> tuple[bool, bool, bool, bool]:
        started = await engine.start(task["id"], pipeline["id"])
        execution_id = started.execution_id
        await in_action.wait()
        kept = engine.defer_to_end(task["id"], execution_id, "archive")
        again = engine.defer_to_end(task["id"], execution_id, "archive")  # the same ask twice
        open_before = engine._ends.is_open(execution_id)
        job = engine._slots.jobs[task["id"]]
        hold.finish.set()
        await asyncio.gather(job)
        return kept, again, open_before, engine._ends.is_open(execution_id)

    assert _on_loop(api, race, hold.finish) == (True, True, True, False)
    assert [status for status, _ in _rows(api, task)] == [ended]
    assert applied == [(task["id"], "archive")]
    assert engine.deferred(task["id"]) is None


def test_an_end_action_asked_after_the_end_of_the_run_is_applied_at_once_and_once(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch
) -> None:
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    in_action = _held_action(hold, monkeypatch)
    applied = _recorded_ends(engine)

    async def race() -> tuple[bool, list[tuple[str, str]]]:
        started = await engine.start(task["id"], pipeline["id"])
        await in_action.wait()
        job = engine._slots.jobs[task["id"]]
        hold.finish.set()
        await asyncio.gather(job)
        assert applied == []  # the run asked for nothing
        kept = engine.defer_to_end(task["id"], started.execution_id, "archive")
        await engine.apply_end(task["id"], started.execution_id)
        await engine.apply_end(task["id"], started.execution_id)  # a second trigger finds no entry
        return kept, list(applied)

    assert _on_loop(api, race, hold.finish) == (False, [(task["id"], "archive")])
    assert engine.deferred(task["id"]) is None


def test_an_end_action_asked_between_the_saved_end_and_the_last_step_of_the_job_is_kept_and_applied_once(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run row says ``failed`` already, but the job is still in its last steps: the card is free and the end action is still owed. The
    ask is taken by the job, not applied a second time at once."""
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    ending, applied = Ending(engine, monkeypatch, "failed", "after"), _recorded_ends(engine)

    async def race() -> tuple[bool, list[tuple[str, str]]]:
        started = await engine.start(task["id"], pipeline["id"])
        job = engine._slots.jobs[task["id"]]
        await ending.in_walk.wait()
        ending.go.set()
        await ending.reached.wait()  # the end is saved, the job is held in its last steps
        assert [status for status, _ in _rows(api, task)] == ["failed"]
        kept = engine.defer_to_end(task["id"], started.execution_id, "archive")
        ending.release.set()
        await asyncio.gather(job)
        return kept, list(applied)

    assert _on_loop(api, race, *ending.events) == (True, [(task["id"], "archive")])
    assert engine.deferred(task["id"]) is None


@pytest.mark.parametrize("action", ["archive", "delete"])
def test_an_ask_that_comes_after_the_end_took_the_first_is_an_entry_of_its_own_applied_once(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    in_action = _held_action(hold, monkeypatch)
    applied = _recorded_ends(engine)

    async def race() -> tuple[bool, bool]:
        started = await engine.start(task["id"], pipeline["id"])
        await in_action.wait()
        first = engine.defer_to_end(task["id"], started.execution_id, action)
        job = engine._slots.jobs[task["id"]]
        hold.finish.set()
        await asyncio.gather(job)
        assert applied == [(task["id"], action)]
        second = engine.defer_to_end(task["id"], started.execution_id, action)
        await engine.apply_end(task["id"], started.execution_id)
        await engine.apply_end(task["id"], started.execution_id)
        return first, second

    assert _on_loop(api, race, hold.finish) == (True, False)
    assert applied == [(task["id"], action), (task["id"], action)]  # two entries, each applied once
    assert engine.deferred(task["id"]) is None


@pytest.mark.parametrize("path", ["done", "failed", "stopped", "paused", "shut down"])
def test_after_every_end_of_a_run_the_end_actions_hold_no_open_execution_of_it(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    applied = _recorded_ends(engine)
    ending = Ending(engine, monkeypatch, "paused", "after") if path == "paused" else None
    in_action = (
        _held_action(hold, monkeypatch, "raise" if path == "failed" else "pass")
        if ending is None
        else None
    )

    async def race() -> tuple[bool, bool]:
        started = await engine.start(task["id"], pipeline["id"])
        execution_id = started.execution_id
        engine.defer_to_end(task["id"], execution_id, "archive")
        opened = engine._ends.is_open(execution_id)
        job = engine._slots.jobs[task["id"]]
        if ending is not None:
            await ending.in_walk.wait()
            ending.go.set()
            await ending.reached.wait()
            ending.release.set()
            await asyncio.gather(job)
        else:
            assert in_action is not None
            await in_action.wait()
            if path == "stopped":
                await engine.stop(task["id"])
            elif path == "shut down":
                await engine.shutdown()
            else:
                hold.finish.set()
                await asyncio.gather(job)
        return opened, engine._ends.is_open(execution_id)

    assert _on_loop(api, race, hold.finish, *(ending.events if ending else ())) == (True, False)
    assert engine.deferred(task["id"]) is None
    assert applied == ([] if path == "shut down" else [(task["id"], "archive")])
