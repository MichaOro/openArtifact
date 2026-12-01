"""The change log of pipelines, actions, guards and agents (card #253, ADR-126): the table, the recorder, the read route, the event and
the migration. These tests write the entries themselves; the mutation sites that write them on their own are in
``tests/test_definition_changes_sites.py`` (card #254)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Awaitable, Callable, Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from alembic import command
from openartifact.activity.recorder import SHORT
from openartifact.app import _create_app
from openartifact.changes import recorder
from openartifact.changes.schemas import ChangeRead
from openartifact.comments.schemas import Author
from openartifact.config import Settings
from openartifact.models import DefinitionChange
from tests.helpers import alembic_config

ASSISTANT = Author("assistant", "Assistant")
YOU = Author("user", "You")
TOKEN = "changes-admin-token-" + "x" * 20


def _call[T](client: TestClient, work: Callable[[], Awaitable[T]]) -> T:
    return client.portal.call(work)  # type: ignore[union-attr]


def _record(
    client: TestClient,
    object_type: str,
    object_id: str,
    kind: str = "draft",
    actor: Author = YOU,
    data: dict[str, Any] | None = None,
    at: datetime | None = None,
) -> ChangeRead:
    """Write one entry the way a mutation site will: in its own transaction, committed, then announced."""
    opener = client.app.state.engine._session  # type: ignore[attr-defined]

    async def work() -> ChangeRead:
        async with opener() as session:
            entry = await recorder.record(session, object_type, object_id, kind, actor, data, at=at)
            await session.commit()
        return entry

    return _call(client, work)


def _create(client: TestClient, url: str, body: dict[str, Any]) -> dict[str, Any]:
    response = client.post(url, json=body)
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def _clear(client: TestClient) -> None:
    """Remove every entry the creation of the objects wrote, so a test counts only its own."""
    opener = client.app.state.engine._session  # type: ignore[attr-defined]

    async def work() -> None:
        async with opener() as session:
            await session.execute(delete(DefinitionChange))
            await session.commit()

    _call(client, work)


def _objects(client: TestClient) -> dict[str, tuple[str, str]]:
    """One object of each type: object type -> (id, URL of its collection)."""
    pipeline = _create(client, "/api/pipelines", {"name": "P"})
    action = _create(client, "/api/actions", {"name": "A"})
    guard = _create(
        client,
        "/api/guards",
        {
            "name": "G",
            "trigger": {"type": "event", "events": ["enter"]},
            "when": {
                "type": "group",
                "mode": "all",
                "items": [{"type": "condition", "field": "runs", "op": "at_least", "value": 1}],
            },
            "consequence": "continue",
        },
    )
    agent = _create(client, "/api/agents", {"name": "Helper"})
    _clear(
        client
    )  # creating them wrote their own "created" entries (card #254): these tests count only what they write
    return {
        "pipeline": (pipeline["id"], "/api/pipelines"),
        "action": (action["id"], "/api/actions"),
        "guard": (guard["id"], "/api/guards"),
        "agent": (agent["id"], "/api/agents"),
    }


# ── record and read, for each type of object ──────────────────────────


def test_an_entry_is_written_and_read_back_for_each_type_of_object(client: TestClient) -> None:
    for object_type, (object_id, base) in _objects(client).items():
        _record(
            client,
            object_type,
            object_id,
            "node_changed",
            YOU,
            {"node": "Fetch", "fields": ["url", "method"]},
        )
        page = client.get(f"{base}/{object_id}/changes")
        assert page.status_code == 200, f"{object_type}: {page.text}"
        [entry] = page.json()["items"]
        assert (entry["object_type"], entry["object_id"], entry["kind"]) == (
            object_type,
            object_id,
            "node_changed",
        )
        assert (entry["actor_kind"], entry["actor_name"]) == ("user", "You")
        assert entry["data"] == {"node": "Fetch", "fields": ["url", "method"]}
        assert page.json()["next"] is None


def test_an_entry_of_one_object_is_not_in_the_log_of_another_object_or_type(
    client: TestClient,
) -> None:
    objects = _objects(client)
    pipeline_id, _ = objects["pipeline"]
    _record(client, "pipeline", pipeline_id, "created")
    action_id, action_base = objects["action"]
    assert client.get(f"{action_base}/{action_id}/changes").json()["items"] == []
    # the same id asked as an action is an action that does not exist: no entries, so 404
    assert client.get(f"/api/actions/{pipeline_id}/changes").status_code == 404


def test_the_agent_log_is_read_by_id_or_by_name(client: TestClient) -> None:
    agent_id, _ = _objects(client)["agent"]
    _record(client, "agent", agent_id, "draft", ASSISTANT, {"fields": ["system_prompt"]})
    by_id = client.get(f"/api/agents/{agent_id}/changes").json()["items"]
    by_name = client.get("/api/agents/Helper/changes").json()["items"]
    assert by_id == by_name and [e["data"] for e in by_id] == [{"fields": ["system_prompt"]}]


def test_the_author_kind_assistant_is_stored_and_read(client: TestClient) -> None:
    pipeline_id, base = _objects(client)["pipeline"]
    entry = _record(client, "pipeline", pipeline_id, "edge_added", ASSISTANT, {"edge": "A to B"})
    assert (entry.actor_kind, entry.actor_name) == ("assistant", "Assistant")
    [read] = client.get(f"{base}/{pipeline_id}/changes").json()["items"]
    assert (read["actor_kind"], read["actor_name"]) == ("assistant", "Assistant")


# ── what is never stored ──────────────────────────────────────────────


def test_a_long_text_is_cut_and_a_secret_under_a_secret_name_is_hidden(client: TestClient) -> None:
    pipeline_id, base = _objects(client)["pipeline"]
    long_prompt = "Summarise the ticket. " * 200
    entry = _record(
        client,
        "pipeline",
        pipeline_id,
        "node_changed",
        YOU,
        {
            "node": "Ask",
            "to": long_prompt,
            "api_key": "sk-live-1234567890",
            "headers": {"Authorization": "Bearer abc.def.ghi", "Accept": "text/plain"},
            "fields": [f"f{n}" for n in range(200)],
        },
    )
    assert entry.data["to"] == long_prompt[: SHORT - 1] + "…"
    assert entry.data["api_key"] == "***"
    assert entry.data["headers"] == {"Authorization": "***", "Accept": "text/plain"}
    assert len(entry.data["fields"]) == recorder.LIST_MAX
    raw = client.get(f"{base}/{pipeline_id}/changes").text
    assert "sk-live-1234567890" not in raw and "abc.def.ghi" not in raw
    assert long_prompt not in raw


def test_a_deeply_nested_value_is_reduced_to_its_key_names() -> None:
    cleaned = recorder.clean({"a": {"b": {"c": {"password": "hunter2", "d": "x"}}}})
    assert cleaned == {"a": {"b": {"c": ["d", "password"]}}}
    assert "hunter2" not in json.dumps(cleaned)


def test_an_unknown_object_type_or_a_bad_kind_is_refused(client: TestClient) -> None:
    with pytest.raises(ValueError, match=r"unknown object type 'card'"):
        _record(client, "card", "x")
    with pytest.raises(ValueError, match=r"the kind must be 1 to 32 characters"):
        _record(client, "agent", "x", kind="k" * 33)
    with pytest.raises(ValueError, match=r"the kind must be 1 to 32 characters"):
        _record(client, "agent", "x", kind="")


# ── the cap ───────────────────────────────────────────────────────────


def test_the_oldest_entries_beyond_the_cap_are_removed_per_object(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(recorder, "MAX_PER_OBJECT", 5)
    objects = _objects(client)
    pipeline_id, base = objects["pipeline"]
    other_id, _ = objects["guard"]
    start = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    _record(client, "guard", other_id, "created", at=start)
    for number in range(8):
        _record(
            client,
            "pipeline",
            pipeline_id,
            "draft",
            data={"n": number},
            at=start + timedelta(minutes=number),
        )
    items = client.get(f"{base}/{pipeline_id}/changes").json()["items"]
    assert [e["data"]["n"] for e in items] == [7, 6, 5, 4, 3]  # the newest five
    assert len(client.get(f"/api/guards/{other_id}/changes").json()["items"]) == 1, (
        "another object keeps its entry"
    )


def test_the_default_cap_is_500() -> None:
    assert recorder.MAX_PER_OBJECT == 500


# ── pages ─────────────────────────────────────────────────────────────


def test_the_log_pages_newest_first_by_a_before_cursor_and_checks_its_input(
    client: TestClient,
) -> None:
    pipeline_id, base = _objects(client)["pipeline"]
    start = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    for number in range(5):
        _record(
            client,
            "pipeline",
            pipeline_id,
            "draft",
            data={"n": number},
            at=start + timedelta(minutes=number),
        )
    url = f"{base}/{pipeline_id}/changes"
    first = client.get(url, params={"limit": 3}).json()
    assert [e["data"]["n"] for e in first["items"]] == [4, 3, 2]
    second = client.get(url, params={"limit": 3, "before": first["next"]}).json()
    assert [e["data"]["n"] for e in second["items"]] == [1, 0]
    assert second["next"] is None
    assert client.get(url, params={"limit": 0}).status_code == 422
    assert client.get(url, params={"limit": 201}).status_code == 422
    refused = client.get(url, params={"before": "nonsense"})
    assert (refused.status_code, refused.json()["detail"]) == (422, "The cursor is not valid")


# ── a deleted object ──────────────────────────────────────────────────


def test_the_entries_of_a_deleted_object_stay_and_are_still_read(client: TestClient) -> None:
    objects = _objects(client)
    guard_id, base = objects["guard"]
    agent_id, agent_base = objects["agent"]
    pipeline_id, pipeline_base = objects["pipeline"]
    for object_type, object_id in (
        ("guard", guard_id),
        ("agent", agent_id),
        ("pipeline", pipeline_id),
    ):
        _record(client, object_type, object_id, "created", YOU, {"name": "gone"})
    for url in (f"{base}/{guard_id}", f"{agent_base}/{agent_id}", f"{pipeline_base}/{pipeline_id}"):
        assert client.delete(url).status_code == 204, url
        assert client.get(url).status_code == 404, f"{url} is deleted"
    # the delete of each object wrote its own "deleted" entry (card #254), newest first; the entry written before stays
    names = {guard_id: "G", agent_id: "Helper", pipeline_id: "P"}
    for object_id, url in (
        (guard_id, f"{base}/{guard_id}"),
        (agent_id, f"{agent_base}/{agent_id}"),
        (pipeline_id, f"{pipeline_base}/{pipeline_id}"),
    ):
        entries = client.get(f"{url}/changes").json()["items"]
        assert [(e["kind"], e["data"]) for e in entries] == [
            ("deleted", {"name": names[object_id]}),
            ("created", {"name": "gone"}),
        ], url


def test_an_id_that_never_existed_is_a_404_with_the_name_of_the_object(client: TestClient) -> None:
    for base, label in (
        ("/api/pipelines", "Pipeline"),
        ("/api/actions", "Action"),
        ("/api/guards", "Guard"),
        ("/api/agents", "Agent"),
    ):
        response = client.get(f"{base}/no-such-id/changes")
        assert (response.status_code, response.json()["detail"]) == (404, f"{label} not found")


# ── the event ─────────────────────────────────────────────────────────


def test_announce_publishes_the_event_with_names_and_never_the_data(
    client: TestClient, published: list[tuple[str, dict[str, Any]]]
) -> None:
    entry = _record(client, "agent", "agent-1", "draft", ASSISTANT, {"fields": ["model"]})
    recorder.announce(client.app.state.event_bus, entry)  # type: ignore[attr-defined]
    assert published == [
        (
            "definition.changed",
            {
                "object_type": "agent",
                "object_id": "agent-1",
                "kind": "draft",
                "actor_kind": "assistant",
                "actor_name": "Assistant",
            },
        )
    ]


# ── the route is gated like the others ────────────────────────────────


@pytest.fixture
def gated(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings)) as c:
        yield c


def test_without_a_token_the_change_log_is_refused_and_with_one_it_is_read(
    gated: TestClient,
) -> None:
    for base in ("/api/pipelines", "/api/actions", "/api/guards", "/api/agents"):
        assert gated.get(f"{base}/x/changes").status_code == 401, base
    assert (
        gated.get(
            "/api/pipelines/x/changes", headers={"Authorization": f"Bearer {TOKEN}"}
        ).status_code
        == 404
    )


# ── the migration ─────────────────────────────────────────────────────


def test_migration_0093_makes_the_table_with_the_guard_views_installed_and_the_downgrade_drops_it(
    at_revision: Callable[[str], Path],
) -> None:
    from openartifact.engine.guard_views import install as install_guard_views

    db = at_revision("0092")
    install_guard_views(db)
    with sqlite3.connect(db) as conn:
        views = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")}
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert views and "definition_changes" not in tables, "the test has guard views installed"
    command.upgrade(alembic_config(), "0093")
    with sqlite3.connect(db) as conn:
        columns = {r[1]: r for r in conn.execute("PRAGMA table_info(definition_changes)")}
        assert list(columns) == [
            "id", "object_type", "object_id", "kind", "actor_kind", "actor_name", "data", "created_at",
        ]  # fmt: skip
        assert all(columns[name][3] == 1 for name in columns), "every column is required"
        assert list(conn.execute("PRAGMA foreign_key_list(definition_changes)")) == [], (
            "no foreign key: the entries outlive the object"
        )
        [index] = [
            r
            for r in conn.execute("PRAGMA index_list(definition_changes)")
            if not r[1].startswith("sqlite_autoindex")  # the primary key's own
        ]
        assert index[1] == "ix_definition_changes_object_created" and index[2] == 0
        assert [r[2] for r in conn.execute("PRAGMA index_info(ix_definition_changes_object_created)")] == [
            "object_type", "object_id", "created_at",
        ]  # fmt: skip
        conn.execute(
            "INSERT INTO definition_changes (id, object_type, object_id, kind, actor_kind, actor_name, created_at) "
            "VALUES ('c', 'agent', 'a', 'draft', 'assistant', 'Assistant', '2026-12-01 08:00:00')"
        )
        assert conn.execute("SELECT data FROM definition_changes").fetchone() == ("{}",)
        assert views <= {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")
        }, "the guard views are untouched: no table was rebuilt"
    command.downgrade(alembic_config(), "0092")
    with sqlite3.connect(db) as conn:
        assert "definition_changes" not in {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    command.upgrade(alembic_config(), "head")


# ── the model matches the migration ───────────────────────────────────


def test_the_model_names_the_table_and_the_index_of_the_migration() -> None:
    assert DefinitionChange.__tablename__ == "definition_changes"
    [index] = DefinitionChange.__table__.indexes  # type: ignore[attr-defined]
    assert index.name == "ix_definition_changes_object_created"
    assert [c.name for c in index.columns] == ["object_type", "object_id", "created_at"]


def test_the_route_documents_its_path_parameter_and_its_two_query_parameters(
    client: TestClient,
) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    for path, parameter in (
        ("/api/pipelines/{graph_id}/changes", "graph_id"),
        ("/api/actions/{graph_id}/changes", "graph_id"),
        ("/api/guards/{guard_id}/changes", "guard_id"),
        ("/api/agents/{ref}/changes", "ref"),
    ):
        found = {(p["name"], p["in"]) for p in paths[path]["get"]["parameters"]}
        assert found == {(parameter, "path"), ("limit", "query"), ("before", "query")}, path
    assert "/api/v1/guards/{guard_id}/changes" not in paths, "read in the editor only"
