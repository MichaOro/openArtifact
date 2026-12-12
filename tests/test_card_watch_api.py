"""Watching a card over the API (ADR-149): the routes of the browser and of the integration API, the person they bind to, and the whole way
from a change of a watched card to the box, to what is kept while no page is open and to its acknowledgement."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from openartifact import database, identity
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.events import EventBus
from openartifact.identity import ActingPerson, Evidence
from tests.helpers import build_pipeline, make_task, post, wait_for_run, wait_until

TOKEN = "watch-admin-token-" + "x" * 20
ADMIN = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json, text/event-stream"}


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    """The application with a token: the way in of a script, whose changes are not the user's own."""
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=ADMIN) as c:
        yield c


def _bus(client: TestClient) -> EventBus:
    return client.app.state.event_bus  # type: ignore[no-any-return,attr-defined]


def _sent(tab: Any) -> list[dict[str, Any]]:
    found = []
    while not tab.empty():
        event = tab.get_nowait()
        if event is not None and event.type == "notification.sent":
            found.append(event.data)
    return found


def _move(client: TestClient, task: dict[str, Any], lane: str) -> None:
    response = client.patch(f"/api/tasks/{task['id']}", json={"status": lane})
    assert response.status_code == 200, response.text


# ── the routes ────────────────────────────────────────────────────────


def test_a_card_is_watched_changed_read_and_left_over_the_browser_routes(
    client: TestClient,
) -> None:
    task = make_task(client)
    url = f"/api/tasks/{task['id']}/watch"
    assert client.get(url).json() == {
        "watching": False,
        "types": [],
        "available": [
            "run", "lane", "state", "title", "description", "labels",
            "parent", "comment", "field", "archived", "pinned", "guard",
        ],
        "default": ["run", "lane", "comment", "archived"],
    }  # fmt: skip
    put = client.put(url, json={"types": ["comment", "lane"]})
    assert put.status_code == 200, put.text
    assert (put.json()["watching"], put.json()["types"]) == (True, ["lane", "comment"])
    assert client.get(f"/api/tasks/{task['number']}/watch").json()["types"] == ["lane", "comment"]
    assert client.put(url, json={"types": ["guard"]}).json()["types"] == ["guard"]
    assert client.delete(url).status_code == 204
    assert client.get(url).json()["watching"] is False
    assert client.delete(url).status_code == 204  # not watched: nothing happens


def test_a_type_that_does_not_exist_none_at_all_and_an_unknown_card_are_refused(
    client: TestClient,
) -> None:
    task = make_task(client)
    url = f"/api/tasks/{task['id']}/watch"
    assert client.put(url, json={"types": ["rule"]}).status_code == 422
    assert client.put(url, json={"types": []}).status_code == 422
    assert client.put(url, json={}).status_code == 422
    assert client.put(url, json={"types": ["lane"], "extra": 1}).status_code == 422
    missing = client.put("/api/tasks/9999/watch", json={"types": ["lane"]})
    assert (missing.status_code, missing.json()["detail"]) == (404, "Artifact not found")
    assert client.get(url).json()["watching"] is False


def test_the_integration_api_has_the_same_routes_for_the_operator(api: TestClient) -> None:
    task = make_task(api)
    url = f"/api/v1/artifacts/{task['id']}/watch"
    assert api.put(url, json={"types": ["run"]}).json()["types"] == ["run"]
    assert api.get(f"/api/tasks/{task['id']}/watch").json()["types"] == [
        "run"
    ]  # the same person, the same watch
    assert api.delete(url).status_code == 204


def test_a_request_that_no_person_acts_for_cannot_watch_or_read_what_was_missed(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = make_task(client)

    def nobody(evidence: Evidence) -> ActingPerson | None:
        return None

    monkeypatch.setattr(identity, "default_resolver", nobody)
    for call in (
        client.get(f"/api/tasks/{task['id']}/watch"),
        client.put(f"/api/tasks/{task['id']}/watch", json={"types": ["lane"]}),
        client.delete(f"/api/tasks/{task['id']}/watch"),
        client.get("/api/notifications/missed"),
        client.post("/api/notifications/missed/seen"),
    ):
        assert call.status_code == 403, call.text
        assert "No person acts" in call.json()["detail"]


def test_two_persons_watch_the_same_card_on_their_own(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def by_header(evidence: Evidence) -> ActingPerson | None:
        name = evidence.headers.get("x-person")
        return ActingPerson(name, name.capitalize()) if name else None

    monkeypatch.setattr(identity, "default_resolver", by_header)
    task = make_task(client)
    url = f"/api/tasks/{task['id']}/watch"
    ann, bob = {"x-person": "ann"}, {"x-person": "bob"}
    client.put(url, json={"types": ["lane"]}, headers=ann).raise_for_status()
    assert client.get(url, headers=bob).json()["watching"] is False
    client.put(url, json={"types": ["guard"]}, headers=bob).raise_for_status()
    assert client.get(url, headers=ann).json()["types"] == ["lane"]
    client.delete(url, headers=bob).raise_for_status()
    assert client.get(url, headers=ann).json()["watching"] is True


# ── the list of cards says which ones are watched (addendum 1) ───────


def test_the_list_of_cards_says_which_cards_the_acting_person_watches(
    client: TestClient,
) -> None:
    watched, other = make_task(client, "Watched"), make_task(client, "Other")
    client.put(f"/api/tasks/{watched['id']}/watch", json={"types": ["lane"]}).raise_for_status()
    listed = {t["id"]: t["watched"] for t in client.get("/api/tasks").json()}
    assert listed == {watched["id"]: True, other["id"]: False}
    assert client.get(f"/api/tasks/{watched['id']}").json()["watched"] is None  # one card: not read
    client.delete(f"/api/tasks/{watched['id']}/watch").raise_for_status()
    assert [t["watched"] for t in client.get("/api/tasks").json()] == [False, False]


def test_the_integration_api_lists_watched_with_the_same_read_model(api: TestClient) -> None:
    watched, other = make_task(api, "Watched"), make_task(api, "Other")
    api.put(f"/api/v1/artifacts/{watched['id']}/watch", json={"types": ["run"]}).raise_for_status()
    listed = api.get("/api/v1/artifacts")
    assert listed.status_code == 200, listed.text
    assert {t["id"]: t["watched"] for t in listed.json()} == {
        watched["id"]: True,
        other["id"]: False,
    }


def test_the_list_says_nothing_about_watching_when_no_person_acts(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = make_task(client)
    client.put(f"/api/tasks/{task['id']}/watch", json={"types": ["lane"]}).raise_for_status()

    def nobody(evidence: Evidence) -> ActingPerson | None:
        return None

    monkeypatch.setattr(identity, "default_resolver", nobody)
    listed = client.get("/api/tasks")
    assert listed.status_code == 200, listed.text
    assert [t["watched"] for t in listed.json()] == [None]


def test_watched_is_one_query_for_the_whole_list_not_one_per_card(client: TestClient) -> None:
    def statements() -> list[str]:
        seen: list[str] = []

        def count(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
            seen.append(statement)

        sync = database._engine.sync_engine  # type: ignore[union-attr]
        event.listen(sync, "before_cursor_execute", count)
        try:
            assert client.get("/api/tasks").status_code == 200
        finally:
            event.remove(sync, "before_cursor_execute", count)
        return seen

    def watch(n: int) -> None:
        task = make_task(client, f"c{n}")
        client.put(f"/api/tasks/{task['id']}/watch", json={"types": ["run"]}).raise_for_status()

    for n in range(2):
        watch(n)
    few = statements()
    for n in range(2, 12):
        watch(n)
    many = statements()
    assert len(many) == len(few), "more watched cards, the same number of statements"
    reads = [s for s in many if "FROM card_watches" in s]
    assert len(reads) == 1, reads  # the one query of the list


# ── from a change to the box, and from the box to the history ─────────


def test_a_change_by_a_script_of_a_watched_card_is_a_box_with_a_link_to_the_history(
    api: TestClient,
) -> None:
    task = make_task(api, "A card with private text")
    api.put(f"/api/tasks/{task['id']}/watch", json={"types": ["title"]}).raise_for_status()
    tab = _bus(api).subscribe()
    response = api.patch(f"/api/tasks/{task['id']}", json={"title": "Renamed in private"})
    assert response.status_code == 200, response.text
    [box] = _sent(tab)
    assert box["kind"] == "card.title"
    assert box["link"] == f"/?artifact={task['number']}&tab=history"
    assert box["type"] == "info"
    assert "Renamed in private" not in str(box) and "private text" not in str(box)


def test_a_change_the_user_makes_in_the_browser_tells_nothing_and_keeps_nothing(
    client: TestClient,
) -> None:
    task = make_task(client)
    client.put(f"/api/tasks/{task['id']}/watch", json={"types": ["title"]}).raise_for_status()
    tab = _bus(client).subscribe()
    assert client.patch(f"/api/tasks/{task['id']}", json={"title": "Mine"}).status_code == 200
    assert _sent(tab) == []
    _bus(client).unsubscribe(tab)
    assert client.patch(f"/api/tasks/{task['id']}", json={"title": "Mine again"}).status_code == 200
    assert client.get("/api/notifications/missed").json() == {"total": 0, "cards": []}


def test_what_happens_while_no_page_is_open_is_kept_grouped_and_forgotten_once_seen(
    api: TestClient,
) -> None:
    one, two = make_task(api, "One"), make_task(api, "Two")
    for task in (one, two):
        api.put(
            f"/api/tasks/{task['id']}/watch", json={"types": ["title", "description"]}
        ).raise_for_status()
    assert api.get("/api/notifications/missed").json() == {"total": 0, "cards": []}
    api.patch(f"/api/tasks/{one['id']}", json={"title": "One!"}).raise_for_status()
    api.patch(f"/api/tasks/{one['id']}", json={"body": "text"}).raise_for_status()
    api.patch(f"/api/tasks/{two['id']}", json={"title": "Two!"}).raise_for_status()
    missed = api.get("/api/notifications/missed").json()
    assert missed["total"] == 3
    assert [(c["number"], c["count"], c["types"]) for c in missed["cards"]] == [
        (two["number"], 1, ["title"]),
        (one["number"], 2, ["title", "description"]),
    ]
    assert missed["cards"][0]["last_at"].endswith("Z")
    assert "Two!" not in str(missed) and "One!" not in str(missed)
    seen = api.post("/api/notifications/missed/seen", json={"numbers": [two["number"]]})
    assert seen.json() == {"forgotten": 1}
    assert [c["number"] for c in api.get("/api/notifications/missed").json()["cards"]] == [
        one["number"]
    ]
    assert api.post("/api/notifications/missed/seen").json() == {"forgotten": 2}
    assert api.get("/api/notifications/missed").json() == {"total": 0, "cards": []}


def test_the_v1_routes_read_and_acknowledge_what_was_missed_too(api: TestClient) -> None:
    task = make_task(api)
    api.put(f"/api/tasks/{task['id']}/watch", json={"types": ["title"]}).raise_for_status()
    api.patch(f"/api/tasks/{task['id']}", json={"title": "Changed"}).raise_for_status()
    assert api.get("/api/v1/notifications/missed").json()["total"] == 1
    assert api.post("/api/v1/notifications/missed/seen", json={"numbers": []}).json() == {
        "forgotten": 0
    }
    assert api.post("/api/v1/notifications/missed/seen", json={}).json() == {"forgotten": 1}


def test_a_card_that_is_deleted_takes_its_watch_and_what_was_missed_with_it(
    api: TestClient, migrated_settings: Settings
) -> None:
    task = make_task(api)
    api.put(f"/api/tasks/{task['id']}/watch", json={"types": ["title"]}).raise_for_status()
    api.patch(f"/api/tasks/{task['id']}", json={"title": "Changed"}).raise_for_status()
    assert api.get("/api/notifications/missed").json()["total"] == 1
    assert api.delete(f"/api/tasks/{task['id']}").status_code in (200, 204)
    assert api.get("/api/notifications/missed").json()["total"] == 0
    with sqlite3.connect(migrated_settings.data_dir / migrated_settings.database_filename) as conn:
        assert conn.execute("SELECT count(*) FROM card_watches").fetchone() == (0,)


def _lane_keys(client: TestClient) -> list[str]:
    return [lane["id"] for lane in client.get("/api/v1/lanes").json()]


def test_a_lane_change_by_a_script_names_the_lane_and_the_default_types_do_not_include_the_title(
    api: TestClient,
) -> None:
    task = make_task(api, "Ordinary")
    lane = next(k for k in _lane_keys(api) if k != task["status"])
    api.put(
        f"/api/tasks/{task['id']}/watch", json={"types": ["run", "lane", "comment", "archived"]}
    ).raise_for_status()
    tab = _bus(api).subscribe()
    api.patch(f"/api/tasks/{task['id']}", json={"title": "Not a chosen type"}).raise_for_status()
    assert _sent(tab) == []
    _move(api, task, lane)
    [box] = _sent(tab)
    assert box["kind"] == "card.lane"
    assert box["params"]["number"] == task["number"] and box["params"]["to"]
    assert "Ordinary" not in str(box) and "Not a chosen type" not in str(box)


# ── the end of a run ──────────────────────────────────────────────────


def _run(client: TestClient, task: dict[str, Any], *, listening: bool = True) -> None:
    pipeline = build_pipeline(client, stages=1)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    if listening:
        wait_for_run(client, task, "done")
        return
    # waiting for the run by its events would be a page that is connected: look at the executions instead
    wait_until(
        lambda: client.get(f"/api/tasks/{task['id']}/executions").json()["items"],
        lambda items: bool(items) and items[0]["status"] == "done",
    )


def test_the_end_of_a_run_of_a_watched_card_leads_to_its_history_and_of_any_other_card_to_the_executions(
    client: TestClient,
) -> None:
    watched, other = make_task(client, "Watched"), make_task(client, "Other")
    client.put(f"/api/tasks/{watched['id']}/watch", json={"types": ["run"]}).raise_for_status()
    tab = _bus(client).subscribe()
    _run(client, other)
    _run(client, watched)
    seen: list[dict[str, Any]] = []

    def gather() -> list[dict[str, Any]]:
        seen.extend(_sent(tab))
        return seen

    wait_until(gather, lambda found: len(found) >= 2)
    by_number = {box["params"]["number"]: box for box in seen}
    assert by_number[other["number"]]["link"] == "/executions"
    assert by_number[watched["number"]]["link"] == f"/?artifact={watched['number']}&tab=history"
    assert (
        by_number[watched["number"]]["kind"] == "execution.done"
    )  # the ending itself, not a second box
    assert len(seen) == 2


def test_the_end_of_a_run_while_no_page_is_open_is_kept_for_a_watched_card_only(
    client: TestClient,
) -> None:
    watched, other = make_task(client, "Watched"), make_task(client, "Other")
    client.put(f"/api/tasks/{watched['id']}/watch", json={"types": ["run"]}).raise_for_status()
    _run(client, other, listening=False)
    _run(client, watched, listening=False)
    assert _bus(client).subscriber_count == 0
    cards = client.get("/api/notifications/missed").json()["cards"]
    assert [(c["number"], c["types"]) for c in cards] == [(watched["number"], ["run"])]


# ── no secret and no text of a card or a comment ──────────────────────

SECRETS = ("TOPSECRETTITLE", "BODYSECRET", "hunter2", "SECRETCOMMENT", "ghp_", "SECRETFIELD")


def _everything_stored(settings: Settings) -> str:
    with sqlite3.connect(settings.data_dir / settings.database_filename) as conn:
        rows = [
            conn.execute(f"SELECT * FROM {table}").fetchall()
            for table in ("card_watches", "missed_notifications")
        ]
    return json.dumps(rows, default=str)


def test_neither_a_box_nor_what_is_kept_has_a_title_a_body_or_a_comment_of_the_card(
    api: TestClient, migrated_settings: Settings
) -> None:
    title = "sk-live-TOPSECRETTITLE-4f9a"
    body = "password=hunter2-BODYSECRET and token ghp_BODYSECRET123"
    task = post(api, "/api/tasks", title=title, body=body, status="backlog")
    every_type = ["title", "description", "comment", "labels", "pinned", "archived", "lane"]
    api.put(f"/api/tasks/{task['id']}/watch", json={"types": every_type}).raise_for_status()

    def change(round_: str) -> None:
        api.patch(
            f"/api/tasks/{task['id']}", json={"title": f"TOPSECRETTITLE {round_}"}
        ).raise_for_status()
        api.patch(
            f"/api/tasks/{task['id']}", json={"body": f"BODYSECRET {round_}"}
        ).raise_for_status()
        api.patch(f"/api/tasks/{task['id']}", json={"pinned": round_ == "first"}).raise_for_status()
        api.post(f"/api/tasks/{task['id']}/comments", json={"body": "comment-SECRETCOMMENT"})
        api.post(f"/api/tasks/{task['id']}/archive").raise_for_status()

    # while no page is open: what is kept
    change("first")
    kept = api.get("/api/notifications/missed").json()
    assert kept["total"] >= 4
    everything = json.dumps(kept) + _everything_stored(migrated_settings)
    for secret in SECRETS:
        assert secret not in everything

    # while a page is open: what is sent
    api.post("/api/notifications/missed/seen", json={}).raise_for_status()
    api.post(f"/api/tasks/{task['id']}/unarchive").raise_for_status()
    tab = _bus(api).subscribe()
    change("second")
    boxes = _sent(tab)
    assert len(boxes) >= 4
    for box in boxes:
        for secret in SECRETS:
            assert secret not in json.dumps(box)
