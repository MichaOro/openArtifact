"""The places of the run engine: ``RunSlots`` holds the starts, the jobs and the limits, and every decision it takes part in is synchronous.

Part of the tests of who owns which state of the run engine: each state that mirrors the database has one owner, and ``RunEngine`` reaches it
only through that owner."""

from __future__ import annotations

import ast
import asyncio
import enum
import inspect
import sys
from collections.abc import Generator
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import slots
from tests.engine_owner_support import (
    BUSY,
    HEADERS,
    STOPPED,
    TOKEN,
    _admission,
    _asynchronous_methods,
    _engine,
    _fake_job,
    _fake_parked,
    _refusal,
)
from tests.helpers import build_pipeline, make_task, wait_for_run


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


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
