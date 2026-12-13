"""The wake service (ADR-182, ``tasks/wakes.py``): what a wake of a child does to the card above it, by the state of that card (the table of section 2.4 of the
record), and what the engine's end of a run does to what was remembered. The node itself is in ``tests/test_wait_children.py``."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Generator
from functools import partial
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact import database
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import card_waits
from openartifact.tasks import wakes
from openartifact.tasks.schemas import TaskUpdate
from openartifact.tasks.service import ArtifactService
from tests.helpers import (
    build_pipeline,
    graph_url,
    link,
    make_task,
    slow_pipeline,
    wait_for_run,
    wait_until,
)
from tests.test_execution_nodes import _definition as _single_action
from tests.test_integration import HEADERS, TOKEN
from tests.test_lane_meaning import card, meaning, put_rules
from tests.test_wait_children import _comments, _pipeline, _row, _run, _steps


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(
        update={"api_token": TOKEN, "secret_key": "k" * 40, "card_sweep_interval_seconds": 0}
    )
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


def is_none(found: object) -> bool:
    return found is None


def _in_app[T](client: TestClient, call: Callable[[], Awaitable[T]]) -> T:
    """Run a coroutine function in the event loop of the application (its sessions and its engine live there)."""
    portal = client.portal
    assert portal is not None, "the client has not started the application"
    return portal.call(call)


def _service(api: TestClient) -> wakes.CardWakes:
    service: wakes.CardWakes = api.app.state.wakes  # type: ignore[attr-defined]
    return service


def _parked(
    api: TestClient, *, done: int, open_: int, mode: str | None = None
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]], str]:
    """A parent that waits for its children (``done`` in the done lane, ``open_`` in the backlog): the parent, its pipeline, the children and the execution that
    parked it."""
    assert put_rules(api, "done", meaning("done")).status_code == 200
    parent = make_task(api, "Parent")
    children = [card(api, f"done {n}", "done", parent_id=parent["id"]) for n in range(done)]
    children += [card(api, f"open {n}", "backlog", parent_id=parent["id"]) for n in range(open_)]
    pipeline = _pipeline(api, mode)
    assert _run(api, parent, pipeline).status_code == 201
    first = wait_for_run(api, parent, "done")["execution_id"]
    assert _row(api, parent) is not None
    return parent, pipeline, children, first


def _finish(api: TestClient, child: dict[str, Any]) -> None:
    api.patch(f"/api/tasks/{child['id']}", json={"status": "done"}).raise_for_status()


def _wake(api: TestClient, child: dict[str, Any], **kwargs: Any) -> wakes.WakeResult:
    async def go() -> wakes.WakeResult:
        return await _service(api).wake_parent(child["id"], **kwargs)

    result: wakes.WakeResult = _in_app(api, go)
    return result


def _entries(api: TestClient, task: dict[str, Any]) -> list[dict[str, Any]]:
    items = api.get(f"/api/tasks/{task['id']}/activity").json()["items"]
    return [e["data"] for e in reversed(items) if e["kind"] == "wake"]


def _later(api: TestClient, parent: dict[str, Any], first: str) -> dict[str, Any]:
    return wait_for_run(api, parent, "done", lambda r: r["execution_id"] != first)


# ── a wake of a parked card ───────────────────────────────────────────────────────────


def test_a_wake_counts_only_until_every_child_is_done_and_the_last_one_continues_the_card(
    api: TestClient,
) -> None:
    parent, _, (first_child, second_child), first = _parked(api, done=0, open_=2)
    _finish(api, first_child)
    result = _wake(api, first_child)
    assert (result.outcome, result.parent) == (wakes.STILL_WAITING, parent["number"])
    assert _row(api, parent) is not None, "it still waits"
    assert _comments(api, parent) == [], "nothing started"
    _finish(api, second_child)
    assert _wake(api, second_child).outcome == wakes.CONTINUED
    run = _later(api, parent, first)
    wait = _steps(api, parent, run["execution_id"])[0]
    assert (wait["data"]["waited"], wait["data"]["woken_by"]) == (True, second_child["number"])
    assert (wait["data"]["done"], wait["data"]["total"]) == (2, 2)
    assert _comments(api, parent) == [
        f"Then ran: 2 of 2 done; waited true; by {second_child['number']}; wakes 1; done 2 of 2"
    ]
    assert _row(api, parent) is None
    assert _entries(api, parent) == [
        {"outcome": "still_waiting", "from": first_child["number"], "done": 1, "total": 2},
        {
            "outcome": "continued",
            "from": second_child["number"],
            "done": 2,
            "total": 2,
            "count": 1,
        },
    ]


def test_at_every_wake_each_wake_continues_the_card_whatever_the_other_children_do(
    api: TestClient,
) -> None:
    parent, _, (child, _other), first = _parked(api, done=0, open_=2, mode="every_wake")
    assert _wake(api, child).outcome == wakes.CONTINUED
    run = _later(api, parent, first)
    wait = _steps(api, parent, run["execution_id"])[0]
    assert (wait["data"]["woken_by"], wait["data"]["done"], wait["data"]["total"]) == (
        child["number"],
        0,
        2,
    )


def test_a_card_that_has_no_parent_wakes_nobody(api: TestClient) -> None:
    loner = make_task(api, "Loner")
    result = _wake(api, loner)
    assert (result.outcome, result.parent) == (wakes.NO_PARENT, None)
    assert _entries(api, loner) == [], "nothing was written anywhere"


def test_a_free_parent_that_waits_for_nothing_keeps_no_wake(api: TestClient) -> None:
    assert put_rules(api, "done", meaning("done")).status_code == 200
    parent = make_task(api, "Parent")
    child = card(api, "child", "done", parent_id=parent["id"])
    result = _wake(api, child)
    assert result.outcome == wakes.NOT_WAITING
    assert _row(api, parent) is None, "no run could reach a waiting point: nothing is kept"
    assert _entries(api, parent) == [{"outcome": "not_waiting", "from": child["number"]}]


def test_an_archived_parent_is_not_woken_and_says_why(api: TestClient) -> None:
    parent, _, (child,), _first = _parked(api, done=0, open_=1)
    _finish(api, child)
    api.post(f"/api/tasks/{parent['id']}/archive").raise_for_status()
    result = _wake(api, child)
    assert (result.outcome, result.detail) == (wakes.NOT_WOKEN, "the card is archived")
    assert _entries(api, parent)[-1]["outcome"] == "not_woken"
    assert _comments(api, parent) == []


# ── a busy parent keeps one wake ──────────────────────────────────────────────────────


def test_a_busy_parent_keeps_one_counted_wake_and_drops_it_when_its_run_ends_without_parking(
    api: TestClient,
) -> None:
    assert put_rules(api, "done", meaning("done")).status_code == 200
    parent = make_task(api, "Parent")
    first = card(api, "a", "done", parent_id=parent["id"])
    second = card(api, "b", "done", parent_id=parent["id"])
    assert _run(api, parent, slow_pipeline(api, seconds=30)).status_code == 201
    wait_for_run(api, parent, "running")
    assert [_wake(api, c).outcome for c in (first, second)] == [wakes.REMEMBERED] * 2
    row = _row(api, parent)
    assert row is not None
    assert (row["wake_count"], row["wake_from"], row["block"]) == (2, first["number"], None), (
        "two wakes are one, and the first card is named"
    )
    api.post(
        f"/api/tasks/{parent['id']}/run/stop"
    ).raise_for_status()  # the run ends when the test says so, not when a timer does
    wait_for_run(api, parent, "stopped")
    wait_until(
        lambda: _row(api, parent), lambda found: found is None
    )  # a run that ended without parking: dropped


def test_a_wake_that_comes_while_the_run_is_about_to_park_continues_the_card_after_the_run_ends(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Between the reading of the children and the parking the last child is done and wakes the card: the card is busy, so the wake is kept, and the pass after
    the end of the run delivers it. Without it the card would wait for ever (review point 1 of the card, in both settings of *Go on*)."""
    assert put_rules(api, "done", meaning("done")).status_code == 200
    original = card_waits.park
    for mode in ("all_done", "every_wake"):
        parent = make_task(api, f"Parent {mode}")
        card(api, "a", "done", parent_id=parent["id"])
        last = card(api, "b", "backlog", parent_id=parent["id"])
        seen: list[str] = []

        async def interleaved(
            session: Any,
            task_id: str,
            *args: Any,
            last: dict[str, Any] = last,
            seen: list[str] = seen,
            **kwargs: Any,
        ) -> Any:
            if (
                not seen
            ):  # the node has read the children and decided to park: the card is not parked yet
                await api.app.state.artifacts.update(last["id"], TaskUpdate(status="done"))  # type: ignore[attr-defined]
                seen.append((await _service(api).wake_parent(last["id"])).outcome)
            return await original(session, task_id, *args, **kwargs)

        monkeypatch.setattr(card_waits, "park", interleaved)
        assert _run(api, parent, _pipeline(api, mode)).status_code == 201
        wait_for_run(api, parent, "done")
        monkeypatch.setattr(card_waits, "park", original)
        assert seen == [wakes.REMEMBERED], mode
        wait_until(partial(_comments, api, parent), bool, timeout=15)
        assert _comments(api, parent) == [
            f"Then ran: 2 of 2 done; waited true; by {last['number']}; wakes 1; done 2 of 2"
        ], mode
        wait_until(partial(_row, api, parent), is_none)


# ── two wakes at the same moment, a stale block ───────────────────────────────────────


def test_two_children_that_wake_at_the_same_moment_continue_the_card_once(
    api: TestClient,
) -> None:
    parent, _, (one, two), first = _parked(api, done=0, open_=2)
    _finish(api, one)
    _finish(api, two)

    async def both() -> list[wakes.WakeResult]:
        service = _service(api)
        return list(
            await asyncio.gather(service.wake_parent(one["id"]), service.wake_parent(two["id"]))
        )

    results = _in_app(api, both)
    assert sorted(r.outcome for r in results) == [wakes.CONTINUED, wakes.REMEMBERED], (
        "one start wins the claim of the parked state; the other wake is kept"
    )
    _later(api, parent, first)
    wait_until(
        lambda: _row(api, parent), lambda found: found is None
    )  # the run that went on covered the kept wake
    assert len(_comments(api, parent)) == 1, "the closing logic behind the node ran once"


def test_a_wake_made_for_a_parking_that_is_gone_is_kept_and_starts_nothing(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The parked state is replaced between the moment the wake read it and the claim of its start (another run parked the card again)."""
    parent, _, (child,), _first = _parked(api, done=0, open_=1)
    _finish(api, child)
    original = ArtifactService.start
    done: list[bool] = []

    async def raced(self: ArtifactService, *args: Any, **kwargs: Any) -> Any:
        if not done:
            done.append(True)
            async with database.new_session() as session:
                row = await card_waits.read(session, parent["id"])
                assert row is not None and row.block is not None
                await card_waits.park(
                    session,
                    parent["id"],
                    block=row.block,
                    mode=card_waits.ALL_DONE,
                    execution_id="a later parking",
                )
                await session.commit()
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(ArtifactService, "start", raced)
    assert _wake(api, child).outcome == wakes.REMEMBERED
    row = _row(api, parent)
    assert row is not None and row["block"] and row["execution_id"] == "a later parking"
    assert row["wake_count"] == 1
    assert _comments(api, parent) == [], "no second start went on after the node"


# ── the emergency stop and the limits ─────────────────────────────────────────────────


def test_the_emergency_stop_keeps_the_wake_and_the_sweep_delivers_it_when_it_is_off(
    api: TestClient,
) -> None:
    parent, _, (child,), first = _parked(api, done=0, open_=1)
    _finish(api, child)
    api.put("/api/settings/personal", json={"show_stop_switch": True}).raise_for_status()
    api.put("/api/settings/stop", json={"active": True}).raise_for_status()
    assert _wake(api, child).outcome == wakes.REMEMBERED
    row = _row(api, parent)
    assert row is not None and row["block"] and row["wake_count"] == 1
    assert _in_app(api, _service(api).sweep) == 1
    row = _row(api, parent)
    assert row is not None and row["block"] and row["wake_count"] == 1, (
        "while the switch is on the pass changes nothing and counts nothing again"
    )
    api.put("/api/settings/stop", json={"active": False}).raise_for_status()
    assert _in_app(api, _service(api).sweep) == 1
    _later(api, parent, first)
    assert len(_comments(api, parent)) == 1
    assert _row(api, parent) is None


def test_a_continuation_at_the_limit_is_queued_and_goes_on_by_itself(api: TestClient) -> None:
    parent, _, (child,), first = _parked(api, done=0, open_=1)
    _finish(api, child)
    other = make_task(api, "busy")
    assert _run(api, other, slow_pipeline(api, stage_name="S{}")).status_code == 201
    wait_for_run(api, other, "running")
    api.put("/api/settings/personal", json={"max_parallel_executions": 1}).raise_for_status()
    assert _wake(api, child).outcome == wakes.CONTINUED
    assert _entries(api, parent)[-1]["queued"] is True
    row = _row(api, parent)
    assert row is not None and row["block"], "the queued start has not claimed the parked state"
    assert row["wake_count"] == 0, "the wake is the queued start itself: nothing is kept for later"
    assert row["continuing_id"], "the row says that a continuation is on its way (ADR-182, N4)"
    assert _comments(api, parent) == []
    api.post(f"/api/tasks/{other['id']}/run/stop").raise_for_status()
    _later(api, parent, first)  # the entry began by itself and went on after the node
    assert len(_comments(api, parent)) == 1
    wait_until(
        lambda: _row(api, parent), lambda found: found is None
    )  # its claim took the parked state and the wake


# ── the pipeline lost the node ────────────────────────────────────────────────────────


def test_a_wake_for_a_pipeline_that_lost_the_node_removes_the_parked_state_and_says_so(
    api: TestClient,
) -> None:
    parent, pipeline, (child,), _first = _parked(api, done=0, open_=1)
    _finish(api, child)
    definition = pipeline["stages"][0][1]
    graph = api.get(graph_url(pipeline)).json()
    used = next(n for n in graph["nodes"] if n["id"] == definition["id"])["definition_id"]
    waiting = next(
        n for n in api.get(f"/api/actions/{used}").json()["nodes"] if n["name"] == "Wait"
    )
    api.delete(f"/api/actions/{used}/nodes/{waiting['id']}").raise_for_status()
    result = _wake(api, child)
    assert result.outcome == wakes.NOT_WOKEN and 'no longer has the node "Wait"' in result.detail
    assert _row(api, parent) is None, "nothing waits at a node that is not there"
    assert 'no longer has the node "Wait"' in _entries(api, parent)[-1]["reason"]


# ── a wake with a named place ─────────────────────────────────────────────────────────


def _plain(api: TestClient) -> tuple[dict[str, Any], dict[str, str]]:
    plain = build_pipeline(api, stages=1, name="Plain")
    link(
        api,
        plain,
        plain["stages"][0][1],
        _single_action(api, "artifact", operation="Add comment", text="plain"),
    )
    place = {
        "pipeline_id": plain["id"],
        "stage_id": plain["stages"][0][0]["id"],
        "action_id": plain["stages"][0][1]["id"],
    }
    return plain, place


def test_a_wake_with_a_place_starts_the_card_there_and_the_start_ends_the_waiting(
    api: TestClient,
) -> None:
    parent, _, (child,), first = _parked(api, done=0, open_=1)
    _, place = _plain(api)
    result = _wake(api, child, place=place)
    assert result.outcome == wakes.STARTED, (
        "also when the children are not done: it names where to go"
    )
    _later(api, parent, first)
    assert _comments(api, parent) == ["plain"]
    assert _row(api, parent) is None
    assert [e["outcome"] for e in _entries(api, parent)] == ["released", "started"]


def test_a_wake_with_a_place_for_a_busy_card_is_kept_and_started_when_the_run_has_ended(
    api: TestClient,
) -> None:
    assert put_rules(api, "done", meaning("done")).status_code == 200
    parent = make_task(api, "Parent")
    child = card(api, "child", "done", parent_id=parent["id"])
    assert _run(api, parent, slow_pipeline(api, seconds=30)).status_code == 201
    wait_for_run(api, parent, "running")
    _, place = _plain(api)
    assert _wake(api, child, place=place).outcome == wakes.REMEMBERED
    row = _row(api, parent)
    assert row is not None and json.loads(row["wake_place"])["action_id"] == place["action_id"]
    api.post(
        f"/api/tasks/{parent['id']}/run/stop"
    ).raise_for_status()  # the run ends when the test says so, not when a timer does
    wait_until(lambda: _comments(api, parent), lambda found: found == ["plain"], timeout=15)
    assert _row(api, parent) is None


# ── what the end of a run and the start of the application look at ───────────────────


def test_a_dry_run_that_ends_neither_delivers_nor_drops_what_was_remembered(
    api: TestClient,
) -> None:
    parent, pipeline, (_child,), _first = _parked(api, done=0, open_=1)

    async def remember() -> None:
        async with database.new_session() as session:
            await card_waits.remember(session, parent["id"], sender=5)
            await session.commit()

    _in_app(api, remember)
    assert _run(api, parent, pipeline, dry_run=True).status_code == 201
    wait_for_run(api, parent, "failed")
    row = _row(api, parent)
    assert row is not None and row["block"] and row["wake_count"] == 1


def test_at_the_start_of_the_application_a_plain_wake_that_no_parked_card_holds_is_dropped(
    api: TestClient,
) -> None:
    assert put_rules(api, "done", meaning("done")).status_code == 200
    parent = make_task(api, "Parent")

    async def remember() -> None:
        async with database.new_session() as session:
            await card_waits.remember(session, parent["id"], sender=5)
            await session.commit()

    _in_app(api, remember)
    assert _row(api, parent) is not None
    assert _in_app(api, _service(api).sweep) == 0, (
        "a pass in the middle of the run of the application keeps it"
    )
    assert _row(api, parent) is not None
    _in_app(api, _service(api).start_up)
    assert _row(api, parent) is None, (
        "the run it was for never ended well; it must not pass a later wait"
    )


def test_a_wake_remembered_before_a_restart_is_delivered_by_the_pass_at_the_start(
    migrated_settings: Settings,
) -> None:
    settings = migrated_settings.model_copy(
        update={"api_token": TOKEN, "secret_key": "k" * 40, "card_sweep_interval_seconds": 0}
    )
    with TestClient(_create_app(settings), headers=HEADERS) as before:
        parent, _, (child,), first = _parked(before, done=0, open_=1)
        _finish(before, child)

        async def remember() -> None:
            async with database.new_session() as session:
                await card_waits.remember(session, parent["id"], sender=child["number"])
                await session.commit()

        _in_app(before, remember)
        assert _comments(before, parent) == [], "nobody has delivered it yet"
    with TestClient(_create_app(settings), headers=HEADERS) as after:
        _later(after, parent, first)
        assert len(_comments(after, parent)) == 1, "the pass at the start continued the card"
        wait_until(partial(_row, after, parent), is_none)


@pytest.mark.parametrize("mode", ["all_done", "every_wake"])
def test_children_that_finish_while_the_parent_is_free_do_not_leave_it_waiting_for_ever(
    api: TestClient, mode: str
) -> None:
    """Every wake of a free parent that waits for nothing is dropped as ``not_waiting``; the parent that reaches the node afterwards must not park for a wake
    that nobody will send (ADR-182 section 2.2): it counts its children and goes on at once, in both settings of *Go on*."""
    assert put_rules(api, "done", meaning("done")).status_code == 200
    parent = make_task(api, "Parent")
    children = [card(api, f"child {n}", "backlog", parent_id=parent["id"]) for n in range(2)]
    for child in children:
        _finish(api, child)
        assert _wake(api, child).outcome == wakes.NOT_WAITING
    assert _row(api, parent) is None, "the wakes were not kept"
    assert _run(api, parent, _pipeline(api, mode)).status_code == 201
    run = wait_for_run(api, parent, "done")
    assert run["note"] in (None, ""), "it did not park"
    wait = _steps(api, parent, run["execution_id"])[1]
    assert (wait["data"]["waited"], wait["data"]["done"], wait["data"]["total"]) == (False, 2, 2)
    assert len(_comments(api, parent)) == 1, "the node after it ran"
    assert _row(api, parent) is None


def test_children_that_finish_only_in_part_while_the_parent_is_free_let_the_next_wake_continue_it(
    api: TestClient,
) -> None:
    assert put_rules(api, "done", meaning("done")).status_code == 200
    parent = make_task(api, "Parent")
    one = card(api, "one", "backlog", parent_id=parent["id"])
    two = card(api, "two", "backlog", parent_id=parent["id"])
    _finish(api, one)
    assert _wake(api, one).outcome == wakes.NOT_WAITING
    assert _run(api, parent, _pipeline(api, "every_wake")).status_code == 201
    first = wait_for_run(api, parent, "done")["execution_id"]
    assert _row(api, parent) is not None, "one child is still open: it parks"
    _finish(api, two)
    assert _wake(api, two).outcome == wakes.CONTINUED
    _later(api, parent, first)
    assert len(_comments(api, parent)) == 1
