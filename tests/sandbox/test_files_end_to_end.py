"""The files of an execution against real containers (ADR-119): one Code node returns a file, a second one in a container of its own opens it,
and an Artifact node writes what it printed as a comment on the card. Application, engine, carrier, runner, Docker."""

# ruff: noqa: F811
# The fixtures `sandboxed` and `threaded_runner` come from the end-to-end sandbox tests and are used by name.
from __future__ import annotations

import sqlite3
from typing import Any

from fastapi.testclient import TestClient

from openartifact.config import Settings
from tests.helpers import make_task, post, wait_for_run
from tests.sandbox.test_engine_sandbox import sandboxed, threaded_runner  # noqa: F401  (fixtures)
from tests.script_support import chain


def _ref(node_id: str, path: str) -> str:
    return f"${{node:{node_id}.file:{path}}}"


def _comments(client: TestClient, task: dict[str, Any]) -> list[str]:
    return [c["body"] for c in client.get(f"/api/tasks/{task['id']}/comments").json()]


def _stored_files(settings: Settings) -> int:
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        return int(db.execute("SELECT COUNT(*) FROM run_files").fetchone()[0])


def test_a_file_made_in_one_container_is_opened_in_the_next_and_commented_on_the_card(
    sandboxed: TestClient,
    migrated_settings: Settings,
) -> None:
    pipeline, _, (first, second, _comment) = chain(
        sandboxed,
        [
            (
                "script",
                {
                    "code": "result = {'files': [{'path': 'hello.txt', 'content': 'Hello from the first container\\n'},"
                    " {'path': 'docs/second.txt', 'content': 'Second file'}]}"
                },
            ),
            (
                "script",
                lambda made: {
                    "input_files": f"{_ref(made[0]['id'], 'hello.txt')}\nextra/two.txt = {_ref(made[0]['id'], 'docs/second.txt')}",
                    "code": "print(open('in/hello.txt', encoding='utf-8').read().strip(), '+', open('in/extra/two.txt').read())",
                },
            ),
            (
                "artifact",
                lambda made: {
                    "operation": "Add comment",
                    "text": f"The second container read: ${{node:{made[1]['id']}.output}}",
                },
            ),
        ],
    )
    task = make_task(sandboxed)
    post(sandboxed, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(sandboxed, task, "done", timeout=120)
    assert _comments(sandboxed, task) == [
        "The second container read: Hello from the first container + Second file"
    ]
    made = next(r for r in run["node_results"] if r["node_id"] == first["id"])
    assert (
        (made["reason"] is None
        and [f["path"] for f in made["data"]["files"]]
        == [
            "docs/second.txt",
            "hello.txt",
        ])
        or [f["path"] for f in made["data"]["files"]] == ["hello.txt", "docs/second.txt"]
    )
    assert _stored_files(migrated_settings) == 0, "the execution ended: the carrier is empty"
    assert second["id"] in {r["node_id"] for r in run["node_results"]}


def test_a_script_that_cannot_return_a_path_it_may_not_has_no_file_for_the_next_node_and_the_carrier_stays_empty(
    sandboxed: TestClient,
    migrated_settings: Settings,
) -> None:
    pipeline, _, _nodes = chain(
        sandboxed,
        [("script", {"code": "result = {'files': [{'path': '../escape.txt', 'content': 'x'}]}"})],
    )
    task = make_task(sandboxed)
    post(sandboxed, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(sandboxed, task, "failed", timeout=120)
    step = next(r for r in run["node_results"] if r["kind"] == "script")
    assert step["error_kind"] == "result_invalid" and "'..'" in step["reason"]
    assert _stored_files(migrated_settings) == 0
