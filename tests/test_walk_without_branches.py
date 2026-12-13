"""A pipeline without an If or a Switch between its stages is walked, listed and replayed as before (ADR-168).

These tests hold what every reader of the order of a pipeline sees for such a pipeline: the entries, the rows of the stage status, the place the
run row keeps, the starts that are refused, the places of an action and the path the flow replay draws. They were written before the order of a
pipeline became a graph and must stay green through that change.
"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.helpers import (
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
    wait_for_run,
)
from tests.test_engine import _call


def _statuses(run: dict[str, Any]) -> list[tuple[str, str]]:
    return [(s["name"], s["status"]) for s in run["stages"]]


def _start(client: TestClient, pipeline: dict[str, Any], task: dict[str, Any], **at: Any) -> None:
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"], **at)


def _failing(client: TestClient, pipeline: dict[str, Any], index: int) -> None:
    """The action of stage ``index`` runs an action definition that fails."""
    link(
        client,
        pipeline,
        pipeline["stages"][index][1],
        build_definition(client, f"Bad {index}", output="fail", fail_enabled=True),
    )


def _flow(client: TestClient, task: dict[str, Any]) -> dict[str, Any]:
    execution = client.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]
    response = client.get(f"/api/tasks/{task['id']}/executions/{execution['id']}/flow")
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def test_a_run_through_three_stages_passes_every_row_and_rests_at_the_last_stage(
    client: TestClient,
) -> None:
    pipeline, task = build_pipeline(client, stages=3), make_task(client)
    _start(client, pipeline, task)
    run = wait_for_run(client, task, "done")
    assert _statuses(run) == [("Stage 1", "passed"), ("Stage 2", "passed"), ("Stage 3", "passed")]
    assert (run["stage_name"], run["stage_id"]) == ("Stage 3", pipeline["stages"][2][0]["id"])
    assert run["action_id"] == pipeline["stages"][2][1]["id"]
    assert [s["id"] for s in run["stages"]] == [s["id"] for s, _ in pipeline["stages"]]


def test_a_failed_run_leaves_the_stages_behind_it_pending_and_a_restart_marks_what_did_not_pass(
    client: TestClient,
) -> None:
    pipeline, task = build_pipeline(client, stages=3), make_task(client)
    _failing(client, pipeline, 1)
    _start(client, pipeline, task)
    run = wait_for_run(client, task, "failed")
    assert _statuses(run) == [("Stage 1", "passed"), ("Stage 2", "failed"), ("Stage 3", "pending")]
    assert run["stage_name"] == "Stage 2"
    # a start at the third stage: the first one passed earlier, the second did not
    _start(client, pipeline, task, stage_id=pipeline["stages"][2][0]["id"])
    run = wait_for_run(client, task, "done")
    assert _statuses(run) == [("Stage 1", "passed"), ("Stage 2", "skipped"), ("Stage 3", "passed")]


def test_a_start_at_the_middle_stage_skips_the_first_and_runs_the_rest(client: TestClient) -> None:
    pipeline, task = build_pipeline(client, stages=3), make_task(client)
    _start(client, pipeline, task, stage_id=pipeline["stages"][1][0]["id"])
    run = wait_for_run(client, task, "done")
    assert _statuses(run) == [("Stage 1", "skipped"), ("Stage 2", "passed"), ("Stage 3", "passed")]


def test_a_dry_run_after_a_dry_run_has_the_same_rows_and_forgets_what_passed_before(
    client: TestClient,
) -> None:
    pipeline, task = build_pipeline(client, stages=2), make_task(client)
    _start(client, pipeline, task, dry_run=True)
    wait_for_run(client, task, "done")
    _start(client, pipeline, task, stage_id=pipeline["stages"][1][0]["id"], dry_run=True)
    run = wait_for_run(client, task, "done")
    assert run["dry_run"] is True
    assert _statuses(run) == [("Stage 1", "skipped"), ("Stage 2", "passed")]


def test_a_pipeline_node_is_a_row_of_its_own_and_the_run_rests_at_it(client: TestClient) -> None:
    outer, inner = build_pipeline(client, stages=1), build_pipeline(client, stages=1)
    _call(client, outer, inner)
    task = make_task(client)
    _start(client, outer, task)
    run = wait_for_run(client, task, "done")
    assert _statuses(run) == [("Stage 1", "passed"), ("Flow", "passed")]


def test_a_loop_between_two_stages_is_walked_once_and_a_stage_off_the_line_is_not_part(
    client: TestClient,
) -> None:
    pipeline, task = build_pipeline(client, stages=2), make_task(client)
    first, second = pipeline["stages"][0][0], pipeline["stages"][1][0]
    complete = kind_of(client, pipeline, "complete")
    graph = client.get(graph_url(pipeline)).json()
    last = next(e for e in graph["edges"] if e["target_id"] == complete["id"])
    client.delete(f"{graph_url(pipeline)}/edges/{last['id']}").raise_for_status()
    connect(client, pipeline, second, "end", first, "start")  # the second leads back to the first
    lonely = node(client, pipeline, "stage", name="Lonely")
    chain = client.get(f"{graph_url(pipeline)}/stages").json()
    assert [e["name"] for e in chain] == ["Stage 1", "Stage 2"]
    _start(client, pipeline, task)
    run = wait_for_run(client, task, "done")
    assert _statuses(run) == [("Stage 1", "passed"), ("Stage 2", "passed")]
    refused = client.post(
        f"/api/tasks/{task['id']}/run",
        json={"pipeline_id": pipeline["id"], "stage_id": lonely["id"]},
    )
    assert refused.status_code == 422 and "not part of the pipeline" in refused.text


def test_a_run_whose_last_stage_has_no_connection_after_it_is_done(client: TestClient) -> None:
    pipeline, task = build_pipeline(client, stages=2), make_task(client)
    complete = kind_of(client, pipeline, "complete")
    graph = client.get(graph_url(pipeline)).json()
    last = next(e for e in graph["edges"] if e["target_id"] == complete["id"])
    client.delete(f"{graph_url(pipeline)}/edges/{last['id']}").raise_for_status()
    _start(client, pipeline, task)
    run = wait_for_run(client, task, "done")
    assert _statuses(run) == [("Stage 1", "passed"), ("Stage 2", "passed")]


def test_a_pipeline_that_leads_from_its_trigger_to_nothing_cannot_be_started(
    client: TestClient,
) -> None:
    pipeline = post(client, "/api/pipelines", name="Empty")
    task = make_task(client)
    refused = client.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]})
    assert refused.status_code == 422 and "no stages" in refused.text
    assert client.get(f"{graph_url(pipeline)}/stages").json() == []


def test_the_stages_of_a_pipeline_list_their_actions_and_the_first_one(client: TestClient) -> None:
    pipeline = build_pipeline(client, stages=2)
    chain = client.get(f"{graph_url(pipeline)}/stages").json()
    assert chain == [
        {
            "id": stage["id"],
            "kind": "stage",
            "name": stage["name"],
            "first_action_id": action["id"],
            "actions": [{"id": action["id"], "name": action["name"]}],
        }
        for stage, action in pipeline["stages"]
    ]


def test_the_flow_of_a_run_names_the_nodes_it_walked_and_those_before_the_start(
    client: TestClient,
) -> None:
    pipeline, task = build_pipeline(client, stages=3), make_task(client)
    (s1, a1), (s2, a2), (s3, a3) = pipeline["stages"]
    complete = kind_of(client, pipeline, "complete")
    trigger = kind_of(client, pipeline, "trigger")
    _start(client, pipeline, task, stage_id=s2["id"])
    wait_for_run(client, task, "done")
    visit = _flow(client, task)["visits"][0]
    assert visit["skipped_nodes"] == [s1["id"], a1["id"]]
    assert visit["nodes"] == [s2["id"], a2["id"], s3["id"], a3["id"], complete["id"]]
    assert visit["outcome"] == "pass"
    _start(client, pipeline, task)
    wait_for_run(client, task, "done")
    visit = _flow(client, task)["visits"][0]
    assert visit["skipped_nodes"] == []
    assert visit["nodes"] == [
        trigger["id"], s1["id"], a1["id"], s2["id"], a2["id"], s3["id"], a3["id"], complete["id"]
    ]  # fmt: skip


def test_the_run_row_of_a_stopped_run_stays_at_its_stage(client: TestClient) -> None:
    pipeline = build_pipeline(client, stages=2)
    task = make_task(client)
    _failing(client, pipeline, 0)
    _start(client, pipeline, task)
    wait_for_run(client, task, "failed")
    row = run_of(client, task)
    assert (row["stage_name"], row["status"]) == ("Stage 1", "failed")
