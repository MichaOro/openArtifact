"""The wake-ups of the queue: ``Waker`` works one wake-up at a time on the queue and reaches no owner but through the admission.

Part of the tests of who owns which state of the run engine: each state that mirrors the database has one owner, and ``RunEngine`` reaches it
only through that owner."""

from __future__ import annotations

import ast
import asyncio
import gc
import inspect
import warnings
from collections.abc import Callable, Coroutine, Generator
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import admission, quota, slots, stop_switch, waker
from openartifact.engine import queue as run_queue
from openartifact.engine.runner import RunEngine
from openartifact.exceptions import ArtifactError
from tests.engine_owner_support import (
    HEADERS,
    TOKEN,
    _admission,
    _class_named,
    _engine,
    _imports,
    _module_tree,
    _self_attribute_nodes,
)
from tests.helpers import make_task, slow_pipeline


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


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
