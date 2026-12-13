"""An action whose entry fails leaves a step and a visit in the flow (ADR-146).

The inputs of an action that cannot be bound (a reference to a field that does not exist) fail the action before a node of it runs. That
failure is recorded as a step of the action's Trigger, where the inputs are declared, so that the flow shows a visit for the action that ends
with *fail*, counts the error edge it leaves by and shows the reason at the node like any other failure.
"""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from tests.helpers import connect, kind_of, make_task, post, run_of, wait_for_run
from tests.test_text_handover import _action, _pipeline


@pytest.fixture
def entry_client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    with TestClient(_create_app(migrated_settings)) as client:
        yield client


def _loop(client: TestClient) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """A -> B, B takes its input from a field of A that does not exist and leaves by its error output, back to A."""
    a = _action(client, "A", ["x"], {"x": "fine"})
    b = _action(client, "B", ["x"], {"x": "${input.x}"})
    pipeline, placed = _pipeline(client, [(a, {"x": "text"}), (b, {"x": "${{{0}.data.missing}}"})])
    connect(client, pipeline, placed[1], "error", placed[0], "in")
    return pipeline, placed[0], placed[1]


def test_a_failed_entry_is_a_step_and_a_visit_with_the_reason_and_a_counted_error_edge(
    entry_client: TestClient,
) -> None:
    assert entry_client.put("/api/settings/run-limits", json={"max_steps": 10}).status_code == 200
    pipeline, a, b = _loop(entry_client)
    task = make_task(entry_client)
    post(entry_client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(entry_client, task, "failed")
    assert run["note"] == (
        "The pipeline does not come to an end: more than 10 steps (Settings > Personal > Execution)"
    )
    execution_id = run_of(entry_client, task)["execution_id"]
    base = f"/api/tasks/{task['id']}/executions/{execution_id}"
    reason = f"B: input 'x': ${{node:{a['id']}.data.missing}}: the data of node \"Action\" has no 'missing'"
    failed = [
        s for s in run["node_results"] if s["action_id"] == b["id"] and s["outcome"] == "fail"
    ]
    assert failed, "the failed entry left no step"
    assert {(s["kind"], s["error_kind"], s["reason"]) for s in failed} == {
        ("trigger", "invalid_input", reason)
    }

    flow = entry_client.get(f"{base}/flow").json()
    definition_b = next(
        n["definition_id"] for n in flow["graphs"][pipeline["id"]]["nodes"] if n["id"] == b["id"]
    )
    visits = [v for v in flow["visits"] if v["graph_id"] == definition_b]
    assert len(visits) == len(failed)
    assert {(v["outcome"], v["left_port"], v["entered_via"]["node_id"]) for v in visits} == {
        ("fail", "error", b["id"])
    }
    root = flow["visits"][0]
    error_edge = next(
        e for e in root["edges"] if e["source_id"] == b["id"] and e["source_port"] == "error"
    )
    assert error_edge["count"] == len(failed)  # the way back to A is counted once for every round
    assert kind_of(entry_client, pipeline, "trigger")["id"] in root["nodes"]
