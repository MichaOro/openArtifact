"""The card labels (ADR-098): the labels and which a card carries, the activity entry, the filter, the rule condition *Has label*, the integration API,
the MCP tools, the events, and migration 0071 with the guard views installed."""

from __future__ import annotations

import asyncio
import sqlite3
import threading
from collections.abc import Callable, Generator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from alembic import command
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.tasks import labels as label_rules
from tests.helpers import alembic_config
from tests.test_integration import HEADERS, TOKEN, _content, _mcp, _tool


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


def labels(client: TestClient) -> list[dict[str, Any]]:
    reply = client.get("/api/board/labels")
    assert reply.status_code == 200, reply.text
    return cast(list[dict[str, Any]], reply.json()["labels"])


def add(client: TestClient, name: str, tone: str | None = None) -> dict[str, Any]:
    reply = client.post(
        "/api/board/labels", json={"name": name, **({"tone": tone} if tone else {})}
    )
    assert reply.status_code == 201, reply.text
    return next(label for label in reply.json()["labels"] if label["name"] == name)


def card(client: TestClient, title: str, **extra: Any) -> dict[str, Any]:
    reply = client.post("/api/tasks", json={"title": title, **extra})
    assert reply.status_code == 201, reply.text
    return cast(dict[str, Any], reply.json())


def names_on(client: TestClient, task: dict[str, Any]) -> list[str]:
    return [label["name"] for label in client.get(f"/api/tasks/{task['id']}").json()["labels"]]


def when_label(*ids: str, op: str = "has") -> dict[str, Any]:
    return {
        "type": "group",
        "mode": "all",
        "items": [{"type": "condition", "field": "label", "op": op, "value": list(ids)}],
    }


def colour_rule(when: dict[str, Any], tone: str = "green") -> dict[str, Any]:
    return {"rules": [{"action": "colour", "when": when, "params": {"tone": tone}}]}


# ── the labels ────────────────────────────────────────────────────────


def test_a_board_starts_without_labels(client: TestClient) -> None:
    assert labels(client) == []


def test_a_label_is_added_renamed_toned_and_ordered_and_its_id_stays(client: TestClient) -> None:
    review = add(client, "Needs review", "yellow")
    bug = add(client, "Bug", "red")
    assert (review["position"], bug["position"]) == (0, 1)
    renamed = client.put(
        f"/api/board/labels/{review['id']}", json={"name": "Review", "tone": "blue"}
    )
    assert renamed.status_code == 200
    now = next(label for label in labels(client) if label["id"] == review["id"])
    assert (now["name"], now["tone"]) == ("Review", "blue"), "a rename keeps the id"
    ordered = client.post("/api/board/labels/order", json={"labels": ["Bug", "Review"]})
    assert [label["name"] for label in ordered.json()["labels"]] == ["Bug", "Review"]
    assert client.post("/api/board/labels/order", json={"labels": ["Bug"]}).status_code == 422


@pytest.mark.parametrize(
    ("payload", "match"),
    [
        ({"name": "  "}, "needs a name"),
        ({"name": "x" * 25}, "at most 24"),
        ({"name": "Fine", "tone": "purple"}, "tone is one of"),
        ({"name": "bad\x00name"}, "control characters"),
    ],
)
def test_a_bad_label_is_refused_and_says_why(
    client: TestClient, payload: dict[str, Any], match: str
) -> None:
    reply = client.post("/api/board/labels", json=payload)
    assert reply.status_code == 422
    assert match in reply.json()["detail"]


def test_a_name_that_exists_ignoring_case_is_refused(client: TestClient) -> None:
    add(client, "Bug")
    reply = client.post("/api/board/labels", json={"name": "bug"})
    assert reply.status_code == 422 and "already called" in reply.json()["detail"]
    other = add(client, "Other")
    clash = client.put(f"/api/board/labels/{other['id']}", json={"name": "BUG"})
    assert clash.status_code == 422


def test_a_label_is_found_by_name_ignoring_case_and_by_id(client: TestClient) -> None:
    review = add(client, "Review")
    assert client.put("/api/board/labels/review", json={"tone": "green"}).status_code == 200
    assert client.put(f"/api/board/labels/{review['id']}", json={"tone": "red"}).status_code == 200
    assert labels(client)[0]["tone"] == "red"
    assert client.put("/api/board/labels/nothing", json={"tone": "red"}).status_code == 404
    assert client.put("/api/board/labels/review", json={}).status_code == 422


# ── on a card ─────────────────────────────────────────────────────────


def test_a_card_carries_any_number_of_labels_set_by_name_or_id(client: TestClient) -> None:
    review = add(client, "Review", "blue")
    add(client, "Bug", "red")
    made = card(client, "with two", labels=["bug", review["id"]])
    assert [(x["name"], x["tone"]) for x in made["labels"]] == [("Review", "blue"), ("Bug", "red")]
    assert card(client, "plain")["labels"] == []


def test_an_update_replaces_the_whole_set_and_an_empty_list_takes_them_all_off(
    client: TestClient,
) -> None:
    add(client, "Review")
    add(client, "Bug")
    mine = card(client, "mine", labels=["Review", "Bug"])
    one = client.patch(f"/api/tasks/{mine['id']}", json={"labels": ["Bug"]})
    assert one.status_code == 200 and [x["name"] for x in one.json()["labels"]] == ["Bug"]
    none = client.patch(f"/api/tasks/{mine['id']}", json={"labels": []})
    assert none.json()["labels"] == []
    assert client.patch(f"/api/tasks/{mine['id']}", json={"labels": None}).status_code == 422


def test_label_changes_of_one_card_that_overlap_are_both_saved(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A change of labels adds to the card what it lacks of the wanted set. Two changes of one card that overlapped each read the labels the card had
    before them, both added Bug, and the later one was refused as "The lane no longer exists." (CI run 47314314748: the label dialog sent each
    click's whole set at once). The second change starts while the first waits between its insert and its commit, which makes the overlap certain."""
    add(client, "Bug")
    add(client, "Review")
    mine = card(client, "mine")
    original = label_rules.set_labels
    inside = threading.Event()

    async def slow(session: Any, task: Any, wanted: Any) -> tuple[list[str], list[str]]:
        changed = await original(session, task, wanted)
        inside.set()
        await asyncio.sleep(0.2)
        return changed

    monkeypatch.setattr("openartifact.tasks.labels.set_labels", slow)
    url = f"/api/tasks/{mine['id']}"
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(client.patch, url, json={"labels": ["Bug"]})
        assert inside.wait(10)
        second = pool.submit(client.patch, url, json={"labels": ["Bug", "Review"]})
        answers = [first.result(), second.result()]
    assert [a.status_code for a in answers] == [200, 200], [a.text for a in answers]
    assert names_on(client, mine) == ["Bug", "Review"]


def test_a_label_that_is_not_defined_is_refused_by_name_and_none_is_made(
    client: TestClient,
) -> None:
    add(client, "Known")
    refused = client.post("/api/tasks", json={"title": "x", "labels": ["Known", "Phantom"]})
    assert refused.status_code == 422 and "Unknown label 'Phantom'" in refused.json()["detail"]
    mine = card(client, "mine")
    again = client.patch(f"/api/tasks/{mine['id']}", json={"labels": ["Phantom"]})
    assert again.status_code == 422
    assert [x["name"] for x in labels(client)] == ["Known"], "naming a label on a card makes none"


def test_a_rename_shows_on_the_cards_and_a_change_goes_into_the_history(client: TestClient) -> None:
    review = add(client, "Review")
    add(client, "Bug")
    mine = card(client, "mine")
    client.patch(f"/api/tasks/{mine['id']}", json={"labels": ["Review", "Bug"]})
    client.patch(f"/api/tasks/{mine['id']}", json={"labels": ["Bug"]})
    client.put(f"/api/board/labels/{review['id']}", json={"name": "Checked"})
    client.patch(f"/api/tasks/{mine['id']}", json={"labels": ["Bug", "Checked"]})
    assert names_on(client, mine) == ["Checked", "Bug"], (
        "the order of the label list, the renamed one first"
    )
    items = client.get(f"/api/tasks/{mine['id']}/activity").json()["items"]
    entries = [a["data"] for a in items if a["kind"] == "labels"]
    assert {"added": ["Checked"], "removed": []} in entries
    assert {"added": [], "removed": ["Review"]} in entries
    assert {"added": ["Review", "Bug"], "removed": []} in entries
    unchanged = client.patch(f"/api/tasks/{mine['id']}", json={"labels": ["Bug", "Checked"]})
    assert unchanged.status_code == 200
    again = client.get(f"/api/tasks/{mine['id']}/activity").json()["items"]
    assert len([a for a in again if a["kind"] == "labels"]) == len(entries), "no change: no entry"


def test_labels_given_when_a_card_is_made_are_in_its_history(client: TestClient) -> None:
    add(client, "Review")
    mine = card(client, "mine", labels=["Review"])
    items = client.get(f"/api/tasks/{mine['id']}/activity").json()["items"]
    assert [a["data"] for a in items if a["kind"] == "labels"] == [
        {"added": ["Review"], "removed": []}
    ]


def test_an_archived_card_keeps_its_labels_and_refuses_a_change(client: TestClient) -> None:
    add(client, "Review")
    add(client, "Bug")
    mine = card(client, "mine", labels=["Review"])
    assert client.post(f"/api/tasks/{mine['id']}/archive").status_code == 200
    assert names_on(client, mine) == ["Review"]
    refused = client.patch(f"/api/tasks/{mine['id']}", json={"labels": ["Bug"]})
    assert refused.status_code == 409 and refused.json()["detail"] == "archived"


def test_a_card_that_is_deleted_takes_its_label_rows_with_it(client: TestClient, db: Path) -> None:
    add(client, "Review")
    mine = card(client, "mine", labels=["Review"])
    assert client.delete(f"/api/tasks/{mine['id']}").status_code == 204
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM task_labels").fetchone() == (0,)
    assert labels(client)[0]["artifact_count"] == 0


# ── deleting ──────────────────────────────────────────────────────────


def test_deleting_a_label_that_cards_carry_asks_for_confirmation_and_names_the_number(
    client: TestClient,
) -> None:
    review = add(client, "Review")
    first, second = card(client, "one", labels=["Review"]), card(client, "two", labels=["Review"])
    assert labels(client)[0]["artifact_count"] == 2
    refused = client.delete(f"/api/board/labels/{review['id']}")
    assert refused.status_code == 409 and "2 card(s)" in refused.json()["detail"]
    assert names_on(client, first) == ["Review"], "nothing changed without the confirmation"
    done = client.delete(f"/api/board/labels/{review['id']}?confirm=true")
    assert done.status_code == 200 and done.json()["labels"] == []
    assert names_on(client, first) == [] and names_on(client, second) == []


def test_a_label_nothing_uses_is_deleted_without_confirmation(client: TestClient) -> None:
    add(client, "Free")
    assert client.delete("/api/board/labels/Free").status_code == 200
    assert client.delete("/api/board/labels/Free").status_code == 404


def test_a_label_that_a_rule_asks_for_cannot_be_deleted_even_when_confirmed(
    client: TestClient,
) -> None:
    asked = add(client, "Asked")
    assert (
        client.put("/api/board/rules", json=colour_rule(when_label(asked["id"]))).status_code == 200
    )
    now = next(x for x in labels(client) if x["id"] == asked["id"])
    assert (now["rule_count"], now["deletable"]) == (1, False)
    refused = client.delete(f"/api/board/labels/{asked['id']}?confirm=true")
    assert refused.status_code == 409 and "1 rule(s)" in refused.json()["detail"]


# ── the filter ────────────────────────────────────────────────────────


def test_the_list_keeps_the_cards_that_carry_every_label_asked_for(client: TestClient) -> None:
    add(client, "Review")
    add(client, "Bug")
    both = card(client, "both", labels=["Review", "Bug"])
    one = card(client, "one", labels=["Review"])
    card(client, "none")

    def numbers(query: str) -> set[int]:
        reply = client.get(f"/api/tasks?{query}")
        assert reply.status_code == 200, reply.text
        return {c["number"] for c in reply.json()}

    assert numbers("label=Review") == {both["number"], one["number"]}
    assert numbers("label=Review&label=bug") == {both["number"]}
    reply = client.get("/api/tasks?label=Review&label=Bug")
    assert reply.headers["X-Total-Count"] == "1", "the count follows the filter"
    assert client.get("/api/tasks?label=Phantom").status_code == 422
    assert len(client.get("/api/v1/artifacts?label=Bug").json()) == 1


# ── the rule condition ────────────────────────────────────────────────


def test_a_rule_has_label_colours_the_cards_that_carry_it_and_follows_a_rename(
    client: TestClient,
) -> None:
    review = add(client, "Review")
    inside, outside = card(client, "in", labels=["Review"]), card(client, "out")
    saved = client.put("/api/board/rules", json=colour_rule(when_label(review["id"]), "blue"))
    assert saved.status_code == 200, saved.text
    marks = {c["id"]: c["marks"] for c in client.get("/api/tasks").json()}
    assert marks[inside["id"]]["colour"]["tone"] == "blue" and marks[outside["id"]] is None
    client.put(f"/api/board/labels/{review['id']}", json={"name": "Checked"})
    again = {c["id"]: c["marks"] for c in client.get("/api/tasks").json()}
    assert again[inside["id"]]["colour"]["tone"] == "blue", "the rule points at the id"
    client.patch(f"/api/tasks/{inside['id']}", json={"labels": []})
    gone = {c["id"]: c["marks"] for c in client.get("/api/tasks").json()}
    assert gone[inside["id"]] is None, "the mark follows the card's labels at once"


def test_has_not_holds_for_a_card_without_the_label_also_one_without_any(
    client: TestClient,
) -> None:
    review = add(client, "Review")
    add(client, "Bug")
    carrying = card(client, "carrying", labels=["Review"])
    other = card(client, "other", labels=["Bug"])
    nothing = card(client, "nothing")
    client.put("/api/board/rules", json=colour_rule(when_label(review["id"], op="has_not"), "red"))
    marks = {c["id"]: c["marks"] for c in client.get("/api/tasks").json()}
    assert marks[carrying["id"]] is None
    assert marks[other["id"]]["colour"]["tone"] == "red"
    assert marks[nothing["id"]]["colour"]["tone"] == "red"


def test_a_condition_with_several_labels_holds_for_any_of_them(client: TestClient) -> None:
    review, bug = add(client, "Review"), add(client, "Bug")
    add(client, "Idea")
    a, b = card(client, "a", labels=["Review"]), card(client, "b", labels=["Bug"])
    c = card(client, "c", labels=["Idea"])
    client.put("/api/board/rules", json=colour_rule(when_label(review["id"], bug["id"])))
    marks = {x["id"]: x["marks"] for x in client.get("/api/tasks").json()}
    assert marks[a["id"]] and marks[b["id"]] and marks[c["id"]] is None


def test_a_rule_that_asks_for_a_label_that_does_not_exist_is_refused(client: TestClient) -> None:
    reply = client.put("/api/board/rules", json=colour_rule(when_label("no-such-id")))
    assert reply.status_code == 422 and "does not exist" in reply.json()["detail"]
    lane = client.put(
        "/api/lanes/backlog/rules",
        json={
            "rules": [
                {
                    "action": "label",
                    "when": when_label("x"),
                    "params": {"text": "a", "tone": "blue"},
                }
            ]
        },
    )
    assert lane.status_code == 422


def test_the_schema_offers_the_label_field_as_a_choice_with_has_and_has_not(
    client: TestClient,
) -> None:
    for purpose in ("board", "lane"):
        schema = client.get(f"/api/rules/schemas/{purpose}").json()
        field = next(f for f in schema["fields"] if f["key"] == "label")
        assert field["kind"] == "choice" and field["options"] == []
        assert field["operators"] == ["has", "has_not"]


def test_the_rule_action_label_is_unchanged_it_still_draws_a_computed_mark(
    client: TestClient,
) -> None:
    review = add(client, "Review")
    mine = card(client, "mine", labels=["Review"])
    rule = {
        "rules": [
            {
                "action": "label",
                "when": when_label(review["id"]),
                "params": {"text": "look", "tone": "yellow"},
            }
        ]
    }
    assert client.put("/api/board/rules", json=rule).status_code == 200
    shown = client.get(f"/api/tasks/{mine['id']}").json()
    assert shown["marks"]["labels"] == [{"text": "look", "tone": "yellow"}]
    assert [x["name"] for x in shown["labels"]] == ["Review"], "the stored label is separate"


def test_the_label_facts_are_read_only_while_a_rule_asks_about_labels(
    client: TestClient,
) -> None:
    from sqlalchemy import event

    from openartifact import database

    add(client, "Review")
    for n in range(12):
        card(client, f"c{n}", labels=["Review"] if n % 2 else [])
    sync = database._engine.sync_engine  # type: ignore[union-attr]

    def statements_of_a_list() -> int:
        seen: list[str] = []

        def count(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
            seen.append(statement)

        event.listen(sync, "before_cursor_execute", count)
        try:
            assert client.get("/api/tasks").status_code == 200
        finally:
            event.remove(sync, "before_cursor_execute", count)
        return len(seen)

    review_id = labels(client)[0]["id"]
    client.put(
        "/api/board/rules",
        json=colour_rule(
            {
                "type": "group",
                "mode": "all",
                "items": [{"type": "condition", "field": "age", "op": "at_least", "value": 1}],
            }
        ),
    )
    without = statements_of_a_list()
    client.put("/api/board/rules", json=colour_rule(when_label(review_id)))
    with_labels = statements_of_a_list()
    assert with_labels == without + 1, "one grouped query for every card, not one per card"


# ── the integration API, the MCP tools and the events ─────────────────


def test_the_integration_api_manages_the_labels_and_sets_them_on_a_card(client: TestClient) -> None:
    created = client.post("/api/v1/labels", json={"name": "Bug", "tone": "red"})
    assert created.status_code == 201
    assert [x["name"] for x in client.get("/api/v1/labels").json()["labels"]] == ["Bug"]
    made = client.post("/api/v1/artifacts", json={"title": "via api", "labels": ["Bug"]})
    assert made.status_code == 201 and made.json()["labels"][0]["name"] == "Bug"
    assert client.delete("/api/v1/labels/Bug").status_code == 409
    assert client.delete("/api/v1/labels/Bug?confirm=true").status_code == 200


def test_the_mcp_tools_list_the_labels_and_set_them_on_a_card(client: TestClient) -> None:
    add(client, "Review", "yellow")
    add(client, "Bug", "red")
    listed = _content(_tool(client, "list_labels"))
    assert [(x["name"], x["tone"]) for x in listed] == [("Review", "yellow"), ("Bug", "red")]
    made = _content(_tool(client, "create_artifact", title="by agent", labels=["Review"]))
    assert [x["name"] for x in made["labels"]] == ["Review"]
    number = made["number"]
    changed = _content(
        _tool(client, "update_artifact", artifact=str(number), labels=["Bug", "Review"])
    )
    assert [x["name"] for x in changed["labels"]] == ["Review", "Bug"]
    brief = _content(_tool(client, "list_artifacts", brief=True, labels=["Bug"]))
    assert [(x["number"], x["labels"]) for x in brief] == [(number, ["Review", "Bug"])]
    bad = _tool(client, "update_artifact", artifact=str(number), labels=["Phantom"])
    assert bad["isError"] and "Unknown label" in str(bad)
    tools = {t["name"] for t in _mcp(client, "tools/list")["result"]["tools"]}
    assert "list_labels" in tools


def test_the_events_carry_the_new_list(client: TestClient) -> None:
    bus = client.app.state.event_bus  # type: ignore[attr-defined]
    queue = bus.subscribe()
    add(client, "Review")
    seen: list[tuple[str, Any]] = []
    while not queue.empty():
        event = queue.get_nowait()
        seen.append((event.type, event.data))
    kinds = [kind for kind, _ in seen]
    assert "board.labels" in kinds and "board.resync" in kinds
    listed = next(data for kind, data in seen if kind == "board.labels")
    assert [x["name"] for x in listed["labels"]] == ["Review"]
    mine = card(client, "mine")
    client.patch(f"/api/tasks/{mine['id']}", json={"labels": ["Review"]})
    updated = [data for kind, data in _drain(queue) if kind == "task.updated"]
    assert updated and updated[-1]["labels"][0]["name"] == "Review"


def _drain(queue: Any) -> list[tuple[str, Any]]:
    found: list[tuple[str, Any]] = []
    while not queue.empty():
        event = queue.get_nowait()
        found.append((event.type, event.data))
    return found


# ── migration 0071 ────────────────────────────────────────────────────

GUARD_VIEWS = ("v_guard_runs", "v_guard_steps", "v_guard_tool_calls", "v_guard_artifacts")


def test_migration_0071_makes_the_tables_with_the_guard_views_installed(
    at_revision: Callable[[str], Path], unmigrated_settings: Settings
) -> None:
    db = at_revision("0070")
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(
            "INSERT INTO tasks (id, title, status, number, position, created_at, updated_at) "
            "VALUES ('old', 'old', 'backlog', 1, 0, '2026-01-01', '2026-01-01')"
        )
        conn.execute("CREATE VIEW v_guard_lanes AS SELECT key FROM lanes")
        conn.execute("CREATE VIEW v_guard_artifacts AS SELECT id, status FROM tasks")
    command.upgrade(alembic_config(), "0071")
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"card_labels", "task_labels"} <= tables
        assert conn.execute("SELECT COUNT(*) FROM card_labels").fetchone() == (0,), (
            "no label is seeded"
        )
        conn.execute(
            "INSERT INTO card_labels (id, name, tone, position) VALUES ('l1', 'Bug', 'red', 0)"
        )
        conn.execute("INSERT INTO task_labels (task_id, label_id) VALUES ('old', 'l1')")
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO card_labels (id, name, tone, position) VALUES ('l2', 'bug', 'red', 1)"
            )
        conn.execute("DELETE FROM card_labels WHERE id = 'l1'")
        assert conn.execute("SELECT COUNT(*) FROM task_labels").fetchone() == (0,), (
            "a deleted label takes its rows"
        )
        leftover = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='view'")}
        assert not leftover & set(GUARD_VIEWS), "the guard views are made again at the next start"
    command.downgrade(alembic_config(), "0070")
    with sqlite3.connect(db) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert not {"card_labels", "task_labels"} & tables
        assert conn.execute("SELECT COUNT(*) FROM tasks").fetchone() == (1,)
