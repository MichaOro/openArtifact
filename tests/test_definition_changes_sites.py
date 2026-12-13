"""The change log written at the mutation sites of pipelines, actions, guards and agents (card #254, ADR-126 addendum 1).

Each site writes exactly one entry per real change: a short fixed kind, NAMES in ``data`` (never a value), the author of the request.
A call that changes nothing writes nothing; the events go out after the commit; a published version names the real channel.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Generator
from contextlib import closing
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from tests.agent_support import HEADERS, SECURE, make_agent
from tests.helpers import graph_url, node, page_tags, post

SECRET = "sk-live-do-not-store-9f8e7d"
VALUE = "hunter2-private-body-value"


def _entries(client: TestClient, base: str, object_id: str, **headers: str) -> list[dict[str, Any]]:
    """The entries of an object, oldest first."""
    response = client.get(f"{base}/{object_id}/changes", headers=headers)
    assert response.status_code == 200, response.text
    return list(reversed(response.json()["items"]))


def _summary(entries: list[dict[str, Any]]) -> list[tuple[str, str, str]]:
    return [(e["kind"], e["actor_kind"], e["actor_name"]) for e in entries]


@pytest.fixture
def gated(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    """A client with an API token: a call with ``Authorization: Bearer`` is a program, one without it the browser."""
    with TestClient(_create_app(migrated_settings.model_copy(update=SECURE))) as c:
        yield c


def _events(client: TestClient) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    bus = client.app.state.event_bus  # type: ignore[attr-defined]
    original = bus.publish

    def spy(event_type: str, data: dict[str, Any]) -> Any:
        events.append((event_type, data))
        return original(event_type, data)

    bus.publish = spy
    return events


# ── graphs: pipeline and action ───────────────────────────────────────


def test_each_edit_of_an_action_writes_one_entry_with_names_and_the_browser_as_author(
    client: TestClient,
) -> None:
    graph = post(client, "/api/actions", name="Intake")
    base = "/api/actions"
    assert [e["data"] for e in _entries(client, base, graph["id"])] == [{"name": "Intake"}]

    fetch = node(client, graph, "http", name="Fetch")
    store = node(client, graph, "set", name="Store")
    url = graph_url(graph)
    assert (
        client.patch(
            f"{url}/nodes/{fetch['id']}",
            json={"config": {"url": "https://x.test", "method": "POST"}},
        ).status_code
        == 200
    )
    edge = client.post(
        f"{url}/edges",
        json={
            "source_id": fetch["id"],
            "source_port": "pass",
            "target_id": store["id"],
            "target_port": "in",
        },
    )
    assert edge.status_code == 201, edge.text
    assert (
        client.patch(f"{url}/edges/{edge.json()['id']}", json={"style": "elbow"}).status_code == 200
    )
    assert client.delete(f"{url}/edges/{edge.json()['id']}").status_code == 204
    assert client.delete(f"{url}/nodes/{store['id']}").status_code == 204
    assert client.patch(url, json={"name": "Intake 2"}).status_code == 200

    log = _entries(client, base, graph["id"])
    assert _summary(log) == [
        ("created", "user", "You"),
        ("node_added", "user", "You"),
        ("node_added", "user", "You"),
        ("node_changed", "user", "You"),
        ("edge_added", "user", "You"),
        ("edge_changed", "user", "You"),
        ("edge_removed", "user", "You"),
        ("node_removed", "user", "You"),
        ("renamed", "user", "You"),
    ]
    data = [e["data"] for e in log]
    assert data[1] == {"node": "Fetch", "node_kind": "http"}
    assert data[3] == {"node": "Fetch", "node_kind": "http", "fields": ["method", "url"]}
    names = {"source": "Fetch", "source_port": "pass", "target": "Store", "target_port": "in"}
    assert data[4] == names
    assert data[5] == {**names, "fields": ["style"]}
    assert data[6] == names
    assert data[7] == {"node": "Store", "node_kind": "set"}
    assert data[8] == {"from": "Intake", "to": "Intake 2"}


def test_a_change_that_changes_nothing_writes_nothing(client: TestClient) -> None:
    graph = post(client, "/api/actions", name="Same")
    fetch = node(client, graph, "http", name="Fetch")
    store = node(client, graph, "set", name="Store")
    url = graph_url(graph)
    client.patch(f"{url}/nodes/{fetch['id']}", json={"config": {"url": "https://x.test"}})
    edge = client.post(
        f"{url}/edges",
        json={
            "source_id": fetch["id"],
            "source_port": "pass",
            "target_id": store["id"],
            "target_port": "in",
        },
    ).json()
    before = len(_entries(client, "/api/actions", graph["id"]))
    assert (
        client.patch(
            f"{url}/nodes/{fetch['id']}", json={"config": {"url": "https://x.test"}}
        ).status_code
        == 200
    )
    assert client.patch(f"{url}/nodes/{fetch['id']}", json={"name": "Fetch"}).status_code == 200
    assert (
        client.patch(f"{url}/edges/{edge['id']}", json={"style": edge["style"]}).status_code == 200
    )
    assert client.patch(url, json={"name": "Same", "tags": []}).status_code == 200
    assert len(_entries(client, "/api/actions", graph["id"])) == before


def test_moving_a_node_is_not_a_change_of_the_definition(client: TestClient) -> None:
    graph = post(client, "/api/actions", name="Moves")
    fetch = node(client, graph, "http", name="Fetch")
    before = len(_entries(client, "/api/actions", graph["id"]))
    assert (
        client.patch(
            f"{graph_url(graph)}/nodes/{fetch['id']}", json={"x": 500, "y": 40}
        ).status_code
        == 200
    )
    assert len(_entries(client, "/api/actions", graph["id"])) == before


def test_a_secret_typed_into_a_setting_is_never_in_the_entry(client: TestClient) -> None:
    graph = post(client, "/api/actions", name="Leaky")
    fetch = node(client, graph, "http", name="Fetch")
    patched = client.patch(
        f"{graph_url(graph)}/nodes/{fetch['id']}",
        json={"config": {"body": f"token={VALUE}", "method": "POST"}},
    )
    assert patched.status_code == 200, patched.text
    changed = _entries(client, "/api/actions", graph["id"])[-1]
    assert changed["kind"] == "node_changed"
    assert changed["data"]["fields"] == ["body", "method"]
    assert VALUE not in json.dumps(_entries(client, "/api/actions", graph["id"]))


def test_the_settings_of_a_graph_are_one_entry_of_field_names(client: TestClient) -> None:
    graph = post(client, "/api/actions", name="Described")
    page_tags(client, "actions", "a")
    client.patch(graph_url(graph), json={"description": "Secret plan " + SECRET, "tags": ["a"]})
    entry = _entries(client, "/api/actions", graph["id"])[-1]
    assert (entry["kind"], entry["data"]) == (
        "settings_changed",
        {"fields": ["description", "tags"]},
    )
    client.patch(graph_url(graph), json={"purpose": "guard"})
    assert _entries(client, "/api/actions", graph["id"])[-1]["data"] == {"fields": ["purpose"]}


def test_publish_discard_republish_and_delete_are_told_and_the_log_outlives_the_graph(
    client: TestClient,
) -> None:
    graph = post(client, "/api/pipelines", name="Life")
    url = graph_url(graph)
    assert client.post(f"{url}/publish", json={"acknowledge": True}).status_code == 200
    node(client, graph, "stage", name="Extra")
    assert client.post(f"{url}/draft/discard").status_code == 200
    node(client, graph, "stage", name="Later")
    assert client.post(f"{url}/publish", json={"acknowledge": True}).status_code == 200
    assert client.post(f"{url}/versions/1/republish").status_code == 200
    assert client.delete(url).status_code == 204
    log = _entries(client, "/api/pipelines", graph["id"])
    assert [(e["kind"], e["data"]) for e in log if e["kind"] != "node_added"] == [
        ("created", {"name": "Life"}),
        ("published", {"version": 1}),
        ("discarded", {"version": 1}),
        ("published", {"version": 2}),
        ("republished", {"version": 3, "from_version": 1}),
        ("deleted", {"name": "Life"}),
    ]


# ── the channel: api for a token, user for the browser ────────────────


def test_a_published_version_names_the_real_channel_and_so_does_the_entry(
    gated: TestClient,
) -> None:
    graph = gated.post("/api/pipelines", json={"name": "Door"}, headers=HEADERS).json()
    url = graph_url(graph)
    published = gated.post(f"{url}/publish", json={"acknowledge": True}, headers=HEADERS)
    assert published.status_code == 200, published.text
    versions = gated.get(f"{url}/versions", headers=HEADERS).json()
    assert [v["published_via"] for v in versions] == ["api"]
    log = _entries(gated, "/api/pipelines", graph["id"], **HEADERS)
    assert _summary(log) == [("created", "api", "user"), ("published", "api", "user")]


def test_the_browser_without_a_token_publishes_as_user(client: TestClient) -> None:
    graph = post(client, "/api/pipelines", name="Door")
    url = graph_url(graph)
    assert client.post(f"{url}/publish", json={"acknowledge": True}).status_code == 200
    assert [v["published_via"] for v in client.get(f"{url}/versions").json()] == ["user"]
    assert (
        client.post(f"{url}/versions/1/republish").status_code == 409
    )  # the published one: nothing is written
    assert _summary(_entries(client, "/api/pipelines", graph["id"]))[-1] == (
        "published",
        "user",
        "You",
    )


def test_a_republish_by_a_program_is_recorded_as_api(gated: TestClient) -> None:
    graph = gated.post("/api/pipelines", json={"name": "Back"}, headers=HEADERS).json()
    url = graph_url(graph)
    gated.post(f"{url}/publish", json={"acknowledge": True}, headers=HEADERS)
    gated.post(f"{url}/nodes", json={"kind": "stage", "name": "N"}, headers=HEADERS)
    gated.post(f"{url}/publish", json={"acknowledge": True}, headers=HEADERS)
    assert gated.post(f"{url}/versions/1/republish", headers=HEADERS).status_code == 200
    versions = gated.get(f"{url}/versions", headers=HEADERS).json()
    assert [(v["number"], v["published_via"]) for v in versions] == [
        (3, "api"),
        (2, "api"),
        (1, "api"),
    ]
    assert _summary(_entries(gated, "/api/pipelines", graph["id"], **HEADERS))[-1] == (
        "republished",
        "api",
        "user",
    )


# ── events after the commit ───────────────────────────────────────────


def test_the_event_goes_out_after_the_commit_and_never_for_a_refused_change(
    client: TestClient, migrated_settings: Settings
) -> None:
    graph = post(client, "/api/pipelines", name="Events")
    events = _events(client)
    database = migrated_settings.data_dir / migrated_settings.database_filename
    seen: list[int] = []
    bus = client.app.state.event_bus  # type: ignore[attr-defined]
    original = bus.publish

    def spy(event_type: str, data: dict[str, Any]) -> Any:
        if (
            event_type == "definition.changed"
        ):  # read the file with another connection: only committed rows are seen
            with closing(sqlite3.connect(database)) as other:
                seen.append(other.execute("SELECT count(*) FROM definition_changes").fetchone()[0])
        return original(event_type, data)

    bus.publish = spy
    added = client.post(f"{graph_url(graph)}/nodes", json={"kind": "stage", "name": "Late"})
    assert added.status_code == 201, added.text
    assert [e for e in events if e[0] == "definition.changed"] == [
        (
            "definition.changed",
            {
                "object_type": "pipeline",
                "object_id": graph["id"],
                "kind": "node_added",
                "actor_kind": "user",
                "actor_name": "You",
            },
        )
    ]
    assert seen == [2], "created and node_added are both committed when the event goes out"
    refused = client.post(f"{graph_url(graph)}/nodes", json={"kind": "http", "name": "X"})
    assert refused.status_code == 422, refused.text
    assert len([e for e in events if e[0] == "definition.changed"]) == 1
    assert len(_entries(client, "/api/pipelines", graph["id"])) == 2


# ── the observe door ──────────────────────────────────────────────────


def test_publishing_through_the_observe_door_is_told_with_its_own_channel(
    gated: TestClient,
) -> None:
    graph = gated.post("/api/pipelines", json={"name": "Watch"}, headers=HEADERS).json()
    done = gated.put(
        f"/api/pipelines/{graph['id']}/observe",
        json={"enabled": True, "days": 3, "publish": True},
        headers=HEADERS,
    )
    assert done.status_code == 200, done.text
    log = _entries(gated, "/api/pipelines", graph["id"], **HEADERS)
    assert [e["kind"] for e in log] == ["created", "settings_changed", "published"]
    assert log[1]["data"] == {"fields": ["observe"]}


# ── guards ────────────────────────────────────────────────────────────

GUARD = {
    "name": "Cap",
    "trigger": {"type": "event", "events": ["enter"]},
    "when": {
        "type": "group",
        "mode": "all",
        "items": [{"type": "condition", "field": "runs", "op": "at_least", "value": 1}],
    },
    "consequence": "continue",
}


def test_every_write_to_a_guard_is_one_entry_and_an_attachment_is_told_on_both_sides(
    client: TestClient,
) -> None:
    guard = client.post("/api/guards", json=GUARD).json()
    pipeline = post(client, "/api/pipelines", name="Holder")
    url = f"/api/guards/{guard['id']}"
    assert (
        client.patch(
            url, json={**GUARD, "name": "Cap 2", "description": "words " + SECRET}
        ).status_code
        == 200
    )
    assert (
        client.patch(
            url, json={**GUARD, "name": "Cap 2", "description": "words " + SECRET}
        ).status_code
        == 200
    )
    assert client.post(f"{url}/publish").status_code == 200
    attached = client.post(
        "/api/guard-attachments",
        json={"guard_id": guard["id"], "graph_id": pipeline["id"], "scope_type": "pipeline"},
    )
    assert attached.status_code == 201, attached.text
    attachment = f"/api/guard-attachments/{attached.json()['id']}"
    assert client.put(f"{attachment}/enabled", json={"enabled": False}).status_code == 200
    assert (
        client.put(f"{attachment}/enabled", json={"enabled": False}).status_code == 200
    )  # no change
    assert client.put(f"{attachment}/enabled", json={"enabled": True}).status_code == 200
    assert client.delete(attachment).status_code == 204
    assert client.delete(url).status_code == 204

    log = _entries(client, "/api/guards", guard["id"])
    assert [(e["kind"], e["data"]) for e in log] == [
        ("created", {"name": "Cap"}),
        ("renamed", {"from": "Cap", "to": "Cap 2"}),
        ("settings_changed", {"fields": ["description"]}),
        ("published", {"version": 1}),
        ("attached", {"holder": "Holder", "holder_kind": "pipeline", "scope_type": "pipeline"}),
        ("deactivated", {"holder": "Holder", "holder_kind": "pipeline", "scope_type": "pipeline"}),
        ("activated", {"holder": "Holder", "holder_kind": "pipeline", "scope_type": "pipeline"}),
        ("detached", {"holder": "Holder", "holder_kind": "pipeline", "scope_type": "pipeline"}),
        ("deleted", {"name": "Cap 2"}),
    ]
    assert {(e["actor_kind"], e["actor_name"]) for e in log} == {("user", "You")}
    assert SECRET not in json.dumps(log)
    holder = _entries(client, "/api/pipelines", pipeline["id"])
    assert [(e["kind"], e["data"]) for e in holder][1:] == [
        ("guard_attached", {"guard": "Cap 2", "scope_type": "pipeline"}),
        ("guard_deactivated", {"guard": "Cap 2", "scope_type": "pipeline"}),
        ("guard_activated", {"guard": "Cap 2", "scope_type": "pipeline"}),
        ("guard_detached", {"guard": "Cap 2", "scope_type": "pipeline"}),
    ]


def test_a_guard_published_through_the_integration_api_is_an_api_entry(gated: TestClient) -> None:
    guard = gated.post("/api/v1/guards", json=GUARD, headers=HEADERS)
    assert guard.status_code == 201, guard.text
    guard_id = guard.json()["id"]
    assert gated.post(f"/api/v1/guards/{guard_id}/publish", headers=HEADERS).status_code == 200
    log = _entries(gated, "/api/guards", guard_id, **HEADERS)
    assert _summary(log) == [("created", "api", "api"), ("published", "api", "api")]


# ── agents ────────────────────────────────────────────────────────────


def test_every_write_to_an_agent_is_one_entry_of_names(gated: TestClient) -> None:
    agent = make_agent(gated, publish=False)
    agent_id = agent["id"]
    url = f"/api/agents/{agent_id}"
    draft = {**agent["draft"], "user_prompt": "Second ${input.ticket} " + SECRET, "max_tokens": 100}
    assert gated.put(f"{url}/draft", json=draft, headers=HEADERS).status_code == 200
    assert (
        gated.put(f"{url}/draft", json=draft, headers=HEADERS).status_code == 200
    )  # the same: nothing
    assert gated.post(f"{url}/publish", headers=HEADERS).status_code == 200
    assert gated.patch(url, json={"active": False}, headers=HEADERS).status_code == 200
    assert gated.patch(url, json={"active": False}, headers=HEADERS).status_code == 200  # nothing
    assert (
        gated.patch(url, json={"active": True, "name": "Triage 2"}, headers=HEADERS).status_code
        == 200
    )
    assert gated.patch(url, json={"description": "d " + SECRET}, headers=HEADERS).status_code == 200
    assert (
        gated.put(f"{url}/draft", json={**draft, "max_tokens": 5}, headers=HEADERS).status_code
        == 200
    )
    assert gated.post(f"{url}/draft/discard", headers=HEADERS).status_code == 200
    assert gated.post(f"{url}/versions/1/republish", headers=HEADERS).status_code == 409
    assert gated.delete(url, headers=HEADERS).status_code == 204

    log = _entries(gated, "/api/agents", agent_id, **HEADERS)
    assert [(e["kind"], e["data"]) for e in log] == [
        ("created", {"name": "Triage"}),
        ("draft_saved", {"fields": ["max_tokens", "user_prompt"]}),
        ("published", {"version": 1}),
        ("deactivated", {}),
        ("renamed", {"from": "Triage", "to": "Triage 2"}),
        ("activated", {}),
        ("settings_changed", {"fields": ["description"]}),
        ("draft_saved", {"fields": ["max_tokens"]}),
        ("discarded", {"version": 1}),
        ("deleted", {"name": "Triage 2"}),
    ]
    assert {(e["actor_kind"], e["actor_name"]) for e in log} == {("api", "user")}
    assert SECRET not in json.dumps(log)


def test_an_agent_created_in_the_browser_is_the_user(client: TestClient) -> None:
    agent = client.post("/api/agents", json={"name": "Browser"}).json()
    assert _summary(_entries(client, "/api/agents", agent["id"])) == [("created", "user", "You")]
