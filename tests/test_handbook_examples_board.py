"""The chapter ``docs/handbook/board-and-cards.md``: its front matter follows the contract and what it says about lanes, cards, status, labels, pins,
parents and children, the archive and a card that a run works on is what the application does. A message the page quotes is checked against the
answer of the application."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from tests.handbook_examples import check_page
from tests.helpers import make_task, post, slow_pipeline

ROOT = Path(__file__).parent.parent
PAGE = ROOT / "docs" / "handbook" / "board-and-cards.md"
TEXT = PAGE.read_text(encoding="utf-8")

NO_CONDITION: dict[str, Any] = {"type": "group", "mode": "all", "items": []}


def _card(client: TestClient, title: str, **extra: Any) -> dict[str, Any]:
    return post(client, "/api/tasks", title=title, **extra)


def _read(client: TestClient, card: dict[str, Any]) -> dict[str, Any]:
    found = client.get(f"/api/tasks/{card['id']}").json()
    assert isinstance(found, dict)
    return found


def test_the_front_matter_follows_the_contract_of_the_handbook() -> None:
    meta = check_page(PAGE)
    assert (meta["id"], meta["since"]) == ("board-and-cards", "0.1.0")


def test_lanes_start_as_three_and_follow_the_rules_of_the_page(client: TestClient) -> None:
    assert [lane["title"] for lane in client.get("/api/lanes").json()] == [
        "Backlog",
        "In Progress",
        "Done",
    ]
    made = _card(client, "No lane named")
    assert made["lane_name"] == "Backlog"  # the first lane
    # a rename keeps the identity of the lane
    before = {lane["title"]: lane["id"] for lane in client.get("/api/lanes").json()}
    renamed = client.put("/api/lanes/Backlog", json={"title": "Ideas"}).json()
    assert next(lane["id"] for lane in renamed) == before["Backlog"]
    assert _read(client, made)["lane_name"] == "Ideas"
    # the title is at most 40 characters, a lane has its own title, and there are at most 12 lanes
    assert client.post("/api/lanes", json={"title": "x" * 41}).status_code == 422
    assert client.post("/api/lanes", json={"title": "Ideas"}).status_code == 422
    for number in range(9):
        assert client.post("/api/lanes", json={"title": f"Lane {number}"}).status_code == 201
    assert client.post("/api/lanes", json={"title": "One too many"}).status_code == 422
    for fact in ("at most 12 lanes", "at most 40 characters"):
        assert fact in TEXT
    # a lane with cards cannot be deleted, an empty one can, the last one cannot
    refused = client.delete("/api/lanes/Ideas")
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "A lane can only be deleted when it contains no artifacts.",
    )
    assert '"A lane can only be deleted when it contains no artifacts."' in TEXT
    assert client.delete("/api/lanes/Done").status_code == 200
    for lane in [lane["title"] for lane in client.get("/api/lanes").json()]:
        if lane != "Ideas":
            assert client.delete(f"/api/lanes/{lane}").status_code == 200
    assert client.delete("/api/lanes/Ideas").status_code == 409


def test_a_number_is_never_given_twice_and_a_body_and_a_title_have_their_limits(
    client: TestClient,
) -> None:
    first = _card(client, "First")
    assert client.delete(f"/api/tasks/{first['id']}").status_code == 204
    assert _card(client, "Second")["number"] == first["number"] + 1
    assert client.post("/api/tasks", json={"title": "x" * 256}).status_code == 422
    assert client.post("/api/tasks", json={"title": "x", "body": "y" * 100_001}).status_code == 422
    assert client.post("/api/tasks", json={"title": "x", "body": "y" * 100_000}).status_code == 201


def test_status_labels_and_the_pin_work_as_the_page_says(client: TestClient) -> None:
    states = client.get("/api/board/states").json()
    assert (states["title"], [s["name"] for s in states["states"]]) == ("Status", ["Open"])
    assert states["states"][0]["is_default"] is True and states["states"][0]["deletable"] is False
    post(client, "/api/board/states", name="Blocked")
    post(client, "/api/board/labels", name="bug")
    post(client, "/api/board/labels", name="urgent")
    card = _card(client, "Both", state="Blocked", labels=["bug", "urgent"])
    assert (card["state_name"], sorted(label["name"] for label in card["labels"])) == (
        "Blocked",
        ["bug", "urgent"],
    )
    assert _card(client, "Plain")["state_name"] == "Open"
    unknown = client.post("/api/tasks", json={"title": "x", "labels": ["never defined"]})
    assert unknown.status_code == 422
    assert [label["name"] for label in client.get("/api/board/labels").json()["labels"]] == [
        "bug",
        "urgent",
    ]
    assert client.post("/api/board/labels", json={"name": "x" * 25}).status_code == 422
    assert client.post("/api/board/states", json={"name": "x" * 41}).status_code == 422
    assert client.put("/api/board/states/title", json={"title": "x" * 25}).status_code == 422
    # a pinned card stands above every unpinned card, whatever its place
    early = _card(client, "Early")
    late = _card(client, "Late", pinned=True)
    titles = [t["title"] for t in client.get("/api/tasks").json() if t["lane_name"] == "Backlog"]
    assert titles.index("Late") < titles.index("Early")
    moved = client.patch(f"/api/tasks/{late['id']}", json={"status": "Done"}).json()
    assert moved["pinned"] is True
    assert (
        client.patch(f"/api/tasks/{late['id']}", json={"pinned": False}).json()["pinned"] is False
    )
    assert _read(client, early)["pinned"] is False


def test_parents_children_and_the_progress_of_a_parent(client: TestClient) -> None:
    parent = _card(client, "Release")
    child = _card(client, "Notes", parent_id=parent["id"], status="Done")
    grandchild = _card(client, "Draft", parent_id=child["id"])
    cycle = client.patch(f"/api/tasks/{parent['id']}", json={"parent_id": grandchild["id"]})
    assert cycle.status_code == 422
    assert cycle.json()["detail"] == "The parent must not be a descendant of this artifact"
    assert '"The parent must not be a descendant of this artifact"' in TEXT
    # a child counts as done only when its lane means done; the lane called Done of a new board means nothing
    assert [lane["meaning"] for lane in client.get("/api/lanes").json()] == [None, None, None]
    assert _read(client, parent)["children_total"] == 1
    assert _read(client, parent)["children_done"] == 0
    rule = {
        "when": NO_CONDITION,
        "actions": [{"action": "phase", "params": {"phase": "done"}}],
    }
    assert client.put("/api/lanes/Done/rules", json={"rules": [rule]}).status_code == 200
    assert _read(client, parent)["children_done"] == 1
    # an archived child counts as it did when it was archived
    assert client.post(f"/api/tasks/{child['id']}/archive").status_code == 200
    after = _read(client, parent)
    assert (after["children_done"], after["children_total"]) == (1, 1)
    assert (
        _read(client, child)["parent_id"] == parent["id"]
    )  # the children of an archived card keep their parent
    assert _read(client, grandchild)["parent_id"] == child["id"]
    # deleting the parent leaves the children without one
    assert client.delete(f"/api/tasks/{parent['id']}").status_code == 204
    assert _read(client, child)["parent_id"] is None


def test_an_archived_card_is_read_only_and_comes_back_to_the_top_of_its_lane(
    client: TestClient,
) -> None:
    old = _card(client, "Old", status="In Progress")
    newer = _card(client, "Newer", status="In Progress")
    assert client.post(f"/api/tasks/{old['id']}/archive").status_code == 200
    assert "Old" not in [t["title"] for t in client.get("/api/tasks").json()]
    answer = client.patch(f"/api/tasks/{old['id']}", json={"title": "Changed"})
    assert (answer.status_code, answer.json()["detail"]) == (409, "archived")
    assert "409 `archived`" in TEXT
    back = client.post(f"/api/tasks/{old['id']}/unarchive").json()
    assert back["lane_name"] == "In Progress"
    tasks = [t["title"] for t in client.get("/api/tasks").json() if t["lane_name"] == "In Progress"]
    assert tasks[0] == "Old"
    # an archived card still counts as a card of its lane: the lane cannot be deleted while it holds one
    assert client.post(f"/api/tasks/{old['id']}/archive").status_code == 200
    client.patch(f"/api/tasks/{newer['id']}", json={"status": "Done"})
    assert client.delete("/api/lanes/In Progress").status_code == 409


def test_the_archive_finds_cards_by_number_and_narrows_with_every_filter(
    client: TestClient,
) -> None:
    """The paragraph on the archive's search and filters (ADR-180): the number rule, every label ticked, every filter further."""
    post(client, "/api/board/labels", name="bug")
    post(client, "/api/board/labels", name="urgent")
    both = _card(client, "Report 12", status="Done", labels=["bug", "urgent"])
    one = _card(client, "Other", status="Done", labels=["bug"])
    elsewhere = _card(client, "Third", status="Backlog", labels=["bug", "urgent"])
    for card in (both, one, elsewhere):
        assert client.post(f"/api/tasks/{card['id']}/archive").status_code == 200

    def titles(query: str) -> list[str]:
        answer = client.get(f"/api/tasks?archived=only&{query}")
        assert answer.status_code == 200, answer.text
        return [card["title"] for card in answer.json()]

    assert titles(f"q=%23{both['number']}") == ["Report 12"]  # `#12` only that card
    digits = {c["title"] for c in (both, one, elsewhere) if c["number"] == 12 or "12" in c["title"]}
    assert (
        set(titles("q=12")) == digits
    )  # `12`: the card with that number and the digits in a title
    assert sorted(titles("label=bug&label=urgent")) == ["Report 12", "Third"]  # every label ticked
    assert titles("label=bug&label=urgent&from_lane=Done") == [
        "Report 12"
    ]  # every filter narrows further
    for fact in (
        "**Lane deleted**",
        "**7 days**",
        "**Custom range**",
        "must carry every label ticked",
        "**Reset filters**",
    ):
        assert fact in TEXT


def test_a_card_a_run_works_on_is_locked(client: TestClient) -> None:
    pipeline = slow_pipeline(client)
    parent = _card(client, "Parent")
    task = make_task(client, "Busy")
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    locked = {
        "lane": client.patch(f"/api/tasks/{task['id']}", json={"status": "Done"}),
        "parent": client.patch(f"/api/tasks/{task['id']}", json={"parent_id": parent["id"]}),
        "archive": client.post(f"/api/tasks/{task['id']}/archive"),
        "delete": client.delete(f"/api/tasks/{task['id']}"),
    }
    assert {name: reply.status_code for name, reply in locked.items()} == dict.fromkeys(locked, 409)
    assert (
        client.patch(f"/api/tasks/{task['id']}", json={"title": "Still editable"}).status_code
        == 200
    )
    assert (
        client.patch(f"/api/tasks/{task['id']}", json={"body": "and the body"}).status_code == 200
    )
    post(client, f"/api/tasks/{task['id']}/run/stop")
    assert client.patch(f"/api/tasks/{task['id']}", json={"status": "Done"}).status_code == 200


def test_the_history_of_a_card_names_what_was_done_and_by_whom(client: TestClient) -> None:
    post(client, "/api/board/labels", name="bug")
    card = _card(client, "History", labels=["bug"])
    client.patch(f"/api/tasks/{card['id']}", json={"title": "Renamed", "pinned": True})
    client.patch(f"/api/tasks/{card['id']}", json={"status": "Done", "state": "Open"})
    client.post(f"/api/tasks/{card['id']}/archive")
    client.post(f"/api/tasks/{card['id']}/unarchive")
    items = client.get(f"/api/tasks/{card['number']}/activity").json()["items"]
    assert [item["kind"] for item in items][:2] == ["unarchived", "archived"]
    assert {"created", "labels", "title", "pinned", "lane"} <= {item["kind"] for item in items}
    assert {item["actor_name"] for item in items} == {"You"}
