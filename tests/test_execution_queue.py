"""The queue of executions (card #366, ADR-129): a real start that meets a limit is queued with 202 and its place instead of being refused, begins
first in first out when a place is free (end of an execution, a changed limit, the 30 second check, a restart), can be cancelled, and a dry run
is never queued."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from alembic import command
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import queue as run_queue
from tests.helpers import (
    alembic_config,
    build_definition,
    build_pipeline,
    graph_url,
    link,
    make_task,
    slow_pipeline,
    wait_for_run,
    wait_until,
)
from tests.test_integration import HEADERS, TOKEN, _content, _tool

GUARD_VIEWS = (
    "v_guard_runs",
    "v_guard_steps",
    "v_guard_tool_calls",
    "v_guard_artifacts",
    "v_guard_lanes",
)


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


def _published_slow(client: TestClient) -> dict[str, Any]:
    """The slow pipeline with its action, both published (a rerun runs the published version)."""
    pipeline = build_pipeline(client, stages=1, stage_name="Stage {}")
    definition = build_definition(client, "Wait", seconds=30)
    link(client, pipeline, pipeline["stages"][0][1], definition)
    assert client.post(f"{graph_url(definition)}/publish").status_code in (200, 201)
    assert client.post(f"{graph_url(pipeline)}/publish").status_code in (200, 201)
    return pipeline


def _engine(client: TestClient) -> Any:
    return client.app.state.engine  # type: ignore[attr-defined]


def _limit(client: TestClient, value: Any) -> None:
    assert (
        client.put("/api/settings/personal", json={"max_parallel_executions": value}).status_code
        == 200
    )


def _run(client: TestClient, task: dict[str, Any], pipeline: dict[str, Any], **body: Any) -> Any:
    return client.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"], **body})


def _stop(client: TestClient, task: dict[str, Any]) -> Any:
    return client.post(f"/api/tasks/{task['id']}/run/stop")


def _executions(client: TestClient, task: dict[str, Any]) -> list[dict[str, Any]]:
    return client.get(f"/api/tasks/{task['id']}/executions").json()["items"]  # type: ignore[no-any-return]


def _newest(client: TestClient, task: dict[str, Any]) -> dict[str, Any]:
    return _executions(client, task)[0]


def _wait_execution(
    client: TestClient, task: dict[str, Any], status: str, timeout: float = 10.0
) -> dict[str, Any]:
    return wait_until(
        lambda: _newest(client, task), lambda e: e["status"] == status, timeout=timeout
    )


def _db(client: TestClient) -> sqlite3.Connection:
    settings = client.app.state.settings  # type: ignore[attr-defined]
    return sqlite3.connect(settings.data_dir / settings.database_filename)


def _queue_rows(client: TestClient) -> list[str]:
    with _db(client) as db:
        return [r[0] for r in db.execute("SELECT task_id FROM execution_queue ORDER BY seq")]


def _call(client: TestClient, make: Callable[[], Any]) -> Any:
    assert client.portal is not None
    return client.portal.call(make)


def _stop_all(client: TestClient, tasks: list[dict[str, Any]]) -> None:
    for task in tasks:
        _stop(client, task)


# ── queued instead of refused ─────────────────────────────────────────


def test_a_start_at_the_parallel_limit_is_queued_with_202_and_its_place(api: TestClient) -> None:
    pipeline = slow_pipeline(api)
    first, second, third = (make_task(api) for _ in range(3))
    _limit(api, 1)
    assert _run(api, first, pipeline).status_code == 201
    queued = _run(api, second, pipeline)
    assert queued.status_code == 202, queued.text
    body = queued.json()
    assert (body["status"], body["queue_position"], body["note"]) == (
        "queued",
        1,
        "Queued: position 1",
    )
    assert body["execution_number"] == 1 and body["task_id"] == second["id"]
    assert _run(api, third, pipeline).json()["queue_position"] == 2
    execution = _newest(api, second)
    assert (execution["status"], execution["note"]) == ("queued", "Queued: position 1")
    assert execution["queued_at"] is not None and execution["finished_at"] is None
    assert _queue_rows(api) == [second["id"], third["id"]]
    _stop_all(api, [first, second, third])


def test_a_start_above_the_operators_limit_is_queued_not_refused_with_429(
    migrated_settings: Settings,
) -> None:
    settings = migrated_settings.model_copy(
        update={"api_token": TOKEN, "secret_key": "k" * 40, "max_concurrent_runs": 2}
    )
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        pipeline = slow_pipeline(client)
        tasks = [make_task(client) for _ in range(3)]
        assert _run(client, tasks[0], pipeline).status_code == 201
        assert _run(client, tasks[1], pipeline).status_code == 201
        queued = _run(client, tasks[2], pipeline)
        assert queued.status_code == 202 and queued.json()["status"] == "queued"
        assert len(_engine(client)._slots.jobs) == 2  # the waiting one is not counted as running
        _stop(client, tasks[0])
        _wait_execution(client, tasks[2], "running")
        _stop_all(client, tasks)


def test_a_second_start_of_a_queued_card_is_409_like_a_card_that_is_processed(
    api: TestClient,
) -> None:
    pipeline = slow_pipeline(api)
    first, second = make_task(api), make_task(api)
    _limit(api, 1)
    _run(api, first, pipeline)
    assert _run(api, second, pipeline).status_code == 202
    again = _run(api, second, pipeline)
    assert again.status_code == 409 and again.json()["code"] == "queued"
    assert len(_executions(api, second)) == 1
    _stop_all(api, [first, second])


def test_the_other_ways_to_start_answer_202_when_queued(api: TestClient) -> None:
    pipeline = _published_slow(api)
    held, v1_card, mcp_card, rerun_card = (make_task(api) for _ in range(4))
    _limit(api, 1)
    _run(api, held, pipeline)
    over_v1 = api.post(
        f"/api/v1/artifacts/{v1_card['number']}/run", json={"pipeline_id": pipeline["id"]}
    )
    assert over_v1.status_code == 202 and over_v1.json()["queue_position"] == 1
    over_mcp = _tool(
        api, "start_processing", artifact=str(mcp_card["number"]), pipeline=pipeline["id"]
    )
    assert not over_mcp.get("isError")
    assert _content(over_mcp)["status"] == "queued" and _content(over_mcp)["queue_position"] == 2
    # a rerun of a finished execution queues like any start
    _stop(api, held)  # frees the place, the first of the queue (v1_card) takes it
    _wait_execution(api, v1_card, "running")
    finished = _newest(api, held)
    assert finished["status"] == "stopped"
    other = api.post(f"/api/executions/{finished['id']}/rerun")
    assert other.status_code == 202, other.text
    assert other.json()["status"] == "queued"
    over_v1_rerun = api.post(f"/api/v1/executions/{finished['id']}/rerun")
    assert over_v1_rerun.status_code == 409  # that card waits already: the rule of a second start
    del rerun_card
    for task in (held, v1_card, mcp_card):
        _stop(api, task)


def test_a_dry_run_always_starts_at_once_and_is_never_queued_or_refused_at_a_limit(
    api: TestClient,
) -> None:
    pipeline = slow_pipeline(api)
    real, dry, dry_two = (make_task(api) for _ in range(3))
    _limit(api, 1)
    assert _run(api, real, pipeline).status_code == 201
    first = _run(api, dry, pipeline, dry_run=True)
    assert first.status_code == 201 and first.json()["status"] != "queued"
    assert _run(api, dry_two, pipeline, dry_run=True).status_code == 201  # no limit holds it back
    assert _queue_rows(api) == []
    assert all(e["queued_at"] is None for t in (dry, dry_two) for e in _executions(api, t))
    assert _newest(api, dry)["dry_run"] is True
    _stop_all(api, [real, dry, dry_two])


def test_a_running_dry_run_counts_as_an_execution_for_the_starts_that_wait(
    api: TestClient,
) -> None:
    """A dry run holds a place like any run (it is never blocked itself): with one running, the place is not free for a real start."""
    engine = _engine(api)
    _limit(api, 1)
    assert engine._admission.has_room() is True
    engine._slots.jobs["a-running-dry-run"] = (
        object()
    )  # what a running job is to the count: one entry
    try:
        assert engine._admission.has_room() is False and engine._must_wait() is True
    finally:
        del engine._slots.jobs["a-running-dry-run"]


# ── order and waking ─────────────────────────────────────────────────


def test_the_queue_is_first_in_first_out_and_an_end_wakes_the_next(api: TestClient) -> None:
    pipeline = slow_pipeline(api)
    tasks = [make_task(api) for _ in range(4)]
    _limit(api, 1)
    _run(api, tasks[0], pipeline)
    for task in tasks[1:]:
        assert _run(api, task, pipeline).status_code == 202
    assert _stop(api, tasks[0]).status_code == 200
    _wait_execution(api, tasks[1], "running")
    assert (_newest(api, tasks[2])["status"], _newest(api, tasks[3])["status"]) == (
        "queued",
        "queued",
    )
    # the places moved up with one write
    assert _newest(api, tasks[2])["note"] == "Queued: position 1"
    assert _newest(api, tasks[3])["note"] == "Queued: position 2"
    assert _stop(api, tasks[1]).status_code == 200
    _wait_execution(api, tasks[2], "running")
    assert _newest(api, tasks[3])["note"] == "Queued: position 1"
    assert _stop(api, tasks[2]).status_code == 200
    _wait_execution(api, tasks[3], "running")
    assert _queue_rows(api) == []
    _stop(api, tasks[3])


def test_a_run_that_ends_by_itself_wakes_the_queue_too(api: TestClient) -> None:
    short = slow_pipeline(api, seconds=1, stage_name="Short {}")
    long_one = slow_pipeline(api, seconds=30, stage_name="Long {}")
    first, second = make_task(api), make_task(api)
    _limit(api, 1)
    assert _run(api, first, short).status_code == 201
    assert _run(api, second, long_one).status_code == 202
    _wait_execution(api, second, "running", timeout=15)
    assert _newest(api, first)["status"] == "done"
    _stop(api, second)


def test_the_places_start_in_the_order_of_queueing_also_when_two_places_free_up(
    api: TestClient,
) -> None:
    pipeline = slow_pipeline(api)
    tasks = [make_task(api) for _ in range(5)]
    _limit(api, 1)
    _run(api, tasks[0], pipeline)
    for task in tasks[1:]:
        _run(api, task, pipeline)
    _limit(api, 3)  # two more places: the two oldest begin, not any two
    _wait_execution(api, tasks[1], "running")
    _wait_execution(api, tasks[2], "running")
    assert (_newest(api, tasks[3])["status"], _newest(api, tasks[4])["status"]) == (
        "queued",
        "queued",
    )
    _stop_all(api, tasks)


def test_a_changed_limit_wakes_the_queue(api: TestClient) -> None:
    pipeline = slow_pipeline(api)
    first, second = make_task(api), make_task(api)
    _limit(api, 1)
    _run(api, first, pipeline)
    assert _run(api, second, pipeline).status_code == 202
    _limit(api, 2)
    _wait_execution(api, second, "running")
    _stop_all(api, [first, second])


def test_the_safety_check_begins_what_a_missed_wake_up_left(api: TestClient) -> None:
    """A place becomes free without anybody waking the queue (the limit is changed in memory only): the check every 30 seconds finds it."""
    pipeline = slow_pipeline(api)
    first, second = make_task(api), make_task(api)
    _limit(api, 1)
    _run(api, first, pipeline)
    assert _run(api, second, pipeline).status_code == 202
    engine = _engine(api)
    time.sleep(0.3)  # the wake-up the queueing asked for has run and found no place
    engine._slots.set_parallel_limit(2)  # no wake-up
    time.sleep(0.3)
    assert _newest(api, second)["status"] == "queued"
    assert run_queue.CHECK_SECONDS == 30.0

    async def watch() -> asyncio.Task[None]:
        return asyncio.create_task(engine.watch_queue(interval=0.05))

    async def end(task: asyncio.Task[None]) -> None:
        task.cancel()

    watcher = _call(api, watch)
    try:
        _wait_execution(api, second, "running")
    finally:
        _call(api, lambda: end(watcher))
    _stop_all(api, [first, second])


def test_two_starts_on_the_last_place_one_runs_and_one_waits(api: TestClient) -> None:
    pipeline = slow_pipeline(api)
    tasks = [make_task(api) for _ in range(3)]
    _limit(api, 2)
    _run(api, tasks[0], pipeline)
    engine = _engine(api)

    async def race() -> tuple[Any, ...]:
        return await asyncio.gather(
            engine.start(tasks[1]["id"], pipeline["id"]),
            engine.start(tasks[2]["id"], pipeline["id"]),
        )

    results = _call(api, race)
    assert sorted(r.status for r in results) == ["queued", "running"]
    assert len(engine._slots.jobs) == 2
    _stop_all(api, tasks)


def test_many_wake_ups_at_once_never_give_a_place_twice(api: TestClient) -> None:
    pipeline = slow_pipeline(api)
    tasks = [make_task(api) for _ in range(4)]
    _limit(api, 1)
    _run(api, tasks[0], pipeline)
    for task in tasks[1:]:
        _run(api, task, pipeline)
    engine = _engine(api)
    time.sleep(0.3)  # the wake-ups the queueing asked for have run and found no place
    engine._slots.set_parallel_limit(2)  # one place is free and nobody woke the queue

    async def wake_all() -> list[int]:
        return list(await asyncio.gather(*(engine.wake() for _ in range(6))))

    started = _call(api, wake_all)
    assert sum(started) == 1
    assert len(engine._slots.jobs) == 2
    assert _queue_rows(api) == [tasks[2]["id"], tasks[3]["id"]]
    _stop_all(api, tasks)


def test_an_end_and_a_wake_up_at_the_same_time_start_only_one(api: TestClient) -> None:
    pipeline = slow_pipeline(api)
    tasks = [make_task(api) for _ in range(3)]
    _limit(api, 1)
    _run(api, tasks[0], pipeline)
    _run(api, tasks[1], pipeline)
    _run(api, tasks[2], pipeline)
    engine = _engine(api)

    async def both() -> None:
        await asyncio.gather(engine.stop(tasks[0]["id"]), engine.wake(), engine.wake())

    _call(api, both)
    _wait_execution(api, tasks[1], "running")
    time.sleep(0.3)
    assert len(engine._slots.jobs) == 1
    assert _newest(api, tasks[2])["status"] == "queued"
    _stop_all(api, tasks)


# ── restart ──────────────────────────────────────────────────────────


def test_recover_ends_what_ran_but_leaves_what_waited(api: TestClient) -> None:
    pipeline = slow_pipeline(api)
    first, second = make_task(api), make_task(api)
    _limit(api, 1)
    _run(api, first, pipeline)
    _run(api, second, pipeline)
    _call(api, _engine(api).recover)
    assert _newest(api, first)["note"] == "Interrupted by restart"
    waiting = _newest(api, second)
    assert (waiting["status"], waiting["note"]) == ("queued", "Queued: position 1")
    assert _queue_rows(api) == [second["id"]]
    _stop_all(api, [first, second])


def test_a_waiting_entry_survives_a_restart_and_begins_after_it(
    migrated_settings: Settings,
) -> None:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        pipeline = slow_pipeline(client)
        first, second = make_task(client), make_task(client)
        _limit(client, 1)
        _run(client, first, pipeline)
        assert _run(client, second, pipeline).status_code == 202
        second_id = second["id"]
        first_id = first["id"]
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        both = {first_id: first, second_id: second}
        wait_for_run(client, both[second_id], "running", timeout=15)
        assert _newest(client, first)["note"] == "Interrupted by restart"
        assert _newest(client, second)["status"] == "running"
        assert _newest(client, second)["queued_at"] is not None
        _stop(client, second)


# ── cancelling ───────────────────────────────────────────────────────


def test_stopping_a_queued_card_cancels_its_entry_and_the_places_close_up(
    api: TestClient,
) -> None:
    pipeline = slow_pipeline(api)
    tasks = [make_task(api) for _ in range(3)]
    _limit(api, 1)
    _run(api, tasks[0], pipeline)
    _run(api, tasks[1], pipeline)
    _run(api, tasks[2], pipeline)
    stopped = _stop(api, tasks[1])
    assert stopped.status_code == 200
    assert (stopped.json()["status"], stopped.json()["note"]) == (
        "stopped",
        "Cancelled while queued",
    )
    cancelled = _newest(api, tasks[1])
    assert (cancelled["status"], cancelled["note"]) == ("stopped", "Cancelled while queued")
    assert cancelled["finished_at"] is not None and cancelled["end_cause"] is None
    assert _queue_rows(api) == [tasks[2]["id"]]
    assert _newest(api, tasks[2])["note"] == "Queued: position 1"
    assert _stop(api, tasks[1]).status_code == 409  # nothing waits for it any more
    assert _run(api, tasks[1], pipeline).status_code == 202  # and it can be started again
    _stop_all(api, tasks)


def test_the_emergency_stop_ends_the_waiting_ones_too(api: TestClient) -> None:
    pipeline = slow_pipeline(api)
    first, second = make_task(api), make_task(api)
    _limit(api, 1)
    _run(api, first, pipeline)
    assert _run(api, second, pipeline).status_code == 202
    assert api.put("/api/settings/personal", json={"show_stop_switch": True}).status_code == 200
    assert api.put("/api/settings/stop", json={"active": True}).json()["aborted"] == 2
    ended = _newest(api, second)
    assert (ended["status"], ended["note"]) == ("stopped", "EMERGENCY STOP")
    assert _queue_rows(api) == []
    refused = _run(api, make_task(api), pipeline)
    assert refused.status_code == 409 and refused.json()["code"] == "stopped"
    api.put("/api/settings/stop", json={"active": False})


def test_deleting_a_queued_card_removes_its_entry(api: TestClient) -> None:
    pipeline = slow_pipeline(api)
    tasks = [make_task(api) for _ in range(3)]
    _limit(api, 1)
    _run(api, tasks[0], pipeline)
    _run(api, tasks[1], pipeline)
    _run(api, tasks[2], pipeline)
    assert api.delete(f"/api/tasks/{tasks[1]['id']}").status_code == 204
    assert _queue_rows(api) == [tasks[2]["id"]]
    wait_until(
        lambda: _newest(api, tasks[2])["note"],
        lambda note: note == "Queued: position 1",
    )
    with _db(api) as db:
        assert db.execute(
            "SELECT COUNT(*) FROM executions WHERE task_id = ?", (tasks[1]["id"],)
        ).fetchone() == (0,)
    _stop_all(api, [tasks[0], tasks[2]])


def test_a_queued_execution_is_kept_by_the_deletes_and_cannot_be_deleted_by_hand(
    api: TestClient,
) -> None:
    pipeline = slow_pipeline(api)
    first, second = make_task(api), make_task(api)
    _limit(api, 1)
    _run(api, first, pipeline)
    _run(api, second, pipeline)
    waiting = _newest(api, second)
    assert api.delete(f"/api/tasks/{second['id']}/executions").json() == {"deleted": 0}
    refused = api.delete(f"/api/tasks/{second['id']}/executions/{waiting['id']}")
    assert refused.status_code == 409
    assert _newest(api, second)["status"] == "queued"
    _stop_all(api, [first, second])


# ── what waits holds nothing ─────────────────────────────────────────


def test_nothing_of_the_card_is_held_while_queued_and_the_card_of_the_start_is_read_at_the_start(
    api: TestClient,
) -> None:
    pipeline = slow_pipeline(api)
    first, second = make_task(api), make_task(api, "Before")
    _limit(api, 1)
    _run(api, first, pipeline)
    assert _run(api, second, pipeline).status_code == 202
    with _db(api) as db:
        snapshot, context = db.execute(
            "SELECT snapshot, context FROM executions WHERE task_id = ?", (second["id"],)
        ).fetchone()
    assert (snapshot, context) == ("{}", "{}")
    changed = api.patch(f"/api/tasks/{second['id']}", json={"title": "After"})
    assert changed.status_code == 200  # the card stays changeable while it waits
    _stop(api, first)
    _wait_execution(api, second, "running")
    execution = _newest(api, second)
    context = api.get(f"/api/tasks/{second['id']}/executions/{execution['id']}/context").json()
    assert "After" in json.dumps(context) and "Before" not in json.dumps(context)
    _stop(api, second)


def test_the_queue_time_is_in_the_record_and_not_in_the_duration(api: TestClient) -> None:
    pipeline = slow_pipeline(api)
    first, second = make_task(api), make_task(api)
    _limit(api, 1)
    _run(api, first, pipeline)
    _run(api, second, pipeline)
    waited = _newest(api, second)
    time.sleep(0.6)
    _stop(api, first)
    started = _wait_execution(api, second, "running")
    assert started["queued_at"] == waited["queued_at"]
    assert started["started_at"] > started["queued_at"]
    queued_for = time.mktime(
        time.strptime(started["started_at"][:19], "%Y-%m-%dT%H:%M:%S")
    ) - time.mktime(time.strptime(started["queued_at"][:19], "%Y-%m-%dT%H:%M:%S"))
    assert queued_for >= 0
    _stop(api, second)
    assert _newest(api, second)["duration_seconds"] < 5
    assert _newest(api, first)["queued_at"] is None  # it started at once


def test_the_time_limit_of_a_run_counts_from_the_start_of_its_processing(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import openartifact.engine.runner as runner

    monkeypatch.setattr(
        runner, "SECONDS_PER_MINUTE", 0.5
    )  # the smallest limit, one minute, is 0.5 s
    pipeline = slow_pipeline(api, seconds=600)
    first, second = make_task(api), make_task(api)
    api.put("/api/settings/run-limits", json={"time_limit_minutes": 0})
    _limit(api, 1)
    _run(api, first, pipeline)  # no time limit of its own
    api.put("/api/settings/run-limits", json={"time_limit_minutes": 1})
    assert _run(api, second, pipeline).status_code == 202
    time.sleep(1.5)  # three times the limit in the queue: it must not fail there
    assert _newest(api, second)["status"] == "queued"
    _stop(api, first)
    running = _wait_execution(api, second, "running")
    assert running["finished_at"] is None
    failed = _wait_execution(api, second, "failed", timeout=15)
    assert failed["note"] == (
        "The execution took longer than its time limit of 1 minutes (Settings > Personal > Execution)"
    )
    # the end of the run still cleans up in the background: wait for it, or the engine is torn down under it on a loaded machine
    wait_until(lambda: len(_engine(api)._slots.jobs), lambda n: n == 0)


def test_a_queued_start_that_cannot_begin_ends_failed_with_the_reason_and_the_queue_goes_on(
    api: TestClient,
) -> None:
    pipeline = slow_pipeline(api)
    tasks = [make_task(api) for _ in range(3)]
    _limit(api, 1)
    _run(api, tasks[0], pipeline)
    _run(api, tasks[1], pipeline)
    _run(api, tasks[2], pipeline)
    assert api.post(f"/api/tasks/{tasks[1]['id']}/archive").status_code == 200
    _stop(api, tasks[0])
    failed = _wait_execution(api, tasks[1], "failed")
    assert failed["note"] == "The card was archived while it was queued"
    _wait_execution(api, tasks[2], "running")
    _stop(api, tasks[2])


def test_a_start_that_cannot_be_told_to_wait_is_refused_at_once(api: TestClient) -> None:
    pipeline = slow_pipeline(api)
    first, second = make_task(api), make_task(api)
    _limit(api, 1)
    _run(api, first, pipeline)
    refused = api.post(
        f"/api/tasks/{second['id']}/run",
        json={"pipeline_id": pipeline["id"], "stage_id": "no-such-stage"},
    )
    assert refused.status_code == 422
    assert _executions(api, second) == []
    assert _queue_rows(api) == []
    _stop(api, first)


# ── the note: only the first places are numbered ─────────────────────


def test_only_the_first_places_get_a_number_and_the_rest_a_fixed_text_that_moves_up(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_queue, "NOTE_PLACES", 2)
    pipeline = slow_pipeline(api)
    tasks = [make_task(api) for _ in range(5)]
    _limit(api, 1)
    _run(api, tasks[0], pipeline)
    for task in tasks[1:]:
        assert _run(api, task, pipeline).status_code == 202
    notes = [_newest(api, task)["note"] for task in tasks[1:]]
    assert notes == [
        "Queued: position 1",
        "Queued: position 2",
        "Queued: it will take a while until it is your turn",
        "Queued: it will take a while until it is your turn",
    ]
    _stop(api, tasks[0])
    _wait_execution(api, tasks[1], "running")
    notes = [_newest(api, task)["note"] for task in tasks[2:]]
    assert (
        notes
        == [
            "Queued: position 1",
            "Queued: position 2",  # the first one behind the numbered places moved up and has its place now
            "Queued: it will take a while until it is your turn",
        ]
    )
    assert run_queue.NOTE_PLACES == 2
    _stop_all(api, tasks)


def test_the_places_default_to_the_first_ten(api: TestClient) -> None:
    unmonkeyed = run_queue.NOTE_PLACES
    assert unmonkeyed == 10
    assert run_queue.note_of(10) == "Queued: position 10"
    assert run_queue.note_of(11) == run_queue.NOTE_LATER


def test_the_flow_of_a_queued_execution_is_a_409_until_it_begins(api: TestClient) -> None:
    """Nothing is frozen while it waits, so there is no flow to show; once it began there is."""
    pipeline = slow_pipeline(api)
    first, second = make_task(api), make_task(api)
    _limit(api, 1)
    _run(api, first, pipeline)
    _run(api, second, pipeline)
    waiting = _newest(api, second)
    for page in ("flow", "position"):
        refused = api.get(f"/api/tasks/{second['id']}/executions/{waiting['id']}/{page}")
        assert refused.status_code == 409 and refused.json()["code"] == "queued", page
    _stop(api, first)
    _wait_execution(api, second, "running")
    assert api.get(f"/api/tasks/{second['id']}/executions/{waiting['id']}/flow").status_code == 200
    _stop(api, second)


# ── migration 0099 ───────────────────────────────────────────────────


def test_migration_0099_adds_the_queue_with_the_views_installed_and_goes_down_ending_the_waiting(
    at_revision: Callable[[str], Path],
) -> None:
    from openartifact.engine import guard_views

    path = at_revision("0098")
    with sqlite3.connect(path) as conn:
        conn.execute(
            "INSERT INTO tasks (id, title, status, position, number) VALUES ('t1', 'T', 'done', 1, 1)"
        )
    guard_views.install(path)  # the views stand on executions: the migration must drop them first
    with sqlite3.connect(path) as conn:
        views = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'view'")]
    assert set(views) == set(GUARD_VIEWS)
    command.upgrade(alembic_config(), "0099")
    with sqlite3.connect(path) as conn:
        assert "queued_at" in {r[1] for r in conn.execute("PRAGMA table_info(executions)")}
        assert {r[1] for r in conn.execute("PRAGMA table_info(execution_queue)")} == {
            "seq",
            "execution_id",
            "task_id",
            "request",
            "queued_at",
        }
        conn.execute(
            "INSERT INTO executions (id, task_id, number, pipeline_name, status, note, started_by, step_count, created_at, started_at, queued_at) "
            "VALUES ('e1', 't1', 1, 'P', 'queued', 'Queued: position 1', 'user', 0, '2026-12-02 10:00:00', '2026-12-02 10:00:00', '2026-12-02 10:00:00')"
        )
        conn.execute(
            "INSERT INTO execution_queue (execution_id, task_id, request, queued_at) VALUES ('e1', 't1', '{}', '2026-12-02 10:00:00')"
        )
    command.downgrade(alembic_config(), "0098")
    with sqlite3.connect(path) as conn:
        assert "queued_at" not in {r[1] for r in conn.execute("PRAGMA table_info(executions)")}
        assert conn.execute("SELECT status, note FROM executions").fetchall() == [
            ("stopped", "Cancelled while queued")
        ]
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert "execution_queue" not in tables
    command.upgrade(alembic_config(), "0099")
