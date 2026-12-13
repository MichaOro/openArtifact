"""The reset of the shared server between two browser tests (``tests/e2e/reset.py``, the ``api`` fixture): what a test sees after it.

No browser: the reset is made of API calls, and this file runs them on the shared server. Every part of the board is made dirty on its own, the
reset runs (as the fixture runs it, from the fingerprint of the state the fixture left), and the board must be what a new server starts with. A
reset that skipped a part it should have cleaned would leave that part to the test after it; each case below fails for it.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from tests.e2e.helpers import LANE_IDS
from tests.e2e.reset import STEP_TABLES, fingerprint, reset_server
from tests.helpers import build_definition, build_pipeline

RULE = {
    "action": "archive",
    "when": {
        "type": "group",
        "mode": "all",
        "items": [{"type": "condition", "field": "title", "op": "is", "value": "never a card"}],
    },
}
ROUND = {
    "type": "group",
    "mode": "all",
    "items": [{"type": "condition", "field": "runs", "op": "at_least", "value": 5}],
}
FIELD = {"name": "repository", "label": "Repository", "kind": "text", "max_length": 200}

#: The personal settings the reset sets (the others are not its).
PERSONAL = ("board_view", "board_groups_open", "max_parallel_executions")

#: What a server starts with, as far as the reset reaches (the ids of the default lanes are the session's: ``LANE_IDS``).
CLEAN = {
    "lanes": [
        ("Backlog", "normal", False),
        ("In Progress", "normal", False),
        ("Done", "normal", False),
    ],
    "lane_rules": [[], [], []],
    "board_rules": [],
    "states": [("Open", "neutral", False, True)],
    "state_title": "Status",
    "labels": [],
    "personal": {
        "board_view": "classic",
        "board_groups_open": "closed",
        "max_parallel_executions": None,
    },
    "artifact_fields": [],
    "cards": [],
    "pipelines": [],
    "actions": [],
    "guards": [],
    "agents": [],
    "page_tags": {"agents": [], "guards": [], "pipelines": [], "actions": []},
}


def _without_ids(answer: dict[str, Any]) -> dict[str, Any]:
    """The answer without the lane ids (a default lane that was deleted comes back with a new one, in every answer that names its lanes)."""
    return {
        **answer,
        "lanes": [{k: v for k, v in lane.items() if k != "id"} for lane in answer["lanes"]],
    }


def _board(api: httpx.Client) -> dict[str, Any]:
    """The board as the API shows it, in the shape of ``CLEAN`` (``sort`` and ``lane_header`` are the raw answers)."""
    lanes = api.get("/api/lanes").json()
    states = api.get("/api/board/states").json()
    personal = api.get("/api/settings/personal").json()
    return {
        "lane_ids": [lane["id"] for lane in lanes],
        "lanes": [(lane["title"], lane["style"], bool(lane.get("collapsed"))) for lane in lanes],
        "lane_rules": [api.get(f"/api/lanes/{lane['id']}/rules").json()["rules"] for lane in lanes],
        "board_rules": api.get("/api/board/rules").json()["rules"],
        "states": [
            (s["name"], s["tone"], s["show_on_card"], s["is_default"]) for s in states["states"]
        ],
        "state_title": states["title"],
        "labels": api.get("/api/board/labels").json()["labels"],
        "personal": {key: personal[key] for key in PERSONAL},
        "sort": _without_ids(api.get("/api/board/sort").json()),
        "lane_header": _without_ids(api.get("/api/board/lane-header").json()),
        "artifact_fields": api.get("/api/artifact-fields").json()["fields"],
        "cards": api.get("/api/tasks", params={"archived": "include"}).json(),
        "pipelines": api.get("/api/pipelines").json(),
        "actions": api.get("/api/actions").json(),
        "guards": api.get("/api/guards").json(),
        "agents": api.get("/api/agents").json(),
        "page_tags": {
            page: api.get(f"/api/tags/{page}").json()["tags"]
            for page in ("agents", "guards", "pipelines", "actions")
        },
    }


def _assert_clean(api: httpx.Client, before: dict[str, Any]) -> None:
    """The board is what it was (a default lane that was deleted comes back under a new id: ``LANE_IDS`` has it)."""
    now = _board(api)
    assert now["lane_ids"] == [LANE_IDS[key] for key in ("backlog", "in_progress", "done")]
    assert {k: v for k, v in now.items() if k != "lane_ids"} == {
        k: v for k, v in before.items() if k != "lane_ids"
    }


def _other_than_the_reset(api: httpx.Client) -> dict[str, Any]:
    """What the reset does not touch: the secrets and the LLM providers (a test that made one leaves it to the tests after it)."""
    return {
        "secrets": [s["name"] for s in api.get("/api/secrets").json()],
        "providers": [p["id"] for p in api.get("/api/providers").json()],
    }


def _lane_ids(api: httpx.Client) -> list[str]:
    return [lane["id"] for lane in api.get("/api/lanes").json()]


def _dirty_rules(api: httpx.Client) -> None:
    api.put("/api/board/rules", json={"rules": [RULE]}).raise_for_status()
    api.put(f"/api/lanes/{_lane_ids(api)[2]}/rules", json={"rules": [RULE]}).raise_for_status()


def _dirty_cards(api: httpx.Client) -> None:
    made = api.post("/api/tasks", json={"title": "left by a test"})
    made.raise_for_status()
    api.post("/api/tasks", json={"title": "archived by a test"}).raise_for_status()
    first = api.get("/api/tasks").json()[-1]
    api.post(f"/api/tasks/{first['id']}/archive").raise_for_status()


def _dirty_artifact_fields(api: httpx.Client) -> None:
    api.put("/api/artifact-fields", json={"fields": [FIELD]}).raise_for_status()


def _dirty_settings(api: httpx.Client) -> None:
    api.put(
        "/api/settings/personal",
        json={"board_view": "grouped", "board_groups_open": "open", "max_parallel_executions": 3},
    ).raise_for_status()
    api.put(
        "/api/board/sort",
        json={
            "default": {"mode": "rule", "criteria": [{"key": "title", "direction": "asc"}]},
            "lanes": [],
        },
    ).raise_for_status()
    api.put(
        "/api/board/lane-header",
        json={
            "default": {"count": False, "sort": True, "add": True, "collapse": True},
            "lanes": [],
        },
    ).raise_for_status()


def _dirty_lanes(api: httpx.Client) -> None:
    api.post("/api/lanes", json={"title": "Added by a test"}).raise_for_status()
    ids = _lane_ids(api)
    first, second, third = ids[:3]
    api.put(f"/api/lanes/{first}", json={"style": "finished"}).raise_for_status()
    api.put(f"/api/lanes/{second}", json={"collapsed": True}).raise_for_status()
    api.put(f"/api/lanes/{third}", json={"title": "Renamed by a test"}).raise_for_status()
    api.post("/api/lanes/order", json={"lanes": [ids[3], third, first, second]}).raise_for_status()


def _dirty_a_deleted_lane(api: httpx.Client) -> None:
    api.delete(f"/api/lanes/{_lane_ids(api)[1]}").raise_for_status()


def _dirty_states(api: httpx.Client) -> None:
    api.post("/api/board/states", json={"name": "Reviewing", "tone": "blue"}).raise_for_status()
    api.put("/api/board/states/title", json={"title": "Phase"}).raise_for_status()


def _dirty_labels(api: httpx.Client) -> None:
    api.post("/api/board/labels", json={"name": "urgent", "tone": "red"}).raise_for_status()


def _dirty_pipelines(api: httpx.Client) -> None:
    build_pipeline(api, stages=1, name="Left by a test")


def _dirty_actions(api: httpx.Client) -> None:
    build_definition(api, "Left by a test")


def _dirty_guards(api: httpx.Client) -> None:
    api.post(
        "/api/guards",
        json={
            "name": "Left by a test",
            "trigger": {"type": "event", "events": ["enter"]},
            "when": ROUND,
            "consequence": "pause",
        },
    ).raise_for_status()


def _dirty_agents(api: httpx.Client) -> None:
    api.post("/api/agents", json={"name": "Left by a test", "draft": {}}).raise_for_status()


def _dirty_page_tags(api: httpx.Client) -> None:
    api.post("/api/tags/agents", json={"name": "Left by a test"}).raise_for_status()


#: Each part of the board that a test can change, how, and the step of the reset that has to run for it.
PARTS: dict[str, tuple[Callable[[httpx.Client], None], str]] = {
    "rules": (_dirty_rules, "rules"),
    "cards": (_dirty_cards, "cards"),
    "artifact_fields": (_dirty_artifact_fields, "artifact_fields"),
    "settings": (_dirty_settings, "settings"),
    "lanes": (_dirty_lanes, "lanes"),
    "a_deleted_lane": (_dirty_a_deleted_lane, "lanes"),
    "states": (_dirty_states, "states"),
    "labels": (_dirty_labels, "labels"),
    "pipelines": (_dirty_pipelines, "graphs"),
    "actions": (_dirty_actions, "graphs"),
    "guards": (_dirty_guards, "guards"),
    "agents": (_dirty_agents, "agents"),
    "page_tags": (_dirty_page_tags, "page_tags"),
}


@pytest.fixture
def clean(api: httpx.Client, database: Path) -> tuple[dict[str, Any], dict[str, str]]:
    """The board the ``api`` fixture left (checked against ``CLEAN``) and the fingerprint of its tables."""
    board = _board(api)
    assert board["lane_ids"] == [LANE_IDS[key] for key in ("backlog", "in_progress", "done")]
    for key, expected in CLEAN.items():
        assert board[key] == expected, key
    return board, fingerprint(database)


def test_the_fixture_leaves_the_board_a_new_server_starts_with(
    clean: tuple[dict[str, Any], dict[str, str]],
) -> None:
    """The three lanes with their titles, the normal style, nothing folded or ruled; one card state ``Open`` under ``Status``; no label,
    artifact field, card, pipeline, action, guard or agent; the personal settings at their defaults (the ``clean`` fixture checks it)."""
    board, _ = clean
    assert board["sort"]["default"] == {"mode": "manual", "criteria": []}
    assert {lane["mode"] for lane in board["sort"]["lanes"]} == {
        "default"
    }  # no lane is sorted of its own
    assert board["lane_header"]["default"] == {
        "count": True,
        "sort": True,
        "add": True,
        "collapse": True,
    }


@pytest.mark.parametrize("part", list(PARTS))
def test_a_part_a_test_changed_is_cleaned_by_the_reset(
    part: str,
    api: httpx.Client,
    database: Path,
    clean: tuple[dict[str, Any], dict[str, str]],
) -> None:
    before, base = clean
    dirty, step = PARTS[part]
    dirty(api)
    assert _board(api) != before, "the case changed nothing, it would prove nothing"
    after, ran = reset_server(api, database, base)
    assert step in ran, f"the reset skipped {step} although {part} changed: ran {ran}"
    _assert_clean(api, before)
    assert after == fingerprint(database), "the fingerprint a reset returns is the state it left"


def test_everything_changed_at_once_is_cleaned_by_one_reset(
    api: httpx.Client, database: Path, clean: tuple[dict[str, Any], dict[str, str]]
) -> None:
    before, base = clean
    for dirty, _ in PARTS.values():
        if dirty is not _dirty_a_deleted_lane:  # it would take away the lane the others change
            dirty(api)
    _, ran = reset_server(api, database, base)
    _assert_clean(api, before)
    assert set(ran) == {step for _, step in PARTS.values()} | {"settings"}


def test_a_reset_after_a_test_that_changed_nothing_runs_no_step(
    api: httpx.Client, database: Path, clean: tuple[dict[str, Any], dict[str, str]]
) -> None:
    before, base = clean
    _, ran = reset_server(api, database, base)
    assert ran == []
    _assert_clean(api, before)


def test_a_test_that_only_made_a_card_costs_the_step_of_the_cards_only(
    api: httpx.Client, database: Path, clean: tuple[dict[str, Any], dict[str, str]]
) -> None:
    before, base = clean
    api.post("/api/tasks", json={"title": "the only change"}).raise_for_status()
    _, ran = reset_server(api, database, base)
    assert ran == ["cards"]
    _assert_clean(api, before)


def test_a_reset_that_knows_nothing_runs_every_step(
    api: httpx.Client, database: Path, clean: tuple[dict[str, Any], dict[str, str]]
) -> None:
    """The first reset of a server, and the one after a reset that failed half way, has no fingerprint: everything runs."""
    _, ran = reset_server(api, database, None)
    assert set(ran) == set(STEP_TABLES)


def test_secrets_and_providers_are_not_touched_by_the_reset(
    api: httpx.Client, database: Path, clean: tuple[dict[str, Any], dict[str, str]]
) -> None:
    """As before the reset was told apart: only what ``_STEPS`` names is reset, a secret or a provider a test made stays for the tests
    after it (the shared server has the default secret key, which refuses a new secret: the lists are compared as they are)."""
    _, base = clean
    untouched = _other_than_the_reset(api)
    _dirty_cards(api)
    reset_server(api, database, base)
    assert _other_than_the_reset(api) == untouched
