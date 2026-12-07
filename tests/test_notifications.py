"""Notifications: the one place that sends a short, temporary hint to the user as an event of the bus (never stored), what an
ending execution sends, and what the text of it can and cannot carry."""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.config import Settings
from openartifact.events import EventBus
from openartifact.notifications import (
    EVENT,
    EXECUTIONS_LINK,
    TEXT_LIMIT,
    Notifications,
    clean_link,
)
from tests.helpers import (
    build_definition,
    build_pipeline,
    link,
    make_task,
    post,
    slow_pipeline,
    wait_for_run,
    wait_until,
)

Published = list[tuple[str, dict[str, Any]]]


def _sent(published: Published) -> list[dict[str, Any]]:
    return [data for name, data in published if name == EVENT]


def _wait_for_notifications(published: Published, count: int) -> list[dict[str, Any]]:
    return wait_until(lambda: _sent(published), lambda found: len(found) >= count)


def _run(client: TestClient, pipeline: dict[str, Any], task: dict[str, Any], status: str) -> None:
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, status)


def _failing_pipeline(client: TestClient) -> dict[str, Any]:
    pipeline = build_pipeline(client, stages=1)
    definition = build_definition(client, "Fails", output="fail", fail_enabled=True)
    link(client, pipeline, pipeline["stages"][0][1], definition)
    return pipeline


# ── the service and the event ─────────────────────────────────────────


def test_a_notification_is_one_event_with_its_type_kind_params_text_link_and_time() -> None:
    bus = EventBus()
    queue = bus.subscribe()
    sent = Notifications(bus).send(
        "warning", "Disk is nearly full", kind="disk.low", params={"free": 3}, link="/settings"
    )
    event = queue.get_nowait()
    assert event is not None and event.type == EVENT == "notification.sent"
    assert event.data == sent.data()
    assert set(event.data) == {"type", "kind", "params", "text", "link", "at"}
    assert event.data["type"] == "warning" and event.data["kind"] == "disk.low"
    assert event.data["params"] == {"free": 3} and event.data["link"] == "/settings"
    assert event.data["text"] == "Disk is nearly full"
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z", event.data["at"])
    assert json.dumps(event.data), "the event is JSON"


def test_a_notification_without_a_link_or_a_kind_is_a_plain_message() -> None:
    bus = EventBus()
    queue = bus.subscribe()
    Notifications(bus).send("info", "Hello")
    data = queue.get_nowait().data  # type: ignore[union-attr]
    assert (data["kind"], data["params"], data["link"]) == ("message", {}, None)


@pytest.mark.parametrize("kind", ["error", "success", "warning", "info"])
def test_the_four_types_are_accepted(kind: str) -> None:
    bus = EventBus()
    queue = bus.subscribe()
    Notifications(bus).send(kind, "x")
    assert queue.get_nowait().data["type"] == kind  # type: ignore[union-attr]


@pytest.mark.parametrize("bad", ["", "ERROR", "debug", "critical", None, 3])
def test_another_type_is_refused_and_nothing_is_published(bad: Any) -> None:
    bus = EventBus()
    queue = bus.subscribe()
    with pytest.raises(ValueError, match="type"):
        Notifications(bus).send(bad, "x")
    assert queue.empty()


@pytest.mark.parametrize(
    "bad",
    [
        "//evil.example/x",
        "http://evil.example/x",
        "https://evil.example",
        "javascript:alert(1)",
        "data:text/html,x",
        "executions",
        "/\\evil.example",
        "/a b",
        "/a\nb",
        "/a\x00b",
        "",
        "/" + "a" * 600,
    ],
)
def test_a_link_that_is_not_a_path_of_the_application_is_refused(bad: str) -> None:
    bus = EventBus()
    queue = bus.subscribe()
    with pytest.raises(ValueError, match="link"):
        Notifications(bus).send("info", "x", link=bad)
    assert queue.empty()
    with pytest.raises(ValueError, match="link"):
        clean_link(bad)


@pytest.mark.parametrize("good", ["/", "/executions", "/tasks?x=1#top", "/pipelines/a-b_c"])
def test_a_path_of_the_application_is_a_link(good: str) -> None:
    assert clean_link(good) == good


def test_a_text_is_cut_to_its_limit_and_must_not_be_empty() -> None:
    bus = EventBus()
    queue = bus.subscribe()
    Notifications(bus).send("info", "x" * (TEXT_LIMIT + 50))
    assert queue.get_nowait().data["text"] == "x" * TEXT_LIMIT  # type: ignore[union-attr]
    for empty in ("", "   \n"):
        with pytest.raises(ValueError, match="text"):
            Notifications(bus).send("info", empty)


def test_a_notification_is_never_stored(client: TestClient, published: Published) -> None:
    path = client.app.state.settings.data_dir / client.app.state.settings.database_filename  # type: ignore[attr-defined]

    def snapshot() -> dict[str, list[Any]]:
        with sqlite3.connect(path) as db:
            tables = [
                r[0]
                for r in db.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
                )
            ]
            return {t: db.execute(f'SELECT * FROM "{t}"').fetchall() for t in tables}

    before = snapshot()
    # the one thing about notifications that is kept is what was missed on a watched card (ADR-149); a notification that is sent holds none
    assert [t for t in before if "notif" in t] == ["missed_notifications"]
    assert before["missed_notifications"] == []
    Notifications(client.app.state.event_bus).send("success", "Done")  # type: ignore[attr-defined]
    assert len(_sent(published)) == 1
    assert snapshot() == before, "sending wrote nothing"


# ── the first trigger: an execution that ends ─────────────────────────


def test_an_execution_that_is_done_sends_a_success_with_the_card_number_and_the_link(
    client: TestClient, published: Published
) -> None:
    pipeline = build_pipeline(client, stages=1)
    task = make_task(client)
    _run(client, pipeline, task, "done")
    (note,) = _wait_for_notifications(published, 1)
    assert (note["type"], note["kind"]) == ("success", "execution.done")
    assert note["text"] == f"Execution #{task['number']} successful"
    assert note["params"]["number"] == task["number"]
    assert (
        note["params"]["execution_id"]
        == client.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]["id"]
    )
    assert note["link"] == EXECUTIONS_LINK == "/executions"


def test_an_execution_that_fails_sends_an_error(client: TestClient, published: Published) -> None:
    task = make_task(client)
    _run(client, _failing_pipeline(client), task, "failed")
    (note,) = _wait_for_notifications(published, 1)
    assert (note["type"], note["kind"]) == ("error", "execution.failed")
    assert note["text"] == f"Execution #{task['number']} failed"


def test_an_execution_that_is_stopped_sends_a_warning_and_a_running_one_sends_nothing(
    client: TestClient, published: Published
) -> None:
    task = make_task(client)
    post(
        client, f"/api/tasks/{task['id']}/run", pipeline_id=slow_pipeline(client, seconds=30)["id"]
    )
    wait_for_run(client, task, "running")
    assert _sent(published) == [], "it has not ended"
    client.post(f"/api/tasks/{task['id']}/run/stop")
    (note,) = _wait_for_notifications(published, 1)
    assert (note["type"], note["kind"]) == ("warning", "execution.stopped")
    assert note["text"] == f"Execution #{task['number']} stopped"


def test_every_ending_sends_one_and_a_start_again_that_ends_again_sends_another(
    client: TestClient, published: Published
) -> None:
    pipeline = build_pipeline(client, stages=1)
    task = make_task(client)
    _run(client, pipeline, task, "done")
    _wait_for_notifications(published, 1)
    _run(client, pipeline, task, "done")
    found = _wait_for_notifications(published, 2)
    assert [n["kind"] for n in found] == ["execution.done", "execution.done"]
    assert found[0]["params"]["execution_id"] != found[1]["params"]["execution_id"]
    assert len(_sent(published)) == 2, "never twice for one ending"


def test_a_dry_run_sends_nothing(client: TestClient, published: Published) -> None:
    pipeline = build_pipeline(client, stages=1)
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"], dry_run=True)
    wait_for_run(client, task, "done")
    execution = client.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]
    assert execution["dry_run"] is True and execution["status"] == "done"
    wait_until(
        lambda: [n for n, _ in published if n == "execution.updated"],
        lambda found: bool(found),
    )
    assert _sent(published) == []


def test_a_run_of_a_hidden_technical_card_sends_nothing(
    client: TestClient, published: Published, migrated_settings: Settings
) -> None:
    pipeline = build_pipeline(client, stages=1)
    task = make_task(client)
    path = migrated_settings.data_dir / migrated_settings.database_filename
    with sqlite3.connect(path) as db:
        db.execute("UPDATE tasks SET technical = 1 WHERE id = ?", (task["id"],))
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"], dry_run=False)
    wait_for_run(client, task, "done")
    wait_until(
        lambda: [n for n, _ in published if n == "execution.updated"],
        lambda found: len(found) >= 2,
    )
    assert _sent(published) == []


def test_a_bus_that_cannot_publish_the_notification_does_not_fail_the_run(
    client: TestClient, published: Published
) -> None:
    bus = client.app.state.event_bus  # type: ignore[attr-defined]
    spy = bus.publish

    def refusing(event_type: str, data: dict[str, Any]) -> Any:
        if event_type == EVENT:
            raise RuntimeError("the bus is broken")
        return spy(event_type, data)

    bus.publish = refusing
    pipeline = build_pipeline(client, stages=1)
    task = make_task(client)
    _run(client, pipeline, task, "done")
    execution = client.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]
    assert execution["status"] == "done"
    wait_until(
        lambda: [n for n, _ in published if n == "execution.updated"],
        lambda found: len(found) >= 2,
    )
    assert _sent(published) == []


def test_the_text_of_an_ending_has_neither_the_title_nor_the_body_of_the_card(
    client: TestClient, published: Published
) -> None:
    title = "sk-live-TOPSECRETTITLE-4f9a"
    body = "password=hunter2-BODYSECRET and token ghp_BODYSECRET123"
    task = post(client, "/api/tasks", title=title, body=body, status="backlog")
    client.post(f"/api/tasks/{task['id']}/comments", json={"body": "comment-SECRETCOMMENT"})
    _run(client, build_pipeline(client, stages=1), task, "done")
    (note,) = _wait_for_notifications(published, 1)
    everything = json.dumps(note)
    for secret in ("TOPSECRETTITLE", "BODYSECRET", "hunter2", "SECRETCOMMENT", "ghp_"):
        assert secret not in everything
    assert note["text"] == f"Execution #{task['number']} successful"
