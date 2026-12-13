"""What a card says of its waiting for its children (ADR-182): the two fields of the card read, and the announcements that keep an open page right (the
chip on the board, the label in the card window). The wake itself is in ``tests/test_wakes_service.py``."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests import test_wakes_service
from tests.helpers import make_task, wait_for_run, wait_until
from tests.test_lane_meaning import card
from tests.test_wait_children import _pipeline, _run
from tests.test_wakes_review import _Held
from tests.test_wakes_service import _finish, _in_app, _later, _parked, _service, _wake

api = test_wakes_service.api  # the fixture of the tests of the state table


def _read(api: TestClient, task: dict[str, Any]) -> dict[str, Any]:
    found: dict[str, Any] = api.get(f"/api/tasks/{task['id']}").json()
    return found


def _spy(api: TestClient) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    bus = api.app.state.event_bus  # type: ignore[attr-defined]
    original = bus.publish

    def spy(event_type: str, data: dict[str, Any]) -> Any:
        events.append((event_type, data))
        return original(event_type, data)

    bus.publish = spy
    return events


def _says(
    events: list[tuple[str, dict[str, Any]]], task: dict[str, Any]
) -> list[tuple[bool, bool]]:
    """What the pages were told of the card, in order: (waiting for children, a wake is kept)."""
    return [
        (data["waiting_for_children"], data["wake_remembered"])
        for kind, data in events
        if kind == "task.updated" and data["id"] == task["id"]
    ]


def test_a_card_that_waits_for_its_children_says_so_in_its_read_and_in_the_list(
    api: TestClient,
) -> None:
    parent, _, (child,), _first = _parked(api, done=0, open_=1)
    other = make_task(api, "Other")
    one = _read(api, parent)
    assert (one["waiting_for_children"], one["wake_remembered"]) == (True, False)
    assert (one["children_done"], one["children_total"]) == (0, 1), (
        "the progress is what the line says"
    )
    assert (
        _read(api, other)["waiting_for_children"],
        _read(api, child)["waiting_for_children"],
    ) == (False, False)
    listed = {t["id"]: t for t in api.get("/api/tasks").json()}
    assert [listed[c["id"]]["waiting_for_children"] for c in (parent, other, child)] == [
        True,
        False,
        False,
    ]


def test_a_wake_that_is_kept_for_a_card_that_waits_is_in_its_read(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    parent, _, (child,), first = _parked(api, done=0, open_=1)
    _finish(api, child)  # every child is done: the wake would continue the card, which is busy
    held = _Held(api, monkeypatch)
    assert _run(api, parent, held.pipeline(), dry_run=True).status_code == 201
    held.reached()
    assert _wake(api, child).outcome == "remembered"
    assert (_read(api, parent)["waiting_for_children"], _read(api, parent)["wake_remembered"]) == (
        True,
        True,
    )
    held.let_go()
    wait_for_run(api, parent, "done", lambda r: r["execution_id"] != first)
    _in_app(api, _service(api).sweep)
    _later(api, parent, first)
    assert _read(api, parent)["waiting_for_children"] is False, "it went on: nothing waits"


def test_the_pages_are_told_when_a_card_starts_to_wait_when_a_wake_is_kept_and_when_it_goes_on(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    events = _spy(api)
    parent, _, (child,), first = _parked(api, done=0, open_=1)
    wait_until(
        lambda: _says(events, parent), lambda told: (True, False) in told
    )  # the run that parked it ended
    _finish(api, child)  # every child is done: the wake would continue the card, which is busy
    held = _Held(api, monkeypatch)
    assert _run(api, parent, held.pipeline(), dry_run=True).status_code == 201
    held.reached()
    assert _wake(api, child).outcome == "remembered"
    assert _says(events, parent)[-1] == (True, True), "a wake is kept"
    held.let_go()
    wait_for_run(api, parent, "done", lambda r: r["execution_id"] != first)
    _in_app(api, _service(api).sweep)
    _later(api, parent, first)
    told = _says(events, parent)
    assert told[-1] == (False, False), "the card went on: the page is told that it waits no more"


def test_a_start_by_hand_ends_the_waiting_and_the_pages_are_told(api: TestClient) -> None:
    events = _spy(api)
    parent, pipeline, _children, first = _parked(api, done=0, open_=1)
    before = len(_says(events, parent))
    assert _run(api, parent, pipeline).status_code == 201
    wait_for_run(api, parent, "done", lambda r: r["execution_id"] != first)
    told = _says(events, parent)[before:]
    assert (False, False) in told, "the start released the card and told the pages"
    assert _read(api, parent)["waiting_for_children"] is True, "and the run parked it again"


def test_a_dry_run_leaves_the_card_waiting_and_tells_nobody(api: TestClient) -> None:
    events = _spy(api)
    parent, pipeline, _children, _first = _parked(api, done=0, open_=1)
    before = len(_says(events, parent))
    assert _run(api, parent, pipeline, dry_run=True).status_code == 201
    run = wait_for_run(api, parent, "failed")
    assert run["execution_id"]
    assert _read(api, parent)["waiting_for_children"] is True
    assert (False, False) not in _says(events, parent)[before:]


@pytest.mark.parametrize("mode", ["all_done", "every_wake"])
def test_a_card_that_never_waited_is_never_announced_for_it(api: TestClient, mode: str) -> None:
    events = _spy(api)
    task = card(api, "Plain", "backlog")
    plain_pipeline = _pipeline(api, mode)
    assert plain_pipeline["id"]
    assert _says(events, task) == [] and _read(api, task)["waiting_for_children"] is False
