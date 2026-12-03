"""A guard names a lane by its id (ADR-090 addendum 3, card #263 stage 2): ``lane.<id>``. The editor offers titles, the API takes an id or a title
and stores the id, an unknown lane is a 422 with the lane names, a rename does not break the guard, and an empty lane has a fact (0)."""

from __future__ import annotations

import sqlite3
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.guards import condition_text
from openartifact.guards.schemas import GuardGroup
from tests.helpers import post
from tests.test_history import HEADERS, TOKEN

GUARDS = "/api/guards"


@pytest.fixture
def client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        c.db = settings.data_dir / settings.database_filename  # type: ignore[attr-defined]
        yield c


def _lanes(client: TestClient) -> dict[str, str]:
    return {lane["title"]: lane["id"] for lane in client.get("/api/lanes").json()}


def _when(*fields: str, nested: bool = False) -> dict[str, Any]:
    items: list[dict[str, Any]] = [
        {"type": "condition", "field": f, "op": "equals", "value": 0} for f in fields
    ]
    return {
        "type": "group",
        "mode": "all",
        "items": [{"type": "group", "mode": "any", "items": items}] if nested else items,
    }


def _guard(client: TestClient, *fields: str, nested: bool = False) -> Any:
    return client.post(
        GUARDS,
        json={
            "name": "Backlog watch",
            "trigger": {"type": "event", "events": ["enter"]},
            "when": _when(*fields, nested=nested),
            "consequence": "continue",
        },
    )


def _stored_fields(client: TestClient, guard_id: str) -> list[str]:
    return [i["field"] for i in client.get(f"{GUARDS}/{guard_id}").json()["when"]["items"]]


def test_a_title_or_an_id_after_lane_is_saved_as_the_id_also_inside_a_group(
    client: TestClient,
) -> None:
    lanes = _lanes(client)
    made = _guard(client, "lane.backlog", f"lane.{lanes['Done']}", nested=True)
    assert made.status_code == 201, made.text
    inner = made.json()["when"]["items"][0]["items"]
    assert [c["field"] for c in inner] == [f"lane.{lanes['Backlog']}", f"lane.{lanes['Done']}"]
    other = _guard(client, "lane.In progress")  # the title in another case, with a space
    assert other.status_code == 201 and _stored_fields(client, other.json()["id"]) == [
        f"lane.{lanes['In Progress']}"
    ]
    changed = client.patch(
        f"{GUARDS}/{other.json()['id']}", json={"when": _when("lane.DONE", "runs")}
    )
    assert changed.status_code == 200, changed.text
    assert [i["field"] for i in changed.json()["when"]["items"]] == [
        f"lane.{lanes['Done']}",
        "runs",
    ]


def test_a_lane_that_is_not_there_is_a_422_that_names_the_lanes_and_nothing_is_saved(
    client: TestClient,
) -> None:
    refused = _guard(client, "lane.sideways")
    assert refused.status_code == 422
    assert "Unknown lane 'sideways'. Lanes: Backlog, In Progress, Done" in refused.json()["detail"]
    assert client.get(GUARDS).json() == [], "no guard was made"
    good = _guard(client, "lane.backlog").json()
    again = client.patch(f"{GUARDS}/{good['id']}", json={"when": _when("lane.nowhere")})
    assert (
        again.status_code == 422 and "Lanes: Backlog, In Progress, Done" in again.json()["detail"]
    )
    assert _stored_fields(client, good["id"]) == [f"lane.{_lanes(client)['Backlog']}"], (
        "the draft is as it was"
    )


def test_a_guard_still_names_its_lane_after_the_lane_is_renamed(client: TestClient) -> None:
    lanes = _lanes(client)
    guard = _guard(client, "lane.Backlog").json()
    assert (
        client.put(f"/api/lanes/{lanes['Backlog']}", json={"title": "Optional"}).status_code == 200
    )
    assert _stored_fields(client, guard["id"]) == [f"lane.{lanes['Backlog']}"]
    assert (
        client.get(f"{GUARDS}/{guard['id']}")
        .json()["when"]["items"][0]["field"]
        .endswith(lanes["Backlog"])
    )


def test_the_schema_says_that_a_lane_is_named_by_its_id(client: TestClient) -> None:
    fields = {f["key"]: f for f in client.get("/api/rules/schemas/guard").json()["fields"]}
    assert fields["lane."]["names"] == "lanes" and fields["lane."]["prefix"] == "lane."
    assert fields["var."]["names"] is None


def test_the_board_facts_have_every_lane_and_an_empty_lane_is_0_and_the_title_is_said(
    client: TestClient,
) -> None:
    """The runner's lookup of the board: one fact per lane, so ``lane.<id> equals 0`` can hold; the question of a handover names the lane by title."""
    lanes = _lanes(client)
    post(client, "/api/tasks", title="one", status=lanes["In Progress"])
    engine = client.app.state.engine  # type: ignore[attr-defined]
    monitor = engine._monitor(_walk())
    assert monitor.board is not None and monitor.lane_titles is not None
    assert client.portal is not None  # the engine's sessions belong to the application's loop
    facts = client.portal.call(monitor.board)
    assert facts == {
        f"lane.{lanes['Backlog']}": 0,
        f"lane.{lanes['In Progress']}": 1,
        f"lane.{lanes['Done']}": 0,
    }
    titles = client.portal.call(monitor.lane_titles)
    group = GuardGroup.model_validate(_when(f"lane.{lanes['Backlog']}"))
    said = condition_text.describe(group, facts, titles)
    assert said == "Artifacts in lane Backlog is 0 (limit: exactly 0)"
    assert lanes["Backlog"] not in said


def test_the_views_of_the_sqlite_node_say_the_lane_by_id_and_title(client: TestClient) -> None:
    from openartifact.engine import guard_views

    lanes = _lanes(client)
    post(client, "/api/tasks", title="one", status=lanes["Done"])
    guard_views.install(client.db)  # type: ignore[attr-defined]
    with sqlite3.connect(client.db) as conn:  # type: ignore[attr-defined]
        assert conn.execute("SELECT id, title FROM v_guard_lanes ORDER BY position").fetchall() == [
            (lanes[t], t) for t in ("Backlog", "In Progress", "Done")
        ]
        assert conn.execute("SELECT lane, lane_title FROM v_guard_artifacts").fetchall() == [
            (lanes["Done"], "Done")
        ]


def _walk() -> Any:
    from openartifact.engine.runner import _Walk

    return _Walk("task", "execution", {}, pipeline_id=None)
