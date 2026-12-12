"""The archive's filter, search, order and pages on the server (card #586, ADR-180): ``GET /api/tasks`` with ``archived=only`` and the new
parameters ``q``, ``from_lane``, ``state``, ``relation``, ``pipeline``, ``stage``, ``archived_since``, ``archived_until`` and the orders
``created_at`` and ``number``, each alone and combined (AND), the refusals that say what there is, and more than 500 archived cards: none is
dropped, ``X-Total-Count`` is right on every page."""

from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from tests.helpers import build_pipeline
from tests.test_integration import HEADERS, TOKEN


@pytest.fixture
def db(migrated_settings: Settings) -> Path:
    return migrated_settings.data_dir / migrated_settings.database_filename


@pytest.fixture
def client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(
        update={"api_token": TOKEN, "secret_key": "k" * 40, "card_sweep_interval_seconds": 0}
    )
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


def card(client: TestClient, title: str, **extra: Any) -> dict[str, Any]:
    reply = client.post("/api/tasks", json={"title": title, **extra})
    assert reply.status_code == 201, reply.text
    return cast(dict[str, Any], reply.json())


def archived(client: TestClient, title: str, **extra: Any) -> dict[str, Any]:
    made = card(client, title, **extra)
    reply = client.post(f"/api/tasks/{made['id']}/archive")
    assert reply.status_code == 200, reply.text
    return cast(dict[str, Any], reply.json())


def lanes(client: TestClient) -> dict[str, str]:
    """The lanes by title: their ids."""
    return {lane["title"]: lane["id"] for lane in client.get("/api/lanes").json()}


def listed(client: TestClient, **params: Any) -> tuple[list[str], int]:
    """The titles the archive lists for these parameters, and its ``X-Total-Count``."""
    reply = client.get("/api/tasks", params={"archived": "only", **params})
    assert reply.status_code == 200, reply.text
    return [t["title"] for t in reply.json()], int(reply.headers["X-Total-Count"])


def titles(client: TestClient, **params: Any) -> list[str]:
    found, total = listed(client, **params)
    assert total == len(found), "without paging the count is the list"
    return found


def refused(client: TestClient, **params: Any) -> str:
    reply = client.get("/api/tasks", params={"archived": "only", **params})
    assert reply.status_code == 422, reply.text
    return cast(str, reply.json()["detail"])


def set_archived_at(db: Path, task: dict[str, Any], moment: datetime) -> None:
    """When the card came into the archive, as the database keeps it (UTC without a zone)."""
    with sqlite3.connect(db) as conn:
        conn.execute(
            "UPDATE tasks SET archived_at = ? WHERE id = ?",
            (moment.astimezone(UTC).replace(tzinfo=None).isoformat(sep=" "), task["id"]),
        )


# ── the lane at archiving ──


def test_from_lane_keeps_the_cards_archived_from_that_lane_by_name_or_id(
    client: TestClient,
) -> None:
    ids = lanes(client)
    archived(client, "Finished", status=ids["Done"])
    archived(client, "Dropped early", status=ids["Backlog"])
    archived(client, "Also finished", status=ids["Done"])
    card(client, "Still on the board", status=ids["Done"])
    assert titles(client, from_lane="Done") == ["Also finished", "Finished"]
    assert titles(client, from_lane=ids["Done"]) == ["Also finished", "Finished"]
    assert titles(client, from_lane="done") == ["Also finished", "Finished"]  # case ignored
    assert titles(client, from_lane="Backlog") == ["Dropped early"]
    assert titles(client, from_lane="In Progress") == []


def test_from_lane_deleted_keeps_the_cards_whose_lane_is_gone(client: TestClient, db: Path) -> None:
    """A lane with archived cards cannot be deleted today (their lane is still theirs), but cards of before can name a lane that is gone:
    a valid row whose ``archived_from_status`` names no lane."""
    gone = archived(client, "From a lane that is gone")
    archived(client, "From the backlog")
    with sqlite3.connect(db) as conn:
        conn.execute(
            "UPDATE tasks SET archived_from_status = 'old-lane-key' WHERE id = ?", (gone["id"],)
        )
    assert titles(client, from_lane="deleted") == ["From a lane that is gone"]
    assert titles(client, from_lane="Backlog") == ["From the backlog"]
    listed_gone = client.get(
        "/api/tasks", params={"archived": "only", "from_lane": "deleted"}
    ).json()
    assert listed_gone[0]["archived_from_lane"] is None


def test_an_unknown_lane_is_refused_with_the_lanes_there_are(client: TestClient) -> None:
    assert refused(client, from_lane="Nowhere") == (
        "Unknown lane 'Nowhere'. Lanes: Backlog, In Progress, Done"
    )


# ── the state ──


def test_state_keeps_the_cards_in_that_state_by_name_or_id(client: TestClient) -> None:
    closed = client.post("/api/board/states", json={"name": "Closed"})
    assert closed.status_code == 201, closed.text
    closed_id = next(s["id"] for s in closed.json()["states"] if s["name"] == "Closed")
    archived(client, "Open one")
    archived(client, "Closed one", state="Closed")
    assert titles(client, state="Closed") == ["Closed one"]
    assert titles(client, state=closed_id) == ["Closed one"]
    assert titles(client, state="open") == ["Open one"]


def test_an_unknown_state_is_refused_with_the_states_there_are(client: TestClient) -> None:
    assert refused(client, state="Shipped") == "Unknown state 'Shipped'. States: Open"


# ── parent and children ──


def test_relation_keeps_cards_with_a_parent_without_one_or_with_children(
    client: TestClient,
) -> None:
    epic = archived(client, "Epic")
    parent_on_board = card(client, "Parent on the board")
    archived(client, "Child of the epic", parent_id=epic["id"])
    archived(client, "Child of a board card", parent_id=parent_on_board["id"])
    archived(client, "Alone")
    parent_in_archive = archived(client, "Parent with a child on the board")
    card(client, "Board child", parent_id=parent_in_archive["id"])

    assert titles(client, relation="has_parent", sort="title") == [
        "Child of a board card",
        "Child of the epic",
    ]
    assert titles(client, relation="no_parent", sort="title") == [
        "Alone",
        "Epic",
        "Parent with a child on the board",
    ]
    # a child in the archive or on the board makes a parent
    assert titles(client, relation="has_children", sort="title") == [
        "Epic",
        "Parent with a child on the board",
    ]


def test_an_unknown_relation_is_refused(client: TestClient) -> None:
    reply = client.get("/api/tasks", params={"archived": "only", "relation": "orphan"})
    assert reply.status_code == 422
    assert "has_parent" in reply.text and "has_children" in reply.text


# ── pipeline and stage ──


def test_pipeline_and_its_stage_keep_their_cards_and_none_the_cards_without(
    client: TestClient,
) -> None:
    flow = build_pipeline(client, stages=2, name="Release flow")
    (first, first_action), (second, second_action) = flow["stages"]
    other = build_pipeline(client, stages=1, name="Other flow")
    archived(
        client,
        "At the first stage",
        pipeline_id=flow["id"],
        stage_id=first["id"],
        action_id=first_action["id"],
    )
    archived(
        client,
        "At the second stage",
        pipeline_id=flow["id"],
        stage_id=second["id"],
        action_id=second_action["id"],
    )
    archived(
        client,
        "In another pipeline",
        pipeline_id=other["id"],
        stage_id=other["stages"][0][0]["id"],
        action_id=other["stages"][0][1]["id"],
    )
    archived(client, "Without a pipeline")

    assert titles(client, pipeline="Release flow", sort="title") == [
        "At the first stage",
        "At the second stage",
    ]
    assert titles(client, pipeline=flow["id"], sort="title") == [
        "At the first stage",
        "At the second stage",
    ]
    assert titles(client, pipeline="release FLOW", stage="Stage 2") == ["At the second stage"]
    assert titles(client, pipeline=flow["id"], stage=first["id"]) == ["At the first stage"]
    assert titles(client, pipeline="none") == ["Without a pipeline"]


def test_a_stage_is_found_by_its_published_name_and_by_its_name_in_the_draft(
    client: TestClient,
) -> None:
    """The page offers the stages of the draft (the editor's), a run starts in the published ones: a name of either finds the card."""
    flow = build_pipeline(client, stages=2, name="Release flow")
    (_first, _), (second, second_action) = flow["stages"]
    published = client.post(f"/api/pipelines/{flow['id']}/publish")
    assert published.status_code == 200, published.text
    renamed = client.patch(
        f"/api/pipelines/{flow['id']}/nodes/{second['id']}", json={"name": "Review"}
    )
    assert renamed.status_code == 200, renamed.text
    archived(
        client,
        "At the second stage",
        pipeline_id=flow["id"],
        stage_id=second["id"],
        action_id=second_action["id"],
    )
    assert titles(client, pipeline="Release flow", stage="Stage 2") == ["At the second stage"]
    assert titles(client, pipeline="Release flow", stage="Review") == ["At the second stage"]


def test_a_stage_needs_its_pipeline_and_unknown_names_say_what_there_is(
    client: TestClient,
) -> None:
    flow = build_pipeline(client, stages=2, name="Release flow")
    assert refused(client, stage=flow["stages"][0][0]["id"]) == (
        "A stage is chosen within a pipeline: give the pipeline as well."
    )
    assert refused(client, pipeline="none", stage="Stage 1") == (
        "A stage is chosen within a pipeline: give the pipeline as well."
    )
    assert refused(client, pipeline="Missing flow") == (
        "Unknown pipeline 'Missing flow'. Pipelines: Release flow"
    )
    assert refused(client, pipeline="Release flow", stage="Stage 9") == (
        "Unknown stage 'Stage 9' of Release flow. Stages: Stage 1, Stage 2"
    )


# ── the period of archiving ──


def test_archived_since_and_until_keep_the_cards_archived_in_the_period(
    client: TestClient, db: Path
) -> None:
    now = datetime.now(UTC)
    for title, days in (
        ("Today", 0.1),
        ("Three days ago", 3),
        ("Two weeks ago", 14),
        ("Long ago", 60),
    ):
        set_archived_at(db, archived(client, title), now - timedelta(days=days))

    day = (now - timedelta(days=1)).isoformat()
    week = (now - timedelta(days=7)).isoformat()
    month = (now - timedelta(days=30)).isoformat()
    assert titles(client, archived_since=day) == ["Today"]
    assert titles(client, archived_since=week) == ["Today", "Three days ago"]
    assert titles(client, archived_since=month) == ["Today", "Three days ago", "Two weeks ago"]
    # a custom period, both ends included; a moment in another zone means the same moment
    since = (now - timedelta(days=20)).astimezone(timezone(timedelta(hours=2))).isoformat()
    until = (now - timedelta(days=2)).isoformat()
    assert titles(client, archived_since=since, archived_until=until) == [
        "Three days ago",
        "Two weeks ago",
    ]
    assert titles(client, archived_until=(now - timedelta(days=30)).isoformat()) == ["Long ago"]


def test_a_period_that_ends_before_it_starts_is_refused(client: TestClient) -> None:
    assert refused(
        client, archived_since="2026-12-10T00:00:00Z", archived_until="2026-12-01T00:00:00Z"
    ) == ("archived_since is after archived_until.")
    reply = client.get("/api/tasks", params={"archived": "only", "archived_since": "yesterday"})
    assert reply.status_code == 422 and "archived_since" in reply.text


# ── the search: what the archive found in the browser before (archive-model.js) ──


def test_the_search_finds_by_number_title_and_text_as_the_archive_did(
    client: TestClient,
) -> None:
    a = archived(client, "Fix the login", body="The session expires too early.")
    b = archived(client, f"Release {a['number']}0 notes", body="nothing here")
    c = archived(client, "Überblick", body="Ein Text über alles")
    archived(client, "Unrelated", body=f"see #{a['number']} for the reason")

    assert titles(client, q=f"#{a['number']}") == [
        "Fix the login"
    ]  # the number only, not a mention
    # plain digits: the card with that number first, then the titles that hold the digits; never the text
    assert titles(client, q=str(a["number"])) == ["Fix the login", b["title"]]
    assert titles(client, q="LOGIN") == ["Fix the login"]  # the title, case ignored
    assert titles(client, q="expires too") == ["Fix the login"]  # the text
    assert titles(client, q="überblick") == ["Überblick"]  # case folded beyond ASCII
    assert titles(client, q="ÜBER ALLES") == ["Überblick"]
    assert titles(client, q=f"#{c['number']} Über") == [
        "Überblick"
    ]  # "#number title" read as one line
    assert titles(client, q="   ") == ["Unrelated", "Überblick", b["title"], "Fix the login"]
    assert titles(client, q="no such words") == []


def test_the_search_reads_the_resolved_first_words_of_a_text_with_a_reference(
    client: TestClient,
) -> None:
    """The browser read a text that holds a reference as its ``preview``: the first words with the reference filled in."""
    fields = client.put(
        "/api/artifact-fields",
        json={"fields": [{"name": "customer", "label": "Customer", "kind": "text"}]},
    )
    assert fields.status_code == 200, fields.text
    archived(
        client,
        "Call back",
        body="Call ${card.customer} tomorrow",
        fields={"customer": "Müller GmbH"},
    )
    archived(client, "Other card", body="Call nobody")
    assert titles(client, q="müller") == ["Call back"]
    assert titles(client, q="card.customer") == ["Call back"]  # the text as written is read too


# ── the orders ──


def test_the_orders_by_creation_and_number_and_the_old_ones_stay(
    client: TestClient, db: Path
) -> None:
    now = datetime.now(UTC)
    first = archived(client, "bravo")
    second = archived(client, "Alpha")
    third = archived(client, "charlie")
    # archived in another order than they were made
    for task, days in ((first, 1), (second, 3), (third, 2)):
        set_archived_at(db, task, now - timedelta(days=days))
    with sqlite3.connect(db) as conn:
        for task, days in ((first, 30), (second, 20), (third, 10)):
            conn.execute(
                "UPDATE tasks SET created_at = ? WHERE id = ?",
                ((now - timedelta(days=days)).replace(tzinfo=None).isoformat(sep=" "), task["id"]),
            )
    assert titles(client) == ["bravo", "charlie", "Alpha"]  # the default: archived, newest first
    assert titles(client, sort="archived_at", order="asc") == ["Alpha", "charlie", "bravo"]
    assert titles(client, sort="title") == ["Alpha", "bravo", "charlie"]
    assert titles(client, sort="title", order="desc") == ["charlie", "bravo", "Alpha"]
    assert titles(client, sort="created_at") == ["charlie", "Alpha", "bravo"]  # newest first
    assert titles(client, sort="created_at", order="asc") == ["bravo", "Alpha", "charlie"]
    assert titles(client, sort="number") == ["charlie", "Alpha", "bravo"]  # highest first
    assert titles(client, sort="number", order="asc") == ["bravo", "Alpha", "charlie"]
    reply = client.get("/api/tasks", params={"archived": "only", "sort": "labels"})
    assert reply.status_code == 422 and "created_at" in reply.text


# ── every filter together (AND) ──


def test_the_filters_are_combined_by_and(client: TestClient, db: Path) -> None:
    ids = lanes(client)
    for name in ("Bug", "Urgent"):
        assert client.post("/api/board/labels", json={"name": name}).status_code == 201
    assert client.post("/api/board/states", json={"name": "Closed"}).status_code == 201
    epic = card(client, "Epic")
    wanted = archived(
        client,
        "Crash on save",
        status=ids["Done"],
        labels=["Bug", "Urgent"],
        parent_id=epic["id"],
        body="stack trace",
    )
    # each of these misses exactly one condition
    archived(
        client,
        "Crash on load",
        status=ids["Done"],
        labels=["Bug"],
        parent_id=epic["id"],
        body="stack trace",
    )
    archived(
        client,
        "Crash on quit",
        status=ids["Backlog"],
        labels=["Bug", "Urgent"],
        parent_id=epic["id"],
        body="stack trace",
    )
    archived(
        client, "Crash on open", status=ids["Done"], labels=["Bug", "Urgent"], body="stack trace"
    )
    archived(
        client,
        "Crash on close",
        status=ids["Done"],
        labels=["Bug", "Urgent"],
        parent_id=epic["id"],
        state="Closed",
        body="stack trace",
    )
    old = archived(
        client,
        "Crash on print",
        status=ids["Done"],
        labels=["Bug", "Urgent"],
        parent_id=epic["id"],
        body="stack trace",
    )
    archived(
        client,
        "Hang on save",
        status=ids["Done"],
        labels=["Bug", "Urgent"],
        parent_id=epic["id"],
        body="no trace",
    )
    set_archived_at(db, old, datetime.now(UTC) - timedelta(days=40))

    every = {
        "label": ["Bug", "Urgent"],
        "from_lane": "Done",
        "state": "Open",
        "relation": "has_parent",
        "pipeline": "none",
        "q": "stack",
        "archived_since": (datetime.now(UTC) - timedelta(days=30)).isoformat(),
    }
    found, total = listed(client, **every)
    assert (found, total) == ([wanted["title"]], 1)
    assert listed(client, **{**every, "state": "Closed"}) == (["Crash on close"], 1)
    assert listed(client, **{**every, "from_lane": "In Progress"}) == ([], 0)


# ── more than 500 archived cards: the pages hold every one ──


def test_more_than_500_archived_cards_are_all_reached_by_the_pages_and_counted(
    client: TestClient, db: Path
) -> None:
    template = archived(client, "Template")
    start = datetime(2026, 1, 1)
    with sqlite3.connect(db) as conn:
        state_id, lane = conn.execute(
            "SELECT state_id, archived_from_status FROM tasks WHERE id = ?", (template["id"],)
        ).fetchone()
        last = conn.execute("SELECT last FROM task_number_seq WHERE id = 1").fetchone()[0]
        rows = [
            (
                str(uuid.uuid4()),
                f"Old card {i:03d}",
                lane,
                last + 1 + i,
                state_id,
                (start + timedelta(minutes=i)).isoformat(sep=" "),
                (start + timedelta(hours=i)).isoformat(sep=" "),
                lane,
            )
            for i in range(620)
        ]
        conn.executemany(
            "INSERT INTO tasks (id, title, status, number, state_id, created_at, archived_at, archived_from_status, position) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)",
            rows,
        )
        conn.execute("UPDATE task_number_seq SET last = ? WHERE id = 1", (last + 620,))

    seen: list[str] = []
    for offset in (0, 500):
        page, total = listed(client, limit=500, offset=offset)
        assert total == 621, "the count is every archived card, not one page"
        seen += page
    assert len(seen) == 621 and len(set(seen)) == 621, "no card is dropped or shown twice"
    assert seen[0] == "Template" and seen[1] == "Old card 619"  # newest archived first
    assert seen[-1] == "Old card 000"

    # a filter and a search over all of them, paged
    page, total = listed(client, q="Old card 6", sort="number", order="asc", limit=10, offset=10)
    assert total == 20 and page == [f"Old card {i}" for i in range(610, 620)]
    page, total = listed(client, from_lane="Backlog", limit=12, offset=600)
    assert total == 621 and len(page) == 12
