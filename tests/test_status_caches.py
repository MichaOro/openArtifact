"""The storage status and the tools volume of the runtimes behind the ``TtlCache`` (ADR-192, 5.1 and 5.8): the second call runs no
statement and no job, a change drops the answer at once (clean, shrink, a storage setting, run limits, install, rollback), a failed read
is not kept, and nothing is shared between people who may not see the same."""

from __future__ import annotations

from collections.abc import Callable, Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.agents.external import management
from openartifact.agents.external.management import RuntimeManager
from openartifact.api.status_cache import RUNTIMES, STORAGE
from openartifact.app import _create_app
from openartifact.cache import GLOBAL, TtlCache
from openartifact.config import Settings
from tests.agent_support import HEADERS, SECURE
from tests.helpers import build_pipeline, make_task, post, wait_for_run
from tests.perf_budget_support import SqlCounter
from tests.test_runtimes_api import Volume

STORAGE_URL = "/api/settings/storage"
RUNTIMES_URL = "/api/settings/runtimes"
INSTALL = "/api/settings/runtimes/claude_code/install"


def _no_portal() -> Any:
    raise AssertionError("the client of the test runs inside a with block: it has a portal")


def _cache(client: TestClient) -> TtlCache:
    return client.app.state.cache  # type: ignore[attr-defined, no-any-return]


def _managed(client: TestClient) -> dict[str, str]:
    made = client.post(
        "/api/credentials/internal",
        json={"type": "api_access_token", "name": "CI_TOKEN", "description": ""},
    )
    assert made.status_code == 201, made.text
    return {"Authorization": f"Bearer {made.json()['token']}"}


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    with TestClient(_create_app(migrated_settings.model_copy(update=SECURE))) as client:
        client.headers.update(HEADERS)
        yield client


@pytest.fixture
def statements(api: TestClient) -> Generator[Callable[[Callable[[], Any]], int], None, None]:
    import openartifact.database as db_mod

    assert db_mod._engine is not None
    counter = SqlCounter(db_mod._engine)

    def count(call: Callable[[], Any]) -> int:
        with counter.counting() as taken:
            call()
        return len(taken)

    yield count
    counter.close()


# ── storage ───────────────────────────────────────────────────────────────


def test_the_second_storage_status_runs_no_statement_and_is_the_same_answer(
    api: TestClient, statements: Callable[[Callable[[], Any]], int]
) -> None:
    first_sql = statements(lambda: api.get(STORAGE_URL))
    answers: list[Any] = []
    second_sql = statements(lambda: answers.append(api.get(STORAGE_URL)))
    assert first_sql > 0 and second_sql == 0
    assert answers[0].status_code == 200
    assert answers[0].json() == api.get(STORAGE_URL).json()
    assert _cache(api).stats()[STORAGE].loads == 1


def test_the_answer_of_the_cache_equals_a_fresh_read(api: TestClient) -> None:
    kept = api.get(STORAGE_URL).json()
    _cache(api).clear(STORAGE)
    assert api.get(STORAGE_URL).json() == kept
    assert set(kept) >= {"db", "run_data_bytes", "last_clean", "interval_hours", "defaults"}


def test_a_cleaning_pass_drops_the_answer(api: TestClient) -> None:
    assert api.get(STORAGE_URL).json()["last_clean"] is None
    assert api.post(f"{STORAGE_URL}/clean", json={}).status_code == 200
    assert (
        api.get(STORAGE_URL).json()["last_clean"] is not None
    )  # not the answer from before the pass


def test_the_background_pass_drops_the_answer_as_well(api: TestClient) -> None:
    assert api.get(STORAGE_URL).json()["last_clean"] is None
    cleaner = api.app.state.storage  # type: ignore[attr-defined]
    (api.portal or _no_portal()).call(
        cleaner.clean
    )  # what the loop of the cleaner calls: no route is involved
    assert api.get(STORAGE_URL).json()["last_clean"] is not None


def test_a_shrink_drops_the_answer(api: TestClient) -> None:
    api.get(STORAGE_URL)
    assert _cache(api).peek(("settings.storage", GLOBAL)) is not None
    assert api.post(f"{STORAGE_URL}/shrink", json={}).status_code in (200, 409)
    assert _cache(api).peek(("settings.storage", GLOBAL)) is None


def test_saving_a_storage_setting_or_the_run_limits_drops_the_answer(api: TestClient) -> None:
    assert api.get(STORAGE_URL).json()["interval_hours"] is None
    assert (
        api.put("/api/settings/personal", json={"storage_clean_interval_hours": 6}).status_code
        == 200
    )
    assert api.get(STORAGE_URL).json()["interval_hours"] == 6
    api.get(STORAGE_URL)
    assert _cache(api).stats()[STORAGE].hits >= 1
    before = api.get(STORAGE_URL).json()["maxima"]
    limits = api.get("/api/settings/run-limits").json()
    assert (
        api.put(
            "/api/settings/run-limits", json={"value_max_kib": limits["value_max_kib"]}
        ).status_code
        == 200
    )
    assert _cache(api).peek(("settings.storage", GLOBAL)) is None
    assert api.get(STORAGE_URL).json()["maxima"] == before


def test_a_setting_that_is_not_a_storage_setting_keeps_the_answer(api: TestClient) -> None:
    api.get(STORAGE_URL)
    assert api.put("/api/settings/personal", json={"board_view": "board"}).status_code in (200, 422)
    assert _cache(api).peek(("settings.storage", GLOBAL)) is not None


def test_the_storage_status_is_the_same_for_the_operator_and_a_managed_token_and_the_cache_is_one_entry(
    api: TestClient,
) -> None:
    managed = _managed(api)
    operator_answer = api.get(STORAGE_URL)
    answers: list[Any] = []
    answers.append(api.get(STORAGE_URL, headers=managed))
    assert answers[0].status_code == 200 and answers[0].json() == operator_answer.json()
    # the answer is no one's own: the entry the operator made serves the token (what runs is its own sign-in, not the scan)
    api.get(STORAGE_URL, headers=managed)
    stats = _cache(api).stats()[STORAGE]
    assert (stats.loads, stats.hits) == (1, 2)


# ── runtimes ──────────────────────────────────────────────────────────────


@pytest.fixture
def runtimes(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> Generator[tuple[TestClient, Volume], None, None]:
    volume = Volume(**{"claude-code": (None, None)})

    async def reachable(socket: Any) -> bool:
        return True

    monkeypatch.setattr(management, "runner_reachable", reachable)
    settings = migrated_settings.model_copy(
        update={
            **SECURE,
            "code_runtime": "sandbox",
            "external_agents_network_allowed": True,
            "external_claude_code_version": "2.1.326",
            "external_opencode_version": "1.19.6",
        }
    )
    with TestClient(_create_app(settings)) as client:
        client.app.state.runtimes = RuntimeManager(settings, volume)  # type: ignore[attr-defined]
        client.headers.update(HEADERS)
        yield client, volume


def _tool_jobs(volume: Volume) -> int:
    return len([j for j in volume.jobs if j.policy.job_kind != "install"])


def test_the_tools_volume_is_read_once_for_two_calls(runtimes: tuple[TestClient, Volume]) -> None:
    client, volume = runtimes
    first = client.get(RUNTIMES_URL)
    second = client.get(RUNTIMES_URL)
    assert first.status_code == second.status_code == 200 and first.json() == second.json()
    assert _tool_jobs(volume) == 1
    assert _cache(client).stats()[RUNTIMES].loads == 1


def test_an_install_and_a_rollback_drop_the_answer(runtimes: tuple[TestClient, Volume]) -> None:
    client, volume = runtimes
    row = next(r for r in client.get(RUNTIMES_URL).json() if r["runtime"] == "claude_code")
    assert row["installed"] is None
    client.post(INSTALL)
    row = next(r for r in client.get(RUNTIMES_URL).json() if r["runtime"] == "claude_code")
    assert (row["installed"], row["state"]) == ("2.1.326", "up_to_date")
    volume.state["claude-code"]["previous"] = "2.1.300"  # an older one to go back to
    client.post("/api/settings/runtimes/claude_code/rollback")
    row = next(r for r in client.get(RUNTIMES_URL).json() if r["runtime"] == "claude_code")
    assert row["installed"] == "2.1.300"


def test_busy_is_never_stale(runtimes: tuple[TestClient, Volume]) -> None:
    client, _ = runtimes
    client.get(RUNTIMES_URL)  # the volume is cached now
    manager: RuntimeManager = client.app.state.runtimes  # type: ignore[attr-defined]
    cache = _cache(client)

    async def scenario() -> tuple[bool, bool]:
        from openartifact.api.status_cache import cached_tools

        gate = manager._lock  # an order runs: the lock is held, as during an install
        async with gate:
            busy = (await manager.status(cached_tools(cache, manager.read_tools)))[0].can_install
        free = (await manager.status(cached_tools(cache, manager.read_tools)))[0].can_install
        return busy, free

    busy, free = (client.portal or _no_portal()).call(scenario)
    assert (busy, free) == (False, True)
    assert _cache(client).stats()[RUNTIMES].loads == 1  # the volume stayed cached all the while


def test_a_volume_that_could_not_be_read_is_not_kept(runtimes: tuple[TestClient, Volume]) -> None:
    client, volume = runtimes
    original = volume.run
    state = {"broken": True}

    async def run(job: Any) -> Any:
        if state["broken"] and job.policy.job_kind != "install":
            from openartifact.runtime.protocol import JobOutcome

            volume.jobs.append(job)
            return JobOutcome(exit_code=1, error="the runner is gone")
        return await original(job)

    volume.run = run  # type: ignore[method-assign]
    row = next(r for r in client.get(RUNTIMES_URL).json() if r["runtime"] == "claude_code")
    assert row["reason_code"] == "tools_unreadable"
    state["broken"] = False
    row = next(r for r in client.get(RUNTIMES_URL).json() if r["runtime"] == "claude_code")
    assert row["reason_code"] is None  # the next call read it again


def test_a_managed_token_never_reaches_the_runtimes_nor_fills_or_reads_their_entry(
    runtimes: tuple[TestClient, Volume],
) -> None:
    client, volume = runtimes
    managed = _managed(client)
    assert client.get(RUNTIMES_URL, headers=managed).status_code == 403
    assert _tool_jobs(volume) == 0 and RUNTIMES not in _cache(client).stats()  # it filled nothing
    client.get(RUNTIMES_URL)  # the operator fills the entry
    assert (
        client.get(RUNTIMES_URL, headers=managed).status_code == 403
    )  # and the token still cannot read it
    assert client.post(INSTALL, headers=managed).status_code == 403
    assert _tool_jobs(volume) == 1


def test_a_status_read_while_the_run_limits_refresh_does_not_keep_the_old_maxima(
    api: TestClient,
) -> None:
    import asyncio

    source = api.app.state.size_limits  # type: ignore[attr-defined]
    limits = api.get("/api/settings/run-limits").json()
    old = api.get(STORAGE_URL).json()["maxima"]
    new_kib = limits["value_max_kib"] + 1
    real = source.refresh
    seen: list[Any] = []

    async def refresh_with_a_read_in_between(session: Any) -> Any:
        seen.append(await asyncio.to_thread(api.get, STORAGE_URL))
        return await real(session)

    source.refresh = refresh_with_a_read_in_between
    try:
        assert (
            api.put("/api/settings/run-limits", json={"value_max_kib": new_kib}).status_code == 200
        )
    finally:
        del source.refresh
    assert seen and seen[0].json()["maxima"] == old
    assert api.get(STORAGE_URL).json()["maxima"] != old


def test_saving_the_retention_rules_drops_the_storage_answer(api: TestClient) -> None:
    api.get(STORAGE_URL)
    assert _cache(api).peek(("settings.storage", GLOBAL)) is not None
    assert api.put("/api/settings/retention", json={"rules": []}).status_code == 200
    assert _cache(api).peek(("settings.storage", GLOBAL)) is None


def test_deleting_executions_by_hand_drops_the_storage_answer(api: TestClient) -> None:
    api.get(STORAGE_URL)
    assert _cache(api).peek(("settings.storage", GLOBAL)) is not None
    assert api.post("/api/executions/delete", json={"ids": ["none"]}).status_code == 200
    assert _cache(api).peek(("settings.storage", GLOBAL)) is None


def _finished_run(client: TestClient) -> tuple[dict[str, Any], dict[str, Any]]:
    pipeline = build_pipeline(client, stages=1)
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, "done")
    execution = client.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]
    return task, execution


def _warm_storage(client: TestClient) -> None:
    client.get(STORAGE_URL)
    assert _cache(client).peek(("settings.storage", GLOBAL)) is not None


def test_deleting_one_execution_drops_the_storage_answer(api: TestClient) -> None:
    task, execution = _finished_run(api)
    _warm_storage(api)
    assert api.delete(f"/api/tasks/{task['id']}/executions/{execution['id']}").status_code == 204
    assert _cache(api).peek(("settings.storage", GLOBAL)) is None


def test_deleting_one_execution_through_the_integration_api_drops_the_storage_answer(
    api: TestClient,
) -> None:
    task, execution = _finished_run(api)
    _warm_storage(api)
    url = f"/api/v1/artifacts/{task['id']}/executions/{execution['id']}"
    assert api.delete(url).status_code == 204
    assert _cache(api).peek(("settings.storage", GLOBAL)) is None


def test_clearing_the_executions_of_a_card_drops_the_storage_answer(api: TestClient) -> None:
    task, _ = _finished_run(api)
    _warm_storage(api)
    assert api.delete(f"/api/tasks/{task['id']}/executions").status_code == 200
    assert _cache(api).peek(("settings.storage", GLOBAL)) is None


def test_deleting_a_card_drops_the_storage_answer(api: TestClient) -> None:
    task, _ = _finished_run(api)
    _warm_storage(api)
    assert api.delete(f"/api/tasks/{task['id']}").status_code == 204
    assert _cache(api).peek(("settings.storage", GLOBAL)) is None


def test_deleting_an_artifact_through_the_integration_api_drops_the_storage_answer(
    api: TestClient,
) -> None:
    task, _ = _finished_run(api)
    _warm_storage(api)
    assert api.delete(f"/api/v1/artifacts/{task['id']}").status_code == 204
    assert _cache(api).peek(("settings.storage", GLOBAL)) is None
