"""The weighted quota of executions, stage 2 (card #365 step B, ADR-128 and ADR-129): a start or a transition between two actions that would put
an agent over the quota waits first in first out; a run that waits mid-pipeline is ``waiting`` (it holds no job and no place), goes on as the SAME
execution when it is its turn, and the places it held end with the action, not with the execution.

The kinds of the agents are put in by name (a definition called ``Heavy`` holds an agent of Claude Code, ``Mid`` one of OpenCode, ``Light`` one of the
internal runner; ``Plain`` has none) and every timer node waits for a permit of the test, so the tests decide when an action ends. The real
choice of a kind from a frozen agent is tested in ``test_quota_ledger.py`` and once end to end at the bottom of this file.
"""

from __future__ import annotations

import asyncio
import sqlite3
import threading
import time
from collections import Counter
from collections.abc import Callable, Generator, Mapping
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from alembic import command
from openartifact.app import _create_app
from openartifact.artifact_fields import service as fields_service
from openartifact.config import Settings
from openartifact.engine import quota
from openartifact.engine import runner as runner_module
from openartifact.engine import snapshot as snapshot_module
from openartifact.engine.executors import EXECUTORS, Registered
from openartifact.engine.results import NodeResult
from openartifact.exceptions import ArtifactError
from openartifact.models import NodeKind
from tests.agent_support import HEADERS, SECURE, completion, fake_llm, make_agent, make_provider
from tests.helpers import (
    alembic_config,
    build_definition,
    build_pipeline,
    connect,
    graph_url,
    kind_of,
    link,
    make_task,
    node,
    post,
    run_of,
    wait_until,
)

HEAVY, MID, LIGHT, PLAIN = "Heavy", "Mid", "Light", "Plain"
KIND_OF = {HEAVY: quota.CLAUDE_CODE, MID: quota.OPENCODE, LIGHT: quota.INTERNAL}


class Gates:
    """What lets the actions of a test end: every timer node waits for a permit of its card (``release``), then for ``hold`` seconds."""

    def __init__(self) -> None:
        self.permits: Counter[str] = Counter()
        self.hold: dict[str, float] = {}
        self.entered: Counter[str] = Counter()
        self.lock = threading.Lock()

    def release(self, task: Mapping[str, Any], count: int = 1) -> None:
        with self.lock:
            self.permits[task["id"]] += count

    async def timer(self, node: dict[str, Any], limits: Any, view: Any = None) -> NodeResult:
        if view is not None and view.dry_run:
            return NodeResult("pass")
        task_id = view.task_id if view is not None else ""
        self.entered[task_id] += 1
        while True:
            with self.lock:
                if self.permits[task_id] > 0:
                    self.permits[task_id] -= 1
                    break
            await asyncio.sleep(0.01)
        await asyncio.sleep(self.hold.get(task_id, 0))
        return NodeResult("pass")


@pytest.fixture
def gates(monkeypatch: pytest.MonkeyPatch) -> Gates:
    found = Gates()
    monkeypatch.setitem(EXECUTORS, NodeKind.TIMER, Registered(found.timer, False))

    def kinds_of_action(snapshot: Mapping[str, Any], node: Mapping[str, Any]) -> set[str]:
        definition = (snapshot.get("definitions") or {}).get(node.get("definition_id") or "")
        return (
            {KIND_OF[definition["name"]]} if definition and definition["name"] in KIND_OF else set()
        )

    monkeypatch.setattr(quota, "kinds_of_action", kinds_of_action)
    return found


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    with TestClient(
        _create_app(migrated_settings.model_copy(update=SECURE)), headers=HEADERS
    ) as client:
        yield client
        engine = _engine(client)
        for _ in range(
            20
        ):  # nothing must run on into the teardown (a stop that frees a place lets the next one go on: stop again)
            for task in client.get("/api/tasks").json():
                client.post(f"/api/tasks/{task['id']}/run/stop")
            if not (
                engine._slots.jobs
                or engine._queue_mirror.waiting
                or engine._slots.starting
                or engine._queue_mirror.queued
            ):
                break
            time.sleep(0.1)
        wait_until(lambda: len(engine._slots.jobs), lambda n: n == 0, timeout=15)


def _engine(client: TestClient) -> Any:
    return client.app.state.engine  # type: ignore[attr-defined]


def _settings(client: TestClient, **changes: Any) -> None:
    assert client.put("/api/settings/personal", json=changes).status_code == 200


def _quota(
    client: TestClient,
    total: float | None = 2.0,
    *,
    claude: float = 0.75,
    opencode: float = 0.75,
    internal: float = 0.25,
) -> None:
    _settings(
        client,
        execution_quota=total,
        quota_weight_claude_code=claude,
        quota_weight_opencode=opencode,
        quota_weight_internal=internal,
    )


def _flow(client: TestClient, *names: str) -> dict[str, Any]:
    """A pipeline with one stage per name; the action of each runs a definition of that name (a timer the test lets end)."""
    pipeline = build_pipeline(client, stages=len(names), stage_name="Stage {}")
    for (_, action), name in zip(pipeline["stages"], names, strict=True):
        link(client, pipeline, action, build_definition(client, name, seconds=1))
    return pipeline


def _go(client: TestClient, task: dict[str, Any], pipeline: dict[str, Any], **body: Any) -> Any:
    return client.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"], **body})


def _stop(client: TestClient, task: dict[str, Any]) -> Any:
    return client.post(f"/api/tasks/{task['id']}/run/stop")


def _executions(client: TestClient, task: dict[str, Any]) -> list[dict[str, Any]]:
    return client.get(f"/api/tasks/{task['id']}/executions").json()["items"]  # type: ignore[no-any-return]


def _newest(client: TestClient, task: dict[str, Any]) -> dict[str, Any]:
    return _executions(client, task)[0]


def _until(
    client: TestClient, task: dict[str, Any], status: str, timeout: float = 10.0
) -> dict[str, Any]:
    return wait_until(
        lambda: _newest(client, task), lambda e: e["status"] == status, timeout=timeout
    )


def _stays(client: TestClient, task: dict[str, Any], status: str, seconds: float = 0.5) -> None:
    """The execution says ``status`` now and for ``seconds`` more (what must NOT happen is given the time to happen)."""
    deadline = time.monotonic() + seconds
    while True:
        assert _newest(client, task)["status"] == status
        if time.monotonic() > deadline:
            return
        time.sleep(0.05)


def _queue_tasks(client: TestClient) -> list[str]:
    settings = client.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        return [r[0] for r in db.execute("SELECT task_id FROM execution_queue ORDER BY seq")]


def _used(client: TestClient) -> str:
    assert client.portal is not None
    return quota.show(client.portal.call(_engine(client)._quota_gate.ledger.used))


def _card(client: TestClient, task: dict[str, Any]) -> dict[str, Any]:
    return client.get(f"/api/tasks/{task['id']}").json()  # type: ignore[no-any-return]


# ── strict first in first out ─────────────────────────────────────────


def test_a_heavy_start_that_waits_holds_back_the_light_ones_behind_it(
    api: TestClient, gates: Gates
) -> None:
    """The owner's example: one OpenCode (0.75) and four internal agents (0.25 each) use 1.75 of 2. A Claude Code (0.75) does not fit; a light one
    that comes after it would, and still waits. Only the end of enough that runs lets the Claude start, and the light one after it."""
    _quota(api)
    mid, lights, heavy, late = (
        make_task(api),
        [make_task(api) for _ in range(4)],
        make_task(api),
        make_task(api),
    )
    for task, name in [(mid, MID), *[(t, LIGHT) for t in lights]]:
        assert _go(api, task, _flow(api, name)).status_code == 201
    assert _used(api) == "1.75"
    queued = _go(api, heavy, _flow(api, HEAVY))
    assert queued.status_code == 202 and queued.json()["status"] == "queued"
    behind = _go(api, late, _flow(api, LIGHT))  # 1.75 + 0.25 = 2.0 would fit
    assert behind.status_code == 202 and behind.json()["queue_position"] == 2
    note = wait_until(lambda: _newest(api, heavy)["note"], lambda n: "weight" in n)
    assert note == "Queued: position 1 · weight 0.75 of quota 2 (in use 1.75)"
    gates.release(lights[0])
    _until(api, lights[0], "done")
    _stays(api, heavy, "queued")  # 1.5 + 0.75 = 2.25: one internal agent is not enough
    _stays(api, late, "queued", 0.2)  # it would fit, and it still waits behind the one before it
    gates.release(lights[1])
    _until(api, lights[1], "done")
    _until(api, heavy, "running")  # 1.25 + 0.75 = 2.0
    _stays(api, late, "queued", 0.3)  # 2.0 + 0.25 does not fit, and the order is kept
    gates.release(lights[2])
    _until(api, lights[2], "done")
    _until(api, late, "running")
    first, second = _newest(api, heavy), _newest(api, late)
    assert first["started_at"] <= second["started_at"]


def test_a_run_that_waits_mid_pipeline_goes_before_a_start_that_was_queued_earlier(
    api: TestClient, gates: Gates
) -> None:
    _quota(api)
    first, second, runner, queued = (make_task(api) for _ in range(4))
    assert _go(api, first, _flow(api, MID)).status_code == 201
    assert _go(api, second, _flow(api, MID)).status_code == 201
    assert _go(api, runner, _flow(api, PLAIN, HEAVY)).status_code == 201
    assert _go(api, queued, _flow(api, HEAVY)).status_code == 202  # 1.5 + 0.75 = 2.25
    gates.release(runner)  # the plain action ends: the Heavy one is next and does not fit
    waiting = _until(api, runner, "waiting")
    assert waiting["note"] == "Waiting: position 1 · weight 0.75 of quota 2 (in use 1.5)"
    assert _newest(api, queued)["note"].startswith(
        "Queued: position 2"
    )  # the running one is ahead of the new start
    assert run_of(api, runner)["status"] == "waiting"
    gates.release(first)
    _until(api, first, "done")
    resumed = _until(api, runner, "running")
    assert resumed["id"] == waiting["id"]  # the same execution goes on
    _stays(api, queued, "queued", 0.4)  # 1.5 + 0.75 does not fit for the queued start
    gates.release(runner)
    _until(api, runner, "done")
    _until(api, queued, "running")


def test_the_places_end_with_the_action_and_not_with_the_execution(
    api: TestClient, gates: Gates
) -> None:
    _quota(api, 1.0)
    runner, next_start = make_task(api), make_task(api)
    assert _go(api, runner, _flow(api, HEAVY, PLAIN)).status_code == 201
    assert _go(api, next_start, _flow(api, HEAVY)).status_code == 202
    gates.release(runner)  # its Heavy action ends, its plain action (no agent) takes no place
    _until(api, next_start, "running")
    assert _newest(api, runner)["status"] == "running"  # the execution of the first goes on
    assert _used(api) == "0.75"
    gates.release(next_start)
    gates.release(runner)
    _until(api, runner, "done")
    _until(api, next_start, "done")
    assert _used(api) == "0"


def test_a_question_an_agent_asked_before_its_run_waits_for_the_quota_is_kept_for_the_run(
    api: TestClient, gates: Gates
) -> None:
    """The question is kept until the node of the agent that asked it ends. A run that waits for the quota ends its job but goes on as the
    same execution, so what it was asked before the wait is still there after it, and the one question of the run is still used."""
    _quota(api)
    first, second, runner = (make_task(api) for _ in range(3))
    assert _go(api, first, _flow(api, MID)).status_code == 201
    assert _go(api, second, _flow(api, MID)).status_code == 201
    assert _go(api, runner, _flow(api, PLAIN, HEAVY)).status_code == 201  # 1.5 + 0.75 = 2.25
    engine, execution_id = _engine(api), _newest(api, runner)["id"]
    assert api.portal is not None
    assert api.portal.call(engine.agent_asks, execution_id, "May it go on?", "Agent") is None
    gates.release(runner)  # the plain action ends: the Heavy one is next and does not fit
    _until(api, runner, "waiting")
    kept = api.portal.call(
        lambda: (
            engine._agent_questions.get(execution_id),
            execution_id in engine._asked_executions,
        )
    )
    assert kept == (("May it go on?", "Agent"), True)
    gates.release(first)
    _until(api, first, "done")
    _until(api, runner, "running")
    gates.release(runner)
    gates.release(second)
    _until(api, runner, "done")
    portal = api.portal
    # the status is saved as done before the run's last step forgets the question: wait for that step, not for a time
    assert wait_until(
        lambda: portal.call(lambda: (dict(engine._agent_questions), set(engine._asked_executions))),
        lambda state: state == ({}, set()),
    ) == ({}, set())  # the end of the execution forgets it


# ── a weight more than the whole quota ───────────────────────────────


def test_a_start_whose_weight_is_more_than_the_quota_stays_queued_and_runs_when_the_quota_is_raised(
    api: TestClient, gates: Gates
) -> None:
    _quota(api, 0.5)
    task = make_task(api)
    queued = _go(api, task, _flow(api, HEAVY))
    assert queued.status_code == 202  # not refused, and it does not run alone
    note = wait_until(lambda: _newest(api, task)["note"], lambda n: "weight" in n)
    assert note == (
        "Queued: position 1 · weight 0.75 of quota 0.5: more than the whole quota, "
        "it waits until the quota is raised"
    )
    _stays(api, task, "queued", 0.4)
    _settings(api, execution_quota=1.0)  # checked again at once
    _until(api, task, "running")


def test_a_run_whose_next_weight_is_more_than_the_quota_waits_and_goes_on_after_a_raise(
    api: TestClient, gates: Gates
) -> None:
    _quota(api, 1.0)
    task = make_task(api)
    assert _go(api, task, _flow(api, PLAIN, HEAVY)).status_code == 201
    _quota(api, 1.0, claude=1.5)  # the weight is changed while it runs
    gates.release(task)
    waiting = _until(api, task, "waiting")
    assert waiting["note"].startswith(
        "Waiting: position 1 · weight 1.5 of quota 1: more than the whole quota"
    )
    _settings(api, execution_quota=2.0)
    resumed = _until(api, task, "running")
    assert resumed["id"] == waiting["id"]


def test_a_changed_weight_checks_the_queue_again_at_once(api: TestClient, gates: Gates) -> None:
    _quota(api, 1.0)
    holder, queued = make_task(api), make_task(api)
    assert _go(api, holder, _flow(api, MID)).status_code == 201
    assert _go(api, queued, _flow(api, HEAVY)).status_code == 202  # 0.75 + 0.75 > 1
    _stays(api, queued, "queued", 0.3)
    _quota(api, 1.0, claude=0.25)  # 0.75 + 0.25 = 1.0
    _until(api, queued, "running")


def test_switching_the_quota_off_lets_everything_that_waits_go_on(
    api: TestClient, gates: Gates
) -> None:
    _quota(api, 1.0)
    holder, runner, queued = make_task(api), make_task(api), make_task(api)
    assert _go(api, holder, _flow(api, HEAVY)).status_code == 201
    assert _go(api, runner, _flow(api, PLAIN, HEAVY)).status_code == 201
    gates.release(runner)
    _until(api, runner, "waiting")
    assert _go(api, queued, _flow(api, HEAVY)).status_code == 202
    _settings(api, execution_quota=None)
    _until(api, runner, "running")
    _until(api, queued, "running")


# ── the same execution goes on ────────────────────────────────────────


def test_two_runs_that_reach_the_last_place_together_one_goes_on_and_one_waits(
    api: TestClient, gates: Gates
) -> None:
    _quota(api, 1.0)
    first, second = make_task(api), make_task(api)
    assert _go(api, first, _flow(api, PLAIN, HEAVY)).status_code == 201
    assert _go(api, second, _flow(api, PLAIN, HEAVY)).status_code == 201
    gates.release(first)
    gates.release(second)
    wait_until(
        lambda: sorted(_newest(api, t)["status"] for t in (first, second)),
        lambda found: found == ["running", "waiting"],
    )
    assert _used(api) == "0.75"  # never given twice
    _stays(api, first if _newest(api, first)["status"] == "waiting" else second, "waiting", 0.3)


def test_a_waiting_run_goes_on_as_the_same_execution_with_its_snapshot_and_context(
    api: TestClient, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    _quota(api, 1.0)
    holder, runner = make_task(api, "Holder"), make_task(api, "Runner")
    assert _go(api, holder, _flow(api, HEAVY)).status_code == 201
    pipeline = _flow(api, PLAIN, HEAVY)
    assert _go(api, runner, pipeline).status_code == 201
    snapshots, cards = [], []
    real_snapshot, real_card = snapshot_module.build_snapshot, fields_service.card_of

    async def counting_snapshot(*args: Any, **kwargs: Any) -> Any:
        snapshots.append(1)
        return await real_snapshot(*args, **kwargs)

    async def counting_card(*args: Any, **kwargs: Any) -> Any:
        cards.append(1)
        return await real_card(*args, **kwargs)

    monkeypatch.setattr(runner_module, "build_snapshot", counting_snapshot)
    monkeypatch.setattr(runner_module, "card_of", counting_card)
    gates.release(runner, 2)
    waiting = _until(api, runner, "waiting")
    before = api.get(f"/api/tasks/{runner['id']}/executions/{waiting['id']}/context").json()
    assert before["card"]["title"] == "Runner" and before["nodes"]
    steps_before = [s["id"] for s in run_of(api, runner)["node_results"]]
    assert (
        api.patch(f"/api/tasks/{runner['id']}", json={"title": "Renamed while waiting"}).status_code
        == 200
    )
    gates.release(holder)
    _until(api, holder, "done")
    _until(api, runner, "done")
    assert [e["id"] for e in _executions(api, runner)] == [waiting["id"]]  # one row, one number
    assert _newest(api, runner)["number"] == waiting["number"]
    after = api.get(f"/api/tasks/{runner['id']}/executions/{waiting['id']}/context").json()
    # ${card.*} is the card as it is when a node starts, also for the run that waited for the quota: its next node reads it (ADR-064, update 2026-12-12)
    assert after["card"]["title"] == "Renamed while waiting"
    assert cards  # read again for the nodes after the wait
    assert set(before["nodes"]) <= set(after["nodes"])  # what the first action left is still there
    assert [s["id"] for s in run_of(api, runner)["node_results"]][
        : len(steps_before)
    ] == steps_before
    # the run was not frozen again: its snapshot is the one of the start (ADR-128, 4)
    assert snapshots == []


def test_a_node_after_the_wait_reads_what_a_node_before_it_left_in_the_context(
    api: TestClient, gates: Gates
) -> None:
    """The context is kept in the execution row: what the first action set is there for the second, which began after a wait and a new job."""
    _quota(api, 1.0)
    holder, runner = make_task(api), make_task(api)
    assert _go(api, holder, _flow(api, HEAVY)).status_code == 201
    pipeline = build_pipeline(api, stages=2, stage_name="Stage {}")
    for (_, action), name, fields in zip(
        pipeline["stages"],
        (PLAIN, HEAVY),
        ("kept = from the first action", "seen = ${var.kept}"),
        strict=True,
    ):
        definition = post(api, "/api/actions", name=name)
        trigger, output = kind_of(api, definition, "trigger"), kind_of(api, definition, "output")
        for edge in api.get(graph_url(definition)).json()["edges"]:
            api.delete(f"{graph_url(definition)}/edges/{edge['id']}")
        step = node(api, definition, "set", name="Say", config={"fields": fields})
        connect(api, definition, trigger, "out", step, "in")
        connect(api, definition, step, "pass", output, "pass")
        link(api, pipeline, action, definition)
    assert _go(api, runner, pipeline).status_code == 201
    waiting = _until(api, runner, "waiting")
    gates.release(holder)
    _until(api, runner, "done")
    context = api.get(f"/api/tasks/{runner['id']}/executions/{waiting['id']}/context").json()
    assert context["vars"] == {"kept": "from the first action", "seen": "from the first action"}


def test_a_waiting_run_holds_no_job_and_no_place_of_the_limits(
    api: TestClient, gates: Gates
) -> None:
    _quota(api, 1.0)
    _settings(api, max_parallel_executions=2)
    holder, runner = make_task(api), make_task(api)
    assert _go(api, holder, _flow(api, HEAVY)).status_code == 201
    assert _go(api, runner, _flow(api, PLAIN, HEAVY)).status_code == 201
    gates.release(runner)
    _until(api, runner, "waiting")
    engine = _engine(api)
    wait_until(
        lambda: runner["id"] in engine._slots.jobs, lambda held: not held
    )  # its job ended: nothing of it runs
    assert len(engine._slots.jobs) == 1 and engine._admission.has_room() is True
    assert _card(api, runner)["id"] == runner["id"]
    assert (
        api.delete(f"/api/tasks/{runner['id']}").status_code == 409
    )  # still in processing: like a running card
    assert _go(api, runner, _flow(api, PLAIN)).status_code == 409  # and cannot be started again
    assert api.get("/api/runs").json()  # the run row is there


# ── the time limit ────────────────────────────────────────────────────


def _limit_of_a_minute(client: TestClient, monkeypatch: pytest.MonkeyPatch, minutes: int) -> None:
    monkeypatch.setattr(runner_module, "SECONDS_PER_MINUTE", 1.0)  # a minute is a second
    assert (
        client.put("/api/settings/run-limits", json={"time_limit_minutes": minutes}).status_code
        == 200
    )


def test_the_time_a_run_waits_does_not_count_for_its_time_limit(
    api: TestClient, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    _quota(api, 1.0)
    holder, runner = make_task(api), make_task(api)
    assert (
        _go(api, holder, _flow(api, HEAVY)).status_code == 201
    )  # started before the limit: it has none
    _limit_of_a_minute(api, monkeypatch, 1)
    assert _go(api, runner, _flow(api, PLAIN, HEAVY)).status_code == 201
    gates.hold[runner["id"]] = 0.3  # 0.6 s of work in all
    gates.release(runner, 2)
    _until(api, runner, "waiting")
    time.sleep(1.5)  # more than the limit
    assert _newest(api, runner)["status"] == "waiting"
    gates.release(holder)
    assert _until(api, runner, "done", timeout=15)["note"] is None


def test_the_time_it_ran_before_the_wait_still_counts(
    api: TestClient, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    _quota(api, 1.0)
    holder, runner = make_task(api), make_task(api)
    assert _go(api, holder, _flow(api, HEAVY)).status_code == 201
    _limit_of_a_minute(api, monkeypatch, 1)
    assert _go(api, runner, _flow(api, PLAIN, HEAVY)).status_code == 201
    gates.hold[runner["id"]] = (
        0.7  # 0.7 s before the wait, 0.7 s after: more than the second of the limit
    )
    gates.release(runner, 2)
    _until(api, runner, "waiting")
    gates.release(holder)
    failed = _until(api, runner, "failed", timeout=15)
    assert failed["note"] == (
        "The execution took longer than its time limit of 1 minutes (Settings > Personal > Execution)"
    )


# ── cancelling ────────────────────────────────────────────────────────


def test_stopping_a_waiting_run_ends_it_and_frees_its_place_in_the_queue(
    api: TestClient, gates: Gates
) -> None:
    _quota(api, 1.0)
    holder, runner, behind = make_task(api), make_task(api), make_task(api)
    assert _go(api, holder, _flow(api, HEAVY)).status_code == 201
    assert _go(api, runner, _flow(api, PLAIN, HEAVY)).status_code == 201
    gates.release(runner)
    _until(api, runner, "waiting")
    assert _go(api, behind, _flow(api, HEAVY)).status_code == 202
    stopped = _stop(api, runner)
    assert stopped.status_code == 200 and stopped.json()["status"] == "stopped"
    ended = _newest(api, runner)
    assert (ended["status"], ended["note"]) == ("stopped", "Cancelled while waiting")
    assert ended["finished_at"] is not None
    assert run_of(api, runner)["status"] == "stopped"
    assert _queue_tasks(api) == [behind["id"]]
    wait_until(
        lambda: _newest(api, behind)["note"],
        lambda note: note == "Queued: position 1 · weight 0.75 of quota 1 (in use 0.75)",
    )
    assert _stop(api, runner).status_code == 409  # nothing waits for it any more
    assert api.delete(f"/api/tasks/{runner['id']}").status_code == 204  # and the card is free again


def test_the_emergency_stop_ends_the_waiting_runs_too(api: TestClient, gates: Gates) -> None:
    _quota(api, 1.0)
    holder, runner = make_task(api), make_task(api)
    assert _go(api, holder, _flow(api, HEAVY)).status_code == 201
    assert _go(api, runner, _flow(api, PLAIN, HEAVY)).status_code == 201
    gates.release(runner)
    _until(api, runner, "waiting")
    assert api.put("/api/settings/personal", json={"show_stop_switch": True}).status_code == 200
    assert api.put("/api/settings/stop", json={"active": True}).json()["aborted"] == 2
    ended = _newest(api, runner)
    assert (ended["status"], ended["note"]) == ("stopped", "EMERGENCY STOP")
    assert _queue_tasks(api) == [] and _used(api) == "0"
    api.put("/api/settings/stop", json={"active": False})


def _race(client: TestClient, race: Callable[[], Any], *held: asyncio.Event) -> Any:
    """Run ``race`` in the application's loop; afterwards every held coroutine is let go, also when an assertion failed in between."""

    async def guarded() -> Any:
        try:
            return await race()
        finally:
            for event in held:
                event.set()

    assert client.portal is not None
    return client.portal.call(guarded)


def _a_waiting_run(client: TestClient) -> tuple[dict[str, Any], dict[str, Any], Any]:
    """A holder fills the quota of 1 with a Heavy action; the runner's Heavy action after a plain one waits for it, and its job has ended."""
    _quota(client, 1.0)
    holder, runner = make_task(client), make_task(client)
    assert _go(client, holder, _flow(client, HEAVY)).status_code == 201
    assert _go(client, runner, _flow(client, PLAIN, HEAVY)).status_code == 201
    return holder, runner, _engine(client)


def _until_it_waits(client: TestClient, gates: Gates, runner: dict[str, Any]) -> None:
    gates.release(runner)
    _until(client, runner, "waiting")
    engine = _engine(client)
    wait_until(lambda: runner["id"] in engine._slots.jobs, lambda held: not held)


def _settled(client: TestClient, gates: Gates, task: dict[str, Any]) -> tuple[str, str]:
    """Let the card's run end if it goes on; then the status of its run row and of its execution."""
    gates.release(task)
    engine = _engine(client)
    wait_until(lambda: task["id"] in engine._slots.jobs, lambda held: not held)
    return run_of(client, task)["status"], _newest(client, task)["status"]


def _nothing_left(client: TestClient, task: dict[str, Any]) -> None:
    """No place in the quota, no entry in the queue table and none in the copies of the queue is left of the card."""
    engine = _engine(client)
    assert engine._quota_gate.has(task["id"]) is False
    assert task["id"] not in _queue_tasks(client)
    assert (
        task["id"] not in engine._queue_mirror.waiting
        and task["id"] not in engine._queue_mirror.queued
    )


@pytest.mark.parametrize(
    "wake_first", [True, False], ids=["wake-up-before-the-stop", "wake-up-while-the-stop-looks"]
)
def test_a_waiting_run_that_goes_on_while_its_stop_looks_for_a_queued_start_is_refused_or_stopped_for_good(
    api: TestClient, gates: Gates, monkeypatch: pytest.MonkeyPatch, wake_first: bool
) -> None:
    """A stop of a waiting run and a wake-up that lets the run go on come together. A wake-up that began first wins: the stop answers 409 at its
    entry and changes nothing, the run goes on and ends normally. A wake-up that comes while the stop looks for a queued start does not begin
    the card being stopped (nobody goes before it), and the stop ends the run for good. Never "stopped" with a job that goes on."""
    holder, runner, engine = _a_waiting_run(api)
    _until_it_waits(api, gates, runner)
    real_cancel, real_read = engine.cancel_queued, engine.read
    in_cancel, stop_on, in_resume, resume_on = (asyncio.Event() for _ in range(4))
    hold_read = wake_first

    async def held_cancel(task_id: str, *args: Any, **kwargs: Any) -> Any:
        in_cancel.set()
        await stop_on.wait()
        return await real_cancel(task_id, *args, **kwargs)

    async def held_read(session: Any, run: Any) -> Any:
        nonlocal hold_read
        if hold_read and run.task_id == runner["id"]:
            hold_read = (
                False  # the read of the resume: after its commit, before its job is registered
            )
            in_resume.set()
            await resume_on.wait()
        return await real_read(session, run)

    monkeypatch.setattr(engine, "cancel_queued", held_cancel)
    monkeypatch.setattr(engine, "read", held_read)

    async def race() -> tuple[int, str, int | None]:
        holder_job = engine._slots.jobs[holder["id"]]
        began = None
        if wake_first:
            gates.release(holder)
            await asyncio.gather(holder_job)  # the quota has room for the waiting run now
            waking = asyncio.ensure_future(engine.wake())
            await (
                in_resume.wait()
            )  # the resume has committed "running" and not registered its job yet
            stopping = asyncio.ensure_future(engine.stop(runner["id"]))
        else:
            stopping = asyncio.ensure_future(engine.stop(runner["id"]))
            await in_cancel.wait()  # past its checks: the card is being stopped
            gates.release(holder)
            await asyncio.gather(holder_job)  # the quota has room for the waiting run now
            waking = asyncio.ensure_future(engine.wake())
            began = await waking
            assert runner["id"] not in engine._slots.starting
            assert runner["id"] not in engine._slots.jobs
            assert runner["id"] in _queue_tasks(api)  # it still waits, first in the queue
            stop_on.set()
        try:
            await stopping
            code = 200
        except ArtifactError as error:
            code = error.status
            assert error.message == "The artifact is just being started"
        async with engine._session() as session:
            row = await engine._run_of(session, runner["id"])
            status_after_stop = str(row.status)
        resume_on.set()
        await waking
        return code, status_after_stop, began

    code, status_after_stop, began = _race(api, race, stop_on, resume_on)
    ended = _settled(api, gates, runner)
    if wake_first:
        assert (code, status_after_stop, *ended) == (409, "running", "done", "done")
    else:
        assert (code, status_after_stop, *ended, began) == (200, "stopped", "stopped", "stopped", 0)
        assert gates.entered[runner["id"]] == 1  # no job of it ran on after the wait
    _nothing_left(api, runner)


def test_a_waiting_run_is_not_begun_while_its_stop_reads_the_run_and_the_stop_ends_it_for_good(
    api: TestClient, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stop has passed its look for a queued start and reads the run row when the quota gets room: the wake-up does not begin the card
    being stopped, and the stop ends the waiting run for good. The end action the run asked for is applied once, by the stop."""
    holder, runner, engine = _a_waiting_run(api)
    _until_it_waits(api, gates, runner)
    applied: list[tuple[str, str]] = []

    async def recorded(task_id: str, action: str, actor: Any) -> None:
        applied.append((task_id, action))

    monkeypatch.setattr(engine, "on_run_end", recorded)
    engine.defer_to_end(runner["id"], _newest(api, runner)["id"], "archive")
    real_run_of = engine._run_of
    in_read, stop_on = asyncio.Event(), asyncio.Event()
    stopper: asyncio.Future[Any] | None = None

    async def held_run_of(session: Any, task_id: str) -> Any:
        if asyncio.current_task() is stopper and not in_read.is_set():
            in_read.set()  # the stop's read of the run row, after it looked for a queued start
            await stop_on.wait()
        return await real_run_of(session, task_id)

    monkeypatch.setattr(engine, "_run_of", held_run_of)

    async def race() -> tuple[int, str, int]:
        nonlocal stopper
        stopper = asyncio.ensure_future(engine.stop(runner["id"]))
        await in_read.wait()
        holder_job = engine._slots.jobs[holder["id"]]
        gates.release(holder)
        await asyncio.gather(holder_job)  # the quota has room for the waiting run now
        began = await engine.wake()
        stop_on.set()
        try:
            await stopper
            code = 200
        except ArtifactError as error:
            code = error.status
        async with engine._session() as session:
            row = await real_run_of(session, runner["id"])
            return code, str(row.status), began

    code, status_after_stop, began = _race(api, race, stop_on)
    ended = _settled(api, gates, runner)
    assert (code, status_after_stop, *ended, began) == (200, "stopped", "stopped", "stopped", 0)
    assert gates.entered[runner["id"]] == 1  # no job of it ran on after the wait
    assert applied == [(runner["id"], "archive")] and engine.deferred(runner["id"]) is None
    _nothing_left(api, runner)


def test_a_start_of_a_card_while_its_stop_is_on_its_way_is_refused_and_no_run_is_made(
    api: TestClient, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    task, pipeline = make_task(api), _flow(api, PLAIN)
    engine = _engine(api)
    real_cancel = engine.cancel_queued
    in_cancel, stop_on = asyncio.Event(), asyncio.Event()

    async def held_cancel(task_id: str, *args: Any, **kwargs: Any) -> Any:
        in_cancel.set()
        await stop_on.wait()
        return await real_cancel(task_id, *args, **kwargs)

    monkeypatch.setattr(engine, "cancel_queued", held_cancel)

    async def answer(call: Any) -> tuple[int, str]:
        try:
            await call
        except ArtifactError as error:
            return error.status, error.message
        return 200, ""

    async def race() -> tuple[tuple[int, str], tuple[int, str]]:
        stopping = asyncio.ensure_future(answer(engine.stop(task["id"])))
        await in_cancel.wait()  # the card is being stopped
        started = await answer(engine.start(task["id"], pipeline["id"]))
        stop_on.set()
        return started, await stopping

    started, stopped = _race(api, race, stop_on)
    assert started == (409, "The artifact is already being processed")
    assert stopped == (409, "The artifact is not being processed")
    assert _executions(api, task) == []
    assert [r for r in api.get("/api/runs").json() if r["task_id"] == task["id"]] == []
    assert task["id"] not in engine._slots.jobs and gates.entered[task["id"]] == 0


def test_a_wake_up_that_stopped_at_a_card_being_stopped_goes_on_when_the_stop_ends_in_a_409(
    api: TestClient, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A start of the card is being written into the queue while its stop looks and finds nothing to stop (409). A wake-up that came in
    between stopped at the card being stopped; when the stop is over the queue is woken again, and the card's own entry begins."""
    _settings(api, max_parallel_executions=1)
    first, card = make_task(api), make_task(api)
    assert _go(api, first, _flow(api, PLAIN)).status_code == 201
    pipeline = _flow(api, PLAIN)
    engine = _engine(api)
    real_enqueue, real_run_of = engine._enqueue, engine._run_of
    in_enqueue, enqueue_on, in_read, stop_on = (asyncio.Event() for _ in range(4))
    stopper: asyncio.Future[Any] | None = None

    async def held_enqueue(task_id: str, request: dict[str, Any]) -> Any:
        in_enqueue.set()
        await enqueue_on.wait()
        return await real_enqueue(task_id, request)

    async def held_run_of(session: Any, task_id: str) -> Any:
        if asyncio.current_task() is stopper and not in_read.is_set():
            in_read.set()  # the stop found no queued start and reads the run row
            await stop_on.wait()
        return await real_run_of(session, task_id)

    monkeypatch.setattr(engine, "_enqueue", held_enqueue)
    monkeypatch.setattr(engine, "_run_of", held_run_of)

    async def race() -> tuple[str, int, tuple[int, str], bool]:
        nonlocal stopper
        starting = asyncio.ensure_future(engine.start(card["id"], pipeline["id"]))
        await (
            in_enqueue.wait()
        )  # the start has passed its checks and writes the card into the queue
        stopper = asyncio.ensure_future(engine.stop(card["id"]))
        await in_read.wait()
        enqueue_on.set()
        queued = await starting
        first_job = engine._slots.jobs[first["id"]]
        gates.release(first)
        await asyncio.gather(first_job)  # a place is free
        held = await engine.wake()  # it stops at the card being stopped
        stop_on.set()
        try:
            await stopper
            stopped = (200, "")
        except ArtifactError as error:
            stopped = (error.status, error.message)
        await asyncio.gather(*list(engine._waker.wakes))
        return str(queued.status), held, stopped, card["id"] in engine._slots.jobs

    assert _race(api, race, enqueue_on, stop_on) == (
        "queued",
        0,
        (409, "The artifact is not being processed"),
        True,
    )
    assert _newest(api, card)["status"] == "running"


def _stop_held_at_its_read(
    engine: Any, monkeypatch: pytest.MonkeyPatch
) -> tuple[Any, asyncio.Event, asyncio.Event]:
    """Hold a stop at its read of the run row (after it took and cancelled the job). Returns a starter, the event that says it is held and
    the one that lets it go on; the starter begins the stop and returns its task."""
    real_run_of = engine._run_of
    in_read, stop_on = asyncio.Event(), asyncio.Event()
    stopper: list[asyncio.Future[Any]] = []

    async def held_run_of(session: Any, task_id: str) -> Any:
        if stopper and asyncio.current_task() is stopper[0] and not in_read.is_set():
            in_read.set()
            await stop_on.wait()
        return await real_run_of(session, task_id)

    monkeypatch.setattr(engine, "_run_of", held_run_of)

    def begin(task_id: str) -> asyncio.Future[Any]:
        stopper.append(asyncio.ensure_future(engine.stop(task_id)))
        return stopper[0]

    return begin, in_read, stop_on


def test_a_job_cancelled_right_after_it_stored_its_wait_is_not_begun_again_while_its_stop_reads_the_run(
    api: TestClient, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stop cancels the job just after it wrote its waiting entry, and the job's end wakes the queue: the wake-up does not begin the card
    being stopped, even with room in the quota, and the stop ends the run for good."""
    holder, runner, engine = _a_waiting_run(api)
    real_store = engine._store_waiting
    stored, store_on = asyncio.Event(), asyncio.Event()

    async def held_store(*args: Any, **kwargs: Any) -> None:
        await real_store(*args, **kwargs)
        stored.set()  # the waiting entry is committed, the job has not ended yet
        await store_on.wait()

    monkeypatch.setattr(engine, "_store_waiting", held_store)
    begin, in_read, stop_on = _stop_held_at_its_read(engine, monkeypatch)
    gates.release(runner)  # its plain action ends, its Heavy action must wait

    async def race() -> tuple[int, int, bool]:
        await stored.wait()
        job = engine._slots.jobs[runner["id"]]
        stopper = begin(runner["id"])
        await in_read.wait()  # the job was taken and cancelled; its end asked for a wake-up
        holder_job = engine._slots.jobs[holder["id"]]
        gates.release(holder)
        await asyncio.gather(holder_job)  # room in the quota
        began = await engine.wake()
        stop_on.set()
        code = 200
        try:
            await stopper
        except ArtifactError as error:
            code = error.status
        return code, began, job.cancelled()

    code, began, cancelled = _race(api, race, store_on, stop_on)
    assert (code, began, cancelled) == (200, 0, True)
    assert _settled(api, gates, runner) == ("stopped", "stopped")
    assert _newest(api, runner)["note"] == "Cancelled while waiting"
    assert gates.entered[runner["id"]] == 1  # nothing of it ran on
    _nothing_left(api, runner)


def test_a_parked_run_whose_job_the_stop_cancelled_is_not_let_go_while_its_stop_reads_the_run(
    api: TestClient, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run that waits inside a called pipeline keeps its job: the stop takes and cancels it, and a wake-up meanwhile does not let the parked
    entry go (it would find its job gone and end the run as lost); the stop ends the run as stopped while waiting."""
    _quota(api, 1.0)
    holder, runner = make_task(api), make_task(api)
    assert _go(api, holder, _flow(api, HEAVY)).status_code == 201
    assert _go(api, runner, _calling(api, HEAVY)).status_code == 201
    gates.release(runner)
    _until(api, runner, "waiting")
    engine = _engine(api)
    begin, in_read, stop_on = _stop_held_at_its_read(engine, monkeypatch)

    async def race() -> tuple[int, int]:
        stopper = begin(runner["id"])
        await in_read.wait()  # the parked job was taken and cancelled
        holder_job = engine._slots.jobs[holder["id"]]
        gates.release(holder)
        await asyncio.gather(holder_job)  # room in the quota
        began = await engine.wake()
        stop_on.set()
        code = 200
        try:
            await stopper
        except ArtifactError as error:
            code = error.status
        return code, began

    assert _race(api, race, stop_on) == (200, 0)
    ended = _newest(api, runner)
    assert (ended["status"], ended["note"]) == ("stopped", "Cancelled while waiting")
    assert run_of(api, runner)["status"] == "stopped"
    wait_until(lambda: len(engine._slots.parked), lambda n: n == 0)
    _nothing_left(api, runner)


def test_stopping_a_parked_run_does_not_free_its_place_while_its_cancelled_job_ends(
    api: TestClient, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stop takes the parked job out of the registry and cancels it; the entry of the park goes in the job's own finally. At that moment a
    wake-up asking for room must still find the limit of 1 reached by the holder's running job (an execution that starts there would run over)."""
    _quota(api, 1.0)
    holder, runner = make_task(api), make_task(api)
    assert _go(api, holder, _flow(api, HEAVY)).status_code == 201
    assert _go(api, runner, _calling(api, HEAVY)).status_code == 201
    gates.release(runner)
    _until(api, runner, "waiting")
    _settings(api, max_parallel_executions=1)  # the two jobs run: the holder's and the parked one
    engine = _engine(api)
    assert engine._admission.has_room() is False
    real_unpark = engine._admission.unpark
    seen: list[tuple[bool, bool]] = []

    def watching_unpark(execution_id: str) -> None:
        seen.append((runner["id"] in engine._slots.jobs, engine._admission.has_room()))
        real_unpark(execution_id)

    monkeypatch.setattr(engine._admission, "unpark", watching_unpark)
    assert _stop(api, runner).status_code == 200
    assert seen == [(False, False)]  # its job was taken, and the holder's job still fills the limit
    assert engine._admission.has_room() is False
    gates.release(holder)


def _stop_held_after_its_read(
    engine: Any, monkeypatch: pytest.MonkeyPatch
) -> tuple[Any, asyncio.Event, asyncio.Event]:
    """Hold a stop just after it read the run row (it has seen it running). Returns a starter of that stop, the event that says it is held
    and the one that lets it go on."""
    real_run_of = engine._run_of
    in_read, stop_on = asyncio.Event(), asyncio.Event()
    stopper: list[asyncio.Future[Any]] = []

    async def held_run_of(session: Any, task_id: str) -> Any:
        row = await real_run_of(session, task_id)
        if stopper and asyncio.current_task() is stopper[0] and not in_read.is_set():
            in_read.set()
            await stop_on.wait()
        return row

    monkeypatch.setattr(engine, "_run_of", held_run_of)

    def begin(task_id: str, note: str = runner_module.STOPPED_NOTE) -> asyncio.Future[Any]:
        stopper.append(asyncio.ensure_future(_answer(engine.stop(task_id, note=note))))
        return stopper[0]

    return begin, in_read, stop_on


async def _answer(call: Any) -> tuple[int, str]:
    """What a call of the engine answers: 200 and the status of the run, or the status and message of its refusal."""
    try:
        result = await call
    except ArtifactError as error:
        return error.status, error.message
    return 200, str(result.status)


def test_a_second_stop_of_a_card_being_stopped_is_refused_and_the_first_keeps_the_card_until_it_ends(
    api: TestClient, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two stops of one card: the second is refused at its entry and changes nothing; the first keeps the card marked until it ends, so a start
    meanwhile is refused and no new run is written over. After both, a start works and its run is untouched."""
    task, pipeline = make_task(api), _flow(api, PLAIN)
    assert _go(api, task, pipeline).status_code == 201
    engine = _engine(api)
    begin, in_read, first_on = _stop_held_after_its_read(engine, monkeypatch)

    async def execution_of() -> tuple[str, str]:
        async with engine._session() as session:
            row = await engine._run_of(session, task["id"])
            return str(row.status), str(row.execution_id)

    async def race() -> dict[str, Any]:
        _, before = await execution_of()
        first = begin(task["id"])
        await in_read.wait()  # the first stop has read the run as running
        second = await _answer(engine.stop(task["id"]))
        marked = engine._slots.being_stopped(task["id"])
        during = await _answer(engine.start(task["id"], pipeline["id"]))
        first_on.set()
        answered = await first
        status, execution = await execution_of()
        marked_after = engine._slots.being_stopped(task["id"])
        after = await _answer(engine.start(task["id"], pipeline["id"]))
        return {
            "second": second,
            "marked": marked,
            "during": during,
            "first": answered,
            "row after the first": (status, execution == before),
            "marked after": marked_after,
            "after": after,
        }

    assert _race(api, race, first_on) == {
        "second": (409, "The artifact is already being stopped"),
        "marked": True,
        "during": (409, "The artifact is already being processed"),
        "first": (200, "stopped"),
        "row after the first": ("stopped", True),
        "marked after": False,
        "after": (200, "running"),
    }
    assert _settled(api, gates, task) == (
        "done",
        "done",
    )  # the run started after both stops is untouched
    assert [e["status"] for e in _executions(api, task)] == ["done", "stopped"]


def test_the_emergency_stop_goes_on_past_a_card_a_user_is_stopping_and_does_not_count_it(
    api: TestClient, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    task, other = make_task(api), make_task(api)
    assert _go(api, task, _flow(api, PLAIN)).status_code == 201
    assert _go(api, other, _flow(api, PLAIN)).status_code == 201
    engine = _engine(api)
    begin, in_read, stop_on = _stop_held_after_its_read(engine, monkeypatch)

    async def race() -> tuple[int, tuple[int, str]]:
        users = begin(task["id"])
        await in_read.wait()  # the user's stop is on its way
        try:
            aborted = await engine.set_stop(True)
        finally:
            stop_on.set()
        answered = await users
        await engine.set_stop(False)
        return aborted, answered

    assert _race(api, race, stop_on) == (1, (200, "stopped"))  # only the other card is counted
    ended, aborted = _newest(api, task), _newest(api, other)
    assert (ended["status"], ended["note"]) == ("stopped", "stopped")  # ended by the user's stop
    assert (aborted["status"], aborted["note"]) == ("stopped", "EMERGENCY STOP")
    wait_until(lambda: len(engine._slots.jobs), lambda n: n == 0)


def test_a_waiting_run_that_is_lost_when_it_is_its_turn_applies_its_end_action_once(
    api: TestClient, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A waiting run whose run row no longer runs when it is its turn is ended as failed ("lost"): like any failed run it applies the end
    action it asked for, once, and leaves no entry behind."""
    holder, runner, engine = _a_waiting_run(api)
    _until_it_waits(api, gates, runner)
    applied: list[tuple[str, str]] = []

    async def recorded(task_id: str, action: str, actor: Any) -> None:
        applied.append((task_id, action))

    monkeypatch.setattr(engine, "on_run_end", recorded)
    engine.defer_to_end(runner["id"], _newest(api, runner)["id"], "archive")
    settings = api.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        db.execute("UPDATE pipeline_runs SET status = 'stopped' WHERE task_id = ?", (runner["id"],))
    gates.release(holder)  # the quota gets room: the wake-up finds the run lost
    failed = _until(api, runner, "failed")
    wait_until(lambda: len(engine._waker.wakes), lambda left: left == 0)
    assert failed["note"] == "The run was lost while it waited"
    assert (applied, engine.deferred(runner["id"])) == ([(runner["id"], "archive")], None)
    _nothing_left(api, runner)


def test_a_stop_of_a_card_that_neither_starts_nor_runs_nor_waits_is_refused_as_before(
    api: TestClient, gates: Gates
) -> None:
    never, finished = make_task(api), make_task(api)
    assert _go(api, finished, _flow(api, PLAIN)).status_code == 201
    gates.release(finished)
    done = _until(api, finished, "done")
    engine = _engine(api)
    wait_until(lambda: finished["id"] in engine._slots.jobs, lambda held: not held)
    for task in (never, finished):
        refused = _stop(api, task)
        assert (refused.status_code, refused.json()["detail"]) == (
            409,
            "The artifact is not being processed",
        )
    assert _executions(api, never) == []
    assert [(e["id"], e["status"]) for e in _executions(api, finished)] == [(done["id"], "done")]
    assert run_of(api, finished)["status"] == "done"


# ── restart ───────────────────────────────────────────────────────────


def test_a_waiting_run_survives_a_restart_and_goes_on_as_the_same_execution(
    migrated_settings: Settings, gates: Gates
) -> None:
    settings = migrated_settings.model_copy(update=SECURE)
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        _quota(client, 1.0)
        holder, runner = make_task(client, "Holder"), make_task(client, "Runner")
        assert _go(client, holder, _flow(client, HEAVY)).status_code == 201
        assert _go(client, runner, _flow(client, PLAIN, HEAVY)).status_code == 201
        gates.release(runner, 2)
        waiting = _until(client, runner, "waiting")
        queued = make_task(client, "Queued")
        assert _go(client, queued, _flow(client, HEAVY)).status_code == 202
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        # recover() ends what ran (the holder) and leaves what waited; the first check after the start lets the waiting run go on
        assert _newest(client, holder)["note"] == "Interrupted by restart"
        done = _until(client, runner, "done", timeout=15)
        assert done["id"] == waiting["id"] and done["number"] == waiting["number"]
        assert len(_executions(client, runner)) == 1
        _until(client, queued, "running")  # and the queued start after it


# ── what is never checked ─────────────────────────────────────────────


def test_an_action_without_an_agent_runs_without_any_check_even_when_the_quota_is_full(
    api: TestClient, gates: Gates
) -> None:
    _quota(api, 0.5, claude=1.0)  # no single agent fits at all
    task = make_task(api)
    assert _go(api, task, _flow(api, PLAIN, PLAIN)).status_code == 201
    gates.release(task, 2)
    _until(api, task, "done")
    assert _used(api) == "0"


def test_a_run_that_moves_on_to_an_action_without_agent_does_not_wait_behind_a_waiting_one(
    api: TestClient, gates: Gates
) -> None:
    _quota(api, 1.0)
    holder, waiter, mover = make_task(api), make_task(api), make_task(api)
    assert _go(api, holder, _flow(api, HEAVY)).status_code == 201
    assert _go(api, waiter, _flow(api, PLAIN, HEAVY)).status_code == 201
    assert _go(api, mover, _flow(api, PLAIN, PLAIN)).status_code == 201
    gates.release(waiter)
    _until(api, waiter, "waiting")
    gates.release(mover, 2)  # its next action has no agent: weight 0, no check
    _until(api, mover, "done")


def test_a_dry_run_neither_waits_nor_counts_for_the_quota(api: TestClient, gates: Gates) -> None:
    _quota(api, 1.0)
    holder, dry = make_task(api), make_task(api)
    assert _go(api, holder, _flow(api, HEAVY)).status_code == 201
    started = _go(api, dry, _flow(api, HEAVY, HEAVY), dry_run=True)
    assert started.status_code == 201 and started.json()["status"] != "queued"
    done = _until(api, dry, "done")
    assert done["dry_run"] is True
    assert _used(api) == "0.75"  # only what the holder holds


def test_without_a_quota_nothing_waits_as_before_step_b(api: TestClient, gates: Gates) -> None:
    _quota(api, None)
    tasks = [make_task(api) for _ in range(4)]
    for task in tasks:
        assert _go(api, task, _flow(api, HEAVY, HEAVY)).status_code == 201
    assert {_newest(api, t)["status"] for t in tasks} == {"running"}
    assert _used(api) == "0"  # nothing is counted while the quota is off
    for task in tasks:
        gates.release(task, 2)
    for task in tasks:
        _until(api, task, "done")


# ── a weight of 0 takes no place (card #435) ──────────────────────────


def test_a_kind_of_weight_zero_is_never_held_back_by_a_full_quota(
    api: TestClient, gates: Gates
) -> None:
    """The internal runner with weight 0: the quota is full (one Claude, 0.75 of 0.75), a light start runs at once (not queued), holds nothing
    and does not change what is in use; a start that does take a place waits as before."""
    _quota(api, 0.75, claude=0.75, internal=0)
    holder, heavy = make_task(api), make_task(api)
    assert _go(api, holder, _flow(api, HEAVY)).status_code == 201
    lights = [make_task(api) for _ in range(5)]
    for task in lights:
        started = _go(api, task, _flow(api, LIGHT))
        assert started.status_code == 201 and started.json()["status"] != "queued"
    assert _used(api) == "0.75"  # the five light agents count for nothing
    queued = _go(api, heavy, _flow(api, HEAVY))
    assert queued.status_code == 202 and queued.json()["status"] == "queued"
    gates.release(holder)
    _until(api, holder, "done")
    _until(api, heavy, "running")
    for task in lights:
        gates.release(task)
        _until(api, task, "done")


def test_a_run_that_moves_on_to_a_kind_of_weight_zero_does_not_wait_behind_a_waiting_one(
    api: TestClient, gates: Gates
) -> None:
    _quota(api, 1.0, claude=1.0, internal=0)
    holder, waiter, mover = make_task(api), make_task(api), make_task(api)
    assert _go(api, holder, _flow(api, HEAVY)).status_code == 201
    assert _go(api, waiter, _flow(api, PLAIN, HEAVY)).status_code == 201
    assert _go(api, mover, _flow(api, PLAIN, LIGHT)).status_code == 201
    gates.release(waiter)
    _until(api, waiter, "waiting")
    gates.release(mover)  # its next action is a light agent: weight 0, no check, no wait
    _until(api, mover, "running")
    assert _used(api) == "1"


def test_when_all_weights_are_zero_nothing_waits_and_nothing_is_counted(
    api: TestClient, gates: Gates
) -> None:
    _quota(api, 0.1, claude=0, opencode=0, internal=0)
    tasks = [make_task(api) for _ in range(3)]
    for task, name in zip(tasks, (HEAVY, MID, LIGHT), strict=True):
        started = _go(api, task, _flow(api, name))
        assert started.status_code == 201 and started.json()["status"] != "queued"
    assert _used(api) == "0"


def test_a_single_weight_above_the_quota_still_waits_when_another_weight_is_zero(
    api: TestClient, gates: Gates
) -> None:
    _quota(api, 0.5, claude=0.75, internal=0)
    heavy, light = make_task(api), make_task(api)
    assert _go(api, light, _flow(api, LIGHT)).status_code == 201  # weight 0 goes on
    queued = _go(api, heavy, _flow(api, HEAVY))
    assert queued.status_code == 202 and queued.json()["status"] == "queued"
    _stays(
        api, heavy, "queued", 0.3
    )  # more than the whole quota: it waits for a change of the quota or the weight
    assert _used(api) == "0"


# ── inside a called pipeline ──────────────────────────────────────────


def _calling(client: TestClient, *inner: str) -> dict[str, Any]:
    """A pipeline whose one stage runs a plain action and then calls a pipeline whose stages run the ``inner`` actions."""
    outer, called = _flow(client, PLAIN), _flow(client, *inner)
    graph = client.get(graph_url(outer)).json()
    complete = next(n for n in graph["nodes"] if n["kind"] == "complete")
    block = node(client, outer, "pipeline")
    connect(client, outer, outer["stages"][-1][0], "end", block, "in")
    connect(client, outer, block, "out", complete, "in")
    response = client.patch(
        f"{graph_url(outer)}/nodes/{block['id']}", json={"definition_id": called["id"]}
    )
    assert response.status_code == 200, response.text
    return outer


def test_a_run_inside_a_called_pipeline_waits_with_its_job_parked_and_goes_on_as_the_same_execution(
    api: TestClient, gates: Gates
) -> None:
    """A run cannot be started again in the middle of a called pipeline: its job stays and waits; it still holds no place of the limits."""
    _quota(api, 1.0)
    holder, runner = make_task(api), make_task(api)
    assert _go(api, holder, _flow(api, HEAVY)).status_code == 201
    assert _go(api, runner, _calling(api, HEAVY)).status_code == 201
    gates.release(runner)
    waiting = _until(api, runner, "waiting")
    assert waiting["note"] == "Waiting: position 1 · weight 0.75 of quota 1 (in use 0.75)"
    engine = _engine(api)
    assert (
        runner["id"] in engine._slots.jobs and len(engine._slots.parked) == 1
    )  # the job is alive ...
    assert (
        engine._admission.has_room() is True
        and len(engine._slots.jobs) - len(engine._slots.parked) == 1
    )  # ... and counts for no place
    assert run_of(api, runner)["status"] == "waiting"
    _stays(api, runner, "waiting", 0.3)
    gates.release(holder)
    resumed = _until(api, runner, "running")
    assert resumed["id"] == waiting["id"]
    gates.release(runner)
    assert _until(api, runner, "done")["id"] == waiting["id"]
    assert _queue_tasks(api) == [] and _used(api) == "0" and not engine._slots.parked


def test_a_waiting_run_gets_its_job_although_the_news_of_its_resume_could_not_be_published(
    api: TestClient, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run is ``running`` in the database from the commit of its resume: it has its job whatever the news of it does, else the card would
    stay in processing with nothing that works on it."""
    holder, runner, engine = _a_waiting_run(api)
    _until_it_waits(api, gates, runner)
    failed: list[str] = []
    real_resume, real_publish = engine._resume, engine.history.publish
    inside = [False]

    async def resume(entry: Any) -> None:
        inside[0] = True
        try:
            await real_resume(entry)
        finally:
            inside[0] = False

    def publish(changes: Any) -> None:
        if inside[0] and not failed:
            failed.append(runner["id"])
            raise RuntimeError("the news could not be sent")
        real_publish(changes)

    monkeypatch.setattr(engine, "_resume", resume)
    monkeypatch.setattr(engine.history, "publish", publish)
    gates.release(holder)
    wait_until(lambda: failed, lambda found: bool(found))
    wait_until(lambda: runner["id"] in engine._slots.jobs, lambda held: bool(held))
    gates.release(runner)
    assert _until(api, runner, "done")["status"] == "done"
    _nothing_left(api, runner)


def test_a_parked_run_goes_on_although_the_news_of_its_release_could_not_be_published(
    api: TestClient, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The release of a parked run is committed before the news of it goes out: a failure of the news must not leave its job waiting for
    a release that the database already holds."""
    _quota(api, 1.0)
    holder, runner = make_task(api), make_task(api)
    assert _go(api, holder, _flow(api, HEAVY)).status_code == 201
    assert _go(api, runner, _calling(api, HEAVY)).status_code == 201
    gates.release(runner)
    _until(api, runner, "waiting")
    engine = _engine(api)
    failed: list[str] = []
    real_unpark, real_publish = engine._unpark, engine._publish
    inside = [False]

    async def unpark(entry: Any) -> None:
        inside[0] = True
        try:
            await real_unpark(entry)
        finally:
            inside[0] = False

    async def publish(task_id: str) -> None:
        if inside[0] and not failed:
            failed.append(task_id)
            raise RuntimeError("the news could not be sent")
        await real_publish(task_id)

    monkeypatch.setattr(engine, "_unpark", unpark)
    monkeypatch.setattr(engine, "_publish", publish)
    gates.release(holder)
    wait_until(lambda: failed, lambda found: bool(found))
    gates.release(runner)
    assert _until(api, runner, "done")["status"] == "done"
    wait_until(lambda: len(engine._slots.parked), lambda n: n == 0)
    _nothing_left(api, runner)


def test_stopping_a_run_that_waits_inside_a_called_pipeline_ends_it(
    api: TestClient, gates: Gates
) -> None:
    _quota(api, 1.0)
    holder, runner = make_task(api), make_task(api)
    assert _go(api, holder, _flow(api, HEAVY)).status_code == 201
    assert _go(api, runner, _calling(api, HEAVY)).status_code == 201
    gates.release(runner)
    _until(api, runner, "waiting")
    assert _stop(api, runner).status_code == 200
    ended = _newest(api, runner)
    assert (ended["status"], ended["note"]) == ("stopped", "Cancelled while waiting")
    engine = _engine(api)
    wait_until(lambda: len(engine._slots.parked), lambda n: n == 0)
    assert _queue_tasks(api) == [] and runner["id"] not in engine._queue_mirror.waiting


def test_a_run_that_waited_inside_a_called_pipeline_is_interrupted_by_a_restart(
    migrated_settings: Settings, gates: Gates
) -> None:
    settings = migrated_settings.model_copy(update=SECURE)
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        _quota(client, 1.0)
        holder, runner = make_task(client), make_task(client)
        assert _go(client, holder, _flow(client, HEAVY)).status_code == 201
        assert _go(client, runner, _calling(client, HEAVY)).status_code == 201
        gates.release(runner)
        _until(client, runner, "waiting")
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        ended = _newest(client, runner)
        assert (ended["status"], ended["note"]) == ("stopped", "Interrupted by restart")
        assert ended["end_cause"] == "restart"
        assert _queue_tasks(client) == []


# ── loops and the way out of an error go through the check again ─────


def test_a_loop_back_to_an_action_goes_through_the_check_every_round(
    api: TestClient, gates: Gates
) -> None:
    """On Error back into the same Heavy action: round 2 meets a run that already waits and waits behind it (first in first out)."""
    assert api.put("/api/settings/run-limits", json={"max_steps": 50}).status_code == 200
    _quota(api, 1.0, claude=0.5)
    holder, waiter, looper = make_task(api), make_task(api), make_task(api)
    assert _go(api, holder, _flow(api, HEAVY)).status_code == 201  # 0.5
    assert _go(api, waiter, _flow(api, PLAIN, HEAVY)).status_code == 201
    pipeline = build_pipeline(api, stages=1)
    action = pipeline["stages"][0][1]
    definition = build_definition(api, HEAVY, seconds=1, output="fail", fail_enabled=True)
    link(api, pipeline, action, definition)
    connect(api, pipeline, action, "error", action, "in")
    assert _go(api, looper, pipeline).status_code == 201  # 1.0 in all
    gates.release(waiter)
    _until(api, waiter, "waiting")  # 1.0 + 0.5 > 1
    gates.release(looper)  # round 1 ends in an error and goes back to the same action
    _until(api, waiter, "running")  # the place of round 1 goes to the one that waited first
    _stays(
        api, looper, "waiting", 0.4
    )  # round 2 asked again, found a run waiting before it, and waits behind it
    assert gates.entered[looper["id"]] == 1
    gates.release(holder)
    _until(api, looper, "running")
    wait_until(lambda: gates.entered[looper["id"]], lambda n: n == 2)


# ── the queue shows what waits ───────────────────────────────────────


def test_a_waiting_run_is_in_the_queue_with_its_note_and_a_running_one_is_not(
    api: TestClient, gates: Gates
) -> None:
    _quota(api, 1.0)
    holder, runner = make_task(api), make_task(api)
    assert _go(api, holder, _flow(api, HEAVY)).status_code == 201
    assert _go(api, runner, _flow(api, PLAIN, HEAVY)).status_code == 201
    assert _queue_tasks(api) == []
    gates.release(runner)
    _until(api, runner, "waiting")
    assert _queue_tasks(api) == [runner["id"]]
    listed = api.get("/api/executions", params={"status": "waiting"}).json()["items"]
    assert [e["task_id"] for e in listed] == [runner["id"]]


# ── an agent that really is one: the kind comes from the frozen agent ──


def test_the_kind_of_a_real_agent_node_is_read_from_the_frozen_snapshot(api: TestClient) -> None:
    """Without the stand-in for the kind: an action that holds an internal agent node takes the internal weight."""
    with fake_llm() as llm:
        make_provider(api, llm)
        agent = make_agent(api)
        action = post(api, "/api/actions", name="Ask")
        trigger, output = kind_of(api, action, "trigger"), kind_of(api, action, "output")
        for edge in api.get(graph_url(action)).json()["edges"]:
            api.delete(f"{graph_url(action)}/edges/{edge['id']}")
        config = {"agent_id": agent["id"], "inputs": "ticket = T-1"}
        ask = node(api, action, "agent", name="Ask", config=config)
        connect(api, action, trigger, "out", ask, "in")
        connect(api, action, ask, "pass", output, "pass")
        pipeline = build_pipeline(api, stages=1)
        link(api, pipeline, pipeline["stages"][0][1], action)
        _quota(api, 0.5, internal=0.75)  # one internal agent is more than the whole quota
        task = make_task(api)
        queued = _go(api, task, pipeline)
        assert queued.status_code == 202, queued.text
        note = wait_until(lambda: _newest(api, task)["note"], lambda n: "weight" in n)
        assert "weight 0.75 of quota 0.5" in note
        _quota(api, 1.0, internal=0.75)
        llm.script = [(200, completion("ok"))]
        _until(api, task, "done", timeout=30)


# ── migration 0100 ───────────────────────────────────────────────────


def test_migration_0100_goes_down_ending_the_waiting_with_the_views_installed(
    at_revision: Callable[[str], Path],
) -> None:
    from openartifact.engine import guard_views

    path = at_revision("0099")
    with sqlite3.connect(path) as conn:
        conn.execute(
            "INSERT INTO tasks (id, title, status, position, number) VALUES ('t1', 'T', 'done', 1, 1)"
        )
    guard_views.install(
        path
    )  # the views stand on executions: a migration that touches it drops them first
    command.upgrade(alembic_config(), "0100")
    with sqlite3.connect(path) as conn:
        conn.execute(
            "INSERT INTO executions (id, task_id, number, pipeline_name, status, note, started_by, step_count, created_at, started_at) "
            "VALUES ('e1', 't1', 1, 'P', 'waiting', 'Waiting: position 1', 'user', 0, '2026-12-02 10:00:00', '2026-12-02 10:00:00')"
        )
        conn.execute(
            "INSERT INTO execution_queue (execution_id, task_id, request, queued_at) VALUES ('e1', 't1', '{}', '2026-12-02 10:00:00')"
        )
        conn.execute(
            "INSERT INTO pipeline_runs (id, task_id, pipeline_id, status, started_by, snapshot, execution_id, created_at, updated_at) "
            "VALUES ('r1', 't1', 'p', 'running', 'user', '{}', 'e1', '2026-12-02 10:00:00', '2026-12-02 10:00:00')"
        )
    command.downgrade(alembic_config(), "0099")
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT status, note FROM executions").fetchall() == [
            ("stopped", "Cancelled while waiting")
        ]
        assert conn.execute("SELECT status FROM pipeline_runs").fetchall() == [("stopped",)]
        assert conn.execute("SELECT count(*) FROM execution_queue").fetchone() == (0,)
    command.upgrade(alembic_config(), "0100")


# ── a wake-up that is cancelled ──────────────────────────────────────


def test_a_wake_up_that_is_cancelled_while_a_waiting_run_goes_on_gives_its_place_back(
    api: TestClient, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wake-up has taken the place for the next action of the waiting run and is held where the run goes on; the shutdown cancels it: the
    place does not stay held in memory for a run that did not go on."""
    holder, runner, engine = _a_waiting_run(api)
    _until_it_waits(api, gates, runner)
    real_resume = engine._resume
    in_resume, go_on = threading.Event(), asyncio.Event()

    async def held_resume(entry: Any) -> None:
        if entry.task_id == runner["id"]:
            in_resume.set()
            await go_on.wait()
        await real_resume(entry)

    monkeypatch.setattr(engine, "_resume", held_resume)
    # the quota gets room: the wake-up takes the place and is held in the resume
    gates.release(holder)
    wait_until(lambda: in_resume.is_set(), lambda held: held, timeout=10)
    assert engine._quota_gate.has(runner["id"])

    async def close() -> bool:
        try:
            await engine._waker.close()  # cancels the wake-up that is on its way
        finally:
            go_on.set()
        return bool(engine._quota_gate.has(runner["id"]))

    assert api.portal is not None
    assert api.portal.call(close) is False


def test_a_wake_up_that_is_cancelled_after_the_waiting_run_became_running_leaves_it_with_its_job(
    api: TestClient, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The resume has committed (the run is ``running``) and is held where it reads the answer; the shutdown cancels the wake-up there. A run that
    is ``running`` has a job: it goes on, and it keeps the place it took."""
    holder, runner, engine = _a_waiting_run(api)
    _until_it_waits(api, gates, runner)
    real_read = engine.read
    in_read, go_on = threading.Event(), asyncio.Event()

    async def held_read(session: Any, run: Any) -> Any:
        if run.task_id == runner["id"] and asyncio.current_task() in engine._waker.wakes:
            in_read.set()
            await go_on.wait()
        return await real_read(session, run)

    monkeypatch.setattr(engine, "read", held_read)
    gates.release(
        holder
    )  # the quota has room: the wake-up resumes the run and is held in the read after its commit
    assert in_read.wait(10)

    async def close() -> tuple[bool, bool]:
        try:
            await engine._waker.close()  # cancels the wake-up that is on its way
        finally:
            go_on.set()
        return engine._slots.has_job(runner["id"]), engine._quota_gate.has(runner["id"])

    assert api.portal is not None
    has_job, has_place = api.portal.call(close)
    assert _newest(api, runner)["status"] == "running"
    assert has_job is True
    assert has_place is True  # the run goes on with its place
    gates.release(runner)
    _until(api, runner, "done")


# ── a run that waits for the quota stays open until it really ends ───


def _recorded(engine: Any, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    applied: list[tuple[str, str]] = []

    async def recorded(task_id: str, action: str, actor: Any) -> None:
        applied.append((task_id, action))

    monkeypatch.setattr(engine, "on_run_end", recorded)
    return applied


def test_a_run_that_waits_for_the_quota_keeps_its_entry_and_its_open_state_until_it_really_ends(
    api: TestClient, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    holder, runner, engine = _a_waiting_run(api)
    applied = _recorded(engine, monkeypatch)
    _until_it_waits(api, gates, runner)
    execution_id = _newest(api, runner)["id"]
    assert engine._ends.is_open(execution_id) is True  # its job ended, the run did not
    assert (
        engine.defer_to_end(runner["id"], execution_id, "archive") is True
    )  # asked while it waits
    assert (engine.deferred(runner["id"]), applied) == ("archive", [])
    gates.release(holder)
    gates.release(runner)  # the quota has room: the same execution goes on and ends
    _until(api, runner, "done")
    # the job leaves the registry when the end is saved, and the end action follows in its last steps: wait for the action itself
    wait_until(lambda: list(applied), lambda got: bool(got), timeout=10)
    assert applied == [(runner["id"], "archive")]
    assert (engine.deferred(runner["id"]), engine._ends.is_open(execution_id)) == (None, False)


def test_a_run_that_goes_on_after_its_wait_opens_its_execution_again(
    api: TestClient, gates: Gates
) -> None:
    """After a restart the set of open executions is empty (it is not stored) and the run that waited goes on with a new job: the job that
    begins opens its execution. The set is emptied here the way a restart does."""
    holder, runner, engine = _a_waiting_run(api)
    _until_it_waits(api, gates, runner)
    execution_id = _newest(api, runner)["id"]
    assert engine._ends.close(execution_id) is True
    assert (
        engine._ends.defer(runner["id"], execution_id, "archive") is False
    )  # nobody holds it open
    engine._ends.forget(runner["id"], execution_id)
    gates.release(holder)  # the quota has room; the runner's action waits for its permit
    _until(api, runner, "running")
    assert engine._ends.is_open(execution_id) is True
    gates.release(runner)
    _until(api, runner, "done")
    wait_until(lambda: runner["id"] in engine._slots.jobs, lambda held: not held)
    # the job leaves the registry when the end is saved; the execution is closed in the last steps of the run, after that
    wait_until(lambda: engine._ends.is_open(execution_id), lambda is_open: not is_open)
    assert engine._ends.is_open(execution_id) is False


def test_the_stop_of_a_waiting_run_applies_its_end_action_once_and_closes_its_execution(
    api: TestClient, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    _holder, runner, engine = _a_waiting_run(api)
    applied = _recorded(engine, monkeypatch)
    _until_it_waits(api, gates, runner)
    execution_id = _newest(api, runner)["id"]
    assert engine.defer_to_end(runner["id"], execution_id, "archive") is True
    assert _stop(api, runner).status_code == 200
    assert applied == [(runner["id"], "archive")]
    assert (engine.deferred(runner["id"]), engine._ends.is_open(execution_id)) == (None, False)
    assert engine.defer_to_end(runner["id"], execution_id, "archive") is False  # it has ended
    _nothing_left(api, runner)


def test_a_waiting_run_that_is_lost_closes_its_execution_when_it_applies_its_end_action(
    api: TestClient, gates: Gates, monkeypatch: pytest.MonkeyPatch
) -> None:
    holder, runner, engine = _a_waiting_run(api)
    applied = _recorded(engine, monkeypatch)
    _until_it_waits(api, gates, runner)
    execution_id = _newest(api, runner)["id"]
    assert engine.defer_to_end(runner["id"], execution_id, "archive") is True
    settings = api.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        db.execute("UPDATE pipeline_runs SET status = 'stopped' WHERE task_id = ?", (runner["id"],))
    gates.release(holder)  # the wake-up finds the run lost
    _until(api, runner, "failed")
    wait_until(lambda: len(engine._waker.wakes), lambda left: left == 0)
    assert applied == [(runner["id"], "archive")]
    assert engine._ends.is_open(execution_id) is False


def test_a_queued_start_that_is_cancelled_was_never_open(api: TestClient, gates: Gates) -> None:
    """A start that waits in the queue has no job yet, so its execution is not open; cancelling it leaves nothing open either."""
    holder, runner, engine = _a_waiting_run(api)
    _until_it_waits(api, gates, runner)
    queued = make_task(api)
    assert _go(api, queued, _flow(api, HEAVY)).status_code == 202  # behind the run that waits
    execution_id = _newest(api, queued)["id"]
    assert engine._ends.is_open(execution_id) is False
    assert _stop(api, queued).json()["note"] == "Cancelled while queued"
    assert engine._ends.is_open(execution_id) is False
    assert engine.defer_to_end(queued["id"], execution_id, "archive") is False
    engine._ends.forget(queued["id"], execution_id)
    assert engine._ends.is_open(_newest(api, holder)["id"]) is True  # the run that works is open
    assert engine._ends.is_open(_newest(api, runner)["id"]) is True  # and so is the one that waits
