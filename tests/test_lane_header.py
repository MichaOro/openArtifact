"""What a lane header shows (card #213, ADR-115): a default of the board and an override per lane, like the sort rules (ADR-107). The elements are the
card count, the sort mark, Add and the collapse arrow; the lane's context menu is not configurable, it is always there."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings

TOKEN = "lane-header-token-" + "x" * 30
PATH = "/api/board/lane-header"
ALL = {"count": True, "sort": True, "add": True, "collapse": True}


@pytest.fixture
def secured(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    headers = {"Authorization": f"Bearer {TOKEN}"}
    with TestClient(_create_app(settings), headers=headers) as c:
        yield c


def _lane(config: dict[str, Any], title: str) -> dict[str, Any]:
    return next(lane for lane in config["lanes"] if lane["name"] == title)


def test_until_something_is_switched_off_every_lane_shows_everything(client: TestClient) -> None:
    config = client.get(PATH).json()
    assert config["default"] == ALL
    assert [lane["name"] for lane in config["lanes"]] == ["Backlog", "In Progress", "Done"]
    for lane in config["lanes"]:
        assert lane["shown"] == ALL, "what the lane shows after the default and its own choice"
        assert [lane[key] for key in ALL] == [None] * 4, (
            "no choice of its own: it follows the default"
        )


def test_a_lane_follows_the_default_and_its_own_choice_wins(client: TestClient) -> None:
    saved = client.put(
        PATH,
        json={
            "default": {**ALL, "count": False},
            "lanes": [
                {"lane": "Next", "count": None},
                {"lane": "done", "count": True, "add": False},
            ],
        },
    )
    assert saved.status_code == 422, "'Next' is no lane here"
    saved = client.put(
        PATH,
        json={
            "default": {**ALL, "count": False},
            "lanes": [{"lane": "done", "count": True, "add": False}],
        },
    )
    assert saved.status_code == 200
    config = client.get(PATH).json()
    assert config["default"]["count"] is False
    assert _lane(config, "Backlog")["shown"] == {**ALL, "count": False}, "follows the default"
    done = _lane(config, "Done")
    assert done["shown"] == {**ALL, "add": False}, (
        "its own count (shown) beats the default (hidden)"
    )
    assert (done["count"], done["add"], done["sort"]) == (True, False, None)

    # a change of the default reaches every lane that has no choice of its own for that element
    client.put(PATH, json={"default": {**ALL, "sort": False}, "lanes": []})
    config = client.get(PATH).json()
    assert all(lane["shown"]["sort"] is False for lane in config["lanes"])
    assert _lane(config, "Done")["add"] is None, (
        "a lane that is not listed has no choice of its own any more"
    )


def test_the_answer_of_a_save_is_what_a_read_gives(client: TestClient) -> None:
    body = {"default": {**ALL, "add": False}, "lanes": [{"lane": "Backlog", "collapse": False}]}
    assert client.put(PATH, json=body).json() == client.get(PATH).json()


def test_a_lane_may_be_named_by_id_or_key_and_a_wrong_request_is_refused(
    client: TestClient,
) -> None:
    lanes = client.get("/api/lanes").json()
    ok = client.put(
        PATH, json={"default": ALL, "lanes": [{"lane": lanes[0]["id"], "count": False}]}
    )
    assert ok.status_code == 200 and _lane(ok.json(), "Backlog")["count"] is False
    twice = client.put(
        PATH, json={"default": ALL, "lanes": [{"lane": "backlog"}, {"lane": "Backlog"}]}
    )
    assert twice.status_code == 422 and "twice" in twice.text
    unknown = client.put(PATH, json={"default": ALL, "lanes": [{"lane": "nowhere"}]})
    assert unknown.status_code == 422 and "nowhere" in unknown.text
    strict = client.put(PATH, json={"default": {**ALL, "count": "no"}, "lanes": []})
    assert strict.status_code == 422
    extra = client.put(PATH, json={"default": {**ALL, "menu": False}, "lanes": []})
    assert extra.status_code == 422, "the context menu is not configurable"
    assert client.get(PATH).json()["default"] == ALL, "a refused request stores nothing"


def test_a_deleted_lane_leaves_nothing_behind_and_a_save_publishes_the_set(
    client: TestClient,
) -> None:
    created = client.post("/api/lanes", json={"title": "Review"}).json()
    client.put(PATH, json={"default": ALL, "lanes": [{"lane": "Review", "count": False}]})
    client.delete(f"/api/lanes/{created[-1]['status']}")
    assert [lane["name"] for lane in client.get(PATH).json()["lanes"]] == [
        "Backlog",
        "In Progress",
        "Done",
    ]
    queue = client.app.state.event_bus.subscribe()  # type: ignore[attr-defined]
    client.put(PATH, json={"default": {**ALL, "count": False}, "lanes": []})
    event = queue.get_nowait()
    assert event.type == "board.lane_header" and event.data["default"]["count"] is False
    assert queue.empty(), "no card and no lane event"


def test_the_integration_api_offers_the_same(secured: TestClient) -> None:
    assert secured.get("/api/v1/lane-header").json() == secured.get(PATH).json()
