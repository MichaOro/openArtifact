"""Rerunning a finished execution (ADR-099): a new execution of the same artifact that runs the PUBLISHED version, starts where the old one
started and keeps its kind (a dry run stays one); the old execution is never changed."""

from __future__ import annotations

import json
from collections.abc import Callable, Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.tasks.service import _inputs_of
from tests.helpers import build_pipeline, graph_url, make_task, slow_pipeline, wait_for_run
from tests.test_execution_nodes import _definition, _use
from tests.test_mcp import _call as mcp_call

TOKEN = "rerun-token-" + "x" * 30
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json, text/event-stream"}


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


def _executions(api: TestClient, task: dict[str, Any]) -> list[dict[str, Any]]:
    """The executions of the artifact, newest first."""
    return list(api.get(f"/api/tasks/{task['id']}/executions").json()["items"])


def _code_output(run: dict[str, Any]) -> str:
    return str(next(r for r in run["node_results"] if r["kind"] == "code")["output"]).strip()


def _published_flow(api: TestClient, text: str = "one") -> tuple[dict[str, Any], dict[str, Any]]:
    """A pipeline whose stage runs a read-only shell action that echoes ``text``; both are published."""
    definition = _definition(api, "code", language="sh", code=f"echo {text}", read_only=True)
    pipeline = build_pipeline(api, stages=1)
    _use(api, pipeline, definition)
    assert api.post(f"{graph_url(definition)}/publish").status_code in (200, 201)
    assert api.post(f"{graph_url(pipeline)}/publish").status_code in (200, 201)
    return pipeline, definition


def _run(api: TestClient, pipeline: dict[str, Any], task: dict[str, Any], **body: Any) -> None:
    response = api.post(
        f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"], **body}
    )
    assert response.status_code == 201, response.text


def _ran_as(dry_run: bool) -> Callable[[dict[str, Any]], bool]:
    return lambda run: bool(run["dry_run"] is dry_run)


def _rerun(api: TestClient, execution: dict[str, Any], url: str = "/api/executions") -> Any:
    return api.post(f"{url}/{execution['id']}/rerun")


def test_a_rerun_runs_the_published_version_and_not_the_frozen_copy_of_the_old_run(
    api: TestClient,
) -> None:
    pipeline, definition = _published_flow(api, "one")
    task = make_task(api)
    _run(api, pipeline, task)
    first = wait_for_run(api, task, "done")
    assert _code_output(first) == "one"
    (old,) = _executions(api, task)
    # the action is changed and published afterwards: the old run froze "one", the published version now says "two"
    api.patch(
        f"{graph_url(definition)}/nodes/{definition['node']['id']}",
        json={"config": {"code": "echo two"}},
    )
    assert api.post(f"{graph_url(definition)}/publish").status_code in (200, 201)
    response = _rerun(api, old)
    assert response.status_code == 201, response.text
    second = wait_for_run(api, task, "done", where=lambda run: _code_output(run) == "two")
    assert _code_output(second) == "two", "a rerun takes the published version"
    newest, oldest = _executions(api, task)
    assert (newest["number"], newest["started_by"], newest["dry_run"]) == (2, "user", False)
    assert (newest["started_stage_id"], newest["started_action_id"]) == (
        old["started_stage_id"],
        old["started_action_id"],
    ), "it starts where the old execution started"
    assert (oldest["id"], oldest["number"], oldest["status"]) == (old["id"], 1, "done"), (
        "the old execution is not changed"
    )


def test_a_dry_run_reruns_as_a_dry_run_and_a_real_run_as_a_real_one(api: TestClient) -> None:
    pipeline, _ = _published_flow(api)
    real_task, dry_task = make_task(api, "Real"), make_task(api, "Dry")
    _run(api, pipeline, real_task)
    wait_for_run(api, real_task, "done")
    _run(api, pipeline, dry_task, dry_run=True)
    wait_for_run(api, dry_task, "done")
    for task, expected in ((real_task, False), (dry_task, True)):
        (old,) = _executions(api, task)
        assert old["dry_run"] is expected
        assert _rerun(api, old).status_code == 201
        wait_for_run(api, task, "done", where=_ran_as(expected))
        newest, _ = _executions(api, task)
        assert (newest["number"], newest["dry_run"]) == (2, expected), "the kind is kept"


def test_a_pipeline_that_was_never_published_is_refused_with_the_reason(api: TestClient) -> None:
    pipeline = build_pipeline(api, stages=1)
    task = make_task(api)
    _run(api, pipeline, task)
    wait_for_run(api, task, "done")
    (old,) = _executions(api, task)
    response = _rerun(api, old)
    assert response.status_code == 409
    assert response.json()["code"] == "never_published"
    assert "publish it first" in response.json()["detail"]
    assert len(_executions(api, task)) == 1, "nothing was started"


def test_a_running_execution_is_refused_and_so_is_an_artifact_that_runs_already(
    api: TestClient,
) -> None:
    pipeline = slow_pipeline(api, 30)
    assert api.post(f"{graph_url(pipeline)}/publish").status_code in (200, 201)
    task = make_task(api)
    _run(api, pipeline, task)
    wait_for_run(api, task, "running")
    (running,) = _executions(api, task)
    refused = _rerun(api, running)
    assert (refused.status_code, refused.json()["code"]) == (409, "running")
    assert api.post(f"/api/tasks/{task['id']}/run/stop").status_code == 200
    wait_for_run(api, task, "stopped")
    (stopped,) = _executions(api, task)
    _run(
        api, pipeline, task
    )  # the artifact runs again: the old, stopped execution cannot start a second run on it
    wait_for_run(api, task, "running")
    busy = _rerun(api, stopped)
    assert busy.status_code == 409
    assert "already being processed" in busy.json()["detail"]
    api.post(f"/api/tasks/{task['id']}/run/stop")


def test_an_archived_artifact_and_a_deleted_pipeline_are_refused(api: TestClient) -> None:
    pipeline, _ = _published_flow(api)
    archived, orphan = make_task(api, "Archived"), make_task(api, "Orphan")
    for task in (archived, orphan):
        _run(api, pipeline, task)
        wait_for_run(api, task, "done")
    (old_archived,) = _executions(api, archived)
    (old_orphan,) = _executions(api, orphan)
    assert api.post(f"/api/tasks/{archived['id']}/archive").status_code == 200
    gone = _rerun(api, old_archived)
    assert (gone.status_code, gone.json()["detail"]) == (409, "archived")
    deleted = api.delete(graph_url(pipeline))
    assert deleted.status_code in (200, 204), deleted.text
    refused = _rerun(api, old_orphan)
    assert (refused.status_code, refused.json()["code"]) == (409, "pipeline_gone")
    assert _rerun(api, {"id": "no-such-execution"}).status_code == 404


def test_the_channel_that_reruns_is_the_origin_of_the_new_execution(api: TestClient) -> None:
    pipeline, _ = _published_flow(api)
    task = make_task(api)
    _run(api, pipeline, task)
    wait_for_run(api, task, "done")
    (old,) = _executions(api, task)
    assert _rerun(api, old, "/api/v1/executions").status_code == 201
    wait_for_run(api, task, "done", where=lambda run: True)
    failed, answer = mcp_call(api, "rerun_execution", artifact=str(task["number"]), number=1)
    assert not failed, answer
    wait_for_run(api, task, "done")
    origins = [e["started_by"] for e in _executions(api, task)]
    assert origins == ["mcp", "api", "user"], (
        "newest first: MCP, then the API, then the browser's first start"
    )


def test_the_inputs_of_a_dry_run_are_read_from_where_the_run_kept_them() -> None:
    by_action = json.dumps({"entry_inputs": {"action_id": "a", "values": {"name": "Ada"}}})
    by_pipeline = json.dumps({"inputs": {"name": "Bob"}, "card": {}})
    assert _inputs_of(by_action, "{}") == {"name": "Ada"}
    assert _inputs_of("{}", by_pipeline) == {"name": "Bob"}
    assert _inputs_of("{}", json.dumps({"inputs": None, "card": {}})) is None
    assert _inputs_of("not json", "{}") is None
