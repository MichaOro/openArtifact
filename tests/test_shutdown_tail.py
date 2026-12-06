"""The shutdown and the last steps of a run: ``RunSlots.tails``, ``EngineState`` and the deadline of ``RunEngine.shutdown``.

A run that has saved its end gives its card free at once, but its task still has last steps to do (close the monitor, remove the files, apply
the end action). The shutdown waits for those tasks, within one deadline, and cancels only what has not saved its end. The calls are held with an
``asyncio.Event`` at the place under test; nothing is decided by a sleep.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.engine import runner, slots, state
from openartifact.engine.executors import EXECUTORS, Registered
from openartifact.engine.results import NodeResult
from openartifact.guards.monitor import Verdict
from openartifact.models import NodeKind
from tests import test_start_cancel as base
from tests.helpers import make_task
from tests.test_start_cancel import (
    Hold,
    _engine,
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

#: The turns of the loop that a shutdown that has nothing to wait for needs to be over; one that waits is still running after them.
TURNS = 30


async def _wait_for(event: asyncio.Event) -> None:
    await event.wait()


async def _nothing() -> None:
    return None


async def _turns() -> None:
    for _ in range(TURNS):
        await asyncio.sleep(0)


def _held_drop(engine: Any, monkeypatch: pytest.MonkeyPatch) -> tuple[asyncio.Event, asyncio.Event]:
    """The removal of the files of an execution (a step of the end of every run) waits for the test, for its first call only."""
    reached, release = asyncio.Event(), asyncio.Event()
    original, held = engine._drop_files, [False]

    async def drop_files(execution_id: str) -> None:
        if not held[0]:
            held[0] = True
            reached.set()
            await release.wait()
        await original(execution_id)

    monkeypatch.setattr(engine, "_drop_files", drop_files)
    return reached, release


# ── tails ────────────────────────────────────────────────────────────


def test_a_task_that_is_finishing_does_not_take_a_place_under_the_cap() -> None:
    async def scenario() -> tuple[bool, bool, set[asyncio.Task[None]], set[asyncio.Task[None]]]:
        owner = slots.RunSlots(1)
        leave, end = asyncio.Event(), asyncio.Event()

        async def job() -> None:
            await leave.wait()
            owner.release_own("a")  # the end is saved: the card is free, the task goes on
            await end.wait()

        task = asyncio.ensure_future(job())
        owner.register_job("a", task)
        assert owner.has_room() is False
        leave.set()
        await _turns()
        finishing = owner.tails_snapshot()
        room = owner.has_room()
        busy = owner.busy("a")
        end.set()
        await task
        await _turns()
        return room, busy, finishing, owner.tails_snapshot()

    room, busy, finishing, after = asyncio.run(scenario())
    assert (room, busy) == (True, False)
    assert len(finishing) == 1
    assert after == set()  # a done callback took it out


def test_a_job_that_leaves_the_registry_while_it_runs_is_a_tail_until_it_ends() -> None:
    async def scenario() -> list[Any]:
        owner = slots.RunSlots(2)
        end = asyncio.Event()
        running = asyncio.ensure_future(_wait_for(end))
        finished = asyncio.ensure_future(_nothing())
        owner.register_job("a", running)
        owner.register_job("b", finished)
        await finished
        seen: list[Any] = [owner.forget_job("a", running)]
        seen.append(owner.forget_job("b", finished))
        seen.append(owner.tails_snapshot() == {running})  # only what still runs is a tail
        seen.append(owner.anything_runs())
        end.set()
        await running
        await _turns()
        seen.extend([owner.tails_snapshot(), owner.anything_runs()])
        return seen

    assert asyncio.run(scenario()) == [True, True, True, True, set(), False]


def test_the_job_a_stop_took_is_a_tail_while_it_ends() -> None:
    async def scenario() -> tuple[bool, bool]:
        owner = slots.RunSlots(1)
        end = asyncio.Event()
        job = asyncio.ensure_future(_wait_for(end))
        owner.register_job("a", job)
        assert owner.begin_stop("a") is None
        taken = owner.take_job("a")
        in_tails = owner.tails_snapshot() == {job}
        end.set()
        await job
        await _turns()
        return taken is job and in_tails, owner.tails_snapshot() == set()

    assert asyncio.run(scenario()) == (True, True)


def test_a_job_that_marked_its_end_as_saved_is_known_until_it_ends() -> None:
    async def scenario() -> tuple[bool, bool, bool]:
        owner = slots.RunSlots(1)
        marked, end = asyncio.Event(), asyncio.Event()
        seen: dict[str, Any] = {}

        async def job() -> None:
            owner.mark_end_saved("a")
            marked.set()
            await end.wait()

        task = asyncio.ensure_future(job())
        owner.register_job("a", task)
        other = asyncio.ensure_future(_wait_for(end))
        owner.register_job("b", other)
        await marked.wait()
        owner.mark_end_saved("b")  # not called by the job of "b": nobody is marked
        seen["a"], seen["b"] = owner.end_is_saved(task), owner.end_is_saved(other)
        end.set()
        await asyncio.gather(task, other)
        await _turns()
        return seen["a"], seen["b"], owner.end_is_saved(task)

    assert asyncio.run(scenario()) == (True, False, False)


# ── EngineState and the waker ────────────────────────────────────────


def test_the_engine_and_the_waker_read_one_state_object(api: TestClient) -> None:
    engine = _engine(api)
    assert isinstance(engine._state, state.EngineState)
    assert engine._waker.state is engine._state
    assert engine._state.closing is False

    async def close() -> None:
        await engine._waker.close()

    assert api.portal is not None
    api.portal.call(close)
    assert engine._state.closing is True


def test_a_wake_up_after_close_starts_nothing_although_an_entry_waits_and_a_place_is_free(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second, pipeline, engine = make_task(api), make_task(api), _flow(api), _engine(api)
    in_action = _held_action(hold, monkeypatch)
    engine._slots.max_runs = 1

    async def race() -> tuple[int, list[str], bool]:
        await engine.start(first["id"], pipeline["id"])
        await in_action.wait()
        queued = await engine.start(second["id"], pipeline["id"])
        assert queued.status == "queued"
        engine._slots.max_runs = 2  # a place is free and the entry waits at the head
        assert engine._admission.has_room() is True
        await engine._waker.close()
        return (
            await engine._waker.wake(),
            _executions(api, second),
            engine._slots.has_job(second["id"]),
        )

    started, states, has_job = _on_loop(api, race, hold.finish)
    assert started == 0
    assert states == ["queued"]
    assert has_job is False


def test_a_wake_up_without_a_close_still_starts_what_waits(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same set-up as the test before, without the close: the entry begins, so that test is about the close and nothing else."""
    first, second, pipeline, engine = make_task(api), make_task(api), _flow(api), _engine(api)
    in_action = _held_action(hold, monkeypatch)
    engine._slots.max_runs = 1

    async def race() -> int:
        await engine.start(first["id"], pipeline["id"])
        await in_action.wait()
        queued = await engine.start(second["id"], pipeline["id"])
        assert queued.status == "queued"
        engine._slots.max_runs = 2
        return int(await engine._waker.wake())

    assert _on_loop(api, race, hold.finish) == 1


# ── the shutdown waits for the last steps of a run that ended by itself ─


def test_shutdown_waits_for_the_task_of_a_run_that_ended_by_itself(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run is over (done is saved, its card is free) and its task is held in the removal of the files. The shutdown does not return while the
    task stands there, does not cancel it, and when it returns the task is done and the end action was applied."""
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    in_action = _held_action(hold, monkeypatch)
    applied = _recorded_ends(engine)
    reached, release = _held_drop(engine, monkeypatch)
    seen: dict[str, Any] = {}

    async def race() -> None:
        started = await engine.start(task["id"], pipeline["id"])
        engine.defer_to_end(task["id"], started.execution_id, "archive")
        await in_action.wait()
        job = engine._slots.jobs[task["id"]]
        hold.finish.set()  # the run ends by itself: done is committed, then the job goes into its last steps
        await asyncio.wait_for(reached.wait(), 10)
        seen["card_free"] = task["id"] not in engine._slots.jobs
        seen["a_tail"] = engine._slots.tails_snapshot() == {job}
        closing = asyncio.ensure_future(engine.shutdown())
        await _turns()
        seen["returned_early"] = closing.done()
        seen["job_cancelled_early"] = job.cancelled()
        release.set()
        await asyncio.wait_for(closing, 10)
        seen["job_done"] = job.done() and not job.cancelled()
        seen["applied"] = list(applied)
        seen["tails"] = engine._slots.tails_snapshot()

    _on_loop(api, race, hold.finish, release)
    assert seen == {
        "card_free": True,
        "a_tail": True,
        "returned_early": False,
        "job_cancelled_early": False,
        "job_done": True,
        "applied": [(task["id"], "archive")],
        "tails": set(),
    }
    assert [status for status, _ in _rows(api, task)] == ["done"]


def test_a_new_start_of_a_card_is_possible_while_the_task_of_its_last_run_is_finishing(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch
) -> None:
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    in_action = _held_action(hold, monkeypatch)
    reached, release = _held_drop(engine, monkeypatch)
    seen: dict[str, Any] = {}

    async def race() -> None:
        first = await engine.start(task["id"], pipeline["id"])
        await in_action.wait()
        old = engine._slots.jobs[task["id"]]
        hold.finish.set()
        await asyncio.wait_for(reached.wait(), 10)  # the old task stands in its last steps
        seen["tail"] = engine._slots.tails_snapshot() == {old}
        second = await engine.start(task["id"], pipeline["id"])  # the card is free: no 409
        seen["second_is_new"] = second.execution_id != first.execution_id
        seen["old_still_tail"] = old.done() is False
        release.set()
        await asyncio.wait_for(asyncio.gather(old), 10)

    _on_loop(api, race, hold.finish, release)
    assert seen == {"tail": True, "second_is_new": True, "old_still_tail": True}


def test_shutdown_ends_at_its_deadline_with_a_warning_that_names_the_number(
    api: TestClient,
    hold: Hold,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    in_action = _held_action(hold, monkeypatch)
    reached, release = _held_drop(engine, monkeypatch)
    monkeypatch.setattr(runner, "_START_WAIT_SECONDS", 0.05)
    seen: dict[str, Any] = {}

    async def race() -> None:
        await engine.start(task["id"], pipeline["id"])
        await in_action.wait()
        job = engine._slots.jobs[task["id"]]
        hold.finish.set()
        await asyncio.wait_for(
            reached.wait(), 10
        )  # the task of the ended run hangs in its last steps
        with caplog.at_level(logging.WARNING, logger=runner.logger.name):
            await asyncio.wait_for(engine.shutdown(), 10)  # it returns at its deadline
        seen["job_waited_for"] = job.done()
        release.set()
        await asyncio.wait_for(asyncio.gather(job), 10)

    _on_loop(api, race, hold.finish, release)
    assert seen == {"job_waited_for": False}
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == ["The shutdown did not wait for 1 task(s) that were still running"]


def test_shutdown_ends_at_its_deadline_when_a_job_ignores_its_cancel(
    api: TestClient,
    hold: Hold,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    task, pipeline, engine = make_task(api), _flow(api), _engine(api)
    in_action, cancelled = asyncio.Event(), asyncio.Event()

    async def stubborn(node: dict[str, Any], limits: Any, view: Any = None) -> NodeResult:
        in_action.set()
        while not hold.finish.is_set():
            try:
                await hold.finish.wait()
            except asyncio.CancelledError:
                cancelled.set()  # it saw the cancel and goes on
        return NodeResult("pass")

    monkeypatch.setitem(EXECUTORS, NodeKind.TIMER, Registered(stubborn, False))
    monkeypatch.setattr(runner, "_START_WAIT_SECONDS", 0.05)
    seen: dict[str, Any] = {}

    async def race() -> None:
        await engine.start(task["id"], pipeline["id"])
        await in_action.wait()
        job = engine._slots.jobs[task["id"]]
        with caplog.at_level(logging.WARNING, logger=runner.logger.name):
            await asyncio.wait_for(engine.shutdown(), 10)
        seen["cancel_seen"] = cancelled.is_set()
        seen["job_still_running"] = not job.done()
        hold.finish.set()
        await asyncio.wait_for(asyncio.gather(job, return_exceptions=True), 10)

    _on_loop(api, race, hold.finish)
    assert seen == {"cancel_seen": True, "job_still_running": True}
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == ["The shutdown did not wait for 1 task(s) that were still running"]


# ── a run whose end is saved is waited for, one whose end is not saved is cancelled ──


def test_a_paused_run_with_a_saved_end_is_waited_for_and_a_run_without_one_is_cancelled(
    api: TestClient, hold: Hold, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A guard pauses the first run: the pause is committed, and its job stays registered, held after the commit. The second run is in its action.
    The shutdown cancels the second job (its end action is forgotten) and waits for the first without cancelling it (its end action is applied)."""
    paused, running, pipeline, engine = make_task(api), make_task(api), _flow(api), _engine(api)
    in_action = _held_action(hold, monkeypatch)
    applied = _recorded_ends(engine)
    committed, release = asyncio.Event(), asyncio.Event()
    finished: list[str] = []
    real_pause = engine._pause

    async def pause(task_id: str, note: str) -> None:
        await real_pause(task_id, note)  # the end is committed and marked
        committed.set()
        await release.wait()
        finished.append(task_id)

    monkeypatch.setattr(engine, "_pause", pause)
    seen: dict[str, Any] = {}

    async def race() -> None:
        first = await engine.start(paused["id"], pipeline["id"])
        engine.defer_to_end(paused["id"], first.execution_id, "archive")
        second = await engine.start(running["id"], pipeline["id"])
        engine.defer_to_end(running["id"], second.execution_id, "archive")
        await in_action.wait()
        while not {first.execution_id, second.execution_id} <= set(engine.monitors):
            await asyncio.sleep(0)  # both runs are in their actions
        first_job, second_job = engine._slots.jobs[paused["id"]], engine._slots.jobs[running["id"]]
        hooks = engine.monitors[first.execution_id][1].hooks
        await hooks.interrupt(Verdict("pause", "the guard pauses it"))
        await asyncio.wait_for(committed.wait(), 10)
        assert paused["id"] in engine._slots.jobs  # a paused run keeps its job until its last steps
        closing = asyncio.ensure_future(engine.shutdown())
        await asyncio.wait(
            {second_job}, timeout=10
        )  # the job without a saved end is cancelled and ends
        await _turns()
        seen["second_cancelled"] = second_job.cancelled()
        seen["first_cancelled_early"] = first_job.cancelled()
        seen["returned_early"] = closing.done()
        release.set()
        await asyncio.wait_for(closing, 10)
        seen["first_done"] = first_job.done() and not first_job.cancelled()
        seen["finished"] = list(finished)

    _on_loop(api, race, hold.finish, release)
    assert seen == {
        "second_cancelled": True,
        "first_cancelled_early": False,
        "returned_early": False,
        "first_done": True,
        "finished": [paused["id"]],
    }
    assert applied == [
        (paused["id"], "archive")
    ]  # the cancelled run's entry was forgotten, not applied
    assert engine.deferred(running["id"]) is None
    assert [status for status, _ in _rows(api, paused)] == ["stopped"]
    assert [status for status, _ in _rows(api, running)] == ["running"]
