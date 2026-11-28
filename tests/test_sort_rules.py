"""The sort rules of the board (ADR-107): the default and the rule of every lane, the validation, the events, the integration API, the MCP tool and
``lane_since`` on the cards."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from tests.test_integration import HEADERS, TOKEN, _content, _tool

__all__ = ["HEADERS", "TOKEN"]


@pytest.fixture
def client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(
        update={"api_token": TOKEN, "secret_key": "k" * 40, "card_sweep_interval_seconds": 0}
    )
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


def sort_rules(client: TestClient) -> dict[str, Any]:
    reply = client.get("/api/board/sort")
    assert reply.status_code == 200, reply.text
    return cast(dict[str, Any], reply.json())


def lanes(client: TestClient) -> list[dict[str, Any]]:
    return cast(list[dict[str, Any]], sort_rules(client)["lanes"])


def put(client: TestClient, body: dict[str, Any]) -> Any:
    return client.put("/api/board/sort", json=body)


def first_state(client: TestClient) -> str:
    return cast(str, client.get("/api/board/states").json()["states"][0]["id"])


# ── the shape ────────────────────────────────────────────────────────


def test_a_board_without_rules_is_manual_and_every_lane_takes_the_default(
    client: TestClient,
) -> None:
    rules = sort_rules(client)
    assert rules["default"] == {"mode": "manual", "criteria": []}
    assert lanes(client)
    for lane in lanes(client):
        assert lane["mode"] == "default" and lane["criteria"] == []
        assert lane["id"] and lane["name"], "a lane is named by its id and its title"
    names = [lane["name"] for lane in lanes(client)]
    assert names == [lane["title"] for lane in client.get("/api/lanes").json()]


def test_a_rule_is_stored_whole_and_read_back_per_lane(client: TestClient) -> None:
    state = first_state(client)
    target = lanes(client)[0]
    body = {
        "default": {"mode": "rule", "criteria": [{"key": "title", "direction": "asc"}]},
        "lanes": [
            {
                "lane": target["name"],
                "mode": "rule",
                "criteria": [
                    {"key": "state", "direction": "asc", "order": [state]},
                    {"key": "number", "direction": "desc"},
                ],
            }
        ],
    }
    saved = put(client, body)
    assert saved.status_code == 200, saved.text
    rules = sort_rules(client)
    assert rules["default"]["mode"] == "rule"
    first = lanes(client)[0]
    assert first["mode"] == "rule" and [c["key"] for c in first["criteria"]] == ["state", "number"]
    assert first["criteria"][0]["order"] == [state]
    assert all(lane["mode"] == "default" for lane in lanes(client)[1:])
    # the lane is named by its id too
    again = put(client, {**body, "lanes": [{**body["lanes"][0], "lane": target["id"]}]})  # type: ignore[dict-item]
    assert again.status_code == 200


def test_the_criterion_phase_is_stored_with_a_custom_order_of_the_three_phases(
    client: TestClient,
) -> None:
    """The criterion Phase (the owner's release of 2026-11-28, ADR-107 addendum 3) is stored like the state, its custom order names phases."""
    body = {
        "default": {
            "mode": "rule",
            "criteria": [{"key": "phase", "direction": "asc", "order": ["done", "backlog"]}],
        }
    }
    assert put(client, body).status_code == 200
    stored = sort_rules(client)["default"]["criteria"]
    assert stored == [{"key": "phase", "direction": "asc", "order": ["done", "backlog"]}]


def test_the_criteria_stay_when_the_mode_goes_back_to_manual(client: TestClient) -> None:
    target = lanes(client)[0]
    criteria = [{"key": "created", "direction": "desc"}]
    put(client, {"lanes": [{"lane": target["id"], "mode": "rule", "criteria": criteria}]})
    put(client, {"lanes": [{"lane": target["id"], "mode": "manual", "criteria": criteria}]})
    lane = lanes(client)[0]
    assert lane["mode"] == "manual" and lane["criteria"] == criteria


def test_a_value_deleted_since_is_left_out_of_the_read(client: TestClient) -> None:
    client.post("/api/board/states", json={"name": "Closed"})
    states = client.get("/api/board/states").json()["states"]
    closed = next(s for s in states if s["name"] == "Closed")
    target = lanes(client)[0]
    put(
        client,
        {
            "lanes": [
                {
                    "lane": target["id"],
                    "mode": "rule",
                    "criteria": [
                        {
                            "key": "state",
                            "direction": "asc",
                            "order": [closed["id"], states[0]["id"]],
                        }
                    ],
                }
            ]
        },
    )
    assert client.delete("/api/board/states/Closed").status_code == 200
    assert lanes(client)[0]["criteria"][0]["order"] == [states[0]["id"]]


# ── the validation ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ({"default": {"mode": "default"}}, "the board default is one of manual, rule"),
        ({"default": {"mode": "rule", "criteria": []}}, "needs at least one criterion"),
        (
            {"default": {"mode": "rule", "criteria": [{"key": "colour"}]}},
            "unknown criterion 'colour'",
        ),
        (
            {
                "default": {
                    "mode": "rule",
                    "criteria": [{"key": "title"}, {"key": "title", "direction": "desc"}],
                }
            },
            "used twice",
        ),
        (
            {"default": {"mode": "rule", "criteria": [{"key": "title", "direction": "up"}]}},
            "is asc or desc",
        ),
        (
            {"default": {"mode": "rule", "criteria": [{"key": "title", "order": ["x"]}]}},
            # the criterion Phase (owner's release of 2026-11-28, ADR-107 addendum 3) has a custom order too: the reason names the three
            "only state, labels and phase have a custom order",
        ),
        (
            {"default": {"mode": "rule", "criteria": [{"key": "phase", "order": ["sideways"]}]}},
            "unknown value",
        ),
        (
            {"default": {"mode": "rule", "criteria": [{"key": "state", "order": ["no-such-id"]}]}},
            "unknown value",
        ),
        ({"lanes": [{"lane": "No such lane", "mode": "manual"}]}, "There is no lane"),
        ({"lanes": [{"lane": "x", "mode": "sideways"}]}, "There is no lane"),
        ({"default": {"mode": "manual", "bogus": 1}}, "Extra inputs are not permitted"),
    ],
)
def test_the_validation_names_what_is_wrong(
    client: TestClient, body: dict[str, Any], reason: str
) -> None:
    reply = put(client, body)
    assert reply.status_code == 422, reply.text
    assert reason in str(reply.json()["detail"])
    assert sort_rules(client)["default"]["mode"] == "manual", "nothing was stored"


def test_a_lane_listed_twice_and_a_bad_lane_mode_are_refused(client: TestClient) -> None:
    target = lanes(client)[0]
    twice = put(
        client,
        {
            "lanes": [
                {"lane": target["id"], "mode": "manual"},
                {"lane": target["name"], "mode": "manual"},
            ]
        },
    )
    assert twice.status_code == 422 and "listed twice" in str(twice.json()["detail"])
    wrong = put(client, {"lanes": [{"lane": target["id"], "mode": "sideways"}]})
    assert wrong.status_code == 422 and "The mode of the lane" in str(wrong.json()["detail"])


# ── the event, the integration API and the MCP tool ──────────────────


def test_a_change_publishes_the_whole_set(client: TestClient) -> None:
    bus = client.app.state.event_bus  # type: ignore[attr-defined]
    queue = bus.subscribe()
    put(client, {"default": {"mode": "rule", "criteria": [{"key": "number", "direction": "desc"}]}})
    seen = []
    while not queue.empty():
        event = queue.get_nowait()
        seen.append((event.type, event.data))
    published = next(data for kind, data in seen if kind == "board.sort")
    assert published["default"]["criteria"][0]["key"] == "number"
    assert len(published["lanes"]) == len(lanes(client))


def test_the_integration_api_reads_and_replaces_the_rules(client: TestClient) -> None:
    assert client.get("/api/v1/sort").json()["default"]["mode"] == "manual"
    saved = client.put(
        "/api/v1/sort",
        json={"default": {"mode": "rule", "criteria": [{"key": "updated", "direction": "desc"}]}},
    )
    assert saved.status_code == 200
    assert client.get("/api/board/sort").json()["default"]["criteria"][0]["key"] == "updated"
    assert client.put("/api/v1/sort", json={"default": {"mode": "x"}}).status_code == 422


def test_the_mcp_tool_reads_the_rules_and_there_is_no_tool_that_writes_them(
    client: TestClient,
) -> None:
    put(client, {"default": {"mode": "rule", "criteria": [{"key": "title", "direction": "asc"}]}})
    rules = _content(_tool(client, "get_sort_rules"))
    assert rules["default"]["criteria"][0]["key"] == "title"
    assert rules["lanes"][0]["name"]
    from openartifact.agents.board_tool_names import READ_TOOLS, WRITE_TOOLS

    assert "get_sort_rules" in READ_TOOLS
    assert not [name for name in WRITE_TOOLS if "sort" in name]


# ── lane_since ───────────────────────────────────────────────────────


def test_a_card_says_since_when_it_is_in_its_lane(client: TestClient) -> None:
    made = client.post("/api/tasks", json={"title": "mover"}).json()
    assert made["lane_since"], "a new card is in its lane since its creation"
    other = next(lane for lane in client.get("/api/lanes").json() if lane["key"] != made["status"])
    moved = client.patch(f"/api/tasks/{made['id']}", json={"status": other["title"]}).json()
    assert moved["lane_since"] >= made["lane_since"]
    listed = next(t for t in client.get("/api/tasks").json() if t["id"] == made["id"])
    assert listed["lane_since"] == moved["lane_since"]
    one = client.get(f"/api/tasks/{made['id']}").json()
    assert one["lane_since"] == moved["lane_since"]
