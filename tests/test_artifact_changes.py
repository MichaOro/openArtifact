"""Changing a card in one go (ADR-111): labels put on and taken off, archiving in the same transaction, all or nothing, and the claim of a
card by the run that works on it (that run may change it, nobody else; archiving and deleting its own card wait for the end of the run)."""

from __future__ import annotations

import json
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.comments.schemas import Author
from openartifact.config import Settings
from openartifact.exceptions import ArtifactError
from openartifact.tasks.schemas import TaskUpdate
from tests.helpers import make_task, post, run_of, slow_pipeline, wait_for_run, wait_until
from tests.test_integration import HEADERS, TOKEN, _content, _tool


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    """The application with a token, for the integration API and MCP."""
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


def _label(client: TestClient, name: str) -> None:
    reply = client.post("/api/board/labels", json={"name": name})
    assert reply.status_code == 201, reply.text


def _names(client: TestClient, task: dict[str, Any]) -> list[str]:
    return [label["name"] for label in client.get(f"/api/tasks/{task['id']}").json()["labels"]]


def _running(client: TestClient, task: dict[str, Any]) -> str:
    """Start a run that stays running on ``task``; its execution id."""
    pipeline = slow_pipeline(client, seconds=30)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(client, task, "running", lambda r: r["execution_id"] is not None)
    return str(run["execution_id"])


def _update(client: TestClient, task: dict[str, Any], run: str | None, **changes: Any) -> Any:
    service = client.app.state.artifacts  # type: ignore[attr-defined]
    return client.portal.call(  # type: ignore[union-attr]
        lambda: service.update(task["id"], TaskUpdate(**changes), Author("run", "Node", run), run)
    )


# ── labels on and off, archive, all or nothing ──────────────────────


def test_labels_are_put_on_and_taken_off_without_touching_the_others(client: TestClient) -> None:
    for name in ("red", "green", "blue", "grey"):
        _label(client, name)
    task = post(client, "/api/tasks", title="Item", labels=["red", "grey"])
    reply = client.patch(
        f"/api/tasks/{task['id']}", json={"labels_add": ["green", "blue"], "labels_remove": ["red"]}
    )
    assert reply.status_code == 200, reply.text
    assert sorted(_names(client, task)) == ["blue", "green", "grey"]
    kinds = [e["kind"] for e in client.get(f"/api/tasks/{task['id']}/activity").json()["items"]]
    assert "labels" in kinds  # the activity says what was done


def test_a_label_both_added_and_removed_is_refused_and_nothing_changes(client: TestClient) -> None:
    _label(client, "red")
    task = make_task(client)
    reply = client.patch(
        f"/api/tasks/{task['id']}",
        json={"title": "Renamed", "labels_add": ["red"], "labels_remove": ["red"]},
    )
    assert reply.status_code == 422, reply.text
    assert "both added and removed" in reply.json()["detail"]
    assert client.get(f"/api/tasks/{task['id']}").json()["title"] == "Item"


def test_labels_and_labels_add_together_are_refused(client: TestClient) -> None:
    task = make_task(client)
    reply = client.patch(f"/api/tasks/{task['id']}", json={"labels": [], "labels_add": ["x"]})
    assert reply.status_code == 422, reply.text
    assert "not both" in reply.text


def test_an_unknown_value_in_one_change_leaves_every_other_change_undone(
    client: TestClient,
) -> None:
    _label(client, "red")
    task = make_task(client)
    reply = client.patch(
        f"/api/tasks/{task['id']}",
        json={"title": "New", "labels_add": ["red"], "state": "No such state", "archive": True},
    )
    assert reply.status_code == 422, reply.text
    card = client.get(f"/api/tasks/{task['id']}").json()
    assert (card["title"], card["labels"], card["archived_at"]) == ("Item", [], None)


def test_archive_comes_after_the_other_changes_in_the_same_call(client: TestClient) -> None:
    _label(client, "red")
    task = make_task(client)
    reply = client.patch(
        f"/api/tasks/{task['id']}",
        json={"title": "Done item", "labels_add": ["red"], "archive": True},
    )
    assert reply.status_code == 200, reply.text
    card = reply.json()
    assert card["title"] == "Done item" and card["archived_at"] is not None
    assert [label["name"] for label in card["labels"]] == ["red"]


def test_archive_false_is_refused(client: TestClient) -> None:
    task = make_task(client)
    reply = client.patch(f"/api/tasks/{task['id']}", json={"archive": False})
    assert reply.status_code == 422 and "unarchive" in reply.text


# ── the claim of the run ────────────────────────────────────────────


def test_the_run_of_a_card_may_move_it_but_the_user_and_another_run_may_not(
    client: TestClient,
) -> None:
    lanes = [lane["id"] for lane in client.get("/api/lanes").json()]
    task, other = make_task(client), make_task(client, "Other")
    execution = _running(client, task)
    refused = client.patch(f"/api/tasks/{task['id']}", json={"status": lanes[1]})
    assert refused.status_code == 409 and "being processed" in refused.text
    try:
        _update(client, task, "some-other-execution", status=lanes[1])
        raise AssertionError("another run moved the card")
    except ArtifactError as error:
        assert error.status == 409 and "being processed" in error.message
    moved = _update(client, task, execution, status=lanes[1])
    assert moved.lane_id == lanes[1]
    # the run of one card does not claim another card: it may change a card nobody processes
    assert _update(client, other, execution, status=lanes[1]).lane_id == lanes[1]


def test_archiving_its_own_card_waits_for_the_end_of_the_run(client: TestClient) -> None:
    task = make_task(client)
    execution = _running(client, task)
    asked = _update(client, task, execution, archive=True)
    assert asked.archived_at is None and "when the run ends" in " ".join(asked.warnings)
    client.post(f"/api/tasks/{task['id']}/run/stop")
    card = wait_until(
        lambda: client.get(f"/api/tasks/{task['id']}").json(),
        lambda c: c["archived_at"] is not None,
    )
    assert card["archived_at"] is not None
    entries = client.get(f"/api/tasks/{task['id']}/activity").json()["items"]
    archived = next(e for e in entries if e["kind"] == "archived")
    assert (archived["actor_kind"], archived["actor_name"]) == (
        "run",
        "Node",
    )  # who asked, not "system"


def test_deleting_its_own_card_waits_for_the_end_and_refuses_everything_until_then(
    client: TestClient,
) -> None:
    task = make_task(client)
    execution = _running(client, task)
    service = client.app.state.artifacts  # type: ignore[attr-defined]
    client.portal.call(lambda: service.delete(task["id"], run=execution))  # type: ignore[union-attr]
    assert (
        client.get(f"/api/tasks/{task['id']}").status_code == 200
    )  # still there while the run works
    try:
        _update(client, task, execution, title="Again")
        raise AssertionError("a deleted card was changed")
    except ArtifactError as error:
        assert error.status == 409 and "deleted" in error.message
    assert run_of(client, task)["status"] == "running"
    client.post(f"/api/tasks/{task['id']}/run/stop")
    wait_until(lambda: client.get(f"/api/tasks/{task['id']}").status_code, lambda s: s == 404)


# ── the same over the integration API and MCP; creating twice ───────


def test_the_same_idempotency_key_and_request_make_one_artifact(api: TestClient) -> None:
    body = {"title": "Once", "body": "text"}
    first = api.post("/api/v1/artifacts", json=body, headers={"Idempotency-Key": "k-1"})
    again = api.post("/api/v1/artifacts", json=body, headers={"Idempotency-Key": "k-1"})
    assert first.status_code == again.status_code == 201, again.text
    assert first.json()["id"] == again.json()["id"]
    assert [t["title"] for t in api.get("/api/v1/artifacts").json()].count("Once") == 1
    # equal contents with another key are a second card: only the key decides
    other = api.post("/api/v1/artifacts", json=body, headers={"Idempotency-Key": "k-2"})
    assert other.json()["id"] != first.json()["id"]


def test_the_same_key_with_another_request_is_refused(api: TestClient) -> None:
    api.post("/api/v1/artifacts", json={"title": "A"}, headers={"Idempotency-Key": "same"})
    reply = api.post("/api/v1/artifacts", json={"title": "B"}, headers={"Idempotency-Key": "same"})
    assert reply.status_code == 422 and "another request" in reply.text
    assert "B" not in [t["title"] for t in api.get("/api/v1/artifacts").json()]


def test_a_key_of_the_api_and_of_mcp_never_meet(api: TestClient) -> None:
    by_api = api.post("/api/v1/artifacts", json={"title": "T"}, headers={"Idempotency-Key": "x"})
    by_mcp = _content(_tool(api, "create_artifact", title="T", request_key="x"))
    assert by_mcp["number"] != by_api.json()["number"]
    again = _content(_tool(api, "create_artifact", title="T", request_key="x"))
    assert again["number"] == by_mcp["number"]


def test_update_artifact_over_mcp_sets_parent_target_labels_and_archives_in_one_call(
    api: TestClient,
) -> None:
    for name in ("red", "green"):
        assert api.post("/api/board/labels", json={"name": name}).status_code == 201
    pipeline = slow_pipeline(api, seconds=1, stage_name="Check {}")
    parent = post(api, "/api/tasks", title="Parent")
    task = post(api, "/api/tasks", title="Child", labels=["red"])
    result = _tool(
        api,
        "update_artifact",
        artifact=str(task["number"]),
        parent=str(parent["number"]),
        pipeline=pipeline["name"],
        labels_add=["green"],
        labels_remove=["red"],
        archive=True,
    )
    assert not result.get("isError"), result
    card = api.get(f"/api/tasks/{task['id']}").json()
    assert card["parent_id"] == parent["id"] and card["pipeline_id"] == pipeline["id"]
    assert [label["name"] for label in card["labels"]] == ["green"]
    assert card["archived_at"] is not None


def test_a_mcp_call_from_outside_the_run_cannot_change_the_claimed_card(api: TestClient) -> None:
    task = make_task(api)
    _running(api, task)
    result = _tool(api, "update_artifact", artifact=str(task["number"]), lane="done")
    assert result.get("isError") and "being processed" in json.dumps(result)
    result = _tool(api, "archive_artifact", artifact=str(task["number"]))
    assert result.get("isError") and "being processed" in json.dumps(result)
    assert api.get(f"/api/tasks/{task['id']}").json()["lane_name"] == "Backlog"
