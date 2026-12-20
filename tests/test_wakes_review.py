"""The wake service after the review of the engine core (ADR-182): what must hold at the edges. A wake is never lost at a shutdown or by a database error, a
card that a run that failed parked is not waiting, a continuation that was cancelled ends the waiting, a card that waits for ``all_done`` goes on when every
child is done even without a wake, and the places where the service looks (after a run, at the start, every 30 seconds) never act twice or on a run that is not
the one they are for. Each test names what it protects; the state table itself is in ``tests/test_wakes_service.py``."""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from openartifact import database
from openartifact.engine import card_waits
from openartifact.engine.executors import EXECUTORS, Registered
from openartifact.engine.results import NodeResult
from openartifact.engine.runner import RunEngine
from openartifact.exceptions import ArtifactError
from openartifact.models import NodeKind, StartedBy
from openartifact.tasks import wakes
from openartifact.tasks.service import ArtifactService
from tests import test_wakes_service
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    kind_of,
    link,
    make_task,
    node,
    post,
    slow_pipeline,
    wait_for_run,
    wait_until,
)
from tests.test_lane_meaning import card, meaning, put_rules
from tests.test_wait_children import _comments, _pipeline, _row, _run
from tests.test_wakes_service import (
    _entries,
    _finish,
    _in_app,
    _later,
    _parked,
    _plain,
    _service,
    _wake,
)

api = test_wakes_service.api  # the fixture of the tests of the state table


def _remember(api: TestClient, parent: dict[str, Any], sender: int = 99) -> None:
    async def go() -> None:
        async with database.new_session() as session:
            await card_waits.remember(session, parent["id"], sender=sender)
            await session.commit()

    _in_app(api, go)


def _executions(api: TestClient, task: dict[str, Any]) -> list[tuple[Any, Any]]:
    found = api.get(f"/api/tasks/{task['id']}/executions").json()["items"]
    return [(e.get("number"), e.get("status")) for e in found]


def _set_status(api: TestClient, execution_id: str, status: str) -> None:
    settings = api.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename, timeout=30) as conn:
        conn.execute("UPDATE executions SET status = ? WHERE id = ?", (status, execution_id))


class _Hook:
    """What the wake service has finished after the end of a run: the engine tells it in a task of its own, so a test that looks at the row right after
    the run has ended says nothing about what the service does at that end, unless it waits for the end of that look."""

    def __init__(self, api: TestClient) -> None:
        self._engine = api.app.state.engine  # type: ignore[attr-defined]
        self._original = self._engine.on_run_over
        self.finished: list[str] = []

        async def watched(task_id: str, execution_id: str) -> None:
            try:
                await self._original(task_id, execution_id)
            finally:
                self.finished.append(execution_id)

        self._engine.on_run_over = watched

    def waited_for(self, execution_id: str) -> None:
        wait_until(lambda: self.finished, lambda done: execution_id in done)

    def close(self) -> None:
        self._engine.on_run_over = self._original


class _Held:
    """A run that stays at a node until the test lets it go: a forced interleaving, no timer. The node kind *Edit Fields* is stood in for by an executor that
    waits for an event of the application's loop (a dry run does run it, and it skips a Timer, so a timer would hold nothing)."""

    def __init__(self, api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
        self._api = api
        self.entered: list[str] = []

        async def make() -> asyncio.Event:
            return asyncio.Event()

        self._event = _in_app(api, make)

        async def hold(*_args: Any, **_kwargs: Any) -> NodeResult:
            self.entered.append("held")
            await self._event.wait()
            return NodeResult("pass", output="let go")

        monkeypatch.setitem(EXECUTORS, NodeKind.SET, Registered(hold))

    def pipeline(self) -> dict[str, Any]:
        """A pipeline whose only node is the held one."""
        api = self._api
        definition = post(api, "/api/actions", name="Held")
        trigger, output = kind_of(api, definition, "trigger"), kind_of(api, definition, "output")
        for edge in api.get(graph_url(definition)).json()["edges"]:
            api.delete(f"{graph_url(definition)}/edges/{edge['id']}")
        held = node(api, definition, "set", name="Held", config={})
        connect(api, definition, trigger, "out", held, "in")
        connect(api, definition, held, "pass", output, "pass")
        pipeline = build_pipeline(api, stages=1, name="Held pipeline")
        link(api, pipeline, pipeline["stages"][0][1], definition)
        return pipeline

    def reached(self) -> None:
        """The run is at the node."""
        wait_until(lambda: list(self.entered), bool)

    def let_go(self) -> None:
        async def release() -> None:
            self._event.set()

        _in_app(self._api, release)


def _broken_database(*_args: Any, **_kwargs: Any) -> Any:
    raise OperationalError("SELECT", {}, Exception("database is locked"))


# ── S1: the shutdown ──────────────────────────────────────────────────────────────────


def test_a_wake_that_meets_the_shutdown_is_kept_and_the_pass_after_the_restart_delivers_it(
    api: TestClient,
) -> None:
    """The start is refused while the application shuts down; that refusal is "not now", so nothing takes the remembered wake away (the card would wait for
    ever after the restart)."""
    parent, _, (child,), first = _parked(api, done=0, open_=1)
    _finish(api, child)
    _remember(api, parent, sender=child["number"])
    engine = api.app.state.engine  # type: ignore[attr-defined]
    engine._state.closing = True
    try:
        assert _in_app(api, _service(api).sweep) == 1
        during = _wake(api, child)
    finally:
        engine._state.closing = False
    assert during.outcome == wakes.REMEMBERED
    row = _row(api, parent)
    assert row is not None and row["block"] and row["wake_count"] == 2, "both wakes are kept"
    assert [e["outcome"] for e in _entries(api, parent)] == ["remembered"], "and none was refused"
    _in_app(api, _service(api).sweep)
    _later(api, parent, first)
    assert len(_comments(api, parent)) == 1


# ── S2: a wake is never an exception ──────────────────────────────────────────────────


def test_a_database_error_while_waking_is_the_answer_and_the_wake_is_kept(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    parent, _, (child,), first = _parked(api, done=0, open_=1)
    _finish(api, child)
    original = card_waits.read
    monkeypatch.setattr(card_waits, "read", _broken_database)
    result = _wake(api, child)
    monkeypatch.setattr(card_waits, "read", original)
    assert result.outcome == wakes.NOT_WOKEN
    assert "OperationalError" in result.detail and "could not be delivered" in result.detail
    row = _row(api, parent)
    assert row is not None and row["block"] and row["wake_count"] == 1, "kept as well as it can be"
    _in_app(api, _service(api).sweep)
    _later(api, parent, first)


def test_a_wake_of_which_not_even_the_parent_can_be_read_is_an_answer_too(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    parent, _, (child,), _first = _parked(api, done=0, open_=1)
    monkeypatch.setattr(_service(api), "_session", _broken_database)
    result = _wake(api, child)
    assert (result.outcome, result.parent) == (wakes.NOT_WOKEN, None)
    assert "OperationalError" in result.detail
    assert _row(api, parent) is not None


def test_a_remembered_place_is_kept_when_the_start_fails_in_a_way_that_is_no_refusal(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The place is taken out of the row before it is started; when the start then fails in another way than a refusal, it must not be lost."""
    assert put_rules(api, "done", meaning("done")).status_code == 200
    parent = make_task(api, "Parent")
    child = card(api, "child", "done", parent_id=parent["id"])
    _, place = _plain(api)

    async def remember_place() -> None:
        async with database.new_session() as session:
            await card_waits.remember_place(
                session, parent["id"], place=place, sender=child["number"]
            )
            await session.commit()

    _in_app(api, remember_place)
    original = ArtifactService.start

    async def broken(self: ArtifactService, *args: Any, **kwargs: Any) -> Any:
        raise OperationalError("UPDATE", {}, Exception("database is locked"))

    monkeypatch.setattr(ArtifactService, "start", broken)
    _in_app(api, _service(api).sweep)  # the pass logs it and goes on
    row = _row(api, parent)
    assert row is not None and row["wake_place"], "the place is still there"
    monkeypatch.setattr(ArtifactService, "start", original)
    _in_app(api, _service(api).sweep)
    wait_until(lambda: _comments(api, parent), bool, timeout=15)
    assert _comments(api, parent) == ["plain"]


# ── S3: a card is parked only by a run that ended done ───────────────────────────────


class _PassFirst:
    """The pass (``CardWakes.sweep``, run by the watch loop every 30 seconds) ends the waiting of a card before the end of its run looks at it. The pass commits
    the row and writes the entry after that commit, in a session of its own; the end of the run then finds nothing to end and writes no entry. The entry is held
    until the test lets it go, so the order is certain: the row is gone and the entry is not there yet."""

    def __init__(self, api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
        self._api = api

        async def make() -> tuple[asyncio.Event, asyncio.Event]:
            return asyncio.Event(), asyncio.Event()

        reached, self._release = _in_app(api, make)
        noted = wakes.CardWakes._noted
        after_run = wakes.CardWakes.after_run

        async def held(service: Any, task_id: str, number: int, outcome: str, **facts: Any) -> Any:
            if outcome == card_waits.RELEASED:
                reached.set()  # the row is committed, the entry is not written
                await self._release.wait()
            return await noted(service, task_id, number, outcome, **facts)

        async def pass_first(service: Any, task_id: str, execution_id: str) -> None:
            self._pass = asyncio.ensure_future(service.sweep())
            await reached.wait()
            await after_run(service, task_id, execution_id)

        monkeypatch.setattr(wakes.CardWakes, "_noted", held)
        monkeypatch.setattr(wakes.CardWakes, "after_run", pass_first)
        _service(api)._engine.on_run_over = _service(
            api
        ).after_run  # the engine holds the method it was given

    def let_go(self) -> None:
        async def release() -> None:
            self._release.set()

        _in_app(self._api, release)


@pytest.mark.parametrize("pass_first", [False, True], ids=["end_of_run", "pass_first"])
def test_a_run_that_fails_after_it_parked_the_card_leaves_nothing_waiting(
    api: TestClient, monkeypatch: pytest.MonkeyPatch, pass_first: bool
) -> None:
    assert put_rules(api, "done", meaning("done")).status_code == 200
    parent = make_task(api, "Parent")
    child = card(api, "open", "backlog", parent_id=parent["id"])
    original = RunEngine._record

    async def failing(
        self: RunEngine, walk: Any, definition_id: Any, current: Any, *rest: Any
    ) -> Any:
        result = rest[2]
        if current["name"] == "Wait" and result is not None and (result.data or {}).get("waiting"):
            raise RuntimeError("the step could not be written")
        return await original(self, walk, definition_id, current, *rest)

    monkeypatch.setattr(RunEngine, "_record", failing)
    held = _PassFirst(api, monkeypatch) if pass_first else None
    hook = _Hook(api)
    try:
        assert _run(api, parent, _pipeline(api)).status_code == 201
        run = wait_for_run(api, parent, "failed")
        monkeypatch.setattr(RunEngine, "_record", original)
        wait_until(
            lambda: _row(api, parent), lambda found: found is None
        )  # the block was written, the run failed: it is not parked
        # the row goes in one commit and the entry that says why is written after it, by the end of the run or by the pass that came first: the end of the
        # look of the service is no sign that the entry is there
        hook.waited_for(run["execution_id"])
        if held is not None:
            held.let_go()
        entries = wait_until(lambda: _entries(api, parent), bool)  # the entry is the named state
    finally:
        hook.close()
    assert [(e["outcome"], e["reason"]) for e in entries] == [("released", wakes.NOT_DONE)]
    _finish(api, child)
    assert _wake(api, child).outcome == wakes.NOT_WAITING, "no wake continues a failed run"
    assert _comments(api, parent) == []
    assert run["status"] == "failed"


def test_the_pass_ends_the_waiting_of_a_card_whose_run_did_not_end_done(api: TestClient) -> None:
    """A run that was interrupted (a restart) never told the service: the pass at the start finds the parked card whose execution did not end done."""
    parent, _, (child,), first = _parked(api, done=0, open_=1)
    _finish(api, child)
    _set_status(api, first, "failed")
    _in_app(api, _service(api).start_up)
    assert _in_app(api, _service(api).sweep) == 1
    assert _row(api, parent) is None
    assert [e["reason"] for e in _entries(api, parent)] == [wakes.NOT_DONE]
    assert _comments(api, parent) == []


def test_a_card_that_waits_is_left_alone_while_its_run_that_parked_it_has_not_ended(
    api: TestClient,
) -> None:
    """The statuses of a run that is still going are no reason to end a waiting: a pass in the moment between the park and the end of that run does nothing."""
    parent, _, (child,), first = _parked(api, done=0, open_=1)
    _set_status(api, first, "running")
    engine = api.app.state.engine  # type: ignore[attr-defined]
    original = engine.check_can_start

    def busy(task_id: str) -> None:
        raise ArtifactError(409, "The artifact is already being processed")

    engine.check_can_start = busy
    try:
        _in_app(api, _service(api).sweep)
    finally:
        engine.check_can_start = original
    row = _row(api, parent)
    assert row is not None and row["block"] and _entries(api, parent) == []
    assert child  # the card keeps its child


# ── N1: delivered at once ─────────────────────────────────────────────────────────────


def test_a_wake_kept_for_a_card_that_is_free_by_then_is_delivered_at_once(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run that made the card busy ended while the wake was written, and its end looked at the row before: waiting for the pass 30 seconds later would
    be a delay for nothing."""
    parent, _, (child,), first = _parked(api, done=0, open_=1)
    _finish(api, child)
    service = _service(api)
    answers = iter(
        [True, True]
    )  # the check that the parked card is free, the check that the refusal is "not now"; then free

    async def busy(task_id: str) -> bool:
        return next(answers, False)

    monkeypatch.setattr(service, "_busy", busy)
    original = ArtifactService.start
    calls: list[int] = []

    async def refuse_first(self: ArtifactService, *args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == 1:
            raise ArtifactError(409, "The artifact is already being processed")
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(ArtifactService, "start", refuse_first)
    result = _wake(api, child)
    assert result.outcome == wakes.CONTINUED, "not 'remembered': it went on at once"
    _later(api, parent, first)
    assert len(calls) == 2 and len(_comments(api, parent)) == 1


# ── N2: the done lane is the signal ───────────────────────────────────────────────────


@pytest.mark.parametrize("mode", ["all_done", "every_wake"])
def test_a_card_goes_on_when_every_child_is_done_even_without_a_wake_in_both_settings(
    api: TestClient, mode: str
) -> None:
    """The arrival rule of the node passes in both settings of *Go on* when every child is done; so does the pass for a card that is parked already (a last
    child moved by hand, or a wake that was cut off by a restart would leave an ``every_wake`` card waiting for ever)."""
    parent, _, (one, two), first = _parked(api, done=0, open_=2, mode=mode)
    _finish(api, one)
    assert _in_app(api, _service(api).sweep) == 0, (
        "one child is open: nothing happens, nothing is said"
    )
    assert _entries(api, parent) == []
    _finish(api, two)  # no wake at all (moved by hand, or the child's run was interrupted)
    assert _in_app(api, _service(api).sweep) == 1
    _later(api, parent, first)
    assert _comments(api, parent) == [
        "Then ran: 2 of 2 done; waited true; by null; wakes 0; done 2 of 2"
    ]
    assert _entries(api, parent) == [
        {
            "outcome": "continued",
            "done": 2,
            "total": 2,
            "count": 0,
            "reason": "every child is done",
        }
    ], "no child is named: none woke it"
    assert _row(api, parent) is None


def test_a_card_at_every_wake_with_open_children_is_not_continued_by_the_done_lane_alone(
    api: TestClient,
) -> None:
    """Only the case "every child is done" goes on without a wake; while a child is open an ``every_wake`` card goes on by a wake alone."""
    parent, _, (one, _two), first = _parked(api, done=0, open_=2, mode="every_wake")
    _finish(api, one)  # moved by hand, no wake: one child is still open
    for _ in range(2):
        assert _in_app(api, _service(api).sweep) == 0
    row = _row(api, parent)
    assert row is not None and row["block"] and _entries(api, parent) == []
    assert len(_executions(api, parent)) == 1, "no second run was started"
    assert _wake(api, one).outcome == wakes.CONTINUED, "a wake still does"
    _later(api, parent, first)


def test_a_remembered_place_at_every_wake_with_open_children_starts_there_and_does_not_continue_the_card(
    api: TestClient,
) -> None:
    """The pass looks at a card that holds a place (a start that was kept): the card at ``every_wake`` has open children and no wake, so it is not continued
    from the waiting point as well; the start at the place is the only run that follows."""
    parent, _, (child,), first = _parked(api, done=0, open_=1, mode="every_wake")
    _, place = _plain(api)

    async def remember_place() -> None:
        async with database.new_session() as session:
            await card_waits.remember_place(
                session, parent["id"], place=place, sender=child["number"]
            )
            await session.commit()

    _in_app(api, remember_place)
    _in_app(api, _service(api).sweep)
    _later(api, parent, first)
    assert _comments(api, parent) == ["plain"], "the run at the place, none from the waiting point"
    assert len(_executions(api, parent)) == 2


def test_an_archived_card_that_waits_is_asked_quietly_at_every_pass_and_goes_on_when_it_is_back(
    api: TestClient,
) -> None:
    """ADR-182, accepted limit: the card stays parked while archived; no entry is made at every pass; an ``all_done`` card goes on after it is unarchived."""
    parent, _, (child,), first = _parked(api, done=0, open_=1)
    _finish(api, child)
    api.post(f"/api/tasks/{parent['id']}/archive").raise_for_status()
    for _ in range(3):
        _in_app(api, _service(api).sweep)
    row = _row(api, parent)
    assert row is not None and row["block"], "still parked"
    assert _entries(api, parent) == [], (
        "and quiet: no wake was remembered, nothing is refused again"
    )
    api.post(f"/api/tasks/{parent['id']}/unarchive").raise_for_status()
    _in_app(api, _service(api).sweep)
    _later(api, parent, first)


def test_an_archived_card_that_holds_a_remembered_wake_says_once_that_it_was_not_woken(
    api: TestClient,
) -> None:
    parent, _, (child,), _first = _parked(api, done=0, open_=1)
    _finish(api, child)
    _remember(api, parent, sender=child["number"])
    api.post(f"/api/tasks/{parent['id']}/archive").raise_for_status()
    for _ in range(3):
        _in_app(api, _service(api).sweep)
    found = _entries(api, parent)
    assert [e["outcome"] for e in found] == ["not_woken"], "once: the wake is cleared by it"
    assert "archived" in found[0]["reason"]
    row = _row(api, parent)
    assert row is not None and row["block"] and row["wake_count"] == 0


# ── N3: a place is not said again and again ───────────────────────────────────────────


def test_a_place_kept_while_the_stop_is_on_leaves_one_entry_and_is_started_when_it_is_off(
    api: TestClient,
) -> None:
    parent, _, (child,), first = _parked(api, done=0, open_=1)
    _, place = _plain(api)
    api.put("/api/settings/personal", json={"show_stop_switch": True}).raise_for_status()
    api.put("/api/settings/stop", json={"active": True}).raise_for_status()
    assert _wake(api, child, place=place).outcome == wakes.REMEMBERED
    for _ in range(3):
        _in_app(api, _service(api).sweep)
    assert [e["outcome"] for e in _entries(api, parent)] == ["remembered"], (
        "one entry, not one per pass"
    )
    row = _row(api, parent)
    assert row is not None and row["wake_place"], "the place is still kept"
    api.put("/api/settings/stop", json={"active": False}).raise_for_status()
    _in_app(api, _service(api).sweep)
    _later(api, parent, first)
    assert _comments(api, parent) == ["plain"]
    assert [e["outcome"] for e in _entries(api, parent)][-1] == "started"


# ── N4: a continuation that was cancelled ends the waiting ───────────────────────────


def test_a_cancelled_queued_continuation_ends_the_waiting_and_is_not_queued_again(
    api: TestClient,
) -> None:
    parent, _, (child,), _first = _parked(api, done=0, open_=1)
    _finish(api, child)
    from tests.test_wait_children import _run as start

    other = make_task(api, "busy")
    assert start(api, other, slow_pipeline(api, stage_name="S{}")).status_code == 201
    wait_for_run(api, other, "running")
    api.put("/api/settings/personal", json={"max_parallel_executions": 1}).raise_for_status()
    assert _wake(api, child).outcome == wakes.CONTINUED
    assert [s for _n, s in _executions(api, parent)].count("queued") == 1
    api.post(f"/api/tasks/{parent['id']}/run/stop").raise_for_status()  # the user cancels it
    _in_app(api, _service(api).sweep)
    assert _row(api, parent) is None, "nothing is parked, nothing is remembered"
    assert [e["reason"] for e in _entries(api, parent) if e["outcome"] == "released"] == [
        wakes.CANCELLED
    ]
    _in_app(api, _service(api).sweep)
    assert [s for _n, s in _executions(api, parent)].count("queued") == 0, "not queued again"
    api.post(f"/api/tasks/{other['id']}/run/stop").raise_for_status()
    assert _comments(api, parent) == []


def test_a_queued_continuation_that_cannot_begin_ends_the_waiting_and_says_why(
    api: TestClient,
) -> None:
    """The pipeline is deleted while the continuation waits in the queue: when the entry comes to its turn the start fails (the execution ends failed, it never
    ran), and the pass ends the waiting with the reason; nothing stays parked and nothing is queued again."""
    parent, pipeline, (child,), _first = _parked(api, done=0, open_=1)
    _finish(api, child)
    other = make_task(api, "busy")
    assert _run(api, other, slow_pipeline(api, stage_name="S{}")).status_code == 201
    wait_for_run(api, other, "running")
    api.put("/api/settings/personal", json={"max_parallel_executions": 1}).raise_for_status()
    assert _wake(api, child).outcome == wakes.CONTINUED
    row = _row(api, parent)
    assert row is not None and row["continuing_id"], "the continuation waits in the queue"
    assert api.delete(graph_url(pipeline)).status_code == 204
    api.post(f"/api/tasks/{other['id']}/run/stop").raise_for_status()  # the entry comes to its turn
    wait_until(lambda: _executions(api, parent)[:1], lambda newest: newest[0][1] == "failed")
    _in_app(api, _service(api).sweep)
    assert _row(api, parent) is None, "no row is left"
    assert [e["reason"] for e in _entries(api, parent) if e["outcome"] == "released"] == [
        wakes.NOT_BEGUN
    ]
    assert wakes.NOT_BEGUN == "waiting ended: the continuation could not begin"
    _in_app(api, _service(api).sweep)
    assert [s for _n, s in _executions(api, parent)].count("queued") == 0, "not queued again"
    assert _comments(api, parent) == []


def test_a_start_by_hand_that_waits_in_the_queue_and_is_cancelled_leaves_the_card_parked(
    api: TestClient,
) -> None:
    """Only the continuation is marked: a start of the card in another way that was cancelled is no reason to end its waiting."""
    parent, pipeline, (_child,), _first = _parked(api, done=0, open_=1)
    other = make_task(api, "busy")
    assert _run(api, other, slow_pipeline(api, stage_name="S{}")).status_code == 201
    wait_for_run(api, other, "running")
    api.put("/api/settings/personal", json={"max_parallel_executions": 1}).raise_for_status()
    queued = api.post(f"/api/tasks/{parent['id']}/run", json={"pipeline_id": pipeline["id"]})
    assert queued.status_code == 202
    api.post(f"/api/tasks/{parent['id']}/run/stop").raise_for_status()
    _in_app(api, _service(api).sweep)
    row = _row(api, parent)
    assert row is not None and row["block"] and row["continuing_id"] is None
    api.post(f"/api/tasks/{other['id']}/run/stop").raise_for_status()


# ── N5: only the node parks ───────────────────────────────────────────────────────────


def test_a_node_of_another_kind_that_hands_over_the_mark_does_not_park_the_card(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def impostor(*_args: Any, **_kwargs: Any) -> NodeResult:
        return NodeResult("pass", output="done", data={"wait_children": "all_done"})

    monkeypatch.setitem(EXECUTORS, NodeKind.SET, Registered(impostor))
    task = make_task(api, "Card")
    pipeline = build_pipeline(api, stages=1, name="Impostor")
    definition = post(api, "/api/actions", name="Impostor action")
    trigger, output = kind_of(api, definition, "trigger"), kind_of(api, definition, "output")
    for edge in api.get(graph_url(definition)).json()["edges"]:
        api.delete(f"{graph_url(definition)}/edges/{edge['id']}")
    fake = node(api, definition, "set", name="Fake", config={})
    after = node(
        api,
        definition,
        "artifact",
        name="After",
        config={"operation": "Add comment", "text": "went on"},
    )
    connect(api, definition, trigger, "out", fake, "in")
    connect(api, definition, fake, "pass", after, "in")
    connect(api, definition, after, "pass", output, "pass")
    link(api, pipeline, pipeline["stages"][0][1], definition)
    assert _run(api, task, pipeline).status_code == 201
    run = wait_for_run(api, task, "done")
    assert run["note"] in (None, "")
    assert _comments(api, task) == ["went on"], "the card went on and was not parked"
    assert _row(api, task) is None


# ── N7: the pass at the start ─────────────────────────────────────────────────────────


def test_the_pass_at_the_start_keeps_the_wake_of_a_card_that_has_a_start_in_the_queue(
    api: TestClient,
) -> None:
    assert put_rules(api, "done", meaning("done")).status_code == 200
    queued_card, free_card = make_task(api, "Queued"), make_task(api, "Free")
    other = make_task(api, "busy")
    assert _run(api, other, slow_pipeline(api, stage_name="S{}")).status_code == 201
    wait_for_run(api, other, "running")
    api.put("/api/settings/personal", json={"max_parallel_executions": 1}).raise_for_status()
    assert _run(api, queued_card, _pipeline(api)).status_code == 202
    for target in (queued_card, free_card):
        _remember(api, target)
    _in_app(api, _service(api).start_up)
    kept, dropped = _row(api, queued_card), _row(api, free_card)
    assert kept is not None and kept["wake_count"] == 1, "its start survived the restart"
    assert dropped is None
    api.post(f"/api/tasks/{queued_card['id']}/run/stop").raise_for_status()
    api.post(f"/api/tasks/{other['id']}/run/stop").raise_for_status()


def test_the_watch_makes_the_pass_at_the_start_again_until_it_has_succeeded_and_survives_a_failed_pass(
    api: TestClient,
) -> None:
    service = object.__new__(
        wakes.CardWakes
    )  # not the one of the application: its own watch must not meet the two stand-ins
    starts: list[int] = []
    sweeps: list[int] = []

    async def go() -> tuple[int, int]:
        done = asyncio.Event()

        async def start_up() -> None:
            starts.append(1)
            if len(starts) == 1:
                raise RuntimeError("database is locked")

        async def sweep() -> int:
            sweeps.append(len(starts))
            if len(sweeps) == 1:
                raise RuntimeError("database is locked")
            done.set()
            return 0

        service.start_up = start_up  # type: ignore[method-assign]
        service.sweep = sweep  # type: ignore[method-assign]
        task = asyncio.ensure_future(service.watch(0.01))
        try:
            await asyncio.wait_for(done.wait(), 30)
        finally:
            task.cancel()
        return len(starts), len(sweeps)

    assert _in_app(api, go) == (2, 2)
    assert sweeps == [2, 2], (
        "no pass ran before the start-up pass had succeeded; a failed pass did not end the loop"
    )


# ── the end of a run, the hook ────────────────────────────────────────────────────────


def test_a_hook_that_fails_does_not_break_the_end_of_a_run(
    api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    engine = api.app.state.engine  # type: ignore[attr-defined]
    original = engine.on_run_over
    seen: list[str] = []

    async def failing(task_id: str, execution_id: str) -> None:
        seen.append(task_id)
        raise RuntimeError("the wake service is broken")

    engine.on_run_over = failing
    plain, _ = _plain(api)
    task = make_task(api, "Card")
    try:
        with caplog.at_level(logging.ERROR):
            assert _run(api, task, plain).status_code == 201
            wait_for_run(api, task, "done")
            wait_until(lambda: seen, bool)
    finally:
        engine.on_run_over = original
    assert any("could not be looked at" in r.getMessage() for r in caplog.records)
    assert _comments(api, task) == ["plain"]


# ── the places where the service looks at the end of a run ───────────────────────────


def test_a_dry_run_that_ends_leaves_a_plain_wake_of_a_card_that_is_not_parked(
    api: TestClient,
) -> None:
    task = make_task(api, "Card")
    plain, _ = _plain(api)
    _remember(api, task)
    hook = _Hook(api)
    try:
        assert _run(api, task, plain, dry_run=True).status_code == 201
        run = wait_for_run(api, task, "done")
        hook.waited_for(run["execution_id"])
    finally:
        hook.close()
    row = _row(api, task)
    assert row is not None and row["wake_count"] == 1, "a dry run is no run of the card"


def test_a_wake_that_came_while_a_dry_run_was_busy_is_kept_when_it_ends_and_the_pass_delivers_it(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The parked card is busy with a dry run: the wake is remembered; the end of the dry run is no run of the card and looks at nothing, the next pass
    delivers (ADR-182, section 2.4)."""
    parent, _, (child,), first = _parked(api, done=0, open_=1)
    _finish(api, child)
    held = _Held(api, monkeypatch)
    assert _run(api, parent, held.pipeline(), dry_run=True).status_code == 201
    held.reached()
    assert _wake(api, child).outcome == wakes.REMEMBERED
    hook = _Hook(api)
    try:
        held.let_go()
        run = wait_for_run(api, parent, "done", lambda r: r["execution_id"] != first)
        hook.waited_for(run["execution_id"])
    finally:
        hook.close()
    row = _row(api, parent)
    assert row is not None and row["block"] and row["wake_count"] == 1, (
        "kept by the end of a dry run"
    )
    assert _comments(api, parent) == []
    _in_app(api, _service(api).sweep)
    _later(api, parent, first)
    assert len(_comments(api, parent)) == 1


def test_the_end_of_a_run_that_is_not_the_one_that_parked_the_card_continues_nothing(
    api: TestClient,
) -> None:
    parent, _, (child,), _first = _parked(api, done=0, open_=1)
    _finish(api, child)
    _remember(api, parent, sender=child["number"])
    other = make_task(api, "Other")
    plain, _ = _plain(api)
    assert _run(api, other, plain).status_code == 201
    stranger = wait_for_run(api, other, "done")["execution_id"]
    _in_app(api, lambda: _service(api).after_run(parent["id"], stranger))
    row = _row(api, parent)
    assert row is not None and row["block"] and row["wake_count"] == 1
    assert _comments(api, parent) == [], "no continuation was started"


def test_a_wake_that_only_counts_is_cleared_and_not_counted_again_at_the_next_pass(
    api: TestClient,
) -> None:
    parent, _, (one, _two), _first = _parked(api, done=0, open_=2)
    _finish(api, one)
    _remember(api, parent, sender=one["number"])
    _in_app(api, _service(api).sweep)
    _in_app(api, _service(api).sweep)
    row = _row(api, parent)
    assert row is not None and row["block"] and row["wake_count"] == 0
    assert [e["outcome"] for e in _entries(api, parent)] == ["still_waiting"], "once"


# ── a pipeline that is gone ───────────────────────────────────────────────────────────


def _delete_place(api: TestClient, pipeline: dict[str, Any], gone: str) -> None:
    """Take the place where a parked card waits out of the pipeline: the pipeline, its stage, or the action of the stage that holds the waiting node."""
    if gone == "pipeline":
        assert api.delete(graph_url(pipeline)).status_code == 204
    else:
        stage, action = pipeline["stages"][0]
        target = stage if gone == "stage" else action
        assert api.delete(f"{graph_url(pipeline)}/nodes/{target['id']}").status_code == 204


@pytest.mark.parametrize("gone", ["pipeline", "stage", "action"])
def test_a_wake_for_a_place_that_is_gone_for_good_ends_the_waiting_once_and_says_why(
    api: TestClient, gone: str
) -> None:
    """ADR-182: a continuation that is refused for good (the pipeline, stage or action is not there) is the same case as a waiting node that is gone: the waiting
    ends once, the entry names the reason, and the pass does not try again."""
    parent, pipeline, (child,), _first = _parked(api, done=0, open_=1)
    _finish(api, child)
    _delete_place(api, pipeline, gone)
    result = _wake(api, child)
    assert result.outcome == wakes.NOT_WOKEN and result.detail
    assert _row(api, parent) is None, "nothing waits any more, nothing is remembered"
    found = _entries(api, parent)
    assert [(e["outcome"], e["reason"]) for e in found] == [("not_woken", result.detail)]
    for _ in range(2):
        assert _in_app(api, _service(api).sweep) == 0
    assert _entries(api, parent) == found, "not said again"
    assert len(_executions(api, parent)) == 1 and _comments(api, parent) == []


def test_only_a_start_with_a_resume_block_says_by_a_code_that_its_place_is_gone(
    api: TestClient,
) -> None:
    """The code ``place_gone`` is for the continuations: a start that is no continuation is refused as before (422, no code)."""
    parent, pipeline, _children, _first = _parked(api, done=0, open_=1)
    block = _row(api, parent)["block"]  # type: ignore[index]
    _delete_place(api, pipeline, "pipeline")

    async def refused(resume: dict[str, Any] | None) -> tuple[int, str | None]:
        try:
            await api.app.state.artifacts.start(  # type: ignore[attr-defined]
                parent["id"],
                pipeline["id"],
                None,
                None,
                StartedBy.SYSTEM,
                retarget=False,
                resume=resume,
            )
        except ArtifactError as error:
            return error.status, error.code
        raise AssertionError("the start was not refused")

    assert _in_app(api, lambda: refused({"block": block, "approved": None, "text": ""})) == (
        422,
        "place_gone",
    )
    assert _in_app(api, lambda: refused(None)) == (422, None)


@pytest.mark.parametrize("mode", ["all_done", "every_wake"])
def test_the_pass_ends_the_waiting_of_a_card_whose_place_is_gone_and_does_not_try_again(
    api: TestClient, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """Every child is done and no wake came (the pass continues the card); the pipeline was deleted meanwhile. One start is tried, refused for good, and the
    waiting ends with an entry; the next passes find nothing (they used to start and refuse again every 30 seconds, without a word)."""
    parent, pipeline, (child,), _first = _parked(api, done=0, open_=1, mode=mode)
    _finish(api, child)
    _delete_place(api, pipeline, "pipeline")
    original = ArtifactService.start
    tried: list[Any] = []

    async def counted(self: ArtifactService, *args: Any, **kwargs: Any) -> Any:
        tried.append(args)
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(ArtifactService, "start", counted)
    for _ in range(3):
        _in_app(api, _service(api).sweep)
    assert len(tried) == 1, "one try, no retry"
    assert _row(api, parent) is None
    (entry,) = _entries(api, parent)
    assert entry["outcome"] == "not_woken" and "does not exist" in entry["reason"]


def test_a_refusal_for_now_keeps_the_waiting_and_is_tried_again_by_the_pass(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The counterpart: a refusal that is "not now" (here: a run on its way) ends nothing; the row stays parked and the next pass starts the card."""
    parent, _, (child,), first = _parked(api, done=0, open_=1)
    _finish(api, child)
    original = ArtifactService.start
    tried: list[Any] = []

    async def busy_once(self: ArtifactService, *args: Any, **kwargs: Any) -> Any:
        tried.append(args)
        if len(tried) == 1:
            raise ArtifactError(409, "A run is on its way", "queued")
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(ArtifactService, "start", busy_once)
    _in_app(api, _service(api).sweep)
    row = _row(api, parent)
    assert row is not None and row["block"], "still parked"
    _in_app(api, _service(api).sweep)
    _later(api, parent, first)
    assert len(tried) == 2
