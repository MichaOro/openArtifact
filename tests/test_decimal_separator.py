"""The personal setting *Decimal separator* (card #454) frozen with a run: the snapshot keeps the character the run started with, and a node reads
it from its ``RunView`` (the comparison of the If node takes it from there, card #450). The evaluation itself is not changed here."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.engine import branching, decimal_separator
from openartifact.engine.context import RunView
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    kind_of,
    link,
    make_task,
    node,
    post,
    slow_pipeline,
    wait_for_run,
)

PERSONAL = "/api/settings/personal"


def test_a_run_view_has_the_point_unless_the_runner_says_otherwise() -> None:
    assert RunView().decimal_separator == "."
    assert RunView(decimal_separator=",").decimal_separator == ","


@pytest.mark.parametrize(
    ("snapshot", "expected"),
    [
        ({}, "."),  # a snapshot of before the setting
        ({"decimal_separator": ","}, ","),
        ({"decimal_separator": "."}, "."),
        ({"decimal_separator": ";"}, "."),  # a hand-edited value: the default
        ({"decimal_separator": None}, "."),
        ({"decimal_separator": 1}, "."),
    ],
)
def test_the_separator_a_snapshot_froze_is_read_with_the_point_as_default(
    snapshot: dict[str, Any], expected: str
) -> None:
    assert decimal_separator.of_snapshot(snapshot) == expected


def _snapshot(client: TestClient) -> dict[str, Any]:
    settings = client.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        (text,) = db.execute("SELECT snapshot FROM pipeline_runs").fetchone()
    return json.loads(text)  # type: ignore[no-any-return]


def test_a_run_freezes_the_separator_at_its_start_and_a_later_change_does_not_touch_it(
    client: TestClient,
) -> None:
    client.put(PERSONAL, json={"decimal_separator": ","}).raise_for_status()
    pipeline = slow_pipeline(client, seconds=30)
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, "running")
    client.put(PERSONAL, json={"decimal_separator": "."}).raise_for_status()
    assert _snapshot(client)["decimal_separator"] == ","
    client.post(f"/api/tasks/{task['id']}/run/stop")


def test_a_run_started_without_the_setting_freezes_the_point(client: TestClient) -> None:
    pipeline = slow_pipeline(client, seconds=30)
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, "running")
    assert _snapshot(client)["decimal_separator"] == "."
    client.post(f"/api/tasks/{task['id']}/run/stop")


def test_the_if_node_of_a_running_run_reads_the_frozen_separator_not_the_changed_setting(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []
    original = branching.evaluate_if

    def spy(config: dict[str, Any], view: RunView) -> Any:
        seen.append(view.decimal_separator)
        return original(config, view)

    monkeypatch.setattr("openartifact.engine.executors.evaluate_if", spy)
    client.put(PERSONAL, json={"decimal_separator": ","}).raise_for_status()
    pipeline = build_pipeline(client, stages=1)
    action = post(client, "/api/actions", name="Decide")
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    wait = node(client, action, "timer", seconds=2)
    decide = node(
        client,
        action,
        "if",
        name="Decide",
        config={"left_1": "a", "operator_1": "equals", "right_1": "a"},
    )
    connect(client, action, trigger, "out", wait, "in")
    connect(client, action, wait, "out", decide, "in")
    connect(client, action, decide, "yes", output, "pass")
    link(client, pipeline, pipeline["stages"][0][1], action)
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, "running")
    client.put(PERSONAL, json={"decimal_separator": "."}).raise_for_status()  # while it waits
    wait_for_run(client, task, "done")
    assert seen == [","]
