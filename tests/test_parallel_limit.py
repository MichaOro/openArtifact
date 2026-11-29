"""The user's limit of executions at the same time (ADR-100): the personal setting, and a start above it refused with 409 ``parallel_limit``."""

from __future__ import annotations

import asyncio
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine.runner import PARALLEL_LIMIT_CODE
from tests.helpers import make_task, slow_pipeline
from tests.test_integration import HEADERS, TOKEN, _text, _tool


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    """The application with a token; the client sends it with every request."""
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


def _limit(client: TestClient, value: Any) -> Any:
    return client.put("/api/settings/personal", json={"max_parallel_executions": value})


def _run(client: TestClient, task: dict[str, Any], pipeline: dict[str, Any], **body: Any) -> Any:
    return client.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"], **body})


def test_the_limit_is_off_by_default_and_the_setting_is_kept(api: TestClient) -> None:
    assert api.get("/api/settings/personal").json()["max_parallel_executions"] is None
    assert _limit(api, 4).json()["max_parallel_executions"] == 4
    assert api.get("/api/settings/personal").json()["max_parallel_executions"] == 4
    assert api.get("/api/v1/settings/personal").json()["max_parallel_executions"] == 4
    assert (
        _limit(api, None).json()["max_parallel_executions"] is None
    )  # switching the limit off clears it
    assert _limit(api, 999).status_code == 200


@pytest.mark.parametrize("value", [0, 1000, -1, "a", 2.5, True])
def test_a_limit_outside_one_to_999_or_not_a_whole_number_is_refused(
    api: TestClient, value: Any
) -> None:
    refused = _limit(api, value)
    assert refused.status_code == 422, value
    assert api.get("/api/settings/personal").json()["max_parallel_executions"] is None


def test_a_start_above_the_limit_is_refused_with_its_code_and_a_finished_run_frees_the_slot(
    api: TestClient,
) -> None:
    pipeline = slow_pipeline(api)
    first, second = make_task(api), make_task(api)
    assert _limit(api, 1).status_code == 200
    assert _run(api, first, pipeline).status_code == 201
    refused = _run(api, second, pipeline)
    assert refused.status_code == 409
    assert refused.json()["code"] == PARALLEL_LIMIT_CODE
    assert "limit of 1 parallel executions is reached (1 are running)" in refused.json()["detail"]
    assert (
        api.post(f"/api/tasks/{first['id']}/run/stop").status_code == 200
    )  # the run ends: its slot is free at once
    assert _run(api, second, pipeline).status_code == 201
    api.post(f"/api/tasks/{second['id']}/run/stop")


def test_with_the_limit_off_or_raised_nothing_is_refused(api: TestClient) -> None:
    pipeline = slow_pipeline(api)
    tasks = [make_task(api) for _ in range(3)]
    assert _limit(api, 1).status_code == 200
    assert _run(api, tasks[0], pipeline).status_code == 201
    assert _run(api, tasks[1], pipeline).status_code == 409
    assert _limit(api, 2).status_code == 200  # raising it takes effect at once
    assert _run(api, tasks[1], pipeline).status_code == 201
    assert _run(api, tasks[2], pipeline).status_code == 409
    assert _limit(api, None).status_code == 200  # off: no limit of the user
    assert _run(api, tasks[2], pipeline).status_code == 201
    for task in tasks:
        api.post(f"/api/tasks/{task['id']}/run/stop")


def test_a_dry_run_counts_like_a_real_run(api: TestClient) -> None:
    pipeline = slow_pipeline(api)
    real, other = make_task(api), make_task(api)
    assert _limit(api, 1).status_code == 200
    assert _run(api, real, pipeline).status_code == 201
    refused = _run(api, other, pipeline, dry_run=True)
    assert refused.status_code == 409 and refused.json()["code"] == PARALLEL_LIMIT_CODE
    api.post(f"/api/tasks/{real['id']}/run/stop")


def test_the_other_ways_to_start_are_refused_too(api: TestClient) -> None:
    pipeline = slow_pipeline(api)
    held, v1_card, mcp_card = make_task(api), make_task(api), make_task(api)
    assert _limit(api, 1).status_code == 200
    assert _run(api, held, pipeline).status_code == 201
    over_v1 = api.post(
        f"/api/v1/artifacts/{v1_card['number']}/run", json={"pipeline_id": pipeline["id"]}
    )
    assert over_v1.status_code == 409 and over_v1.json()["code"] == PARALLEL_LIMIT_CODE
    over_mcp = _tool(
        api, "start_processing", artifact=str(mcp_card["number"]), pipeline=pipeline["id"]
    )
    assert over_mcp["isError"] and "parallel executions" in _text(over_mcp)
    api.post(f"/api/tasks/{held['id']}/run/stop")


def test_a_run_is_one_execution_whatever_its_stages_and_steps(api: TestClient) -> None:
    """The count is the engine's starts on their way plus its running jobs, one entry per card: a run, however many
    stages, steps or called pipelines it has, is one (a called pipeline runs inside the job of its caller)."""
    pipeline = slow_pipeline(api, seconds=30, stage_name="Stage {}")
    task = make_task(api)
    assert _limit(api, 1).status_code == 200
    assert _run(api, task, pipeline).status_code == 201
    engine = api.app.state.engine  # type: ignore[attr-defined]
    assert len(engine._jobs) + len(engine._starting) == 1
    api.post(f"/api/tasks/{task['id']}/run/stop")


def test_two_starts_at_the_limit_minus_one_do_not_both_get_in(api: TestClient) -> None:
    """The check and the registration of a start happen without an await between them, so of two starts that race
    for the last slot exactly one passes."""
    pipeline = slow_pipeline(api)
    tasks = [make_task(api) for _ in range(3)]
    assert _limit(api, 2).status_code == 200
    assert _run(api, tasks[0], pipeline).status_code == 201  # one slot of two is taken
    engine = api.app.state.engine  # type: ignore[attr-defined]

    async def race() -> tuple[Any, ...]:
        return await asyncio.gather(
            engine.start(tasks[1]["id"], pipeline["id"]),
            engine.start(tasks[2]["id"], pipeline["id"]),
            return_exceptions=True,
        )

    assert api.portal is not None
    results = api.portal.call(race)
    started = [r for r in results if not isinstance(r, BaseException)]
    refused = [r for r in results if isinstance(r, BaseException)]
    assert len(started) == 1 and len(refused) == 1
    assert getattr(refused[0], "status", None) == 409
    assert getattr(refused[0], "code", None) == PARALLEL_LIMIT_CODE
    for task in tasks:
        api.post(f"/api/tasks/{task['id']}/run/stop")


def test_the_limit_is_read_again_when_the_application_starts(migrated_settings: Settings) -> None:
    """A limit saved before a restart applies after it: the engine reads the setting at startup."""
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        assert _limit(client, 2).status_code == 200
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        assert client.app.state.engine._parallel_limit == 2  # type: ignore[attr-defined]


def test_the_emergency_stop_keeps_its_precedence(api: TestClient) -> None:
    """With both the stop and a reached limit, the answer is the stop's (its code, not the limit's)."""
    pipeline = slow_pipeline(api)
    first, second = make_task(api), make_task(api)
    assert _limit(api, 1).status_code == 200
    assert _run(api, first, pipeline).status_code == 201
    engine = api.app.state.engine  # type: ignore[attr-defined]
    engine._stopped = True
    refused = _run(api, second, pipeline)
    engine._stopped = False
    assert refused.status_code == 409 and refused.json()["code"] != PARALLEL_LIMIT_CODE
    api.post(f"/api/tasks/{first['id']}/run/stop")
