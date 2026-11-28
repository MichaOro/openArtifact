"""The version an execution ran with (ADR-099 addendum, migration 0073): ``pipeline_version`` is n for the published version n, 0 when the draft
ran and ``None`` when it is not known; the lists, the detail and the events carry it with ``pipeline_current_version`` (the published number
now), so that a rerun asks only when the two differ. Migration 0073 adds the column with the guard views installed."""

from __future__ import annotations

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
from tests.helpers import alembic_config, build_pipeline, graph_url, make_task
from tests.test_engine import _call
from tests.test_execution_nodes import _definition, _use

TOKEN = "version-token-" + "x" * 30
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json, text/event-stream"}


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


def _published(api: TestClient) -> dict[str, Any]:
    """A pipeline with one stage that echoes, published once (version 1)."""
    definition = _definition(api, "code", language="sh", code="echo v", read_only=True)
    pipeline = build_pipeline(api, stages=1)
    _use(api, pipeline, definition)
    assert api.post(f"{graph_url(definition)}/publish").status_code in (200, 201)
    assert api.post(f"{graph_url(pipeline)}/publish").status_code in (200, 201)
    return pipeline


def _next_version(api: TestClient, pipeline: dict[str, Any]) -> None:
    stage = pipeline["stages"][0][0]
    api.patch(
        f"{graph_url(pipeline)}/nodes/{stage['id']}", json={"name": "Renamed"}
    ).raise_for_status()
    assert api.post(f"{graph_url(pipeline)}/publish").status_code in (200, 201)


def _run(api: TestClient, pipeline: dict[str, Any], task: dict[str, Any], **body: Any) -> None:
    response = api.post(
        f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"], **body}
    )
    assert response.status_code == 201, response.text


def _executions(api: TestClient, task: dict[str, Any]) -> list[dict[str, Any]]:
    return list(api.get(f"/api/tasks/{task['id']}/executions").json()["items"])


def _settled(api: TestClient, task: dict[str, Any], count: int) -> None:
    """Wait until the artifact has ``count`` executions and none of them runs (the row of the run is reused, so its status says nothing)."""
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        items = _executions(api, task)
        if len(items) >= count and all(e["status"] != "running" for e in items):
            return
        time.sleep(0.05)
    raise AssertionError(f"{count} finished executions were not reached: {_executions(api, task)}")


def test_a_run_records_the_published_version_it_read_and_a_later_one_the_next(
    api: TestClient,
) -> None:
    pipeline = _published(api)
    task = make_task(api)
    _run(api, pipeline, task)
    _settled(api, task, 1)
    _next_version(api, pipeline)
    _run(api, pipeline, task)
    _settled(api, task, 2)
    newest, oldest = _executions(api, task)
    assert (oldest["pipeline_version"], newest["pipeline_version"]) == (1, 2)
    assert oldest["pipeline_current_version"] == newest["pipeline_current_version"] == 2


def test_a_dry_run_reads_the_draft_by_default_and_records_0_unless_the_published_version_is_asked_for(
    api: TestClient,
) -> None:
    pipeline = _published(api)
    task = make_task(api)
    _run(
        api, pipeline, task, dry_run=True
    )  # a dry run tests what is being edited unless it is told otherwise (ADR-086)
    _settled(api, task, 1)
    _run(api, pipeline, task, dry_run=True, version="published")
    _settled(api, task, 2)
    newest, oldest = _executions(api, task)
    assert oldest["pipeline_version"] == 0, "the draft ran: 0"
    assert newest["pipeline_version"] == 1, (
        "a dry run asked to read the published version records it"
    )


def test_a_pipeline_that_was_never_published_runs_its_draft_and_has_no_current_version(
    api: TestClient,
) -> None:
    definition = _definition(api, "code", language="sh", code="echo d", read_only=True)
    pipeline = build_pipeline(api, stages=1)
    _use(api, pipeline, definition)
    task = make_task(api)
    _run(api, pipeline, task)
    _settled(api, task, 1)
    (execution,) = _executions(api, task)
    assert execution["pipeline_version"] == 0
    assert execution["pipeline_current_version"] is None, (
        "nothing is published: a rerun is refused with its reason"
    )


def test_only_the_root_pipeline_counts_for_a_nested_run(api: TestClient) -> None:
    outer, inner = build_pipeline(api, stages=1), build_pipeline(api, stages=1, name="Inner")
    _use(api, inner, _definition(api, "code", language="sh", code="echo in", read_only=True))
    _call(api, outer, inner)
    assert api.post(f"{graph_url(inner)}/publish").status_code in (200, 201)
    _next_version(api, inner)  # the inner pipeline is at version 2
    assert api.post(f"{graph_url(outer)}/publish").status_code in (
        200,
        201,
    )  # the outer one at version 1
    task = make_task(api)
    _run(api, outer, task)
    _settled(api, task, 1)
    (execution,) = _executions(api, task)
    assert execution["pipeline_version"] == 1, "the root's version, not the called pipeline's"


def test_the_overview_and_the_detail_carry_both_numbers(api: TestClient) -> None:
    pipeline = _published(api)
    task = make_task(api)
    _run(api, pipeline, task)
    _settled(api, task, 1)
    _next_version(api, pipeline)
    listed = api.get("/api/executions").json()["items"][0]
    assert (listed["pipeline_version"], listed["pipeline_current_version"]) == (1, 2)
    one = _executions(api, task)[0]
    detail = api.get(f"/api/tasks/{task['id']}/executions/{one['id']}").json()
    assert (detail["pipeline_version"], detail["pipeline_current_version"]) == (1, 2)
    v1 = api.get("/api/v1/executions").json()["items"][0]
    assert (v1["pipeline_version"], v1["pipeline_current_version"]) == (1, 2)


def test_an_event_of_a_run_carries_the_published_version_too(api: TestClient) -> None:
    from openartifact.engine.schemas import ExecutionRead

    assert "pipeline_current_version" in ExecutionRead.model_fields
    assert ExecutionRead.model_fields["pipeline_version"].default is None


def test_the_overview_takes_no_query_per_execution(api: TestClient) -> None:
    from sqlalchemy import event

    from openartifact import database

    pipeline = _published(api)
    task = make_task(api)
    for n in range(6):
        _run(api, pipeline, task, dry_run=True)
        _settled(api, task, n + 1)
    statements: list[str] = []
    sync = database._engine.sync_engine  # type: ignore[union-attr]

    def count(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        statements.append(statement)

    event.listen(sync, "before_cursor_execute", count)
    try:
        assert len(api.get("/api/executions").json()["items"]) >= 6
        assert len(_executions(api, task)) >= 6
    finally:
        event.remove(sync, "before_cursor_execute", count)
    assert len(statements) < 14, f"one set of queries, not one per row: {len(statements)}"


# ── migration 0073 ───────────────────────────────────────────────────

GUARD_VIEWS = ("v_guard_runs", "v_guard_steps", "v_guard_tool_calls", "v_guard_artifacts")


def test_migration_0073_adds_the_column_with_the_guard_views_installed_and_leaves_old_runs_unknown(
    at_revision: Callable[[str], Path], unmigrated_settings: Settings
) -> None:
    db = at_revision("0072")
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(
            "INSERT INTO tasks (id, number, title, status, position, created_at, updated_at) "
            "VALUES ('t1', 1, 'Old', 'backlog', 0, '2026-01-01', '2026-01-01')"
        )
        conn.execute(
            "INSERT INTO executions (id, task_id, number, status, started_by, step_count, created_at, started_at) "
            "VALUES ('e1', 't1', 1, 'done', 'user', 0, '2026-01-01', '2026-01-01')"
        )
        conn.execute("CREATE VIEW v_guard_artifacts AS SELECT id, status FROM tasks")
    command.upgrade(alembic_config(), "0073")
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT pipeline_version FROM executions WHERE id = 'e1'"
        ).fetchone() == (None,), "an execution of before the column is 'not known', not a version"
        leftover = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")}
        assert not leftover & set(GUARD_VIEWS), "the guard views are made again at the next start"
    command.downgrade(alembic_config(), "0072")
    with sqlite3.connect(db) as conn:
        assert "pipeline_version" not in {
            r[1] for r in conn.execute("PRAGMA table_info(executions)")
        }
        assert conn.execute("SELECT COUNT(*) FROM executions").fetchone() == (1,)
