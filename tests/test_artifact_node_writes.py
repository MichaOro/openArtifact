"""The Artifact node's resource *Artifact* (ADR-111): Update changes a card in one go (this card or another one), Create makes a card the
next node can use, Archive and Delete wait for the end of the run, a dry run changes nothing, and a list that does not fit changes nothing."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient

from openartifact.comments.schemas import Author
from openartifact.engine.artifact_runner import CREATE, run_artifact
from openartifact.engine.context import NodeIndex, RunContext, RunView
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    make_task,
    node,
    post,
    wait_for_run,
    wait_until,
)
from tests.test_execution_nodes import _definition, _start, _use


def _labels(client: TestClient, *names: str) -> None:
    for name in names:
        assert client.post("/api/board/labels", json={"name": name}).status_code == 201


def _steps(client: TestClient, task: dict[str, Any], status: str = "done") -> list[dict[str, Any]]:
    run = wait_for_run(client, task, status)
    return [r for r in run["node_results"] if r["kind"] == "artifact"]


def _one(
    client: TestClient, task: dict[str, Any], status: str = "done", **config: Any
) -> dict[str, Any]:
    """Run one Artifact node with ``config`` on ``task``; its step."""
    pipeline = build_pipeline(client, stages=1)
    _use(client, pipeline, _definition(client, "artifact", resource="Artifact", **config))
    _start(client, pipeline, task)
    (step,) = _steps(client, task, status)
    return step


def _steps_at_the_end(
    client: Any, task: dict[str, Any], status: str, start: Callable[[], None]
) -> list[dict[str, Any]]:
    """The steps of a run that deletes its own card when it ends, read from the event that ends it: the card goes right after the run (ADR-111) and
    takes the run with it, so what the API answers afterwards depends on how fast the deletion is. The event carries the run as it ended."""
    bus = client.app.state.event_bus
    queue = bus.subscribe()  # before the run starts: nothing can slip in between

    async def ended() -> dict[str, Any]:
        async with asyncio.timeout(10):
            while True:
                event = await queue.get()
                if event is None:
                    raise AssertionError("the event stream ended")
                if (
                    event.type == "run.updated"
                    and event.data["task_id"] == task["id"]
                    and event.data["status"] == status
                ):
                    return dict(event.data)

    try:
        start()
        run = client.portal.call(ended)
    finally:
        bus.unsubscribe(queue)
    return [r for r in run["node_results"] if r["kind"] == "artifact"]


def _chain(
    client: TestClient,
    task: dict[str, Any],
    *configs: dict[str, Any],
    status: str = "done",
    at_the_end: bool = False,
) -> list[dict[str, Any]]:
    """Run several Artifact nodes one after the other (each named by its ``name``) on ``task``; their steps."""
    action = post(client, "/api/actions", name="Several")
    nodes = client.get(graph_url(action)).json()["nodes"]
    trigger = next(n for n in nodes if n["kind"] == "trigger")
    output = next(n for n in nodes if n["kind"] == "output")
    client.patch(f"{graph_url(action)}/nodes/{output['id']}", json={"fail_enabled": True})
    previous, port = trigger, "out"
    for config in configs:
        made = node(
            client,
            action,
            "artifact",
            name=config.pop("name"),
            config={"resource": "Artifact", **config},
        )
        connect(client, action, previous, port, made, "in")
        connect(client, action, made, "fail", output, "fail")
        previous, port = made, "pass"
    connect(client, action, previous, port, output, "pass")
    pipeline = build_pipeline(client, stages=1)
    _use(client, pipeline, action)
    if at_the_end:
        return _steps_at_the_end(client, task, status, lambda: _start(client, pipeline, task))
    _start(client, pipeline, task)
    return _steps(client, task, status)


def _card(client: TestClient, task: dict[str, Any]) -> dict[str, Any]:
    card: dict[str, Any] = client.get(f"/api/tasks/{task['id']}").json()
    return card


def test_update_sets_lane_state_labels_parent_start_and_a_field_of_its_own_card_in_one_go(
    client: TestClient,
) -> None:
    _labels(client, "red", "green", "blue")
    assert (
        client.put(
            "/api/artifact-fields",
            json={"fields": [{"name": "score", "label": "Score", "kind": "number"}]},
        ).status_code
        == 200
    )
    states = client.get("/api/board/states").json()["states"]
    lanes = [lane["status"] for lane in client.get("/api/lanes").json()]
    parent = make_task(client, "Parent")
    later = build_pipeline(client, stages=1, name="Later")
    task = post(client, "/api/tasks", title="Item", status="backlog", labels=["red", "blue"])
    step = _one(
        client,
        task,
        operation="Update artifact",
        changes=[
            {"change": "lane", "value": lanes[1]},
            {"change": "state", "value": states[-1]["name"]},
            {"change": "add_label", "value": "green"},
            {"change": "remove_label", "value": "red"},
            {"change": "parent", "value": str(parent["number"])},
            {"change": "pipeline", "value": "Later"},
            {"change": "field", "field": "score", "value": "7"},
        ],
    )
    assert step["outcome"] == "pass", step
    card = _card(client, task)
    assert card["status"] == lanes[1] and card["parent_id"] == parent["id"]
    assert card["state_name"] == states[-1]["name"]
    assert sorted(label["name"] for label in card["labels"]) == ["blue", "green"]
    assert card["pipeline_id"] == later["id"] and card["fields"]["score"] == 7
    lane_entry = next(
        e
        for e in client.get(f"/api/tasks/{task['id']}/activity").json()["items"]
        if e["kind"] == "lane"
    )
    assert (lane_entry["actor_kind"], lane_entry["actor_name"]) == ("run", step["node_name"])


def test_a_list_with_one_value_that_does_not_fit_fails_the_node_and_changes_nothing(
    client: TestClient,
) -> None:
    task = make_task(client)
    step = _one(
        client,
        task,
        status="failed",
        operation="Update artifact",
        changes=[{"change": "title", "value": "Renamed"}, {"change": "add_label", "value": "nope"}],
    )
    assert step["outcome"] == "fail" and "Unknown label 'nope'" in step["reason"]
    assert _card(client, task)["title"] == "Item"


def test_update_and_archive_reach_another_card_but_delete_never_does(client: TestClient) -> None:
    task, other = make_task(client), make_task(client, "Other")
    steps = _chain(
        client,
        task,
        {
            "name": "Rename",
            "operation": "Update artifact",
            "target": "Another artifact",
            "target_card": str(other["number"]),
            "changes": [{"change": "title", "value": "Renamed by a run"}],
        },
        {
            "name": "Tidy",
            "operation": "Archive artifact",
            "target": "Another artifact",
            "target_card": str(other["number"]),
        },
    )
    assert [s["outcome"] for s in steps] == ["pass", "pass"]
    card = _card(client, other)
    assert card["title"] == "Renamed by a run" and card["archived_at"] is not None
    assert _card(client, task)["archived_at"] is None
    # Delete has no target: it is always the run's own card (the setting is not even offered)
    kind = next(k for k in client.get("/api/node-types").json() if k["kind"] == "artifact")
    target = next(s for s in kind["settings"] if s["key"] == "target")
    assert "Delete artifact" not in target["shown_when"]["values"]


def test_create_makes_a_card_the_next_node_changes_by_its_number(client: TestClient) -> None:
    _labels(client, "todo")
    states = client.get("/api/board/states").json()["states"]
    parent = make_task(client, "Epic")
    task = make_task(client)
    steps = _chain(
        client,
        task,
        {
            "name": "Make",
            "operation": "Create artifact",
            "changes": [
                {"change": "title", "value": "Work package for #${card.number}"},
                {"change": "parent", "value": str(parent["number"])},
                {"change": "add_label", "value": "todo"},
                {"change": "state", "value": states[-1]["name"]},
            ],
        },
        {
            "name": "Outline",
            "operation": "Update artifact",
            "target": "Another artifact",
            "target_card": "${node.Make.data.number}",
            "changes": [{"change": "body", "value": "1. first\n2. second"}],
        },
    )
    made, changed = steps
    assert made["outcome"] == changed["outcome"] == "pass", steps
    number = made["data"]["number"]
    assert made["data"]["url"].endswith(f"/?artifact={number}")
    card = client.get(f"/api/tasks/{number}").json()
    assert (
        card["title"] == f"Work package for #{task['number']}" and card["parent_id"] == parent["id"]
    )
    assert [label["name"] for label in card["labels"]] == ["todo"]
    assert card["state_name"] == states[-1]["name"] and card["body"] == "1. first\n2. second"
    lane = [t for t in client.get("/api/tasks").json() if t["status"] == card["status"]]
    assert min(lane, key=lambda t: t["position"])["id"] == card["id"]  # at the top of its lane


def test_delete_needs_its_switch_and_then_every_later_operation_on_the_card_is_refused(
    client: TestClient,
) -> None:
    kept = make_task(client, "Kept")
    off = _one(client, kept, status="failed", operation="Delete artifact")
    assert off["outcome"] == "fail" and "Allow deleting" in off["reason"]
    assert client.get(f"/api/tasks/{kept['id']}").status_code == 200

    task = make_task(client)
    steps = _chain(
        client,
        task,
        {"name": "Remove", "operation": "Delete artifact", "allow_delete": True},
        {
            "name": "After",
            "operation": "Update artifact",
            "changes": [{"change": "title", "value": "x"}],
        },
        status="failed",
        at_the_end=True,
    )
    assert [s["outcome"] for s in steps] == ["pass", "fail"]
    assert "deleted" in steps[1]["reason"]
    wait_until(lambda: client.get(f"/api/tasks/{task['id']}").status_code, lambda s: s == 404)


def test_a_dry_run_changes_nothing_and_says_what_it_would_have_done(client: TestClient) -> None:
    _labels(client, "red")
    task = make_task(client)
    pipeline = build_pipeline(client, stages=1)
    _use(
        client,
        pipeline,
        _definition(
            client,
            "artifact",
            resource="Artifact",
            operation="Update artifact",
            changes=[{"change": "add_label", "value": "red"}, {"change": "archive"}],
        ),
    )
    started = client.post(
        f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"], "dry_run": True}
    )
    assert started.status_code == 201, started.text
    (step,) = _steps(client, task)
    assert step["data"]["dry_run"] is True
    assert "add label red" in step["data"]["would_have"] and "archive" in step["data"]["would_have"]
    card = _card(client, task)
    assert card["labels"] == [] and card["archived_at"] is None


def test_an_old_node_without_a_resource_still_writes_its_comment(client: TestClient) -> None:
    # a node saved before ADR-111 has an operation and no resource: it keeps working as a Comment node
    task = make_task(client)
    pipeline = build_pipeline(client, stages=1)
    _use(
        client,
        pipeline,
        _definition(client, "artifact", operation="Add comment", text="Still here"),
    )
    _start(client, pipeline, task)
    (step,) = _steps(client, task)
    assert step["outcome"] == "pass"
    assert [c["body"] for c in client.get(f"/api/tasks/{task['id']}/comments").json()] == [
        "Still here"
    ]


async def test_a_retry_in_the_same_run_uses_the_same_key_and_a_later_visit_a_new_one() -> None:
    keys: list[str | None] = []

    class Gateway:
        async def create(self, changes: Any, author: Any, key: str | None) -> dict[str, Any]:
            keys.append(key)
            return {"number": 5, "title": "T", "url": "/?artifact=5", "lane": "backlog"}

        def is_deleted(self, task_id: str) -> bool:
            return False

    config = {"operation": CREATE, "changes": [{"change": "title", "value": "T"}]}

    async def once(context: RunContext) -> Any:
        view = RunView(context, NodeIndex(), "task-1", "exec-1")
        return await run_artifact(
            config, node_name="Make", view=view, gateway=None, author_factory=Author,
            artifacts=Gateway(), node_id="n1",  # type: ignore[arg-type]
        )  # fmt: skip

    first = await once(RunContext())
    await once(RunContext())  # a retry: the node has no result in the context yet
    later = await once(RunContext({"nodes": {"n1": {"data": first.data}}}))
    assert keys == ["run:exec-1:n1:1", "run:exec-1:n1:1", "run:exec-1:n1:2"]
    assert later.data["visit"] == 2
