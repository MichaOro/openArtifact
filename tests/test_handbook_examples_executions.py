"""The chapter 17 of the handbook, ``docs/handbook/executions*.md``: the front matter of its pages follows the contract, the labels, messages, limits and
rules they quote are the ones the application has, and what they say the list, the states, stop, rerun, delete, the queue and the retention do is what the
application does when it is driven through its interfaces. The chapter has no runnable example of a node: it describes the pages around the execution, so
its facts are proven against the code, the templates, the translations and real runs."""
# ruff: noqa: RUF001  (the interface texts quoted here have curly quotes)

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from openartifact.api.contract import (
    ARTIFACT_EXECUTIONS_DEFAULT_LIMIT,
    ARTIFACT_EXECUTIONS_MAX_LIMIT,
)
from openartifact.config import Settings
from openartifact.engine import (
    context,
    history_query,
    queue,
    retention,
    runner,
    stop_switch,
    storage,
)
from openartifact.engine.limits import RunLimits
from openartifact.models import RunStatus
from openartifact.models.enums import UNFINISHED
from openartifact.ui.regions import executions as regions
from tests.handbook_examples import Example, check_page
from tests.handbook_pipeline_example import build_action
from tests.helpers import (
    build_definition,
    build_pipeline,
    link,
    make_task,
    slow_pipeline,
    wait_for_run,
)

ROOT = Path(__file__).parent.parent
HANDBOOK = ROOT / "docs" / "handbook"
JS = ROOT / "openartifact" / "static" / "js"
EN: dict[str, str] = {}


def _flat(tree: dict[str, Any], prefix: str = "") -> None:
    for key, value in tree.items():
        if isinstance(value, dict):
            _flat(value, f"{prefix}{key}.")
        else:
            EN[f"{prefix}{key}"] = value


_flat(json.loads((ROOT / "openartifact" / "i18n" / "locales" / "en.json").read_text("utf-8")))

#: The pages of the chapter: ``id -> order``.
PAGES: dict[str, int] = {
    "executions": 1700,
    "executions-list": 1710,
    "executions-states": 1720,
    "executions-detail": 1730,
    "executions-control": 1740,
    "executions-queue": 1750,
    "executions-retention": 1760,
    "executions-monitoring": 1770,
    "executions-mistakes": 1780,
}
TEXT = {name: (HANDBOOK / f"{name}.md").read_text(encoding="utf-8") for name in PAGES}
SET: tuple[str, dict[str, Any]] = ("set", {})


def _plain(text: str) -> str:
    """A page without the marks of the markdown that the interface does not show (bold, code ticks)."""
    return text.replace("**", "").replace("`", "")


def _says(page: str, *quoted: str) -> None:
    for text in quoted:
        assert _plain(text) in _plain(TEXT[page]), f"{page} does not say: {text}"


def _label(key: str, **values: Any) -> str:
    return EN[key].format(**values)


def _js(path: str, name: str) -> int:
    """The number a script gives to the constant ``name``."""
    found = re.search(rf"const {name} = (\d+)", (JS / path).read_text("utf-8"))
    assert found, f"{path} has no constant {name}"
    return int(found.group(1))


# ── the pages ────────────────────────────────────────────────────────


@pytest.mark.parametrize("page", sorted(PAGES))
def test_the_front_matter_of_every_page_follows_the_contract(page: str) -> None:
    meta = check_page(HANDBOOK / f"{page}.md")
    assert (meta["id"], meta["order"], meta["since"]) == (page, PAGES[page], "0.1.0")


def test_the_chapter_page_lists_every_page_and_the_index_lists_the_chapter() -> None:
    for page in PAGES:
        if page != "executions":
            assert f"]({page}.md)" in TEXT["executions"], page
    index = (HANDBOOK / "index.md").read_text(encoding="utf-8")
    assert "## 17 Executions and monitoring" in index
    for page in PAGES:
        assert f"]({page}.md)" in index, page
    assert "[Executions and monitoring](executions.md)" in (HANDBOOK / "task-index.md").read_text(
        "utf-8"
    )


def test_the_words_and_numbers_of_a_card_number_are_never_written_as_a_hash_and_digits() -> None:
    for page, text in TEXT.items():
        assert not re.search(r"#\d", text), page


# ── the list: counters, columns, filters, paging ─────────────────────


def test_the_columns_filters_and_counters_are_the_ones_of_the_page() -> None:
    assert [key for key, _ in regions.COLUMNS] == [
        "select",
        "status",
        "artifact",
        "number",
        "pipeline",
        "time",
        "duration",
        "origin",
        "steps",
        "note",
        "actions",
    ]
    for key in ("common.status", "executions.artifact", "execution_flow.execution"):
        _says("executions-list", f"**{EN[key]}**")
    for key in (
        "executions.started",
        "executions.duration",
        "executions.started_by",
        "common.steps",
        "executions.note",
        "common.pipeline",
    ):
        _says("executions-list", f"**{EN[key]}**")
    assert [key for key, *_ in regions.FILTERS] == [
        "search",
        "pipeline",
        "status",
        "started_by",
        "kind",
        "ended",
        "started",
    ]
    for key in (
        "executions.running_now",
        "executions.failed_in_the_last_24_h",
        "executions.done_in_the_last_24_h",
        "executions.total",
        "executions.search",
        "executions.kind",
        "executions.ended",
        "executions.ended_by_the_system",
        "executions.not_acknowledged",
        "executions.load_more",
        "executions.reset_filters",
        "executions.last_hour",
        "executions.24_hours",
        "executions.7_days",
        "executions.real_runs",
        "executions.dry_runs",
        "executions.observed",
        "executions.any_kind",
        "executions.deleted",
    ):
        _says("executions-list", EN[key].replace("(", "").replace(")", ""))
    _says(
        "executions-list",
        EN["executions.artifact_title_number_note"],
        EN["executions.name_or_part_of_it"],
        EN["executions.no_execution_matches_these_filters"],
        EN["executions.no_executions_yet"],
        EN["executions.start_processing_an_artifact_on_the"],
        _label("executions.page.load_more_rows_total_shown", rows=50, total=120),
        EN["executions.table.running_execution_cannot_be_deleted"],
        _label("components.bulk_bar.select_all", what="N executions"),
    )
    for chip in ("queued", "waiting", "running", "done", "failed", "stopped"):
        assert re.search(rf'"{chip}"', (JS / "executions" / "filters.js").read_text("utf-8"))
    assert [s.value for s in RunStatus] == [
        "queued",
        "waiting",
        "running",
        "stopped",
        "done",
        "failed",
    ]
    assert (history_query.DEFAULT_LIMIT, history_query.MAX_LIMIT) == (50, 200)


def _failing_pipeline(client: TestClient, name: str = "Compose") -> dict[str, Any]:
    """A pipeline whose one action fails: an Edit Fields node reads a variable nobody set."""
    shown = Example("flow", ROOT, "Trigger.out -> Fill.in\nFill.pass -> Output.pass", 1)
    shown._settings["Fill.fields"] = "msg = Hello ${var.whom}"
    action = build_action(client, shown, {"Fill": SET}, name)
    pipeline = build_pipeline(client, stages=1, name=f"{name} flow")
    link(client, pipeline, pipeline["stages"][0][1], action)
    return pipeline


def _numbered(number: int) -> Callable[[dict[str, Any]], bool]:
    return lambda run: bool(run["execution_number"] == number)


def _start(client: TestClient, task: dict[str, Any], pipeline: dict[str, Any]) -> Any:
    return client.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]})


def test_the_list_counts_filters_searches_and_pages_as_the_page_says(client: TestClient) -> None:
    passing = build_pipeline(client, stages=1, name="Pass flow")
    link(client, passing, passing["stages"][0][1], build_definition(client, "Pass"))
    failing = _failing_pipeline(client)
    slow = slow_pipeline(client, 30)
    alpha, beta = make_task(client, "Alpha"), make_task(client, "Beta")
    gamma, delta = make_task(client, "Gamma"), make_task(client, "Delta")
    assert _start(client, alpha, passing).status_code == 201
    wait_for_run(client, alpha, "done")
    assert _start(client, beta, failing).status_code == 201
    wait_for_run(client, beta, "failed")
    put = client.put("/api/settings/personal", json={"max_parallel_executions": 1})
    assert put.status_code == 200, put.text
    assert _start(client, gamma, slow).status_code == 201
    queued = _start(client, delta, slow)
    assert queued.status_code == 202
    assert (queued.json()["status"], queued.json()["queue_position"]) == ("queued", 1)

    everything = client.get("/api/executions").json()
    # the counters: running counts running only, total counts the queued one too
    assert everything["summary"] == {"running": 1, "failed_24h": 1, "done_24h": 1, "total": 4}
    # newest first
    assert [i["task"]["title"] for i in everything["items"]] == ["Delta", "Gamma", "Beta", "Alpha"]
    by_title = {i["task"]["title"]: i for i in everything["items"]}
    assert by_title["Delta"]["status"] == "queued" and by_title["Delta"]["duration_seconds"] is None
    assert by_title["Delta"]["note"] == "Queued: position 1"
    assert (
        by_title["Beta"]["note"]
        == "\"Compose\" failed: Field 'msg': ${var.whom}: variable 'whom' is not set"
    )
    assert by_title["Beta"]["step_count"] == 2
    _says("executions-states", "Queued: position N", "Waiting: position N")
    # the counters ignore the filters
    only_failed = client.get("/api/executions?status=failed").json()
    assert (only_failed["total"], only_failed["summary"]["total"]) == (1, 4)
    assert client.get("/api/executions?status=queued,running").json()["total"] == 2
    assert client.get("/api/executions?started_by=api").json()["total"] == 0
    # the search finds a title, a pipeline name, a note and a number, ignoring case
    assert client.get("/api/executions?q=alph").json()["total"] == 1
    assert client.get("/api/executions?q=COMPOSE").json()["total"] == 1  # name and note
    assert client.get("/api/executions?q=whom").json()["total"] == 1
    assert (
        client.get(f"/api/executions?q={beta['number']}").json()["items"][0]["task"]["title"]
        == "Beta"
    )
    assert client.get(f"/api/executions?q=%23{beta['number']}").json()["total"] >= 1
    assert client.get("/api/executions?pipeline=pass").json()["total"] == 1
    assert client.get(f"/api/executions?pipeline={failing['id']}").json()["total"] == 1
    assert client.get("/api/executions?dry_run=exclude").json()["total"] == 4
    assert client.get("/api/executions?dry_run=only").json()["total"] == 0
    # the messages of the page
    bad = client.get("/api/executions?status=bogus")
    assert bad.status_code == 422
    assert (
        bad.json()["detail"]
        == "status: unknown bogus (use done, failed, queued, running, stopped, waiting)"
    )
    _says(
        "executions-list",
        "status: unknown NAME (use done, failed, queued, running, stopped, waiting)",
    )
    assert client.get("/api/executions?limit=201").status_code == 422
    assert client.get("/api/executions?limit=0").status_code == 422
    # paging: a cursor, the same total
    first = client.get("/api/executions?limit=3").json()
    assert (len(first["items"]), first["total"]) == (3, 4) and first["next_cursor"]
    second = client.get(f"/api/executions?limit=3&cursor={first['next_cursor']}").json()
    assert [i["task"]["title"] for i in second["items"]] == ["Alpha"] and second[
        "next_cursor"
    ] is None
    # the tiles of the page: each is a filter, Total is none
    summary_js = (JS / "executions" / "summary.js").read_text("utf-8")
    for tile in ("running", "failed_24h", "done_24h", "total"):
        assert tile in summary_js
    # the card's own list: 100 by default, 1 to 500
    assert (ARTIFACT_EXECUTIONS_DEFAULT_LIMIT, ARTIFACT_EXECUTIONS_MAX_LIMIT) == (100, 500)
    assert client.get(f"/api/tasks/{alpha['id']}/executions?limit=501").status_code == 422
    for page in ("executions-list", "executions-mistakes"):
        assert "50" in TEXT[page] and "200" in TEXT[page]
    # clean up what runs
    for task in (gamma, delta):
        client.post(f"/api/tasks/{task['id']}/run/stop")


def test_the_page_follows_the_live_numbers_the_script_has() -> None:
    assert _js("executions/page.js", "COUNTS_MS") == 300
    assert _js("executions/page.js", "BATCH") == 500
    for text in (
        "The list may have changed. Reload it",
        "Live updates stopped. Reload the page or sign in again.",
    ):
        assert text in EN.values()
        _says("executions-monitoring", text)
    _says(
        "executions-monitoring", "Too many open event streams", "OPENARTIFACT_MAX_SSE_SUBSCRIBERS"
    )
    assert Settings().max_sse_subscribers == 50
    assert _label("count.new_execution.one", count=1) == "1 new execution"
    _says("executions-monitoring", "1 new execution")


# ── states and notes ─────────────────────────────────────────────────


def test_the_states_and_notes_are_the_ones_of_the_page(client: TestClient) -> None:
    assert {s.value for s in RunStatus} == {
        "queued",
        "waiting",
        "running",
        "stopped",
        "done",
        "failed",
    }
    assert {RunStatus.QUEUED, RunStatus.WAITING, RunStatus.RUNNING} == UNFINISHED
    for label in ("Queued", "Waiting", "Running", "Done", "Failed", "Stopped"):
        _says("executions-states", f"| {label} |")
    assert (runner.INTERRUPTED_NOTE, stop_switch.NOTE, runner.STOPPED_NOTE) == (
        "Interrupted by restart",
        "EMERGENCY STOP",
        "stopped",
    )
    assert (runner.END_RESTART, runner.END_LOST, runner.END_CRASH) == ("restart", "lost", "crash")
    for note in (
        "Interrupted by restart",
        "EMERGENCY STOP",
        "Cancelled while queued",
        "Cancelled while waiting",
    ):
        _says("executions-states", note)
    assert (queue.CANCELLED_NOTE, queue.CANCELLED_WAITING_NOTE) == (
        "Cancelled while queued",
        "Cancelled while waiting",
    )
    assert queue.NOTE.format("N") == "Queued: position N"
    assert queue.WAITING_NOTE.format("N") == "Waiting: position N"
    assert queue.NOTE_LATER == "Queued: it will take a while until it is your turn"
    _says("executions-states", queue.NOTE_LATER)
    assert (
        queue.NOTE.format(1)
        + queue.WEIGHT_PART.format(weight="0.75", quota="2")
        + queue.IN_USE_PART.format(used="1.75")
        == "Queued: position 1 · weight 0.75 of quota 2 (in use 1.75)"
    )
    _says(
        "executions-queue",
        "Queued: position 1 · weight 0.75 of quota 2 (in use 1.75)",
        queue.TOO_HEAVY,
    )
    for mark in (
        "execution.flow_view.stopped_here",
        "execution.flow_view.skipped",
        "execution.flow_view.not_run",
        "credentials.credentials_page.passed",
        "common.failed",
        "common.running",
    ):
        _says("executions-states", EN[mark])
    # a restart ends a running run as stopped with the note; the other ends are written by the engine
    assert (runner.INTERRUPTED_NOTE, runner.END_RESTART) == ("Interrupted by restart", "restart")
    # the notes of a failed run: the action and the reason
    pipeline = _failing_pipeline(client)
    task = make_task(client, "Greeting")
    assert _start(client, task, pipeline).status_code == 201
    run = wait_for_run(client, task, "failed")
    assert run["note"] == "\"Compose\" failed: Field 'msg': ${var.whom}: variable 'whom' is not set"
    _says("executions-states", '"NAME" failed: REASON')
    # no state paused, no state waiting for a person
    for absent in ("paused", "interrupted"):
        assert absent not in {s.value for s in RunStatus}


def test_a_step_limit_and_a_time_limit_end_the_run_with_the_notes_of_the_page(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert client.put("/api/settings/run-limits", json={"max_steps": 10}).status_code == 200
    ring = Example("ring", ROOT, "Trigger.out -> One.in\nOne.pass -> Two.in\nTwo.pass -> One.in", 1)
    ring._settings.update({"One.fields": "a = 1", "Two.fields": "b = 2"})
    action = build_action(client, ring, {"One": SET, "Two": SET}, "Ring")
    pipeline = build_pipeline(client, stages=1, name="Ring flow")
    link(client, pipeline, pipeline["stages"][0][1], action)
    task = make_task(client, "Loop")
    _start(client, task, pipeline)
    run = wait_for_run(client, task, "failed")
    assert run["note"] == (
        "The pipeline does not come to an end: more than 10 steps (Settings > Personal > Execution)"
    )
    _says(
        "executions-states",
        "The pipeline does not come to an end: more than 1000 steps (Settings > Personal > Execution)",
    )
    # a time limit of 5 minutes, a minute made short
    assert (
        client.put(
            "/api/settings/run-limits", json={"max_steps": 1000, "time_limit_minutes": 5}
        ).status_code
        == 200
    )
    monkeypatch.setattr(runner, "SECONDS_PER_MINUTE", 0.2)
    slow = slow_pipeline(client, 30)
    other = make_task(client, "Slow")
    _start(client, other, slow)
    run = wait_for_run(client, other, "failed", timeout=20)
    assert run["note"] == (
        "The execution took longer than its time limit of 5 minutes (Settings > Personal > Execution)"
    )
    _says(
        "executions-states",
        "The execution took longer than its time limit of 5 minutes (Settings > Personal > Execution)",
    )
    _says("executions-queue", "limit reached")


# ── stop, delete, rerun ──────────────────────────────────────────────


def test_stop_delete_and_rerun_follow_the_rules_of_the_page(client: TestClient) -> None:
    slow = slow_pipeline(client, 30)
    one, two = make_task(client, "One"), make_task(client, "Two")
    assert (
        client.put("/api/settings/personal", json={"max_parallel_executions": 1}).status_code == 200
    )
    assert _start(client, one, slow).status_code == 201
    second = _start(client, two, slow)
    assert second.status_code == 202
    again = _start(client, two, slow)
    assert (again.status_code, again.json()["detail"]) == (409, "The artifact is already queued")
    running, queued = (
        client.get(f"/api/tasks/{t['id']}/executions").json()["items"][0] for t in (one, two)
    )
    assert (running["status"], queued["status"]) == ("running", "queued")
    # delete and rerun of an execution that has not ended
    refused = client.delete(f"/api/tasks/{one['id']}/executions/{running['id']}")
    assert (refused.status_code, refused.json()["detail"], refused.json()["code"]) == (
        409,
        "The execution is queued or running; stop it first",
        "running",
    )
    refused = client.post(f"/api/executions/{running['id']}/rerun")
    assert (refused.status_code, refused.json()["detail"], refused.json()["code"]) == (
        409,
        "The execution is still queued or running: stop it first",
        "running",
    )
    bulk = client.post(
        "/api/executions/delete", json={"ids": [running["id"], queued["id"], "nothing"]}
    )
    assert bulk.json() == {"deleted": 0, "skipped_running": 2}
    assert client.post("/api/executions/delete", json={"ids": []}).status_code == 422
    assert client.post("/api/executions/delete", json={"ids": ["x"] * 501}).status_code == 422
    # stopping: a queued start is cancelled, a running one ends as stopped with the note stopped
    assert client.post(f"/api/tasks/{two['id']}/run/stop").json()["status"] == "stopped"
    assert (
        client.get(f"/api/tasks/{two['id']}/executions").json()["items"][0]["note"]
        == "Cancelled while queued"
    )
    assert client.post(f"/api/tasks/{one['id']}/run/stop").json()["status"] == "stopped"
    ended = client.get(f"/api/tasks/{one['id']}/executions").json()["items"][0]
    assert (ended["status"], ended["note"]) == ("stopped", "stopped")
    nothing = client.post(f"/api/tasks/{one['id']}/run/stop")
    assert (nothing.status_code, nothing.json()["detail"]) == (
        409,
        "The artifact is not being processed",
    )
    # a rerun of a pipeline that was never published, and of one that is gone
    never = client.post(f"/api/executions/{ended['id']}/rerun")
    assert never.status_code == 409 and never.json()["code"] == "never_published"
    assert never.json()["detail"] == (
        '"Flow" has never been published: a rerun runs the published version, so publish it first'
    )
    assert client.delete(f"/api/pipelines/{slow['id']}").status_code in (200, 204)
    gone = client.post(f"/api/executions/{ended['id']}/rerun")
    assert (gone.status_code, gone.json()["code"], gone.json()["detail"]) == (
        409,
        "pipeline_gone",
        "Its pipeline or action no longer exists, so it cannot be rerun",
    )
    for message in (
        "The execution is queued or running; stop it first",
        "The execution is still queued or running: stop it first",
        "Its pipeline or action no longer exists, so it cannot be rerun",
        '"NAME" has never been published: a rerun runs the published version, so publish it first',
        "The artifact is already queued",
        "The artifact is not being processed",
        "Cancelled while queued",
    ):
        assert message in "".join(TEXT.values()), message
    # deleting a finished one leaves a trace in the activity of the card
    assert client.delete(f"/api/tasks/{one['id']}/executions/{ended['id']}").status_code == 204
    entries = client.get(f"/api/tasks/{one['id']}/activity").json()["items"]
    assert entries[0]["kind"] == "run" and entries[0]["data"]["number"] == ended["number"]
    assert _label("tasks.activity.deleted_execution", number=1) == "deleted execution #1"
    assert client.delete(f"/api/tasks/{one['id']}/executions/{ended['id']}").status_code == 404
    assert client.get(f"/api/tasks/{one['id']}/executions/{ended['id']}").status_code == 404


def test_a_rerun_runs_the_published_version_and_leaves_the_old_execution(
    client: TestClient,
) -> None:
    pipeline = build_pipeline(client, stages=1, name="Pass flow")
    link(client, pipeline, pipeline["stages"][0][1], build_definition(client, "Pass"))
    assert client.post(f"/api/pipelines/{pipeline['id']}/publish").status_code == 200
    task = make_task(client, "Again")
    _start(client, task, pipeline)
    wait_for_run(client, task, "done")
    before = client.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]
    response = client.post(f"/api/executions/{before['id']}/rerun")
    assert response.status_code == 201, response.text
    wait_for_run(client, task, "done", where=lambda r: r["execution_number"] == 2)
    after = client.get(f"/api/tasks/{task['id']}/executions").json()
    assert [e["number"] for e in after["items"]] == [2, 1]
    assert after["items"][1]["id"] == before["id"] and after["items"][1]["status"] == "done"
    assert after["items"][0]["pipeline_version"] == 1
    for text in (
        "tasks.rerun.message",
        "tasks.rerun.change_one",
        "tasks.rerun.change_one_draft",
        "executions.rerun_title_running",
        "executions.rerun_title_everything",
    ):
        _says("executions-control", _label(text, **{"from": 2, "to": 3}))
    assert _label("tasks.rerun.started", n=3) == "3 started"
    assert _label("tasks.rerun.refused", n=1) == "1 refused"
    _says("executions-control", "3 started", "1 refused")


def test_the_texts_of_the_stop_and_delete_windows_are_the_ones_of_the_page() -> None:
    subject = _label("executions.page.execution_number_number2", number="N", number2="M")
    _says(
        "executions-control",
        _label("executions.page.stop_subject_it_ends_as_stopped", subject=subject),
    )
    _says(
        "executions-control",
        EN["executions.page.steps_already_done_stay"],
        EN["executions.page.stop_too_late"],
        EN["executions.page.stop_execution"],
        _label("executions.page.delete_subject_cannot_be_undone", subject=subject),
        EN["executions.page.its_steps_deleted_with"],
        _label(
            "executions.page.delete_subject_cannot_be_undone_2", subject="3 selected executions"
        ),
        EN["executions.page.their_steps_deleted_with_them"],
        _label("executions.page.delete_all_subject_match_filters", subject="120 executions"),
        EN["executions.delete_selected"],
        EN["history.clear_finished"],
        EN["history.delete_execution"],
        EN["tasks.processing.stop_processing"],
        EN["executions.rerun"],
    )
    assert (
        _label("executions.page.deleted_count", what="2 executions")
        + _label("executions.page.skipped_running_skipped", skipped=1)
        == "2 executions deleted, 1 running skipped"
    )
    _says("executions-control", "2 executions deleted, 1 running skipped")
    for key, count in (("stop.confirm_running.other", 2),):
        _says("executions-control", _label(key, count=count))
    _says(
        "executions-control",
        EN["stop.confirm_idle"],
        EN["stop.confirm_note"],
        EN["stop.banner_title"],
        EN["stop.banner_off"],
        stop_switch.MESSAGE,
        EN["stop.label"],
    )
    assert (
        _label("tasks.activity.deleted_executions.other", count=3, numbers="#N–#M")
        == "deleted 3 executions (#N–#M)"
    )
    _says("executions-control", "deleted 3 executions (#N–#M)")
    form = yaml.safe_load(
        (ROOT / "openartifact" / "ui" / "forms" / "personal.yaml").read_text("utf-8")
    )
    labels = {f["label"] for section in form["sections"] for f in section["fields"]}
    assert "Show the emergency stop" in labels
    _says("executions-control", "Show the emergency stop")


def test_the_emergency_stop_aborts_what_runs_and_refuses_starts_as_the_page_says(
    client: TestClient,
) -> None:
    assert client.put("/api/settings/personal", json={"show_stop_switch": True}).status_code == 200
    slow = slow_pipeline(client, 30)
    task = make_task(client, "Running")
    _start(client, task, slow)
    wait_for_run(client, task, "running")
    state = client.put("/api/settings/stop", json={"active": True}).json()
    assert state["active"] is True and state["aborted"] == 1
    ended = client.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]
    assert (ended["status"], ended["note"]) == ("stopped", "EMERGENCY STOP")
    other = make_task(client, "Refused")
    refused = _start(client, other, slow)
    assert refused.status_code == 409 and refused.json()["detail"] == stop_switch.MESSAGE
    assert client.put("/api/settings/stop", json={"active": False}).json()["active"] is False
    # it cannot be switched off in the settings while it is on is the page's claim: it is on the personal setting
    _says("executions-control", "cannot be switched off while the emergency stop is on")


# ── the queue and the limits ─────────────────────────────────────────


def test_the_queue_and_the_limits_are_the_numbers_of_the_page(client: TestClient) -> None:
    assert Settings().max_concurrent_runs == 8
    _says("executions-queue", "OPENARTIFACT_MAX_CONCURRENT_RUNS", "default 8")
    read = client.get("/api/settings/run-limits").json()
    assert (
        read["max_steps"],
        read["time_limit_minutes"],
        read["list_max_items"],
        read["loop_max_rounds"],
    ) == (
        1000,
        0,
        200,
        100,
    )
    assert (
        read["workbench_max_files"],
        read["workbench_max_file_kib"],
        read["workbench_max_total_kib"],
    ) == (
        50,
        1024,
        5120,
    )
    assert read["max_concurrent_runs"] == 8
    assert (
        read["max_steps_bounds"],
        read["time_limit_bounds"],
        read["list_max_items_bounds"],
        read["loop_max_rounds_bounds"],
        read["workbench_max_files_bounds"],
        read["workbench_max_file_kib_bounds"],
        read["workbench_max_total_kib_bounds"],
    ) == ([10, 100000], [0, 10080], [1, 1000], [1, 1000], [1, 1000], [1, 10240], [1, 102400])
    for text in (
        "| **Steps per execution** | 1000 | 10 to 100,000 |",
        "| **Time limit per execution** | 0 (none) | 0 to 10,080 minutes |",
        "| **Items per list** | 200 | 1 to 1,000 |",
        "| **Rounds per Repeat** | 100 | 1 to 1,000 |",
        "50 files, 1024 KiB, 5120 KiB",
        "1 to 1,000 files, 1 to 10,240 KiB, 1 to 102,400 KiB",
    ):
        assert text in TEXT["executions-queue"], text
    for key in (
        "run_limits.steps_per_execution",
        "run_limits.time_limit_per_execution",
        "run_limits.items_per_list",
        "run_limits.rounds_per_repeat",
        "run_limits.workbench_files",
        "run_limits.workbench_file_size",
        "run_limits.workbench_total_size",
    ):
        _says("executions-queue", EN[key])
    _says(
        "executions-queue",
        _label("run_limits.limits_of_one_execution_an_execution"),
        "Runs at the same time: 8",
    )
    assert (
        client.put("/api/settings/personal", json={"max_parallel_executions": 0}).status_code == 422
    )
    assert (
        client.put("/api/settings/personal", json={"max_parallel_executions": 1000}).status_code
        == 422
    )
    assert (
        client.put("/api/settings/personal", json={"max_parallel_executions": 999}).status_code
        == 200
    )
    assert queue.CHECK_SECONDS == 30.0
    _says("executions-queue", "Limit parallel executions", "Weighted quota", "Quota")
    form = yaml.safe_load(
        (ROOT / "openartifact" / "ui" / "forms" / "personal.yaml").read_text("utf-8")
    )
    titles = {s["key"]: (s["title"], s["tab"]) for s in form["sections"]}
    assert titles["stop"] == ("Execution", "general") and titles["quota"] == (
        "Weighted quota",
        "general",
    )
    assert EN["settings.personal_page.tab_execution"] == "Execution"
    assert (EN["common.queued"], EN["common.waiting"]) == ("Queued", "Waiting")
    _says("executions-queue", EN["tasks.processing.already_queued"].split(".")[0])


def test_a_queued_start_waits_and_begins_by_itself_when_a_place_is_free(client: TestClient) -> None:
    assert (
        client.put("/api/settings/personal", json={"max_parallel_executions": 1}).status_code == 200
    )
    quick = build_pipeline(client, stages=1, name="Quick flow")
    link(client, quick, quick["stages"][0][1], build_definition(client, "Quick", seconds=1))
    first, second = make_task(client, "First"), make_task(client, "Second")
    assert _start(client, first, quick).status_code == 201
    waiting = _start(client, second, quick)
    assert waiting.status_code == 202 and waiting.json()["queue_position"] == 1
    wait_for_run(client, first, "done", timeout=20)
    done = wait_for_run(client, second, "done", timeout=20)
    assert done["status"] == "done"
    row = client.get(f"/api/tasks/{second['id']}/executions").json()["items"][0]
    assert row["queued_at"] is not None and row["status"] == "done"


# ── retention and data storage ───────────────────────────────────────


def test_the_default_keep_the_rules_and_the_storage_limits_are_the_ones_of_the_page(
    client: TestClient,
) -> None:
    assert Settings().execution_history_default_keep == 50
    for text in ("OPENARTIFACT_EXECUTION_HISTORY_DEFAULT_KEEP", "newest 50 executions"):
        _says("executions-retention", text)
    assert (
        retention.MAX_RULES,
        retention.MAX_CONDITIONS,
        retention.MAX_DEPTH,
        retention.MAX_NAME,
    ) == (20, 50, 4, 80)
    _says(
        "executions-retention",
        "4 levels at most, 50 conditions per rule, 20 rules",
        "up to 80 characters",
    )
    assert set(retention.FIELDS) == {"status", "pipeline", "started_by", "age", "position"}
    assert retention.FIELDS["status"] == ("is", "is_not")
    assert retention.FIELDS["pipeline"] == ("is", "is_not", "contains")
    assert retention.FIELDS["age"] == ("older_than",) and retention.FIELDS["position"] == (
        "beyond",
    )
    assert retention.ACTIONS == ("delete", "notify")
    for key in (
        "executions.retention",
        "executions.retention_dialog.delete_execution",
        "executions.retention_dialog.notify",
        "executions.retention_dialog.position_among_artifact_s_executions",
        "executions.retention_dialog.complete_every_condition_value_missing",
        "executions.retention_dialog.no_rules_nothing_happens_executions",
        "executions.retention_dialog.notify_needs_delete",
        "executions.retention_dialog.save_apply",
    ):
        _says("executions-retention", EN[key].replace("{matching}", "3 executions"))
    _says(
        "executions-retention",
        _label("executions.retention_dialog.save_delete_matching", matching="3 executions"),
        _label("executions.retention_dialog.preview_deletes.other", count=3),
        _label("executions.page.deleted_by_rules", what="3 executions"),
        EN["executions.page.rules_saved"],
        EN["executions.what_happens_to_it_the_rules"].split("what happens to it. ")[1],
        EN["storage.nothing"],
    )
    # storage bounds and defaults
    bounds = storage.StoragePolicy.of({})
    # empty: the stored output follows the size of a value (card #632 WP5), 960 and 1024 Ki characters at the default size
    assert bounds.step_output_chars is None and bounds.run_output_chars is None
    assert bounds.limits().step_chars(RunLimits()) == 960 * 1024
    assert bounds.limits().run_chars(RunLimits()) == 1024 * 1024
    assert storage.ON_VALUES["storage_step_data_days"] == 30
    from openartifact.api.settings import STORAGE_BOUNDS

    assert {k: v[:2] for k, v in STORAGE_BOUNDS.items()} == {
        "storage_keep_executions": (0, 100000),
        "storage_step_data_days": (1, 36500),
        "storage_workbench_days": (1, 36500),
        "storage_run_data_mib": (1, 1000000),
        "storage_step_output_kib": (1, 960),
        "storage_run_output_kib": (1, 1024),
        "storage_clean_interval_hours": (1, 8760),
        "storage_warn_mib": (1, 10000000),
    }
    form = yaml.safe_load(
        (ROOT / "openartifact" / "ui" / "forms" / "personal.yaml").read_text("utf-8")
    )
    labels = {
        f["key"]: f["label"] for s in form["sections"] if s["tab"] == "storage" for f in s["fields"]
    }
    for key in STORAGE_BOUNDS:
        _says("executions-retention", f"**{labels[key]}**")
    assert EN["settings.personal_page.tab_storage"] == "Data storage"
    for text in (
        "| **Longest stored output of a step** | 1 to 960 Ki characters",
        "| **Longest stored output of an execution** | 1 to 1024 Ki characters",
        "| **Empty step outputs after** | 1 to 36,500 days",
        "| **Clean automatically** | every 1 to 8,760 hours",
    ):
        assert text in TEXT["executions-retention"], text
    assert storage.PRUNED_FLAG == "data_pruned"
    _says("executions-retention", "data_pruned")


def test_the_number_kept_per_card_and_the_rules_delete_what_the_page_says(
    client: TestClient,
) -> None:
    pipeline = build_pipeline(client, stages=1, name="Pass flow")
    link(client, pipeline, pipeline["stages"][0][1], build_definition(client, "Pass"))
    assert (
        client.put("/api/settings/personal", json={"storage_keep_executions": 2}).status_code == 200
    )
    task = make_task(client, "Many")
    for number in range(1, 5):
        _start(client, task, pipeline)
        wait_for_run(client, task, "done", where=_numbered(number))
    kept = client.get(f"/api/tasks/{task['id']}/executions").json()
    assert [e["number"] for e in kept["items"]] == [4, 3] and kept["total"] == 2
    assert (
        client.put("/api/settings/personal", json={"storage_keep_executions": 0}).status_code == 200
    )
    # a rule: delete the done ones that started by the user; the preview counts, saving deletes and says how many
    rules = {
        "rules": [
            {
                "name": "clean done",
                "enabled": True,
                "when": {
                    "type": "group",
                    "mode": "all",
                    "items": [
                        {"type": "condition", "field": "status", "op": "is", "value": ["done"]},
                        {"type": "condition", "field": "started_by", "op": "is", "value": ["user"]},
                    ],
                },
                "actions": [{"action": "delete"}],
            }
        ]
    }
    preview = client.post("/api/settings/retention/preview", json=rules).json()
    assert preview == {"matching": 2, "per_rule": [2]}
    saved = client.put("/api/settings/retention", json=rules).json()
    assert saved["deleted"] == 2
    assert client.get(f"/api/tasks/{task['id']}/executions").json()["total"] == 0
    activity = client.get(f"/api/tasks/{task['id']}/activity").json()["items"]
    assert next(e["actor_name"] for e in activity if e["kind"] == "run") == "retention rule"
    # a rule without conditions deletes nothing; Notify needs the action that deletes
    empty = {
        "rules": [
            {
                "when": {"type": "group", "mode": "all", "items": []},
                "actions": [{"action": "delete"}],
            }
        ]
    }
    assert client.post("/api/settings/retention/preview", json=empty).json()["matching"] == 0
    assert _label("executions.retention_dialog.notify_needs_delete") == (
        "Notify needs the action that deletes: the rule is executed when it has deleted something."
    )


# ── monitoring ───────────────────────────────────────────────────────


def test_the_health_check_and_the_stream_are_what_the_page_says(client: TestClient) -> None:
    health = client.get("/health").json()
    assert set(health) == {"status", "application", "version", "uptime_status"}
    assert health["status"] == "ok"
    from openartifact.api.events import stream_events

    doc = stream_events.__doc__ or ""
    for event in (
        "execution.updated",
        "execution.deleted",
        "run.updated",
        "agent.turn",
        "agent.tool_call",
    ):
        assert f"``{event}``" in doc, event
    assert (
        "503" in TEXT["executions-monitoring"]
        and "Too many open event streams" in TEXT["executions-monitoring"]
    )
    assert runner.RUN_READ_RESULTS == 200
    _says("executions-monitoring", "the newest 200 steps")
    for kind in ("done", "failed", "stopped"):
        assert _label(f"notifications.execution.{kind}", number="N").startswith("Execution #N ")
    _says(
        "executions-monitoring",
        "Execution #N successful",
        "Execution #N failed",
        "Execution #N stopped",
        _label("notifications.rule.executed", name="NAME"),
    )
    for key in (
        "uncontrolled.intro",
        "uncontrolled.open",
        "uncontrolled.rerun",
        "uncontrolled.acknowledge",
        "uncontrolled.acknowledge_all",
        "uncontrolled.show_in_overview",
    ):
        _says("executions-monitoring", EN[key])
    _says("executions-monitoring", _label("uncontrolled.title", count="N"))


def test_the_numbers_of_the_messages_page_are_the_ones_of_the_code() -> None:
    assert (context.CONTEXT_LIMIT_BYTES, context.NODE_OUTPUT_LIMIT_BYTES) == (64 * 1024, 4096)
    assert (storage.STEP_OUTPUT_CHARS, storage.RUN_OUTPUT_CHARS) == (960 * 1024, 1024 * 1024)
    from openartifact.engine import agent_turns

    assert agent_turns.RUN_BYTES == 8 * 1024 * 1024
    for row in (
        "| Executions per page of the list | 50 (up to 200 through the interface) |",
        "| Ids in one `POST /api/executions/delete` | 1 to 500 |",
        "| Steps of one execution | 1000 by default (10 to 100,000) |",
        "| Stored output of one step | at most 960 Ki characters by default (the size of a value kept whole), cut and marked beyond |",
        "| Stored output of one execution | at most 1024 Ki characters in all by default |",
        "| The run context | 64 KiB in all, 4 KiB of the output of one node |",
        "| The rounds of agents of one execution | 8 MiB in all",
    ):
        assert row.split(" | ")[0] in TEXT["executions-mistakes"], row
    for message in (
        EN["executions.page.executions_could_not_be_loaded"],
        EN["executions.page.more_executions_could_not_be"],
        EN["execution.flow_page.flow_could_not_be_loaded"],
        EN["execution.flow_page.page_could_not_be_loaded"],
        EN["execution.flow_page.execution_was_deleted"],
        EN["execution.flow_panel.output_could_not_be_loaded"],
        EN["execution.flow_panel.run_context_could_not_be"],
        EN["executions.retention_dialog.rules_could_not_be_loaded"],
        EN["executions.retention_dialog.rules_could_not_be_saved"],
        EN["execution_flow.this_execution_does_not_exist"],
    ):
        _says("executions-mistakes", message)


def test_the_flow_page_texts_and_the_error_rules_are_the_ones_of_the_page() -> None:
    assert _js("execution/failure-model.js", "INLINE_LIMIT") == 100
    assert (
        _js("execution/trace-model.js", "SHOWN") == 3
        and _js("execution/trace-model.js", "CHUNK") == 20
    )
    for key, values in (
        ("execution.flow_error.failed_here", {}),
        ("execution.flow_error.stopped_here", {}),
        ("execution.flow_error.show_error", {}),
        ("execution.flow_error.title_failed", {"name": "NAME"}),
        ("execution.flow_error.title_stopped", {"name": "NAME"}),
        ("execution.flow_error.title_run_failed", {}),
        ("execution.flow_error.title_run_stopped", {}),
        ("execution.flow_error.run_failed", {}),
        ("execution_flow.back_to_executions", {}),
        ("execution_flow.back_to_the_board", {}),
        ("execution_flow.back_to_the_card", {}),
        ("execution_flow.back_to_the_pipeline", {"name": "NAME"}),
        ("execution_flow.back_to_the_action", {"name": "NAME"}),
        ("execution_flow.guard_firings", {}),
        ("execution_flow.previous_pass", {}),
        ("execution_flow.next_pass", {}),
        ("execution_flow.zoom_in", {}),
        ("execution_flow.zoom_out", {}),
        ("execution_flow.fit", {}),
        ("execution_flow.tab_overview", {}),
        ("execution_flow.tab_trace", {}),
        ("execution_flow.tab_context", {}),
        ("execution_flow.run_context", {}),
        ("execution_flow.path", {}),
        ("execution.flow_panel.select_node_path_canvas_see", {}),
        ("execution.flow_panel.ran_no_steps", {}),
        ("execution.flow_panel.action_has_no_definition_so", {}),
        ("execution.flow_panel.pass_of", {"number": 2, "total": 3}),
        ("execution.flow_view.loop_item", {"index": 2, "count": 5}),
        ("execution.flow_view.loop_round", {"round": 2, "max": 10}),
        ("history_step.files_made", {}),
        ("history_step.the_output_was_cut_off_only", {}),
        ("execution_flow.it_was_deleted_or_the_link", {}),
        ("execution.flow_view.edge_walked.one", {}),
    ):
        text = EN[key].format(**values)
        assert _plain(text).rstrip(".") in _plain(TEXT["executions-detail"]), key
    assert _label("execution.flow_error.run_failed_why", text="REASON") == "The run failed: REASON"
    assert (_label("execution.flow_view.edge_walked.other", count=3)) == "gone along 3 times"
    _says("executions-detail", "The run failed: Field 'msg': ${var.who}: variable 'who' is not set")
    _says(
        "executions-detail",
        "gone along 3 times",
        "gone along once",
        "#overview",
        "#trace",
        "#context",
    )
    assert _label("tasks.history_step.tries_summary", n=2) == "Tried 2 times"
    _says("executions-detail", "Tried 2 times")
    # where the Trace register shows: only for an Agent node
    assert "hidden" in (
        ROOT / "openartifact" / "templates" / "regions" / "execution_flow" / "trace.html"
    ).read_text("utf-8")


def test_waiting_for_a_person_and_pausing_are_not_states_the_application_has() -> None:
    """The page says so: no pause, no resume, no waiting-for-a-person state. The engine's states are the six."""
    assert not any("pause" in s.value or "person" in s.value for s in RunStatus)
    assert "no paused state" in TEXT["executions-states"]
