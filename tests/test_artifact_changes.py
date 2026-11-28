"""Changing a card in one go (ADR-110): labels put on and taken off, archiving in the same transaction, all or nothing, and the claim of a
card by the run that works on it (that run may change it, nobody else; archiving and deleting its own card wait for the end of the run)."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from openartifact.comments.schemas import Author
from openartifact.exceptions import ArtifactError
from openartifact.tasks.schemas import TaskUpdate
from tests.helpers import make_task, post, run_of, slow_pipeline, wait_for_run, wait_until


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
    lanes = [lane["status"] for lane in client.get("/api/lanes").json()]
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
    assert moved.status == lanes[1]
    # the run of one card does not claim another card: it may change a card nobody processes
    assert _update(client, other, execution, status=lanes[1]).status == lanes[1]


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
