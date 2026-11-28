"""Executions the SYSTEM ended without a stop by the owner (ADR-106): the recovery after a restart and the executions no run points to
any more are marked (``end_cause`` ``restart`` / ``lost``), a stop by a user, the API or MCP and a failure with the pipeline's own reason are
not; the list filters ``end_cause`` and ``acknowledged``; acknowledging one, several or all is idempotent and works over the browser API,
``/api/v1`` and MCP; migration 0076 adds the columns with the guard views installed and backfills the old restart endings as acknowledged."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from alembic import command
from openartifact.app import _create_app
from openartifact.config import Settings
from tests.helpers import (
    alembic_config,
    build_definition,
    build_pipeline,
    link,
    make_task,
    post,
    slow_pipeline,
    wait_for_run,
)
from tests.test_integration import HEADERS, TOKEN, _content, _text, _tool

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


def _list(client: TestClient, **query: str) -> list[dict[str, Any]]:
    response = client.get("/api/executions", params=query)
    assert response.status_code == 200, response.text
    return response.json()["items"]  # type: ignore[no-any-return]


def _leave_a_crash(settings: Settings) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two finished executions, then what a hard crash leaves behind: one still 'running' with its run, one that no run points to."""
    path = settings.data_dir / settings.database_filename
    with TestClient(_create_app(settings)) as client:
        pipeline = build_pipeline(client, stages=1)
        first = make_task(client, "First")
        second = make_task(client, "Second")
        for task in (first, second):
            post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
            wait_for_run(client, task, "done")
    with sqlite3.connect(path) as conn:
        conn.execute(
            "UPDATE pipeline_runs SET status = 'running' WHERE task_id = ?", (first["id"],)
        )
        conn.execute(
            "UPDATE executions SET status = 'running', finished_at = NULL WHERE task_id = ?",
            (first["id"],),
        )
        conn.execute(  # no run points to this one any more
            "UPDATE executions SET status = 'running', finished_at = NULL WHERE task_id = ?",
            (second["id"],),
        )
        conn.execute(
            "UPDATE pipeline_runs SET execution_id = NULL WHERE task_id = ?", (second["id"],)
        )
    return first, second


# ── what is marked ────────────────────────────────────────────────────


def test_the_recovery_marks_a_run_that_a_restart_interrupted_and_an_execution_that_got_lost(
    migrated_settings: Settings,
) -> None:
    first, second = _leave_a_crash(migrated_settings)
    with TestClient(_create_app(migrated_settings)) as client:
        found = {
            row["task"]["id"]: row for row in _list(client, end_cause="any", acknowledged="false")
        }
        assert found[first["id"]]["end_cause"] == "restart"
        assert found[second["id"]]["end_cause"] == "lost"
        assert all(row["acknowledged"] is False for row in found.values())
        assert all(row["note"] == "Interrupted by restart" for row in found.values())
        # the unfiltered list carries the same fields
        assert {row["end_cause"] for row in _list(client)} == {"restart", "lost"}


def test_a_stop_by_the_user_the_api_and_mcp_is_not_an_uncontrolled_ending(api: TestClient) -> None:
    pipeline = slow_pipeline(api, seconds=30)
    stopped_by: list[dict[str, Any]] = []
    for how in ("user", "api", "mcp"):
        task = make_task(api, how)
        post(api, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
        wait_for_run(api, task, "running")
        if how == "user":
            assert api.post(f"/api/tasks/{task['id']}/run/stop").status_code == 200
        elif how == "api":
            assert api.post(f"/api/v1/artifacts/{task['number']}/run/stop").status_code == 200
        else:
            _tool(api, "stop_processing", artifact=str(task["number"]))
        stopped_by.append(task)
    rows = {row["task"]["id"]: row for row in _list(api)}
    for task in stopped_by:
        assert rows[task["id"]]["status"] == "stopped"
        assert rows[task["id"]]["end_cause"] is None
        assert rows[task["id"]]["acknowledged"] is False
    assert _list(api, end_cause="any") == []


def test_a_failure_with_its_own_reason_is_not_uncontrolled(api: TestClient) -> None:
    pipeline = build_pipeline(api, stages=1)
    definition = build_definition(api, "Fails", output="fail", fail_enabled=True)
    link(api, pipeline, pipeline["stages"][0][1], definition)
    task = make_task(api)
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(api, task, "failed")
    row = _list(api)[0]
    assert (row["status"], row["end_cause"]) == ("failed", None)


def test_an_unexpected_internal_error_is_a_crash_the_owner_is_told_about(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openartifact.engine.runner import RunEngine

    async def boom(self: Any, *args: Any, **kwargs: Any) -> None:
        raise RuntimeError("something nobody planned for")

    monkeypatch.setattr(RunEngine, "_walk", boom)
    pipeline = build_pipeline(api, stages=1)
    task = make_task(api)
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(api, task, "failed")
    row = _list(api)[0]
    assert (row["status"], row["note"], row["end_cause"]) == ("failed", "Internal error", "crash")
    assert [r["id"] for r in _list(api, end_cause="any", acknowledged="false")] == [row["id"]]


# ── the filters ───────────────────────────────────────────────────────


def test_the_list_filters_by_cause_and_by_acknowledged_and_refuses_nonsense(
    migrated_settings: Settings,
) -> None:
    first, second = _leave_a_crash(migrated_settings)
    with TestClient(_create_app(migrated_settings)) as client:
        assert {r["task"]["id"] for r in _list(client, end_cause="restart")} == {first["id"]}
        assert {r["task"]["id"] for r in _list(client, end_cause="lost")} == {second["id"]}
        assert len(_list(client, end_cause="any")) == 2
        assert _list(client, end_cause="crash") == []
        assert (
            client.post(
                f"/api/executions/{_list(client, end_cause='restart')[0]['id']}/acknowledge"
            ).status_code
            == 200
        )
        assert len(_list(client, end_cause="any", acknowledged="false")) == 1
        assert len(_list(client, end_cause="any", acknowledged="true")) == 1
        assert client.get("/api/executions", params={"end_cause": "boom"}).status_code == 422
        assert client.get("/api/executions", params={"acknowledged": "maybe"}).status_code == 422


# ── acknowledging ─────────────────────────────────────────────────────


def test_acknowledging_one_several_or_all_is_idempotent_and_records_the_channel(
    migrated_settings: Settings,
) -> None:
    _leave_a_crash(migrated_settings)
    with TestClient(_create_app(migrated_settings)) as client:
        ids = [row["id"] for row in _list(client, end_cause="any")]
        assert len(ids) == 2
        one = client.post(f"/api/executions/{ids[0]}/acknowledge")
        assert (one.status_code, one.json()) == (200, {"acknowledged": 1})
        again = client.post(f"/api/executions/{ids[0]}/acknowledge")  # nothing more to mark
        assert again.json() == {"acknowledged": 0}
        everything = client.post("/api/executions/acknowledge", json={"all": True})
        assert everything.json() == {"acknowledged": 1}
        assert _list(client, end_cause="any", acknowledged="false") == []
        assert all(row["acknowledged"] for row in _list(client, end_cause="any"))
        assert client.post("/api/executions/acknowledge", json={"all": True}).json() == {
            "acknowledged": 0
        }


def test_acknowledging_asks_for_ids_or_all_and_knows_what_it_can_mark(
    migrated_settings: Settings,
) -> None:
    _leave_a_crash(migrated_settings)
    with TestClient(_create_app(migrated_settings)) as client:
        assert client.post("/api/executions/acknowledge", json={}).status_code == 422
        both = client.post("/api/executions/acknowledge", json={"ids": ["x"], "all": True})
        assert both.status_code == 422
        assert client.post("/api/executions/does-not-exist/acknowledge").status_code == 404
        pipeline = build_pipeline(client, stages=1)
        link(client, pipeline, pipeline["stages"][0][1], build_definition(client, "Pass"))
        task = make_task(client, "Fine")
        post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
        wait_for_run(client, task, "done")
        fine = next(r for r in _list(client) if r["task"]["id"] == task["id"])
        refused = client.post(f"/api/executions/{fine['id']}/acknowledge")
        assert refused.status_code == 409 and refused.json()["code"] == "not_uncontrolled"
        counted = client.post("/api/executions/acknowledge", json={"ids": [fine["id"]]})
        assert counted.json() == {"acknowledged": 0}


def test_the_integration_api_and_mcp_acknowledge_in_their_own_name(
    migrated_settings: Settings,
) -> None:
    _leave_a_crash(migrated_settings)
    path = migrated_settings.data_dir / migrated_settings.database_filename
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        ids = [row["id"] for row in _list(client, end_cause="any")]
        v1 = client.get("/api/v1/executions", params={"end_cause": "any", "acknowledged": "false"})
        assert (
            v1.status_code == 200 and len(v1.json()["items"]) == 2
        )  # the integration list takes the same filters
        by_api = client.post(f"/api/v1/executions/{ids[0]}/acknowledge")
        assert by_api.json() == {"acknowledged": 1}
        left = _content(_tool(client, "list_uncontrolled_executions"))
        assert [row["id"] for row in left["items"]] == [ids[1]]
        assert _content(_tool(client, "acknowledge_executions", executions=[ids[1]])) == {
            "acknowledged": 1
        }
        assert _content(_tool(client, "list_uncontrolled_executions"))["items"] == []
        refused = _text(_tool(client, "acknowledge_executions"))  # neither ids nor all
        assert "either executions" in refused
    with sqlite3.connect(path) as conn:
        channels = dict(
            conn.execute("SELECT id, acknowledged_by FROM executions WHERE end_cause IS NOT NULL")
        )
    assert channels[ids[0]] == "api" and channels[ids[1]] == "mcp"


# ── migration 0076 ────────────────────────────────────────────────────


def test_migration_0076_adds_the_columns_with_the_views_installed_backfills_old_restarts_and_goes_down(
    at_revision: Callable[[str], Path],
) -> None:
    path = at_revision("0074")
    with sqlite3.connect(path) as conn:
        conn.execute(
            "INSERT INTO tasks (id, title, status, position, number) VALUES ('t1', 'T', 'done', 1, 1)"
        )
        for number, note in ((1, "Interrupted by restart"), (2, "stopped"), (3, "boom")):
            conn.execute(
                "INSERT INTO executions (id, task_id, number, pipeline_name, status, note, started_by, step_count, created_at, started_at) "
                "VALUES (?, 't1', ?, 'P', 'stopped', ?, 'user', 0, '2026-11-26 10:00:00', '2026-11-26 10:00:00')",
                (f"e{number}", number, note),
            )
        views = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'view'")]
    assert set(views) <= set(GUARD_VIEWS)
    command.upgrade(alembic_config(), "0076")
    with sqlite3.connect(path) as conn:
        columns = {r[1] for r in conn.execute("PRAGMA table_info(executions)")}
        rows = {
            r[0]: (r[1], r[2] is not None)
            for r in conn.execute("SELECT id, end_cause, acknowledged_at FROM executions")
        }
    assert {"end_cause", "acknowledged_at", "acknowledged_by"} <= columns
    assert rows == {"e1": ("restart", True), "e2": (None, False), "e3": (None, False)}
    command.downgrade(alembic_config(), "0074")
    with sqlite3.connect(path) as conn:
        columns = {r[1] for r in conn.execute("PRAGMA table_info(executions)")}
    assert not {"end_cause", "acknowledged_at", "acknowledged_by"} & columns
    command.upgrade(alembic_config(), "0076")
