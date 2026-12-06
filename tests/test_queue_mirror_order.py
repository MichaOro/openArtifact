"""The mirror of the queue and the order in which the starts are let through: a wake-up that reads the queue keeps what a stop or a cancel removed
meanwhile away, a start never takes the place of a run that waits, and the mirror is read from the database before the first request."""

from __future__ import annotations

import asyncio
from collections.abc import Generator
from contextlib import asynccontextmanager
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import admission, guard_views, quota, slots, stop_switch, waker
from openartifact.engine import queue as run_queue
from openartifact.engine.runner import RunEngine
from openartifact.exceptions import ArtifactError
from tests.engine_owner_support import _quota_settings
from tests.helpers import make_task, slow_pipeline, wait_until
from tests.test_engine_state_owners_admission import _first_action
from tests.test_integration import HEADERS, TOKEN


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


def _engine(client: TestClient) -> RunEngine:
    return client.app.state.engine  # type: ignore[attr-defined,no-any-return]


def _refusal(owner: admission.Admission, task_id: str) -> tuple[int, str, str | None] | None:
    try:
        owner.check_can_start(task_id)
    except ArtifactError as refused:
        return refused.status, refused.message, refused.code
    return None


class _Nothing:
    """A session that the held read of the tests never uses."""


@asynccontextmanager
async def _session() -> Any:
    yield _Nothing()


async def _unused(*args: Any) -> Any:
    raise AssertionError("the waker called back into the engine")


def _waker(owner: admission.Admission) -> waker.Waker:
    return waker.Waker(
        owner,
        open_session=_session,  # type: ignore[arg-type]
        publish_places=_unused,
        start_entry=_unused,
        wake_waiting=_unused,
        quiet_wake=_unused,
    )


def _admission(max_runs: int = 2) -> admission.Admission:
    return admission.Admission(
        stop_switch.StopGate(), quota.QuotaGate(), slots.RunSlots(max_runs), run_queue.QueueMirror()
    )


def _fake_job() -> Any:
    """What a running job is to the owners here: one entry (never run, never awaited)."""
    return object()


class _HeldRead:
    """``run_queue.states`` that reads what it is given at once, then waits until the test lets it return."""

    def __init__(self, found: dict[str, tuple[str, str]]) -> None:
        self.found = found
        self.read = asyncio.Event()
        self.release = asyncio.Event()

    async def __call__(self, session: Any) -> dict[str, tuple[str, str]]:
        found = dict(self.found)
        self.read.set()
        await self.release.wait()
        return found


# ── the read of the queue does not bring back what was removed meanwhile ──


def test_a_queued_card_removed_while_the_queue_is_read_does_not_come_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _admission()
    mirror = owner.queue_mirror
    held = _HeldRead({"gone": ("e-gone", "queued"), "stays": ("e-stays", "queued")})
    monkeypatch.setattr(run_queue, "states", held)
    mirror.queued.update({"gone": "e-gone", "stays": "e-stays"})
    sync = _waker(owner).sync_queued

    async def scenario() -> None:
        reading = asyncio.create_task(sync())
        await held.read.wait()
        mirror.queued.pop(
            "gone"
        )  # cancel_queued or a start that began took it, the read has it still
        held.release.set()
        await reading

    asyncio.run(scenario())
    assert mirror.queued == {"stays": "e-stays"}
    assert _refusal(owner, "gone") is None
    assert _refusal(owner, "stays") == (409, "The artifact is already queued", "queued")
    assert owner.must_wait() is True  # the card that stays queued: nobody goes before it


def test_a_card_removed_by_the_emergency_stop_while_the_queue_is_read_does_not_come_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _admission()
    mirror = owner.queue_mirror
    held = _HeldRead({"a": ("e-a", "queued"), "b": ("e-b", "queued")})
    monkeypatch.setattr(run_queue, "states", held)
    mirror.queued.update({"a": "e-a", "b": "e-b"})
    sync = _waker(owner).sync_queued

    async def scenario() -> None:
        reading = asyncio.create_task(sync())
        await held.read.wait()
        mirror.queued.clear()  # what the emergency stop does once the rows are gone
        held.release.set()
        await reading

    asyncio.run(scenario())
    assert mirror.queued == {}
    assert owner.must_wait() is False


def test_a_waiting_run_that_ended_while_the_queue_is_read_does_not_come_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _admission()
    mirror = owner.queue_mirror
    held = _HeldRead({"w": ("e-w", "waiting")})
    monkeypatch.setattr(run_queue, "states", held)
    mirror.waiting["w"] = "e-w"
    sync = _waker(owner).sync_queued

    async def scenario() -> None:
        reading = asyncio.create_task(sync())
        await held.read.wait()
        mirror.waiting.pop("w")  # the run was stopped, its row is gone
        held.release.set()
        await reading

    asyncio.run(scenario())
    assert mirror.waiting == {}
    assert _refusal(owner, "w") is None


def test_a_card_found_in_the_database_and_added_to_the_mirror_meanwhile_is_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _admission()
    mirror = owner.queue_mirror
    held = _HeldRead({"old": ("e-old", "queued")})
    monkeypatch.setattr(run_queue, "states", held)
    mirror.queued["old"] = "e-old"
    sync = _waker(owner).sync_queued

    async def scenario() -> None:
        reading = asyncio.create_task(sync())
        await held.read.wait()
        mirror.queued["late"] = "e-late"  # committed while the read was on its way
        held.release.set()
        await reading

    asyncio.run(scenario())
    assert mirror.queued == {"old": "e-old", "late": "e-late"}


def test_a_waiting_run_whose_row_is_still_written_stays_when_the_queue_is_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _admission()
    mirror = owner.queue_mirror
    held = _HeldRead({})  # the read finds no row: the run's transaction has not committed yet
    monkeypatch.setattr(run_queue, "states", held)
    owner.slots.jobs["w"] = _fake_job()  # its job lives until the wait is stored
    owner.enter_wait("w", "e-w", None)
    mirror.waiting["ended"] = "e-ended"  # no job: its row is gone, it goes
    sync = _waker(owner).sync_queued

    async def scenario() -> None:
        reading = asyncio.create_task(sync())
        await held.read.wait()
        held.release.set()
        await reading

    asyncio.run(scenario())
    assert mirror.waiting == {"w": "e-w"}
    assert owner.must_wait() is True  # whoever starts now goes after the run that waits


def test_a_queued_card_cancelled_while_the_queue_is_read_can_start_again_at_once(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _engine(api)
    pipeline = slow_pipeline(api)
    first, second = make_task(api), make_task(api)
    assert api.put("/api/settings/personal", json={"max_parallel_executions": 1}).status_code == 200

    def run(task: dict[str, Any]) -> Any:
        return api.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]})

    assert run(first).status_code == 201
    assert run(second).status_code == 202
    real_states = run_queue.states
    seen: list[Any] = []

    async def scenario() -> None:
        read_done, let_go = asyncio.Event(), asyncio.Event()

        async def held(session: Any) -> Any:
            found = await real_states(session)
            if asyncio.current_task() is reading:  # the reads of the other wake-ups go through
                read_done.set()
                await let_go.wait()
            return found

        monkeypatch.setattr(run_queue, "states", held)
        reading = asyncio.create_task(engine._waker.sync_queued())
        await read_done.wait()
        assert (await engine.cancel_queued(second["id"])) is not None
        let_go.set()
        await reading
        seen.extend([dict(engine._queue_mirror.queued), _refusal(engine._admission, second["id"])])

    assert api.portal is not None
    try:
        api.portal.call(scenario)
        assert seen == [{}, None]
    finally:
        api.post(f"/api/tasks/{first['id']}/run/stop")


# ── the order in which the starts are let through ─────────────────────


def test_a_start_whose_first_place_is_asked_after_a_run_began_to_wait_does_not_take_the_place() -> (
    None
):
    owner = _admission()
    owner.quota_gate.configure(_quota_settings(1.0, claude=0.75))
    snapshot, stage, _ = _first_action(quota.CLAUDE_CODE)
    assert owner.must_wait() is False  # the start was let through: nobody waited
    owner.enter_wait("w", "e-w", None)  # while it read its pipeline, a run began to wait
    assert (
        owner.first_place("c", snapshot, stage, "act") == quota.CLAUDE_CODE
    )  # it fits, but goes after
    assert owner.quota_gate.has("c") is False
    assert owner.quota_gate.used() == Decimal(
        0
    )  # nothing was taken: the place stays for the run that waits


def test_the_first_place_of_a_start_goes_on_when_only_starts_wait_in_the_queue() -> None:
    owner = _admission()
    owner.quota_gate.configure(_quota_settings(1.0, claude=0.75))
    snapshot, stage, _ = _first_action(quota.CLAUDE_CODE)
    owner.queue_mirror.queued["q"] = (
        "e-q"  # the head of the queue is asked for its place, as the others are behind it
    )
    assert owner.first_place("q", snapshot, stage, "act") is None
    assert owner.quota_gate.holds("q", "act") is True


def test_a_queued_head_does_not_take_the_place_of_a_run_whose_wait_is_being_written(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = _admission()
    owner.quota_gate.configure(_quota_settings(1.0, claude=0.75))
    snapshot, stage, _ = _first_action(quota.CLAUDE_CODE)
    held = _HeldRead(
        {"head": ("e-head", "queued")}
    )  # the database has the queued head and not the wait
    monkeypatch.setattr(run_queue, "states", held)
    owner.queue_mirror.queued["head"] = "e-head"
    owner.slots.jobs["w"] = _fake_job()
    owner.enter_wait("w", "e-w", None)
    sync = _waker(owner).sync_queued

    async def scenario() -> None:
        reading = asyncio.create_task(sync())
        await held.read.wait()
        held.release.set()
        await reading

    asyncio.run(scenario())
    assert owner.queue_mirror.waiting == {"w": "e-w"}
    assert owner.first_place("head", snapshot, stage, "act") == quota.CLAUDE_CODE
    assert owner.quota_gate.used() == Decimal(0)


# ── the mirror after a restart ────────────────────────────────────────


def test_a_start_after_a_restart_is_refused_for_a_card_that_waited_in_the_queue_before_any_wake_up(
    api: TestClient,
) -> None:
    engine = _engine(api)
    pipeline = slow_pipeline(api)
    task = make_task(api)
    engine._slots.parallel_limit = 0  # no place: the start is queued, nothing begins it
    queued = api.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]})
    assert queued.status_code == 202
    # the application that restarts: its engine has an empty mirror and has not woken the queue yet
    restarted = RunEngine(engine._bus, engine._session)
    began: list[str] = []

    async def begin(task_id: str, *args: Any, **kwargs: Any) -> Any:
        began.append(task_id)

    restarted._start = begin  # type: ignore[method-assign]

    async def early_start() -> tuple[int, str, str | None] | None:
        await restarted.recover()
        try:
            await restarted.start(task["id"], pipeline["id"])
        except ArtifactError as refused:
            return refused.status, refused.message, refused.code
        return None

    try:
        assert api.portal is not None
        assert api.portal.call(early_start) == (409, "The artifact is already queued", "queued")
        assert began == []
        assert restarted._queue_mirror.queued == {task["id"]: queued.json()["id"]}
    finally:
        api.post(f"/api/tasks/{task['id']}/run/stop")


# ── the first wake-up of the application ──────────────────────────────


def test_reading_the_quota_at_start_does_not_ask_for_a_wake_up_but_changing_it_does(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = _engine(api)
    asked: list[str] = []
    monkeypatch.setattr(engine, "wake_soon", lambda: asked.append("wake"))
    assert api.portal is not None
    api.portal.call(engine.refresh_quota)
    assert (
        asked == []
    )  # the first wake-up is the first pass of the queue watch, after the views are made
    engine.set_quota({})
    assert asked == ["wake"]


def test_the_first_wake_up_after_the_start_comes_after_the_views_of_the_guards_are_made(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    app = _create_app(settings)
    calls: list[str] = []
    real_install = guard_views.install
    real_wake = app.state.engine.wake

    def install(*args: Any, **kwargs: Any) -> Any:
        result = real_install(*args, **kwargs)
        calls.append("views made")
        return result

    async def wake() -> int:
        calls.append("wake")
        return int(await real_wake())

    monkeypatch.setattr(guard_views, "install", install)
    monkeypatch.setattr(app.state.engine, "wake", wake)
    with TestClient(app, headers=HEADERS) as client:
        wait_until(lambda: list(calls), lambda seen: "wake" in seen)
        assert client.get("/health").status_code == 200
    assert calls[:2] == ["views made", "wake"]
