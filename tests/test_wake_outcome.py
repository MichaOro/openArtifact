"""What the wake-up of the queue is told about one start: ``WakeOutcome`` is a type, the loop handles each of its members, and it does not
try an entry that was gone a second time in the same wake-up."""

from __future__ import annotations

import ast
import asyncio
import inspect
import logging
import uuid
from collections.abc import Callable, Coroutine, Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import queue as run_queue
from openartifact.engine import waker
from openartifact.engine.runner import RunEngine
from openartifact.engine.waker import WakeOutcome
from openartifact.models import Execution, ExecutionQueue
from tests.engine_owner_support import HEADERS, TOKEN, _admission
from tests.helpers import make_task, slow_pipeline


class _NoSession:
    """A session of nothing: the queue is read through a patched ``head``."""

    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *exc: Any) -> None:
        return None


def _entry(n: int = 1) -> run_queue.Entry:
    return run_queue.Entry(n, f"execution-{n}", f"task-{n}", {"pipeline_id": "p"})


class _Heads:
    """The entries ``head`` answers one after the other (the last one again and again when ``repeat``), and how often it was asked."""

    def __init__(self, entries: list[run_queue.Entry], *, repeat: bool = False) -> None:
        self.entries = entries
        self.repeat = repeat
        self.asked = 0

    async def __call__(self, session: Any) -> run_queue.Entry | None:
        self.asked += 1
        if self.asked <= len(self.entries):
            return self.entries[self.asked - 1]
        return self.entries[-1] if self.repeat else None


def _waker(
    monkeypatch: pytest.MonkeyPatch,
    heads: _Heads,
    start: Callable[[run_queue.Entry], Coroutine[Any, Any, WakeOutcome]],
) -> waker.Waker:
    async def nothing() -> None:
        return None

    async def not_called(entry: run_queue.Entry) -> WakeOutcome:
        raise AssertionError("a queued start was woken as a waiting run")

    def quiet() -> Coroutine[Any, Any, None]:
        return nothing()

    owner = waker.Waker(
        _admission(),
        open_session=_NoSession,  # type: ignore[arg-type]
        publish_places=nothing,
        start_entry=start,
        wake_waiting=not_called,
        quiet_wake=quiet,
    )
    monkeypatch.setattr(owner, "sync_queued", nothing)
    monkeypatch.setattr(run_queue, "head", heads)
    return owner


def test_the_outcomes_are_the_strings_that_logs_and_tests_know() -> None:
    assert {member.name: member.value for member in WakeOutcome} == {
        "STARTED": "started",
        "GONE": "gone",
        "KEPT": "kept",
        "BLOCKED": "blocked",
    }
    assert str(WakeOutcome.GONE) == "gone"
    assert f"{WakeOutcome.KEPT}" == "kept"


@pytest.mark.parametrize("outcome", list(WakeOutcome), ids=lambda member: member.value)
def test_the_wake_loop_handles_every_outcome(
    monkeypatch: pytest.MonkeyPatch, outcome: WakeOutcome
) -> None:
    """``started`` counts and goes on, ``gone`` goes on, ``kept`` and ``blocked`` end the wake-up (first in first out)."""
    attempts: list[str] = []

    async def start(entry: run_queue.Entry) -> WakeOutcome:
        attempts.append(entry.task_id)
        return outcome

    heads = _Heads([_entry(1), _entry(2)])
    owner = _waker(monkeypatch, heads, start)

    started = asyncio.run(owner.wake())

    goes_on = outcome in (WakeOutcome.STARTED, WakeOutcome.GONE)
    assert attempts == (["task-1", "task-2"] if goes_on else ["task-1"])
    assert started == (2 if outcome is WakeOutcome.STARTED else 0)
    assert (
        owner.admission.slots.busy("task-1") is False
    )  # the mark of the start is gone in every case


def _wake_method() -> ast.AsyncFunctionDef:
    tree = ast.parse(inspect.getsource(waker))
    (cls,) = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Waker"]
    (method,) = [n for n in cls.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "wake"]
    return method


def test_the_wake_loop_names_every_outcome_and_ends_in_assert_never() -> None:
    """A new member that the loop does not handle is reported by mypy: the ``match`` ends in ``assert_never``, and no outcome is compared as
    a string."""
    method = _wake_method()
    (match,) = [n for n in ast.walk(method) if isinstance(n, ast.Match)]
    named = {
        node.attr
        for case in match.cases
        for node in ast.walk(case.pattern)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "WakeOutcome"
    }
    assert named == {member.name for member in WakeOutcome}
    last = match.cases[-1]
    assert (
        isinstance(last.pattern, ast.MatchAs) and last.pattern.pattern is None
    )  # the case that catches the rest
    calls = [
        n.func.id
        for stmt in last.body
        for n in ast.walk(stmt)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
    ]
    assert calls == ["assert_never"]
    strings = {
        n.value
        for n in ast.walk(method)
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    }
    assert strings.isdisjoint({member.value for member in WakeOutcome})


class _TriedTooOftenError(AssertionError):
    """A start that was tried more often than a wake-up may try it."""


def test_an_entry_that_is_gone_every_time_is_tried_once_and_the_wake_up_ends(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The queue gives the same entry again and again (its row stays); the lock is held while the loop works, so a loop that tried it again
    would never let go of it. The count is the held point: a second try fails the test instead of spinning."""
    attempts: list[str] = []

    async def start(entry: run_queue.Entry) -> WakeOutcome:
        attempts.append(entry.execution_id)
        if len(attempts) > 1:
            raise _TriedTooOftenError(f"{entry.execution_id} was tried {len(attempts)} times")
        return WakeOutcome.GONE

    heads = _Heads([_entry(1)], repeat=True)
    owner = _waker(monkeypatch, heads, start)

    started = asyncio.run(owner.wake())

    assert (started, attempts) == (0, ["execution-1"])
    assert owner.lock.locked() is False
    assert owner.admission.slots.busy("task-1") is False


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


def test_a_queue_row_of_an_execution_that_is_not_queued_is_dropped_from_the_mirror_and_tried_once(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An inconsistent row (its execution is neither queued nor waiting): the start finds that out, rolls back, and says ``gone``. The row is
    still there, so the queue gives the same entry again; the wake-up must not try the start again, it removes the row."""
    engine: RunEngine = api.app.state.engine  # type: ignore[attr-defined]
    pipeline = slow_pipeline(api)
    task = make_task(api)
    execution_id = str(uuid.uuid4())
    request = {
        "pipeline_id": pipeline["id"],
        "stage_id": None,
        "action_id": None,
        "started_by": "user",
        "retarget": False,
        "resume": None,
    }
    outcomes: list[WakeOutcome] = []
    dropped: list[str] = []
    real_start_entry = engine._start_entry
    real_drop = engine._queue_mirror.drop_queued

    async def counted(entry: run_queue.Entry) -> WakeOutcome:
        if len(outcomes) >= 2:
            raise _TriedTooOftenError(f"{entry.execution_id} was tried {len(outcomes) + 1} times")
        outcome = await real_start_entry(entry)
        outcomes.append(outcome)
        return outcome

    def drop(task_id: str) -> bool:
        dropped.append(task_id)
        return real_drop(task_id)

    monkeypatch.setattr(engine, "_start_entry", counted)
    monkeypatch.setattr(engine._queue_mirror, "drop_queued", drop)

    async def scenario() -> tuple[int, int | None]:
        async with engine._session() as session:
            session.add(
                Execution(
                    id=execution_id,
                    task_id=task["id"],
                    number=1,
                    pipeline_id=pipeline["id"],
                    status="failed",
                    started_by="user",
                )
            )
            await session.flush()
            await run_queue.add(session, execution_id, task["id"], request)
            await session.commit()
        engine._queue_mirror.queued[task["id"]] = execution_id
        started = await engine.wake()
        async with engine._session() as session:
            return started, await run_queue.position_of(session, execution_id)

    assert api.portal is not None
    started, position = api.portal.call(scenario)

    assert outcomes == [WakeOutcome.GONE]
    assert dropped == [task["id"]]
    assert started == 0
    assert position is None  # the wake-up removed the row of the ended execution


def test_a_wake_up_that_ends_at_a_row_it_cannot_clear_says_so_once_and_leaves_the_row(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The row of an execution that is neither queued nor waiting stays the head when the wake-up cannot remove it: the queue behind it does
    not move. The wake-up says that once, with the entry and the execution, and does not try the entry again."""

    async def start(entry: run_queue.Entry) -> WakeOutcome:
        return WakeOutcome.GONE

    async def not_removed(session: Any, execution_id: str) -> bool:
        return False  # the guard of the removal found the execution queued or waiting after all

    # the state is what the execution of the row says; the row is from before it ended
    heads = _Heads([run_queue.Entry(1, "execution-1", "task-1", {}, state="failed")], repeat=True)
    owner = _waker(monkeypatch, heads, start)
    monkeypatch.setattr(run_queue, "drop_orphan", not_removed)

    with caplog.at_level("DEBUG", logger="openartifact.engine.waker"):
        started = asyncio.run(owner.wake())
        errors = [record for record in caplog.records if record.levelname == "ERROR"]

    assert started == 0
    assert len(errors) == 1
    message = errors[0].getMessage()
    assert "execution-1" in message  # the execution
    assert "task-1" in message  # the card of the entry
    assert "failed" in message  # what the execution is
    assert "not removed" in message
    assert "blocks the queue" in message
    assert heads.asked == 2  # the entry was read, tried, read again and left


def test_the_inconsistent_row_of_the_database_is_reported_once_and_removed(
    api: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    engine: RunEngine = api.app.state.engine  # type: ignore[attr-defined]
    pipeline = slow_pipeline(api)
    task = make_task(api)
    execution_id = str(uuid.uuid4())
    request = {
        "pipeline_id": pipeline["id"],
        "stage_id": None,
        "action_id": None,
        "started_by": "user",
        "retarget": False,
        "resume": None,
    }

    async def scenario() -> tuple[int, int | None]:
        async with engine._session() as session:
            session.add(
                Execution(
                    id=execution_id,
                    task_id=task["id"],
                    number=1,
                    pipeline_id=pipeline["id"],
                    status="failed",
                    started_by="user",
                )
            )
            await session.flush()
            await run_queue.add(session, execution_id, task["id"], request)
            await session.commit()
        engine._queue_mirror.queued[task["id"]] = execution_id
        started = await engine.wake()
        async with engine._session() as session:
            return started, await run_queue.position_of(session, execution_id)

    assert api.portal is not None
    with caplog.at_level("DEBUG", logger="openartifact.engine.waker"):
        started, position = api.portal.call(scenario)
    logged = [
        (record.levelname, record.getMessage())
        for record in caplog.records
        if record.name == "openartifact.engine.waker" and record.levelno >= logging.WARNING
    ]

    assert (started, position) == (0, None)  # not started, and the row is gone
    assert [level for level, _ in logged] == ["WARNING"]  # once, and not as an error
    message = logged[0][1]
    assert execution_id in message
    assert task["id"] in message
    assert "failed" in message  # the state that was found
    assert "removed" in message
    assert "not removed" not in message


def _request(pipeline: dict[str, Any]) -> dict[str, Any]:
    return {
        "pipeline_id": pipeline["id"],
        "stage_id": None,
        "action_id": None,
        "started_by": "user",
        "retarget": False,
        "resume": None,
    }


async def _put_in_queue(
    engine: RunEngine, pipeline: dict[str, Any], task: dict[str, Any], status: str
) -> str:
    """An execution of ``status`` with a row at the end of the queue; returns its id."""
    execution_id = str(uuid.uuid4())
    async with engine._session() as session:
        session.add(
            Execution(
                id=execution_id,
                task_id=task["id"],
                number=1,
                pipeline_id=pipeline["id"],
                status=status,
                started_by="user",
            )
        )
        await session.flush()
        await run_queue.add(session, execution_id, task["id"], _request(pipeline))
        await session.commit()
    return execution_id


async def _rows(engine: RunEngine) -> list[str]:
    async with engine._session() as session:
        return list(
            (
                await session.execute(
                    select(ExecutionQueue.execution_id).order_by(ExecutionQueue.seq)
                )
            ).scalars()
        )


def test_the_entry_behind_an_orphan_row_starts_in_the_same_wake_up(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The row of an ended execution is at the head; the entry behind it goes in the same wake-up, not after somebody removed the row."""
    engine: RunEngine = api.app.state.engine  # type: ignore[attr-defined]
    pipeline = slow_pipeline(api)
    orphan_task, next_task = make_task(api), make_task(api)
    real_start_entry = engine._start_entry
    begun: list[str] = []

    async def start(entry: run_queue.Entry) -> WakeOutcome:
        if entry.task_id != next_task["id"]:
            return await real_start_entry(entry)
        begun.append(
            entry.execution_id
        )  # the start itself is not what is held here: it takes the row, as a start does
        async with engine._session() as session:
            await run_queue.take(session, entry.execution_id)
            await session.commit()
        return WakeOutcome.STARTED

    monkeypatch.setattr(engine, "_start_entry", start)

    async def scenario() -> tuple[int, list[str], str, str]:
        orphan = await _put_in_queue(engine, pipeline, orphan_task, "failed")
        queued = await _put_in_queue(engine, pipeline, next_task, "queued")
        engine._queue_mirror.queued[orphan_task["id"]] = orphan
        engine._queue_mirror.queued[next_task["id"]] = queued
        started = await engine.wake()
        return started, await _rows(engine), orphan, queued

    assert api.portal is not None
    started, rows, _orphan, queued = api.portal.call(scenario)

    assert begun == [queued]
    assert started == 1
    assert rows == []


def test_the_row_of_a_waiting_run_is_never_removed_as_an_orphan(
    api: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A start that says ``gone`` for a row whose execution still waits (the run could not be ended meanwhile) does not cost the row: the
    removal checks the state of the execution in its own statement."""
    engine: RunEngine = api.app.state.engine  # type: ignore[attr-defined]
    pipeline = slow_pipeline(api)
    task = make_task(api)
    tried: list[str] = []

    async def wake_waiting(entry: run_queue.Entry) -> WakeOutcome:
        tried.append(entry.execution_id)
        return WakeOutcome.GONE

    monkeypatch.setattr(engine, "_wake_waiting", wake_waiting)

    async def scenario() -> tuple[int, list[str], str]:
        waiting = await _put_in_queue(engine, pipeline, task, "waiting")
        started = await engine.wake()
        return started, await _rows(engine), waiting

    assert api.portal is not None
    with caplog.at_level("DEBUG", logger="openartifact.engine.waker"):
        started, rows, waiting = api.portal.call(scenario)
    errors = [record.getMessage() for record in caplog.records if record.levelname == "ERROR"]

    assert (started, tried) == (0, [waiting])  # tried once
    assert rows == [waiting]  # and the row of the waiting run is still there
    assert len(errors) == 1
    assert "not removed" in errors[0]


class _RefusingSession:
    """A session whose every statement fails, as a database that does not answer."""

    async def __aenter__(self) -> _RefusingSession:
        return self

    async def __aexit__(self, *exc: Any) -> None:
        return None

    async def execute(self, *args: Any, **kwargs: Any) -> Any:
        self.statements = getattr(self, "statements", 0) + 1
        raise OperationalError("DELETE", {}, Exception("database is locked"))

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None


def test_a_removal_that_fails_is_logged_and_the_row_stays_the_head(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The database does not answer when the row of the ended execution is to go: the wake-up says so with the cause, does not try the entry
    again, and ends (the row is read again by the next wake-up, which tries once more)."""
    sessions: list[_RefusingSession] = []
    attempts: list[str] = []

    def refusing() -> _RefusingSession:
        sessions.append(_RefusingSession())
        return sessions[-1]

    async def start(entry: run_queue.Entry) -> WakeOutcome:
        attempts.append(entry.execution_id)
        return WakeOutcome.GONE

    heads = _Heads([run_queue.Entry(1, "execution-1", "task-1", {}, state="failed")], repeat=True)
    owner = _waker(monkeypatch, heads, start)
    owner._open_session = refusing  # type: ignore[assignment]

    with caplog.at_level("DEBUG", logger="openartifact.engine.waker"):
        started = asyncio.run(owner.wake())
        errors = [record for record in caplog.records if record.levelname == "ERROR"]

    assert (started, attempts) == (0, ["execution-1"])
    assert (
        sum(getattr(session, "statements", 0) for session in sessions) >= 1
    )  # the removal was tried
    assert len(errors) == 1
    assert errors[0].exc_info is not None  # with the cause
    message = errors[0].getMessage()
    assert "execution-1" in message
    assert "not removed" in message
    assert "blocks the queue" in message
    assert owner.lock.locked() is False
