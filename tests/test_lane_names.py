"""A lane has an id (uuid) and a name (its title); the key it was made from says nothing after a rename (ADR-090).

The owner's board: the lane that was made as ``in_progress`` is called *Must have*, ``done`` is *MVP*, a later lane called *DONE* got the key
``done_2`` (since migration 0096 the key is the id, nothing of that is left in the storage; the tests keep the board and the refusals). An agent that took the keys for the meaning found 0 cards in *Must have* and *DONE*. Every interface now takes the name (or the id),
shows names, and an unknown lane is an error that lists the lanes, never an empty answer. The key is not an input any more (addendum 2):
``status: "done"`` once landed in *MVP*.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable, Generator
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from alembic import command
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import guard_views
from tests.helpers import alembic_config
from tests.test_integration import HEADERS, TOKEN
from tests.test_mcp import _call


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        c.db = settings.data_dir / settings.database_filename  # type: ignore[attr-defined]
        yield c


def _stored_keys(api: TestClient) -> dict[str, str]:
    """title -> the key the lane carries in storage: its id (migration 0096)."""
    with sqlite3.connect(api.db) as conn:  # type: ignore[attr-defined]
        return {title: key for key, title in conn.execute("SELECT key, title FROM lanes")}


def _rename(api: TestClient, lane: str, title: str) -> None:
    response = api.put(f"/api/lanes/{lane}", json={"title": title})
    assert response.status_code == 200, response.text


def _board(api: TestClient) -> dict[str, dict[str, Any]]:
    """The owner's lanes, with a card or more in each: title -> {lane, cards}."""
    _rename(api, "Backlog", "Optional")
    _rename(api, "In Progress", "Must have")
    _rename(api, "Done", "MVP")
    assert api.post("/api/lanes", json={"title": "DONE"}).status_code == 201
    lanes = {lane["title"]: lane for lane in api.get("/api/lanes").json()}
    keys = _stored_keys(
        api
    )  # no slug of a first title is left to mislead: the key is the id (migration 0096)
    assert keys == {title: lane["id"] for title, lane in lanes.items()}
    for title, how_many in (("Optional", 2), ("Must have", 3), ("MVP", 4), ("DONE", 1)):
        for n in range(how_many):
            created = api.post("/api/tasks", json={"title": f"{title} {n}", "status": title})
            assert created.status_code == 201, created.text
    return lanes


def _names(cards: list[dict[str, Any]]) -> list[str]:
    return sorted(c["title"] for c in cards)


def test_every_lane_has_a_uuid_and_a_rename_keeps_it(api: TestClient) -> None:
    before = {lane["position"]: lane["id"] for lane in api.get("/api/lanes").json()}
    assert len(set(before.values())) == 3 and all(len(i) == 36 for i in before.values())
    _rename(api, "In Progress", "Must have")
    after = {lane["position"]: lane["id"] for lane in api.get("/api/lanes").json()}
    assert after == before, "the id survives a rename"
    added = api.post("/api/lanes", json={"title": "Later"}).json()
    new = next(lane for lane in added if lane["title"] == "Later")
    assert len(new["id"]) == 36 and new["id"] not in before.values()


def test_the_owners_lanes_are_found_by_name_and_by_id_not_as_empty(api: TestClient) -> None:
    lanes = _board(api)
    for lane, expected in (("Must have", 3), ("MVP", 4), ("DONE", 1), ("Optional", 2)):
        failed, cards = _call(api, "list_artifacts", lane=lane, brief=True)
        assert not failed, cards
        assert len(cards) == expected, (lane, cards)
        failed, counted = _call(api, "count_artifacts", lane=lane)
        assert not failed and counted["total"] == expected and counted["lane"] == lane
        failed, by_id = _call(api, "list_artifacts", lane=lanes[lane]["id"], brief=True)
        assert not failed and _names(by_id) == _names(cards)
    failed, spaced = _call(api, "list_artifacts", lane="  must HAVE ", brief=True)
    assert not failed and len(spaced) == 3, "case and the spaces at the ends do not matter"
    failed, found = _call(api, "search_artifacts", query="Must have", lane="Must have")
    assert not failed and len(found) == 3
    failed, moved = _call(api, "count_artifacts", lane="MVP")
    assert not failed and moved["total"] == 4


def test_an_unknown_lane_is_an_error_that_lists_the_lanes_never_an_empty_answer(
    api: TestClient,
) -> None:
    _board(api)
    for tool, extra in (
        ("list_artifacts", {}),
        ("count_artifacts", {}),
        ("search_artifacts", {"query": "card"}),
        ("move_artifacts", {"artifacts": ["1"]}),
        ("create_artifact", {"title": "x"}),
        ("update_artifact", {"artifact": "1"}),
    ):
        failed, text = _call(api, tool, lane="in-progress", **extra)
        assert failed, (tool, text)
        assert "Unknown lane 'in-progress'" in text, (tool, text)
        assert "Lanes: Optional, Must have, MVP, DONE" in text, (tool, text)
    response = api.post("/api/tasks", json={"title": "x", "status": "nowhere"})
    assert response.status_code == 422
    assert "Unknown lane 'nowhere'. Lanes: Optional, Must have, MVP, DONE" in response.text


def test_the_tools_show_names_and_ids_and_nothing_of_the_old_keys(api: TestClient) -> None:
    lanes = _board(api)
    failed, listed = _call(api, "list_lanes")
    assert not failed
    assert [lane["name"] for lane in listed] == ["Optional", "Must have", "MVP", "DONE"]
    for lane in listed:
        assert set(lane) == {
            "name",
            "id",
            "style",
            "meaning",  # ADR-109 (card #185)
            "artifact_count",
            "position",
            "deletable",
        }, lane
        assert lane["id"] == lanes[lane["name"]]["id"]
    failed, brief = _call(api, "list_artifacts", lane="Must have", brief=True)
    assert not failed
    assert {c["lane"] for c in brief} == {"Must have"}
    assert {c["lane_id"] for c in brief} == {lanes["Must have"]["id"]}
    failed, full = _call(api, "get_artifact", artifact=str(brief[0]["number"]))
    assert not failed
    assert full["lane"] == "Must have" and full["lane_id"] == lanes["Must have"]["id"]
    assert "status" not in full and "lane_name" not in full
    assert "in_progress" not in str(brief) and "in_progress" not in str(full)
    failed, created = _call(api, "create_artifact", title="By id", lane=lanes["DONE"]["id"])
    assert not failed and created["lane"] == "DONE"
    failed, updated = _call(api, "update_artifact", artifact=str(created["number"]), lane="MVP")
    assert not failed and updated["lane"] == "MVP"


def test_move_artifacts_takes_a_name_or_an_id_and_says_where_to(api: TestClient) -> None:
    lanes = _board(api)
    failed, answer = _call(api, "move_artifacts", artifacts=["1", "2"], lane="Must have")
    assert not failed, answer
    assert [r["to"] for r in answer["results"]] == ["Must have", "Must have"]
    failed, counted = _call(api, "count_artifacts", lane="Must have")
    assert counted["total"] == 5
    failed, answer = _call(api, "move_artifacts", artifacts=["1"], lane=lanes["DONE"]["id"])
    assert not failed and answer["results"][0]["to"] == "DONE"


def test_the_rest_interface_keeps_its_fields_and_takes_the_new_forms(api: TestClient) -> None:
    lanes = _board(api)
    card = api.get("/api/tasks").json()[0]
    assert {"status", "lane_name", "lane_id"} <= set(
        card
    )  # `status` stays the internal storage key
    assert card["lane_name"] == "Optional"
    assert card["lane_id"] == lanes["Optional"]["id"]
    by_id = api.post("/api/tasks", json={"title": "by id", "status": lanes["MVP"]["id"]})
    by_name = api.post("/api/tasks", json={"title": "by name", "status": "must HAVE"})
    assert [r.status_code for r in (by_id, by_name)] == [201, 201]
    assert by_id.json()["lane_name"] == "MVP", "the id was taken"
    assert by_name.json()["lane_name"] == "Must have", "the name, ignoring its case, was taken"
    moved = api.patch(f"/api/tasks/{by_id.json()['id']}", json={"status": "DONE"})
    assert moved.status_code == 200 and moved.json()["lane_name"] == "DONE"
    for old_key in ("in_progress", "in-progress", "done_2"):
        bad = api.patch(f"/api/tasks/{by_id.json()['id']}", json={"status": old_key})
        assert bad.status_code == 422, old_key
        assert "Lanes: Optional, Must have, MVP, DONE" in bad.text, old_key
    integration = api.get("/api/v1/artifacts").json()
    assert all("lane_name" in c and "lane_id" in c for c in integration)


def test_a_lane_in_a_path_is_taken_by_name_or_id_not_by_key(api: TestClient) -> None:
    lanes = _board(api)
    renamed = api.put(f"/api/lanes/{lanes['MVP']['id']}", json={"title": "Shipped"})
    assert renamed.status_code == 200, renamed.text
    assert "Shipped" in [lane["title"] for lane in renamed.json()]
    again = api.put("/api/lanes/Shipped", json={"title": "MVP"})
    assert again.status_code == 200, again.text
    unknown = api.put("/api/lanes/nowhere", json={"title": "x"})
    assert unknown.status_code == 404
    for old_key in ("in_progress", "done_2"):  # a key is a relic: not a lane in a path either
        assert api.put(f"/api/lanes/{old_key}", json={"title": "x"}).status_code == 404, old_key
        assert api.get(f"/api/lanes/{old_key}/rules").status_code == 404, old_key
    by_id = api.get(f"/api/lanes/{lanes['MVP']['id']}/rules")
    assert by_id.status_code == 200 and by_id.json() == {"rules": []}


def test_a_lane_called_like_another_lanes_old_key_is_found_by_its_name(api: TestClient) -> None:
    """A lane can be called what another lane's old key is: the name is the lane, the key is nothing (the id still reaches the other lane)."""
    _rename(api, "Done", "Shipped")  # the lane with the key ``done`` is called Shipped now
    _rename(api, "Backlog", "done")  # the lane made as backlog is called ``done``
    lanes = {lane["title"]: lane for lane in api.get("/api/lanes").json()}
    created = api.post("/api/tasks", json={"title": "x", "status": "done"})
    assert created.status_code == 201
    assert created.json()["lane_id"] == lanes["done"]["id"], (
        "the name, not the key of the other lane"
    )
    by_id = api.post("/api/tasks", json={"title": "y", "status": lanes["Shipped"]["id"]})
    assert by_id.json()["lane_name"] == "Shipped", "its id reaches that other lane"


def test_the_web_page_never_shows_a_lane_id(api: TestClient) -> None:
    """The page uses a lane's id as the address of the lane (``data-lane``), but never as something the user reads."""
    lanes = _board(api)
    page = api.get("/", headers={"Accept": "text/html"})
    assert page.status_code == 200
    shown = re.sub(  # the answers that come with the page (ADR-190) are data for http.js, a browser draws none of it
        r'<script type="application/json" data-first-get="[^"]*">.*?</script>',
        " ",
        page.text,
        flags=re.S,
    )
    visible = re.sub(
        r"<[^>]*>", " ", shown
    )  # what is left when the markup, with its attributes, is gone
    for lane in lanes.values():
        assert f'data-lane="{lane["id"]}"' in page.text
        assert lane["id"] not in visible


# ── the migration ────────────────────────────────────────────────────


def test_migration_0069_gives_every_lane_a_uuid_and_loses_nothing(
    at_revision: Callable[[str], Any],
) -> None:
    path = at_revision("0068")
    guard_views.install(path)
    with sqlite3.connect(path) as conn:
        conn.execute(
            "INSERT INTO tasks (id, title, status, position, number) VALUES ('t1', 'T', 'done', 1, 1)"
        )
        before = conn.execute("SELECT key, title FROM lanes ORDER BY position").fetchall()
    command.upgrade(alembic_config(), "0069")
    guard_views.install(path)
    with sqlite3.connect(path) as conn:
        rows = conn.execute("SELECT key, title, uuid FROM lanes ORDER BY position").fetchall()
        assert [(k, t) for k, t, _ in rows] == before, "no lane was lost or changed"
        ids = [u for _, _, u in rows]
        assert all(len(u) == 36 for u in ids) and len(set(ids)) == len(ids)
        assert conn.execute("SELECT id FROM tasks").fetchall() == [("t1",)], (
            "the card is still there"
        )
        assert conn.execute("SELECT COUNT(*) FROM v_guard_lanes").fetchall() == [(len(rows),)]
        assert conn.execute("SELECT COUNT(*) FROM v_guard_artifacts").fetchall() == [(1,)]
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE lanes SET uuid = ?", (ids[0],))
    command.downgrade(alembic_config(), "0068")
    with sqlite3.connect(path) as conn:
        assert "uuid" not in [r[1] for r in conn.execute("PRAGMA table_info(lanes)")]
        assert conn.execute("SELECT key, title FROM lanes ORDER BY position").fetchall() == before
        assert conn.execute("SELECT id FROM tasks").fetchall() == [("t1",)]
    command.upgrade(alembic_config(), "head")


def test_migration_0069_is_not_disturbed_by_the_empty_copy_a_failed_start_left_behind(
    at_revision: Callable[[str], Any],
) -> None:
    path = at_revision("0068")
    guard_views.install(path)
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE _alembic_tmp_lanes (key VARCHAR(32) PRIMARY KEY)")
    command.upgrade(alembic_config(), "0069")
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM lanes WHERE uuid != ''").fetchone()[0] == 3


def _owners_lanes_without_a_done_title(api: TestClient) -> dict[str, dict[str, Any]]:
    """The lane made as ``done`` is titled MVP and no lane is titled DONE: ``done`` fits no title at all."""
    _rename(api, "Backlog", "Optional")
    _rename(api, "In Progress", "Must have")
    _rename(api, "Done", "MVP")
    lanes = {lane["title"]: lane for lane in api.get("/api/lanes").json()}
    assert _stored_keys(api) == {title: lane["id"] for title, lane in lanes.items()}
    return lanes


def test_an_old_key_is_not_a_lane_it_is_the_error_with_the_names(api: TestClient) -> None:
    """The mistake of 2026-12-01: ``status: "done"`` landed in the lane titled MVP, because that lane had been made as ``done``."""
    lanes = _owners_lanes_without_a_done_title(api)
    card = api.post("/api/tasks", json={"title": "Dropped", "status": "Optional"}).json()
    names = "Lanes: Optional, Must have, MVP"
    for key in ("done", "in_progress", "in-progress", "backlog"):
        created = api.post("/api/tasks", json={"title": "x", "status": key})
        assert created.status_code == 422, key
        assert f"Unknown lane '{key}'. {names}" in created.json()["detail"], key
        moved = api.patch(f"/api/tasks/{card['id']}", json={"status": key})
        assert moved.status_code == 422 and names in moved.json()["detail"], key
        failed, text = _call(api, "update_artifact", artifact=str(card["number"]), lane=key)
        assert failed and f"Unknown lane '{key}'" in text and names in text, (key, text)
        failed, text = _call(api, "list_artifacts", lane=key)
        assert failed and names in text, key
    assert api.get(f"/api/tasks/{card['id']}").json()["lane_id"] == lanes["Optional"]["id"]
    assert [t["title"] for t in api.get("/api/tasks").json()] == ["Dropped"], "no card was made"


def test_a_lane_is_found_by_id_by_the_exact_title_and_by_the_title_in_another_case(
    api: TestClient,
) -> None:
    lanes = _owners_lanes_without_a_done_title(api)
    card = api.post("/api/tasks", json={"title": "Moves", "status": "Optional"}).json()
    for value in (lanes["MVP"]["id"], "MVP", "mvp", "  Mvp  "):
        moved = api.patch(f"/api/tasks/{card['id']}", json={"status": value})
        assert moved.status_code == 200 and moved.json()["lane_name"] == "MVP", value
        back = api.patch(f"/api/tasks/{card['id']}", json={"status": "Optional"})
        assert back.json()["lane_name"] == "Optional"
    assert (
        api.patch(f"/api/tasks/{card['id']}", json={"status": "must have"}).json()["lane_name"]
        == "Must have"
    )
    failed, listed = _call(api, "list_artifacts", lane="MVP", brief=True)
    assert not failed and listed == []


def test_a_title_that_fits_several_lanes_is_an_error_not_a_guess() -> None:
    """Titles are unique ignoring case (a unique index), so the data must be broken to have two: the resolver still refuses to guess."""
    from types import SimpleNamespace

    from openartifact.models import Lane
    from openartifact.tasks.lanes import pick_lane

    rows = cast(
        list[Lane],
        [
            SimpleNamespace(key="a", uuid="11111111-1111-1111-1111-111111111111", title="Done"),
            SimpleNamespace(key="b", uuid="22222222-2222-2222-2222-222222222222", title="done"),
        ],
    )
    assert pick_lane(rows, "DONE") is None, "two titles fit, neither is taken"
    assert pick_lane(rows, "Done") is rows[0], "the exact title is one lane"
    assert pick_lane(rows, rows[1].uuid) is rows[1], "the id is always one lane"
    assert pick_lane(rows, "a") is None, "a key is not a lane"
