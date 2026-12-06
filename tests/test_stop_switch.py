"""The emergency stop (ADR-076): no execution starts and every running one is aborted while it is on."""

from __future__ import annotations

import asyncio
import sqlite3
import threading
import time
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from alembic import command
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import runner as runner_module
from openartifact.engine import stop_switch
from openartifact.engine.runner import RunEngine
from tests.helpers import alembic_config, build_pipeline, make_task, run_of, wait_for_run
from tests.test_execution_nodes import _definition, _start, _use
from tests.test_mcp import _call as mcp_call

TOKEN = "stop-token-" + "x" * 30
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json, text/event-stream"}
RETRY_WAITING = {"enabled": True, "max_tries": 5, "wait_ms": 120_000}


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


def _offer(client: TestClient, on: bool = True) -> None:
    assert client.put("/api/settings/personal", json={"show_stop_switch": on}).status_code == 200


def _stop(client: TestClient, active: bool) -> dict[str, Any]:
    response = client.put("/api/settings/stop", json={"active": active})
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def _long_run(client: TestClient, **config: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """A task running an Execute Command that would run for a minute; returns (pipeline, task)."""
    pipeline, task = build_pipeline(client, stages=1), make_task(client)
    _use(client, pipeline, _definition(client, "code", code="sleep 60", **config))
    _start(client, pipeline, task)
    wait_for_run(client, task, "running")
    return pipeline, task


# ── the state ─────────────────────────────────────────────────────────


def test_a_new_system_has_stop_off_and_the_switch_not_offered(api: TestClient) -> None:
    state = api.get("/api/settings/stop").json()
    assert state == {"active": False, "since": None, "available": False, "running": 0, "aborted": 0}
    assert api.get("/api/settings/personal").json()["show_stop_switch"] is False


def test_switching_on_needs_the_setting_and_says_which(api: TestClient) -> None:
    refused = api.put("/api/settings/stop", json={"active": True})
    assert refused.status_code == 409
    assert refused.json()["code"] == "stop_unavailable"
    assert 'switch on "Show the emergency stop"' in refused.json()["detail"]
    assert api.get("/api/settings/stop").json()["active"] is False  # nothing was switched on
    _offer(api)
    assert _stop(api, True)["active"] is True
    assert _stop(api, True)["active"] is True  # asking again changes nothing and is no error


def test_switching_off_is_always_allowed_so_a_stop_cannot_get_stuck(api: TestClient) -> None:
    _offer(api)
    _stop(api, True)
    # the setting is changed behind the back of the API (a hand-edited row): off must still work
    engine: RunEngine = api.app.state.engine  # type: ignore[attr-defined]
    sessions = engine._session

    async def hide() -> None:
        async with sessions() as session:
            from openartifact import personal_settings

            await personal_settings.save(session, {"show_stop_switch": False})
            await session.commit()

    api.portal.call(hide)  # type: ignore[union-attr]
    assert api.get("/api/settings/stop").json()["available"] is False
    assert _stop(api, False)["active"] is False


def test_the_switch_cannot_be_hidden_while_stop_is_on(api: TestClient) -> None:
    _offer(api)
    _stop(api, True)
    refused = api.put("/api/settings/personal", json={"show_stop_switch": False})
    assert refused.status_code == 409
    assert refused.json()["code"] == "stop_active"
    assert "switch it off before you hide it" in refused.json()["detail"]
    assert api.get("/api/settings/personal").json()["show_stop_switch"] is True
    _stop(api, False)
    assert api.put("/api/settings/personal", json={"show_stop_switch": False}).status_code == 200


def test_the_state_is_the_same_under_v1_and_a_change_is_published(api: TestClient) -> None:
    published: list[tuple[str, dict[str, Any]]] = []
    bus = api.app.state.event_bus  # type: ignore[attr-defined]
    original = bus.publish

    def spy(kind: str, data: dict[str, Any]) -> None:
        published.append((kind, data))
        original(kind, data)

    bus.publish = spy
    _offer(api)
    assert api.put("/api/v1/settings/stop", json={"active": True}).json()["active"] is True
    assert api.get("/api/settings/stop").json()["active"] is True
    events = [d["stop"] for t, d in published if t == "settings.changed" and "stop" in d]
    assert events[-1]["active"] is True and events[-1]["since"] is not None


def test_the_body_is_checked(api: TestClient) -> None:
    assert api.put("/api/settings/stop", json={"active": "yes"}).status_code == 422
    assert api.put("/api/settings/stop", json={}).status_code == 422


# ── no execution starts from any source ───────────────────────────────


def test_no_source_can_start_an_execution_while_stop_is_on(api: TestClient) -> None:
    pipeline, task = build_pipeline(api, stages=1), make_task(api)
    _use(api, pipeline, _definition(api, "code", code="echo hi"))
    _offer(api)
    _stop(api, True)
    body = {"pipeline_id": pipeline["id"]}

    browser = api.post(f"/api/tasks/{task['id']}/run", json=body)
    integration = api.post(f"/api/v1/artifacts/{task['id']}/run", json=body)
    for refused in (browser, integration):
        assert refused.status_code == 409
        assert refused.json() == {"detail": stop_switch.MESSAGE, "code": "stopped"}
    is_error, text = mcp_call(api, "start_processing", artifact=task["id"], pipeline=pipeline["id"])
    assert is_error is True and text.endswith(f"stopped: {stop_switch.MESSAGE}")
    # nothing was half started: no run, no execution
    assert [r for r in api.get("/api/runs").json() if r["task_id"] == task["id"]] == []
    assert api.get(f"/api/tasks/{task['id']}/executions").json()["items"] == []

    _stop(api, False)
    assert api.post(f"/api/tasks/{task['id']}/run", json=body).status_code == 201
    wait_for_run(api, task, "done")


def test_everything_but_the_execution_keeps_working(api: TestClient) -> None:
    _offer(api)
    _stop(api, True)
    task = make_task(api, "while stopped")
    assert api.patch(f"/api/tasks/{task['id']}", json={"title": "renamed"}).status_code == 200
    assert api.get("/api/tasks").status_code == 200
    assert api.post("/api/pipelines", json={"name": "Made while stopped"}).status_code == 201
    assert api.get("/api/runs").status_code == 200


# ── activation aborts what runs ───────────────────────────────────────


def test_switching_on_aborts_every_running_execution_with_its_note(api: TestClient) -> None:
    assert (
        stop_switch.NOTE == "EMERGENCY STOP"
    )  # the name the user sees, in capitals, not the old 'STOP switch'
    _offer(api)
    runs = [_long_run(api) for _ in range(2)]
    assert api.get("/api/settings/stop").json()["running"] == 2
    state = _stop(api, True)
    assert (state["active"], state["aborted"]) == (True, 2)
    for _, task in runs:
        run = run_of(api, task)
        assert (run["status"], run["note"]) == ("stopped", stop_switch.NOTE)
        (execution,) = api.get(f"/api/tasks/{task['id']}/executions").json()["items"]
        assert (execution["status"], execution["note"]) == ("stopped", stop_switch.NOTE)
    assert api.get("/api/settings/stop").json()["running"] == 0


def test_the_openapi_document_describes_the_fields_of_the_switch_state(api: TestClient) -> None:
    document = api.get("/openapi.json").json()
    for method in ("get", "put"):
        schema = document["paths"]["/api/settings/stop"][method]["responses"]["200"]["content"][
            "application/json"
        ]["schema"]
        described = document["components"]["schemas"][schema["$ref"].rsplit("/", 1)[1]]
        assert set(described["properties"]) == {
            "active",
            "since",
            "available",
            "running",
            "aborted",
            "not_stopped",
        }, method
    # the answer itself is as it was: an empty list is left out
    assert "not_stopped" not in api.get("/api/settings/stop").json()


def _locked() -> OperationalError:
    """What a write that waited out the busy timeout raises (SQLAlchemy wraps the error of the driver)."""
    return OperationalError(
        "UPDATE pipeline_runs", {}, sqlite3.OperationalError("database is locked")
    )


def test_the_emergency_stop_goes_on_with_the_other_runs_after_one_stop_failed(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _offer(api)
    tasks = [_long_run(api)[1] for _ in range(3)]
    first, *others = sorted(
        task["id"] for task in tasks
    )  # the emergency stop goes through them in this order
    engine: RunEngine = api.app.state.engine  # type: ignore[attr-defined]
    real_stop = engine.stop

    async def failing_first(task_id: str, note: str = "stopped") -> Any:
        if task_id == first:
            raise _locked()
        return await real_stop(task_id, note=note)

    monkeypatch.setattr(engine, "stop", failing_first)
    state = _stop(api, True)
    assert (state["aborted"], state["not_stopped"]) == (2, [first])
    by_id = {task["id"]: run_of(api, task)["status"] for task in tasks}
    assert by_id == {first: "running", others[0]: "stopped", others[1]: "stopped"}
    monkeypatch.undo()  # the first one is stopped by hand now: the way out is open
    assert api.post(f"/api/tasks/{first}/run/stop").status_code == 200
    assert "not_stopped" not in _stop(
        api, False
    )  # nothing was left over: the answer says nothing of it


def test_a_stop_gets_through_a_write_that_finds_the_database_locked_once(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, task = _long_run(api)
    monkeypatch.setattr(runner_module, "_STOP_WRITE_PAUSE_SECONDS", 0)
    engine: RunEngine = api.app.state.engine  # type: ignore[attr-defined]
    real_close = engine._close_execution
    calls = 0

    async def locked_once(session: Any, run: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise _locked()
        return await real_close(session, run)

    monkeypatch.setattr(engine, "_close_execution", locked_once)
    assert api.post(f"/api/tasks/{task['id']}/run/stop").status_code == 200
    assert calls == 2
    run = run_of(api, task)
    assert (run["status"], run["note"]) == ("stopped", "stopped")
    assert engine._slots.job_ids() == set()


def test_a_stop_gives_up_after_a_few_tries_and_does_not_retry_another_error(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, task = _long_run(api)
    monkeypatch.setattr(runner_module, "_STOP_WRITE_PAUSE_SECONDS", 0)
    engine: RunEngine = api.app.state.engine  # type: ignore[attr-defined]
    calls: list[int] = []
    error: list[OperationalError] = [_locked()]

    async def failing(session: Any, run: Any) -> Any:
        calls.append(1)
        raise error[0]

    monkeypatch.setattr(engine, "_close_execution", failing)
    with pytest.raises(OperationalError, match="database is locked"):
        api.portal.call(engine.stop, task["id"])  # type: ignore[union-attr]
    assert len(calls) == runner_module._STOP_WRITE_TRIES
    calls.clear()
    error[0] = OperationalError(
        "UPDATE pipeline_runs", {}, sqlite3.OperationalError("disk I/O error")
    )
    with pytest.raises(OperationalError, match="disk I/O error"):
        api.portal.call(engine.stop, task["id"])  # type: ignore[union-attr]
    assert len(calls) == 1  # only a locked database is tried again
    monkeypatch.undo()
    assert (
        api.post(f"/api/tasks/{task['id']}/run/stop").status_code == 200
    )  # a second stop closes it


def test_a_node_that_waits_between_tries_is_aborted_at_once(api: TestClient) -> None:
    pipeline, task = build_pipeline(api, stages=1), make_task(api)
    _use(api, pipeline, _definition(api, "code", code="exit 1", retry=RETRY_WAITING))
    _start(api, pipeline, task)
    wait_for_run(api, task, "running")
    time.sleep(0.5)  # the first try failed and the node now waits two minutes for the next
    _offer(api)
    began = time.monotonic()
    assert _stop(api, True)["aborted"] == 1
    assert time.monotonic() - began < 5
    assert run_of(api, task)["status"] == "stopped"


def test_a_start_that_is_on_its_way_when_the_switch_goes_on_does_not_slip_through(
    api: TestClient,
) -> None:
    pipeline = build_pipeline(api, stages=1)
    _use(api, pipeline, _definition(api, "code", code="sleep 60"))
    tasks = [make_task(api, f"racer {i}") for i in range(6)]
    _offer(api)
    engine: RunEngine = api.app.state.engine  # type: ignore[attr-defined]

    async def race() -> list[str]:
        async def start(task_id: str) -> str:
            try:
                await engine.start(task_id, pipeline["id"])
                return "started"
            except Exception as error:  # a refused start is the other good outcome
                return getattr(error, "code", None) or repr(error)

        starts = [asyncio.ensure_future(start(t["id"])) for t in tasks]
        await asyncio.sleep(0)  # the starts have begun and wait for the database
        await engine.set_stop(True)
        return list(await asyncio.gather(*starts))

    outcomes = api.portal.call(race)  # type: ignore[union-attr]
    assert set(outcomes) <= {"started", "stopped"}, outcomes
    # whatever started was aborted by the switch; nothing runs and nothing can start now
    assert api.get("/api/settings/stop").json()["running"] == 0
    assert all(r["status"] != "running" for r in api.get("/api/runs").json())
    refused = api.post(f"/api/tasks/{tasks[0]['id']}/run", json={"pipeline_id": pipeline["id"]})
    assert refused.status_code == 409 and refused.json()["code"] == "stopped"


def test_a_start_from_another_thread_while_the_switch_goes_on_is_never_left_running(
    api: TestClient,
) -> None:
    pipeline = build_pipeline(api, stages=1)
    _use(api, pipeline, _definition(api, "code", code="sleep 60"))
    tasks = [make_task(api, f"thread {i}") for i in range(4)]
    _offer(api)
    codes: list[int] = []

    def start(task: dict[str, Any]) -> None:
        codes.append(
            api.post(
                f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]}
            ).status_code
        )

    threads = [threading.Thread(target=start, args=(t,)) for t in tasks]
    for thread in threads:
        thread.start()
    _stop(api, True)
    for thread in threads:
        thread.join()
    assert set(codes) <= {201, 409}
    assert api.get("/api/settings/stop").json()["running"] == 0


def test_a_read_of_the_stop_that_was_on_its_way_does_not_bring_it_back_after_switching_off(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    pipeline, task = build_pipeline(api, stages=1), make_task(api)
    _use(api, pipeline, _definition(api, "code", code="echo hi"))
    _offer(api)
    _stop(api, True)
    engine: RunEngine = api.app.state.engine  # type: ignore[attr-defined]
    real_load = stop_switch.load
    calls = 0
    reading, release = asyncio.Event(), asyncio.Event()

    async def held_load(session: Any) -> tuple[bool, Any]:
        nonlocal calls
        calls += 1
        result = await real_load(session)
        if calls == 1:  # the read inside stop_active: it has read "on" and waits before it returns
            reading.set()
            await release.wait()
        return result

    monkeypatch.setattr(stop_switch, "load", held_load)

    async def race() -> bool:
        held = asyncio.ensure_future(engine.stop_active())
        await reading.wait()
        assert await engine.set_stop(False) == 0  # switched off completely while the read waits
        release.set()
        return await held

    assert api.portal.call(race) is False  # type: ignore[union-attr]
    assert engine._stop_gate.active is False
    started = api.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]})
    assert started.status_code == 201, started.text
    wait_for_run(api, task, "done")


# ── a restart keeps it ────────────────────────────────────────────────


def test_stop_survives_a_restart_and_a_new_system_starts_with_it_off(
    migrated_settings: Settings,
) -> None:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as first:
        pipeline, task = build_pipeline(first, stages=1), make_task(first)
        _use(first, pipeline, _definition(first, "code", code="echo hi"))
        _offer(first)
        _stop(first, True)
    with TestClient(_create_app(settings), headers=HEADERS) as second:
        state = second.get("/api/settings/stop").json()
        assert state["active"] is True and state["since"] is not None
        refused = second.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]})
        assert refused.status_code == 409 and refused.json()["code"] == "stopped"
        _stop(second, False)
    with TestClient(_create_app(settings), headers=HEADERS) as third:
        assert third.get("/api/settings/stop").json()["active"] is False


# ── MCP ───────────────────────────────────────────────────────────────


def test_mcp_reads_and_sets_the_switch_under_the_same_rules(api: TestClient) -> None:
    is_error, state = mcp_call(api, "get_stop_switch")
    assert is_error is False and state["active"] is False and state["available"] is False
    is_error, text = mcp_call(api, "set_stop_switch", active=True)
    assert is_error is True and "stop_unavailable: The emergency stop is switched off" in text
    _offer(api)
    is_error, state = mcp_call(api, "set_stop_switch", active=True)
    assert is_error is False and state["active"] is True
    assert api.get("/api/settings/stop").json()["active"] is True
    is_error, state = mcp_call(api, "set_stop_switch", active=False)
    assert is_error is False and state["active"] is False


# ── migration 0061: the stored note carries the new name ──────────────


def test_migration_0061_renames_only_the_old_note_of_runs_and_executions_and_goes_down_again(
    at_revision: Callable[[str], Path],
) -> None:
    path = at_revision("0060")
    with sqlite3.connect(path) as conn:
        for number in (1, 2, 3):  # one run per artifact: a run each for three artifacts
            conn.execute(
                "INSERT INTO tasks (id, title, status, position, number) VALUES (?, 'T', 'done', ?, ?)",
                (f"t{number}", number, number),
            )
        for run_id, task_id, note in (
            ("r1", "t1", "STOP switch"),
            ("r2", "t2", "interrupted"),
            ("r3", "t3", "STOP switch off by hand"),
        ):
            conn.execute(
                "INSERT INTO pipeline_runs (id, task_id, status, started_by, snapshot, note) "
                "VALUES (?, ?, 'stopped', 'user', '{}', ?)",
                (run_id, task_id, note),
            )
        for number, note in ((1, "STOP switch"), (2, "interrupted")):
            conn.execute(
                "INSERT INTO executions (id, task_id, number, pipeline_name, status, note, started_by, step_count, created_at, started_at) "
                "VALUES (?, 't1', ?, 'P', 'stopped', ?, 'user', 0, '2026-11-26 10:00:00', '2026-11-26 10:00:00')",
                (f"e{number}", number, note),
            )
    command.upgrade(alembic_config(), "0061")
    with sqlite3.connect(path) as conn:
        runs = dict(conn.execute("SELECT id, note FROM pipeline_runs"))
        executions = dict(conn.execute("SELECT id, note FROM executions"))
    assert runs == {
        "r1": "EMERGENCY STOP",
        "r2": "interrupted",
        "r3": "STOP switch off by hand",
    }  # only the exact old text
    assert executions == {"e1": "EMERGENCY STOP", "e2": "interrupted"}
    command.downgrade(alembic_config(), "0060")
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT note FROM pipeline_runs WHERE id = 'r1'").fetchone() == (
            "STOP switch",
        )
        assert conn.execute("SELECT note FROM executions WHERE id = 'e1'").fetchone() == (
            "STOP switch",
        )


def test_a_stop_that_fails_for_good_logs_one_error_that_names_the_card(
    api: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The closing write never goes through: the run stays as it is (a second stop closes it) and the log says which card it is."""
    _, task = _long_run(api)
    monkeypatch.setattr(runner_module, "_STOP_WRITE_PAUSE_SECONDS", 0)
    engine: RunEngine = api.app.state.engine  # type: ignore[attr-defined]

    async def failing(session: Any, run: Any) -> Any:
        raise _locked()

    monkeypatch.setattr(engine, "_close_execution", failing)
    with (
        caplog.at_level("WARNING", logger=runner_module.logger.name),
        pytest.raises(OperationalError, match="database is locked"),
    ):
        api.portal.call(engine.stop, task["id"])  # type: ignore[union-attr]
    errors = [r for r in caplog.records if r.levelname == "ERROR"]
    assert len(errors) == 1
    assert task["id"] in errors[0].getMessage()
    assert "could not be stopped" in errors[0].getMessage()
    assert run_of(api, task)["status"] == "running"
