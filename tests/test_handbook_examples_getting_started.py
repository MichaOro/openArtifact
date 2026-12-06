"""The chapter ``docs/handbook/getting-started.md``: its front matter follows the contract, the action and the pipeline it builds are built by this
test and give the output the page states, and the messages it quotes are the ones the application gives."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from tests.handbook_examples import check_page, examples
from tests.handbook_pipeline_example import (
    build_action,
    check_observed,
    run_action,
    wiring,
)
from tests.helpers import build_pipeline, graph_url, link, make_task, post, wait_for_run

ROOT = Path(__file__).parent.parent
PAGE = ROOT / "docs" / "handbook" / "getting-started.md"
TEXT = PAGE.read_text(encoding="utf-8")
EXAMPLES = examples(PAGE)
TITLE = "Write the release notes"


def test_the_front_matter_follows_the_contract_of_the_handbook() -> None:
    meta = check_page(PAGE)
    assert (meta["id"], meta["since"]) == ("getting-started", "0.1.0")


def test_the_action_of_the_page_gives_the_output_the_page_states(client: TestClient) -> None:
    action = build_action(client, EXAMPLES["hello"], {"Greeting": ("set", {})}, "Hello")
    run = run_action(client, action, title=TITLE)
    assert check_observed(EXAMPLES["hello"], run) == 1
    assert TITLE in TEXT


def test_the_pipeline_of_the_page_is_the_one_the_editor_makes(client: TestClient) -> None:
    """The four connections of the page are exactly the ones of a pipeline with one stage and one action that runs ``Hello``."""
    action = build_action(client, EXAMPLES["hello"], {"Greeting": ("set", {})}, "Hello")
    pipeline = build_pipeline(client, stages=1, stage_name="Stage")
    link(client, pipeline, pipeline["stages"][0][1], action)
    graph = client.get(graph_url(pipeline)).json()
    name = {n["id"]: "Hello" if n["kind"] == "action" else n["name"] for n in graph["nodes"]}
    made = {
        (name[e["source_id"]], e["source_port"], name[e["target_id"]], e["target_port"])
        for e in graph["edges"]
    }
    assert made == set(wiring(EXAMPLES["first-pipeline"].code))
    assert {"Trigger", "Stage", "Hello", "Complete"} == set(name.values())


def test_a_start_is_recorded_each_time_and_an_action_without_a_definition_leaves_no_step(
    client: TestClient,
) -> None:
    """Section 5 and the list "When it does not work": every start is an execution, and an empty action passes at once."""
    pipeline = build_pipeline(client, stages=1)
    task = make_task(client, TITLE)
    for _ in range(2):
        post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
        run = wait_for_run(client, task, "done")
        assert run["node_results"] == []
    executions = client.get(f"/api/tasks/{task['id']}/executions").json()
    assert sorted(e["number"] for e in executions["items"]) == [1, 2]
    assert {e["started_by"] for e in executions["items"]} == {"user"}


def test_a_start_without_a_pipeline_is_refused_with_the_message_of_the_page(
    client: TestClient,
) -> None:
    task = make_task(client, TITLE)
    answer = client.post(f"/api/tasks/{task['id']}/run", json={})
    assert answer.status_code == 422
    assert answer.json()["detail"] == "Choose a pipeline first"
    assert '"Choose a pipeline first"' in TEXT


def test_a_new_action_and_a_new_pipeline_are_born_connected(client: TestClient) -> None:
    for kind, end in (("actions", "output"), ("pipelines", "complete")):
        graph = post(client, f"/api/{kind}", name="New")
        parts = client.get(graph_url(graph)).json()
        assert sorted(n["kind"] for n in parts["nodes"]) == sorted(["trigger", end])
        assert len(parts["edges"]) == 1


def test_the_lanes_of_a_new_board_are_the_ones_the_page_names(client: TestClient) -> None:
    lanes = [lane["title"] for lane in client.get("/api/lanes").json()]
    assert lanes == ["Backlog", "In Progress", "Done"]
    assert "Backlog, In Progress and Done" in TEXT
