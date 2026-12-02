"""Every way a run can go wrong leaves a visible entry (card #294, item "no error ends silently").

The table of the error paths and the tests that prove each one is in ``docs/guides/execution-history.md`` ("Where an error shows"). The
tests of this file cover what no other test shows from the card's side: the **execution row of the card** (what the card's History lists
and the Executions page shows: ``status``, ``note``, ``end_cause``) and the **step** carry the reason of the failure.

One path still ends without an entry; it is written down as ``xfail(strict=True)``: when somebody makes it visible, the test turns
red and has to be changed to a plain test (the table in the guide then changes with it).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import run_files
from openartifact.engine.storage import Cleaner
from openartifact.exceptions import ArtifactError
from tests.helpers import build_pipeline, make_task, post, wait_for_run
from tests.script_support import ScriptedRuntime, chain, script_outcome, use_runtime
from tests.test_execution_nodes import _definition, _start, _use


@pytest.fixture
def client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    with TestClient(_create_app(migrated_settings)) as c:
        yield c


def _execution_row(client: TestClient, task: dict[str, Any]) -> dict[str, Any]:
    """The newest execution of the card as the card's History lists it."""
    items = client.get(f"/api/tasks/{task['id']}/executions").json()["items"]
    row: dict[str, Any] = items[0]
    return row


def _run_one_node(
    client: TestClient, kind: str, **config: Any
) -> tuple[dict[str, Any], dict[str, Any]]:
    """A one-stage pipeline whose action is trigger -> one node of ``kind`` -> Output; the failed run and its card."""
    pipeline = build_pipeline(client, stages=1)
    _use(client, pipeline, _definition(client, kind, **config))
    task = make_task(client)
    _start(client, pipeline, task)
    return wait_for_run(client, task, "failed"), task


# ── a failed node: the reason is on the execution row of the card ────────────────────────────────────


@pytest.mark.parametrize(
    ("kind", "config", "reason", "error_kind"),
    [
        ("code", {"code": "exit 3"}, "Exit code 3", "script_failed"),
        ("http", {}, "The URL is empty", "invalid_input"),
        ("http", {"url": "https://example.invalid/${var.nothing}"}, "nothing", "invalid_input"),
        (
            "postgres",
            {"secret": "NOT_STORED", "query": "SELECT 1"},
            "NOT_STORED",
            "credentials_missing",
        ),
        (
            "github",
            {"secret": "NOT_STORED", "repository": "acme/tool", "operation": "Get repository"},
            "NOT_STORED",
            "credentials_missing",
        ),
    ],
    ids=[
        "code",
        "http-no-url",
        "http-unresolved-reference",
        "postgres-no-secret",
        "github-no-secret",
    ],
)
def test_a_failing_node_puts_its_reason_on_the_execution_row_of_the_card(
    client: TestClient, kind: str, config: dict[str, Any], reason: str, error_kind: str | None
) -> None:
    run, task = _run_one_node(client, kind, **config)
    row = _execution_row(client, task)
    assert (
        row["status"] == "failed" and row["end_cause"] is None
    )  # the node's own failure, not an uncontrolled ending
    assert row["note"] == run["note"] and row["note"].startswith(f'"Do {kind}" failed')
    assert reason in row["note"]  # the reason of the last node is in the note, not only in the step
    (step,) = [s for s in run["node_results"] if s["kind"] == kind]
    assert step["outcome"] == "fail" and step["reason"]
    if error_kind is not None:
        assert step["error_kind"] == error_kind
    assert step["error_kind"], "a failed step always names a kind"


def test_a_node_that_continues_after_a_failure_keeps_the_failure_in_its_step_and_the_card_shows_a_done_run(
    client: TestClient,
) -> None:
    """``continue`` (fail open, ADR-061) is the one setting under which the execution row of the card says ``done``: the failure is then
    a step of the history (its reason names the way it went on), not a note of the execution."""
    pipeline = build_pipeline(client, stages=1)
    _use(client, pipeline, _definition(client, "code", code="exit 4", on_failure="continue"))
    task = make_task(client)
    _start(client, pipeline, task)
    run = wait_for_run(client, task, "done")
    (step,) = [s for s in run["node_results"] if s["kind"] == "code"]
    assert (step["outcome"], step["port"], step["error_kind"]) == ("fail", "pass", "script_failed")
    assert (
        "continued through On Pass" in step["reason"]
        and step["data"]["error"]["mode"] == "continue"
    )
    detail = client.get(f"/api/tasks/{task['id']}/executions/{run['execution_id']}").json()
    assert detail["status"] == "done"
    assert [s["outcome"] for s in detail["steps"] if s["kind"] == "code"] == ["fail"]


def test_an_action_the_error_output_leads_nowhere_fails_the_run_with_the_reason_on_the_row(
    client: TestClient,
) -> None:
    """With nothing connected behind the error output the failure is not swallowed: the run fails and the note names the node's reason."""
    pipeline = build_pipeline(client, stages=1)
    _use(client, pipeline, _definition(client, "http", on_failure="error_output"))
    task = make_task(client)
    _start(client, pipeline, task)
    run = wait_for_run(client, task, "failed")
    assert run["note"] == '"Do http" failed: The URL is empty'
    assert _execution_row(client, task)["note"] == run["note"]


# ── a stored file that cannot be read ends the run with the reason ───────────────────────────────────


def test_a_damaged_stored_file_fails_the_run_and_the_note_says_so(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def damaged(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise run_files.FileStoreError("the file notes.txt is damaged")

    monkeypatch.setattr(run_files, "load", damaged)
    runtime = ScriptedRuntime()
    use_runtime(client, runtime)
    pipeline, _, (script, _reader) = chain(
        client,
        [
            ("script", {"code": "result = 1"}),
            (
                "artifact",
                lambda made: {
                    "operation": "Add comment",
                    "text": "${node:" + made[0]["id"] + ".file:notes.txt}",
                },
            ),
        ],
    )
    runtime.answers[script["id"]] = script_outcome(
        {"files": [{"path": "notes.txt", "content": "x"}]}
    )
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(client, task, "failed")
    assert run["note"] == "the file notes.txt is damaged"
    row = _execution_row(client, task)
    assert (row["status"], row["note"], row["end_cause"]) == ("failed", run["note"], None)


# ── a guard that fails does not stop the run, and says so on the card ────────────────────────────────


def test_a_guard_whose_action_fails_and_is_told_to_go_on_leaves_its_entry_and_the_run_goes_on(
    client: TestClient,
) -> None:
    """The guard's own action fails; with the fallback ``continue`` the run is not touched (fail open, ADR-060), but the card's activity
    holds an entry of the guard with the reason."""
    from tests.test_guards import _activity, _code_definition, _guard_on

    pipeline = build_pipeline(client, stages=1)
    stage = pipeline["stages"][0][0]
    judge = _code_definition(client, "Judge", "exit 1", purpose="guard")
    _guard_on(
        client,
        pipeline,
        "stage",
        stage["id"],
        consequence="run_action",
        fallback="continue",
        action_id=judge["id"],
    )
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(client, task, "done")
    assert run["note"] is None  # the run was not touched
    (entry,) = _activity(client, task)
    assert entry["data"]["detail"] == "its action failed: Exit code 1; continue"
    assert entry["execution_id"] == run["execution_id"] and entry["actor_kind"] == "system"


# ── the system ended it ──────────────────────────────────────────────────────────────────────────────


def test_an_execution_the_restart_found_running_says_so_in_note_and_cause_and_the_run_of_the_card(
    migrated_settings: Settings,
) -> None:
    import sqlite3

    path = migrated_settings.data_dir / migrated_settings.database_filename
    with TestClient(_create_app(migrated_settings)) as first:
        pipeline = build_pipeline(first, stages=1)
        task = make_task(first)
        _start(first, pipeline, task)
        wait_for_run(first, task, "done")
    with sqlite3.connect(path) as conn:  # what a hard kill leaves behind
        conn.execute("UPDATE pipeline_runs SET status = 'running', note = NULL")
        conn.execute("UPDATE executions SET status = 'running', finished_at = NULL, note = NULL")
    with TestClient(_create_app(migrated_settings)) as second:
        row = _execution_row(second, task)
        assert (row["status"], row["note"], row["end_cause"]) == (
            "stopped",
            "Interrupted by restart",
            "restart",
        )
        run = next(r for r in second.get("/api/runs").json() if r["task_id"] == task["id"])
        assert (run["status"], run["note"]) == ("stopped", "Interrupted by restart")


# ── what still ends without an entry (found by the audit of card #294, not fixed there) ──────────────


def _end_entries(client: TestClient, task: dict[str, Any]) -> list[dict[str, Any]]:
    items = client.get(f"/api/tasks/{task['id']}/activity").json()["items"]
    return [e for e in items if e["kind"] == "end_action"]


@pytest.mark.parametrize(
    ("operation", "action"), [("Archive artifact", "archive"), ("Delete artifact", "delete")]
)
def test_a_failing_end_action_of_a_run_leaves_an_entry_on_the_card(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    operation: str,
    action: str,
) -> None:
    async def broken(task_id: str, action: str, actor: Any) -> None:
        raise ArtifactError(409, "the card is locked (marker 4c1d)")

    # what ArtifactService._end_of_run does for the engine (ADR-111), failing
    monkeypatch.setattr(client.app.state.engine, "on_run_end", broken)  # type: ignore[attr-defined]
    pipeline = build_pipeline(client, stages=1)
    _use(
        client,
        pipeline,
        _definition(
            client,
            "artifact",
            resource="Artifact",
            operation=operation,
            allow_delete=action == "delete",
        ),
    )
    task = make_task(client)
    with caplog.at_level(logging.ERROR):
        _start(client, pipeline, task)
        run = wait_for_run(client, task, "done")
        wait_for_log(caplog, "end action")
        wait_for_entry(client, task)
    (entry,) = _end_entries(client, task)
    assert entry["actor_kind"] == "system"
    assert entry["data"]["action"] == action
    assert entry["data"]["outcome"] == "failed"
    assert entry["data"]["reason"] == "the card is locked (marker 4c1d)"
    assert entry["execution_id"] == run["execution_id"]
    # the run stays as it ended, the card is still there
    assert wait_for_run(client, task, "done")["status"] == "done"
    assert _execution_row(client, task)["status"] == "done"
    assert client.get(f"/api/tasks/{task['id']}").status_code == 200


def test_the_note_of_a_failed_end_action_does_not_show_an_unexpected_error_text(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def broken(task_id: str, action: str, actor: Any) -> None:
        raise RuntimeError("secret-token-9f2 in a traceback")

    monkeypatch.setattr(client.app.state.engine, "on_run_end", broken)  # type: ignore[attr-defined]
    pipeline = build_pipeline(client, stages=1)
    _use(
        client,
        pipeline,
        _definition(client, "artifact", resource="Artifact", operation="Archive artifact"),
    )
    task = make_task(client)
    with caplog.at_level(logging.ERROR):
        _start(client, pipeline, task)
        wait_for_run(client, task, "done")
        wait_for_log(caplog, "end action")
        wait_for_entry(client, task)
    (entry,) = _end_entries(client, task)
    assert entry["data"]["action"] == "archive"
    assert entry["data"]["reason"] == "internal error, see the log"
    assert "secret-token" not in json.dumps(entry)


def test_a_failing_note_of_a_failed_end_action_stays_with_the_log_line(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from openartifact.activity import recorder

    async def broken(task_id: str, action: str, actor: Any) -> None:
        raise RuntimeError("the archive could not be done")

    async def no_entry(*args: Any, **kwargs: Any) -> Any:
        raise OSError("the entry cannot be written")

    monkeypatch.setattr(client.app.state.engine, "on_run_end", broken)  # type: ignore[attr-defined]
    pipeline = build_pipeline(client, stages=1)
    _use(
        client,
        pipeline,
        _definition(client, "artifact", resource="Artifact", operation="Archive artifact"),
    )
    task = make_task(client)
    monkeypatch.setattr(recorder, "record", no_entry)
    with caplog.at_level(logging.ERROR):
        _start(client, pipeline, task)
        run = wait_for_run(client, task, "done")
        wait_for_log(caplog, "could not be noted")
    assert run["status"] == "done"
    assert _end_entries(client, task) == []


def wait_for_entry(client: TestClient, task: dict[str, Any], timeout: float = 5.0) -> None:
    import time

    deadline = time.monotonic() + timeout
    while not _end_entries(client, task):
        if time.monotonic() > deadline:
            raise AssertionError("the end action's entry was never written")
        time.sleep(0.02)


def wait_for_log(caplog: pytest.LogCaptureFixture, text: str, timeout: float = 5.0) -> None:
    import time

    deadline = time.monotonic() + timeout
    while text not in caplog.text:
        if time.monotonic() > deadline:
            raise AssertionError(f"{text!r} was never logged")
        time.sleep(0.02)


@pytest.mark.xfail(
    strict=True,
    reason=(
        "GAP found by the audit of card #294: a pass of the background cleaner that fails (Cleaner.loop) is only logged; the status the "
        "Data page reads and the event stream say nothing, so the owner sees an old 'last clean' and no reason."
    ),
)
def test_a_failing_background_cleaning_pass_shows_its_error_in_the_status_or_the_stream(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openartifact.engine import storage

    marker = "the disk said no (marker 8f3a)"

    async def broken(*args: Any, **kwargs: Any) -> Any:
        raise OSError(marker)

    async def always_due(*args: Any, **kwargs: Any) -> bool:
        return True

    cleaner: Cleaner = client.app.state.storage  # type: ignore[attr-defined]
    bus = client.app.state.event_bus  # type: ignore[attr-defined]
    monkeypatch.setattr(storage, "clean", broken)
    monkeypatch.setattr(cleaner, "due", always_due)
    monkeypatch.setattr(cleaner, "_check", 0.01)
    queue = bus.subscribe()

    async def one_second_of_the_loop() -> str:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(cleaner.loop(), timeout=0.3)
        seen = []
        while not queue.empty():
            seen.append(queue.get_nowait())
        return json.dumps(
            [await cleaner.status(), [getattr(e, "data", None) for e in seen]], default=str
        )

    try:
        assert client.portal is not None
        shown = client.portal.call(one_second_of_the_loop)
    finally:
        bus.unsubscribe(queue)
    assert marker in shown  # the reason is somewhere the owner can read it
