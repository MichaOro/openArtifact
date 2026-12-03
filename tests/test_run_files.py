"""The carrier of the files of an execution (ADR-119): files a Code node returns stay for the execution that made them and are gone when it ends,
whatever the end was; the limits; what is stored; the sweep at the start of the application."""

from __future__ import annotations

import asyncio
import hashlib
import sqlite3
import zlib
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import run_files
from openartifact.models import RunFile
from openartifact.runtime.base import Job
from openartifact.runtime.protocol import JobOutcome
from tests.helpers import make_task, post, run_of, wait_for_run, wait_until
from tests.script_support import ScriptedRuntime, chain, script_outcome, use_runtime
from tests.test_approval import api  # noqa: F401  (a client with a token: a question needs one)


async def _rows_async(client: TestClient) -> list[RunFile]:
    async with client.app.state.engine._session() as session:  # type: ignore[attr-defined]
        return list((await session.execute(select(RunFile).order_by(RunFile.path))).scalars())


def _rows(client: TestClient) -> list[RunFile]:
    return client.portal.call(lambda: _rows_async(client))  # type: ignore[union-attr]


# ── what is stored ───────────────────────────────────────────────────


def test_a_file_is_stored_compressed_and_comes_back_as_it_was() -> None:
    text = "x" * 10_000 + "ä"
    blob = run_files.pack(text)
    raw = text.encode()
    assert len(blob) < 200, "compressed"
    assert zlib.decompress(blob) == raw
    assert run_files.unpack(blob, len(raw), hashlib.sha256(raw).hexdigest()) == text


def test_a_stored_file_that_is_damaged_is_refused_not_read() -> None:
    raw = b"hello"
    sha = hashlib.sha256(raw).hexdigest()
    with pytest.raises(run_files.FileStoreError, match="does not match its checksum"):
        run_files.unpack(zlib.compress(b"hellp"), 5, sha)
    with pytest.raises(run_files.FileStoreError, match="does not match its checksum"):
        run_files.unpack(zlib.compress(raw), 99, sha)
    with pytest.raises(run_files.FileStoreError, match="is damaged"):
        run_files.unpack(b"not zlib", 5, sha)


def test_a_bomb_is_never_inflated_beyond_the_size_that_was_stored() -> None:
    bomb = zlib.compress(b"0" * 50_000_000)
    with pytest.raises(run_files.FileStoreError, match="does not match its checksum"):
        run_files.unpack(bomb, 10, hashlib.sha256(b"0" * 10).hexdigest())


# ── in a real execution (the runner is a stand-in) ────────────────────


def _scripts(
    client: TestClient, count: int = 2
) -> tuple[dict[str, Any], list[dict[str, Any]], ScriptedRuntime]:
    runtime = ScriptedRuntime()
    use_runtime(client, runtime)
    pipeline, _, nodes = chain(
        client, [("script", {"code": f"result = {i}"}) for i in range(count)]
    )
    return pipeline, nodes, runtime


def _run(client: TestClient, pipeline: dict[str, Any]) -> dict[str, Any]:
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    return task


def test_the_files_are_there_while_the_execution_runs_and_gone_when_it_is_done(
    client: TestClient,
) -> None:
    pipeline, nodes, runtime = _scripts(client)
    seen: list[list[tuple[str, str, int, str]]] = []

    async def second(job: Job) -> JobOutcome:
        seen.append([(r.path, r.node_id, r.size, r.sha256) for r in await _rows_async(client)])
        return script_outcome({})

    runtime.answers[nodes[0]["id"]] = script_outcome(
        {"files": [{"path": "a/one.txt", "content": "1"}, {"path": "two.md", "content": "två"}]}
    )
    runtime.answers[nodes[1]["id"]] = second
    task = _run(client, pipeline)
    run = wait_for_run(client, task, "done")
    assert seen == [
        [
            ("a/one.txt", nodes[0]["id"], 1, hashlib.sha256(b"1").hexdigest()),
            ("two.md", nodes[0]["id"], 4, hashlib.sha256("två".encode()).hexdigest()),
        ]
    ], "the second node ran while the first node's files were kept"
    assert _rows(client) == [], "the execution ended: nothing is left"
    step = next(r for r in run["node_results"] if r["node_id"] == nodes[0]["id"])
    assert [f["path"] for f in step["data"]["files"]] == ["a/one.txt", "two.md"]
    assert "två" not in str(step), "the step keeps names, sizes and checksums, never the text"


def test_a_script_that_writes_but_does_not_return_files_leaves_none(client: TestClient) -> None:
    pipeline, nodes, runtime = _scripts(client, 1)
    probe: list[int] = []

    async def only(job: Job) -> JobOutcome:
        probe.append(len(await _rows_async(client)))
        return script_outcome({"output": "wrote hello.txt but did not return it"})

    runtime.answers[nodes[0]["id"]] = only
    task = _run(client, pipeline)
    run = wait_for_run(client, task, "done")
    step = run["node_results"][-1] if run["node_results"][-1]["kind"] == "script" else None
    assert step is None or step["data"]["files"] == []
    assert probe == [0] and _rows(client) == []


def test_a_failing_node_ends_the_execution_and_its_files_are_gone(client: TestClient) -> None:
    pipeline, nodes, runtime = _scripts(client)
    runtime.answers[nodes[0]["id"]] = script_outcome(
        {"files": [{"path": "kept.txt", "content": "while it runs"}]}
    )
    seen: list[int] = []

    async def fails(job: Job) -> JobOutcome:
        seen.append(len(await _rows_async(client)))
        return JobOutcome(exit_code=1, result=None)

    runtime.answers[nodes[1]["id"]] = fails
    task = _run(client, pipeline)
    run = wait_for_run(client, task, "failed")
    assert seen == [1] and run["status"] == "failed"
    assert _rows(client) == []


def test_a_stopped_execution_leaves_no_files(client: TestClient) -> None:
    pipeline, nodes, runtime = _scripts(client)
    runtime.answers[nodes[0]["id"]] = script_outcome(
        {"files": [{"path": "kept.txt", "content": "x"}]}
    )
    waiting = asyncio.Event
    started: list[bool] = []

    async def hangs(job: Job) -> JobOutcome:
        started.append(True)
        await waiting().wait()  # until the run is stopped (the job is cancelled)
        raise AssertionError("not reached")

    runtime.answers[nodes[1]["id"]] = hangs
    task = _run(client, pipeline)
    wait_until(lambda: started, bool)
    assert len(_rows(client)) == 1, "the first node's file is kept while the second runs"
    stopped = post(client, f"/api/tasks/{task['id']}/run/stop")
    assert stopped["status"] == "stopped"
    assert _rows(client) == []


def _running_execution(client: TestClient) -> tuple[str, dict[str, Any]]:
    """An execution that stays running (its node hangs): its id and the task."""
    pipeline, nodes, runtime = _scripts(client, 1)
    started: list[bool] = []

    async def hangs(job: Job) -> JobOutcome:
        started.append(True)
        await asyncio.Event().wait()
        raise AssertionError("not reached")

    runtime.answers[nodes[0]["id"]] = hangs
    task = _run(client, pipeline)
    wait_until(lambda: started, bool)
    execution = client.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]
    return str(execution["id"]), task


def _keep(
    client: TestClient, execution_id: str, node_id: str, files: list[tuple[str, str]], **limits: int
) -> None:
    from openartifact.engine.results import FileLimits, ResultFile

    async def go() -> None:
        async with client.app.state.engine._session() as session:  # type: ignore[attr-defined]
            await run_files.keep(
                session,
                execution_id,
                node_id,
                1,
                [ResultFile(p, c) for p, c in files],
                FileLimits(**limits),
            )
            await session.commit()

    client.portal.call(go)  # type: ignore[union-attr]


def test_a_node_that_runs_again_replaces_its_files_with_its_newest(client: TestClient) -> None:
    execution_id, task = _running_execution(client)
    node_a, node_b = "a" * 36, "b" * 36
    _keep(client, execution_id, node_a, [("old.txt", "1"), ("keep.txt", "2")])
    _keep(client, execution_id, node_b, [("other.txt", "3")])
    _keep(client, execution_id, node_a, [("new.txt", "4")])
    assert [(r.node_id[0], r.path) for r in _rows(client)] == [("a", "new.txt"), ("b", "other.txt")]
    _keep(client, execution_id, node_a, [])  # it ran again and returned nothing
    assert [r.path for r in _rows(client)] == ["other.txt"]
    post(client, f"/api/tasks/{task['id']}/run/stop")


def test_the_files_of_one_execution_are_limited_and_the_refusal_says_by_how_much(
    client: TestClient,
) -> None:
    execution_id, task = _running_execution(client)
    _keep(client, execution_id, "a" * 36, [("a.txt", "x" * 600)], max_execution_bytes=1000)
    with pytest.raises(
        run_files.FileStoreError, match=r"more than the 1000 bytes an execution may keep"
    ) as refused:
        _keep(client, execution_id, "b" * 36, [("b.txt", "y" * 500)], max_execution_bytes=1000)
    assert "600 bytes are kept by other nodes" in str(refused.value)
    assert "OPENARTIFACT_RUN_FILES_MAX_EXECUTION_BYTES" in str(refused.value)
    assert [r.path for r in _rows(client)] == ["a.txt"], "nothing of the refused node was stored"
    _keep(client, execution_id, "a" * 36, [("a2.txt", "z" * 900)], max_execution_bytes=1000)
    assert [r.path for r in _rows(client)] == ["a2.txt"], (
        "a node's own earlier files do not count against it"
    )
    post(client, f"/api/tasks/{task['id']}/run/stop")


def test_a_node_whose_files_pass_the_executions_limit_fails_with_the_reason(
    client: TestClient,
) -> None:
    from dataclasses import replace

    from openartifact.engine.results import FileLimits

    engine = client.app.state.engine  # type: ignore[attr-defined]
    pipeline, nodes, runtime = _scripts(client)
    engine._limits = replace(engine._limits, files=FileLimits(max_execution_bytes=1500))
    runtime.answers[nodes[0]["id"]] = script_outcome(
        {"files": [{"path": "a.txt", "content": "a" * 1000}]}
    )
    runtime.answers[nodes[1]["id"]] = script_outcome(
        {"files": [{"path": "b.txt", "content": "b" * 1000}]}
    )
    run = wait_for_run(client, _run(client, pipeline), "failed")
    step = next(r for r in run["node_results"] if r["node_id"] == nodes[1]["id"])
    assert step["outcome"] == "fail" and step["error_kind"] == "result_invalid"
    assert "an execution may keep" in step["reason"]
    assert _rows(client) == []


# ── a restart ────────────────────────────────────────────────────────


def _insert(settings: Settings, execution_id: str, name: str) -> None:
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        db.execute(
            "INSERT INTO run_files (id, execution_id, node_id, seq, path, size, sha256, content, created_at) "
            "VALUES (?, ?, ?, 1, ?, 1, ?, ?, '2026-12-01 10:00:00')",
            (
                name.ljust(36, "0"),
                execution_id,
                "n" * 36,
                f"{name}.txt",
                "0" * 64,
                zlib.compress(b"x"),
            ),
        )


def _files_in_database(settings: Settings) -> list[str]:
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        return [r[0] for r in db.execute("SELECT path FROM run_files ORDER BY path")]


def test_files_left_by_executions_that_ended_are_removed_when_the_application_starts(
    migrated_settings: Settings,
) -> None:
    with TestClient(_create_app(migrated_settings)) as first:
        pipeline, nodes, runtime = _scripts(first, 1)
        runtime.answers[nodes[0]["id"]] = script_outcome({})
        done = _run(first, pipeline)
        wait_for_run(first, done, "done")
        execution = first.get(f"/api/tasks/{done['id']}/executions").json()["items"][0]
    # a crash between the end of an execution and the removal of its files, and a file of a run that was still going
    _insert(migrated_settings, str(execution["id"]), "orphan")
    with TestClient(_create_app(migrated_settings)) as second:
        assert _files_in_database(migrated_settings) == [], (
            "removed by the start of the application"
        )
        assert second.get(f"/api/tasks/{done['id']}/executions").status_code == 200


def test_a_restart_that_interrupts_a_running_execution_leaves_no_file_behind(
    migrated_settings: Settings,
) -> None:
    with TestClient(_create_app(migrated_settings)) as first:
        execution_id, task = _running_execution(first)
        _insert(migrated_settings, execution_id, "running")
        assert _files_in_database(migrated_settings) == ["running.txt"]
    with TestClient(_create_app(migrated_settings)) as second:
        run = run_of(second, task)
        assert (run["status"], run["note"]) == ("stopped", "Interrupted by restart")
        assert _files_in_database(migrated_settings) == []


def test_deleting_the_execution_takes_its_files_with_it_by_cascade(
    migrated_settings: Settings,
) -> None:
    with TestClient(_create_app(migrated_settings)) as client:
        pipeline, nodes, runtime = _scripts(client, 1)
        runtime.answers[nodes[0]["id"]] = script_outcome({})
        task = _run(client, pipeline)
        wait_for_run(client, task, "done")
        execution = client.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]
        _insert(migrated_settings, str(execution["id"]), "cascade")
        assert _files_in_database(migrated_settings) == ["cascade.txt"]
        deleted = client.delete(f"/api/tasks/{task['id']}/executions/{execution['id']}")
        assert deleted.status_code in (200, 204), deleted.text
        assert _files_in_database(migrated_settings) == []


# ── a question to a person ends the execution: its files do not survive it ──────────────────────────


def test_a_question_ends_the_execution_and_the_files_with_it_the_answer_run_says_so_clearly(
    api: TestClient,  # noqa: F811
) -> None:
    from tests.test_approval import _comments, _decide

    runtime = ScriptedRuntime()
    use_runtime(api, runtime)
    pipeline, _, (script, _ask, _after) = chain(
        api,
        [
            ("script", {"code": "result = 1"}),
            ("artifact", {"operation": "Ask yes or no", "text": "Go on?"}),
            (
                "artifact",
                lambda made: {
                    "operation": "Add comment",
                    "text": f"read: ${{node:{made[0]['id']}.file:hello.txt}}",
                },
            ),
        ],
    )
    runtime.answers[script["id"]] = script_outcome(
        {"files": [{"path": "hello.txt", "content": "Hello"}]}
    )
    task = make_task(api)
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    first = wait_for_run(api, task, "done")
    assert "Waiting for the answer" in (first["note"] or "")
    assert _rows(api) == [], "the asking run is an execution that ended: its files are gone"
    (question,) = [c for c in _comments(api, task) if c["kind"] == "question"]
    assert _decide(api, task, question, decision="approve").status_code == 201
    second = wait_for_run(api, task, "failed", lambda r: r["execution_id"] != first["execution_id"])
    step = next(
        r for r in second["node_results"] if r["kind"] == "artifact" and r["outcome"] == "fail"
    )
    assert step["error_kind"] == "invalid_input"
    assert 'returned no file "hello.txt": it has none in this execution' in step["reason"]
    assert "which a question to a person also does" in step["reason"]
    assert [c["body"] for c in _comments(api, task) if c["kind"] == "comment"] == []
    assert _rows(api) == []
