"""``GET /api/tasks?lanes=expanded`` and ``?lane=<id>``: the cards of the open lanes, or of one lane, in board order."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.board_facts_helpers import card, fold, lanes_of


def _ids(client: TestClient, query: str) -> list[str]:
    reply = client.get(f"/api/tasks?{query}")
    assert reply.status_code == 200, reply.text
    return [c["id"] for c in reply.json()]


def test_expanded_returns_the_cards_of_the_open_lanes_in_board_order(client: TestClient) -> None:
    lanes = [lane["id"] for lane in lanes_of(client)]
    for lane in lanes[:3]:
        for n in range(2):
            card(client, f"{lane[:4]}-{n}", lane)
    fold(client, lanes[1])

    everything = client.get("/api/tasks").json()
    expected = [c["id"] for c in everything if c["lane_id"] != lanes[1]]
    assert len(expected) == 4
    assert _ids(client, "lanes=expanded&body=preview") == expected


def test_a_lane_returns_only_its_cards_with_the_body_of_lanes_expanded(client: TestClient) -> None:
    lanes = [lane["id"] for lane in lanes_of(client)]
    card(client, "a", lanes[0])
    long = card(client, "b", lanes[0])
    client.patch(f"/api/tasks/{long['id']}", json={"body": "word " * 100})
    card(client, "c", lanes[1])

    one = client.get(f"/api/tasks?lane={lanes[0]}&body=preview").json()
    open_lanes = client.get("/api/tasks?lanes=expanded&body=preview").json()
    assert [c["id"] for c in one] == [c["id"] for c in open_lanes if c["lane_id"] == lanes[0]]
    assert one == [c for c in open_lanes if c["lane_id"] == lanes[0]]
    assert any(c["body"] is None and c["preview"] for c in one), "the long text is a preview"


def test_a_lane_that_is_folded_can_still_be_read_by_its_id(client: TestClient) -> None:
    lane = lanes_of(client)[1]["id"]
    ids = [card(client, f"c{n}", lane)["id"] for n in range(2)]
    fold(client, lane)

    assert _ids(client, "lanes=expanded") == []
    assert sorted(_ids(client, f"lane={lane}")) == sorted(ids)


def test_an_unknown_lane_is_404(client: TestClient) -> None:
    reply = client.get("/api/tasks?lane=no-such-lane")
    assert reply.status_code == 404, reply.text


def test_lane_and_lanes_together_are_422(client: TestClient) -> None:
    lane = lanes_of(client)[0]["id"]
    assert client.get(f"/api/tasks?lane={lane}&lanes=expanded").status_code == 422


def test_an_unknown_value_of_lanes_is_422(client: TestClient) -> None:
    assert client.get("/api/tasks?lanes=collapsed").status_code == 422
