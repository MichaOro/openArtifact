"""A lane can be collapsed (card #213, ADR-115): the state is a column of the lane, so every device sees the same, and it changes no card."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient


def _put(client: TestClient, status: str, **body: Any) -> Any:
    return client.put(f"/api/lanes/{status}", json=body)


def _lane(client: TestClient, status: str) -> dict[str, Any]:
    return next(lane for lane in client.get("/api/lanes").json() if lane["title"].lower() == status)


def test_a_lane_is_expanded_until_it_is_collapsed_and_the_state_is_kept(client: TestClient) -> None:
    assert {lane["collapsed"] for lane in client.get("/api/lanes").json()} == {False}
    answer = _put(client, "done", collapsed=True)
    assert answer.status_code == 200
    assert [lane["collapsed"] for lane in answer.json()] == [False, False, True]
    assert _lane(client, "done")["collapsed"] is True, "a later read says the same"
    assert _lane(client, "backlog")["collapsed"] is False, "the other lanes are not touched"
    assert _put(client, "done", collapsed=False).json()[2]["collapsed"] is False


def test_collapsing_is_a_change_of_its_own_and_keeps_the_title_and_the_style(
    client: TestClient,
) -> None:
    _put(client, "done", title="Shipped", style="finished").raise_for_status()
    lane = _put(client, "shipped", collapsed=True).json()[2]
    assert (lane["title"], lane["style"], lane["collapsed"]) == ("Shipped", "finished", True)
    renamed = _put(client, lane["id"], title="Closed").json()[2]
    assert (renamed["title"], renamed["collapsed"]) == ("Closed", True), "a rename keeps the state"


def test_collapsing_changes_no_card_and_publishes_the_lanes(client: TestClient) -> None:
    card = client.post("/api/tasks", json={"title": "Keep me", "status": "done"}).json()
    queue = client.app.state.event_bus.subscribe()  # type: ignore[attr-defined]
    _put(client, "done", collapsed=True).raise_for_status()
    events = [queue.get_nowait()]
    assert events[0].type == "board.lanes" and events[0].data["lanes"][2]["collapsed"] is True
    assert queue.empty(), "no card event"
    assert client.get(f"/api/tasks/{card['id']}").json()["updated_at"] == card["updated_at"]


def test_the_state_must_be_a_real_boolean(client: TestClient) -> None:
    refused = _put(client, "done", collapsed="yes")
    assert refused.status_code == 422
    assert _lane(client, "done")["collapsed"] is False
