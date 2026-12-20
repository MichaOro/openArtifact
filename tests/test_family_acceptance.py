"""Acceptance of the cards that wait for their children (card #653, ADR-182): three levels of cards, built the way a user builds them, from the parts of
the product only (the node Wait for children and the operations Get Children, Start Processing, Update Lane and Wake Parent of the Artifact node).

The top card hands its work to two cards, each of them to two cards of its own. Nothing in the pipelines names a card, a pipeline or a lane by its number: the
same builder with other names makes a second family that runs in the same application without a line of code changed. What is checked is what the user
sees: the card at the top closes exactly once, however many of the cards below wake it and however close together they do."""

from __future__ import annotations

import asyncio
from functools import partial
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests import test_wakes_service
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    kind_of,
    link,
    make_task,
    node,
    post,
    slow_pipeline,
    wait_for_run,
    wait_until,
)
from tests.test_lane_meaning import card, meaning, put_rules, read
from tests.test_wait_children import _comments, _row
from tests.test_wakes_service import _in_app, _service

api = (
    test_wakes_service.api
)  # the application with a database of its own, as the other tests of the wakes

DONE = {"operator": "Update", "object": "Lane", "value": "done"}
WAKE = {"operator": "Wake", "object": "Parent"}
CLOSED = "closed"


def _empty_action(api: Any, name: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    definition = post(api, "/api/actions", name=name)
    trigger, output = kind_of(api, definition, "trigger"), kind_of(api, definition, "output")
    for edge in api.get(graph_url(definition)).json()["edges"]:
        api.delete(f"{graph_url(definition)}/edges/{edge['id']}")
    return definition, trigger, output


def _leaf_action(api: Any, name: str) -> dict[str, Any]:
    """A card with no children: it does its work (nothing here), moves its card to a done lane and wakes the parent: in this order, the move last."""
    definition, trigger, output = _empty_action(api, name)
    move = node(api, definition, "artifact", name="Done", config=DONE)
    wake = node(api, definition, "artifact", name="Tell the parent", config=WAKE)
    connect(api, definition, trigger, "out", move, "in")
    connect(api, definition, move, "pass", wake, "in")
    connect(api, definition, wake, "pass", output, "pass")
    return definition


def _parent_action(api: Any, name: str, *, top: bool) -> dict[str, Any]:
    """Get the children, start each of them, wait for all of them, then close: the top card writes a comment, a card in the middle moves itself to a done
    lane and wakes its own parent."""
    definition, trigger, output = _empty_action(api, name)
    children = node(
        api,
        definition,
        "artifact",
        name="Children",
        config={"operator": "Get", "object": "Children"},
    )
    each = node(
        api,
        definition,
        "for_each",
        name="Each child",
        config={"list": f"${{node:{children['id']}.data.children}}", "result": "text"},
    )
    start = node(
        api,
        definition,
        "artifact",
        name="Start the child",
        config={
            "operator": "Start",
            "object": "Processing",
            "which_card": "Another artifact",
            "card_number": "${loop.item.number}",
        },
    )
    wait = node(api, definition, "wait_children", name="Wait for them", config={})
    connect(api, definition, trigger, "out", children, "in")
    connect(api, definition, children, "pass", each, "in")
    connect(api, definition, each, "each", start, "in")
    connect(api, definition, start, "pass", each, "next")
    connect(api, definition, each, "done", wait, "in")
    if top:
        closing = node(
            api,
            definition,
            "artifact",
            name="Close",
            config={"operation": "Add comment", "text": CLOSED},
        )
        connect(api, definition, wait, "pass", closing, "in")
        connect(api, definition, closing, "pass", output, "pass")
    else:
        move = node(api, definition, "artifact", name="Done", config=DONE)
        wake = node(api, definition, "artifact", name="Tell the parent", config=WAKE)
        connect(api, definition, wait, "pass", move, "in")
        connect(api, definition, move, "pass", wake, "in")
        connect(api, definition, wake, "pass", output, "pass")
    return definition


def _pipeline_of(api: Any, name: str, action: dict[str, Any]) -> dict[str, Any]:
    pipeline = build_pipeline(api, stages=1, name=name, stage_name=f"{name} stage")
    link(api, pipeline, pipeline["stages"][0][1], action)
    return pipeline


def _give(api: TestClient, task: dict[str, Any], pipeline: dict[str, Any]) -> None:
    api.patch(f"/api/tasks/{task['id']}", json={"pipeline_id": pipeline["id"]}).raise_for_status()


def _tree(
    api: TestClient, names: tuple[str, str, str], leaf_pipeline: dict[str, Any] | None = None
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """The top card, the two cards in the middle, the four leaves and the pipeline of the top card. ``names``: what the three kinds of pipeline are called."""
    top_name, middle_name, leaf_name = names
    top_pipeline = _pipeline_of(api, top_name, _parent_action(api, f"{top_name} action", top=True))
    middle_pipeline = _pipeline_of(
        api, middle_name, _parent_action(api, f"{middle_name} action", top=False)
    )
    leaves_pipeline = leaf_pipeline or _pipeline_of(
        api, leaf_name, _leaf_action(api, f"{leaf_name} action")
    )
    top = make_task(api, f"{top_name} card")
    middles, leaves = [], []
    for m in (1, 2):
        middle = card(api, f"{middle_name} {m}", "backlog", parent_id=top["id"])
        _give(api, middle, middle_pipeline)
        middles.append(middle)
        for n in (1, 2):
            leaf = card(api, f"{leaf_name} {m}.{n}", "backlog", parent_id=middle["id"])
            _give(api, leaf, leaves_pipeline)
            leaves.append(leaf)
    return top, middles, leaves, top_pipeline


def _is_parked(api: TestClient, task: dict[str, Any]) -> bool:
    row = _row(api, task)
    return row is not None and bool(row["block"])


def _executions(api: TestClient, task: dict[str, Any]) -> int:
    return int(api.get(f"/api/tasks/{task['id']}/executions").json()["total"])


def _statuses(api: TestClient, task: dict[str, Any]) -> list[str]:
    found = api.get(f"/api/tasks/{task['id']}/executions").json()["items"]
    return [str(e["status"]) for e in found]


def _lane(api: TestClient, task: dict[str, Any]) -> str:
    return str(read(api, task)["lane_name"]).casefold()


def _closed(api: TestClient, top: dict[str, Any]) -> None:
    """The top card has closed; the passes of the service find nothing more to do, so what the user sees is final."""
    wait_until(lambda: _comments(api, top), lambda comments: bool(comments), timeout=90)
    for _ in range(3):
        _in_app(api, _service(api).sweep)
    wait_until(lambda: _statuses(api, top), lambda found: bool(found) and set(found) == {"done"})


def _watch_ends(
    api: TestClient, *, gate: asyncio.Event | None = None, gated: frozenset[str] = frozenset()
) -> set[str]:
    """Remember the executions whose end the service of the wakes has looked at (``RunEngine.on_run_over``, told after the card is free and its end action is
    done); the set is filled as they come. ``gate``: the end of a run of a card in ``gated`` is held back until it is set, so that a test can let the rest go
    first."""
    engine = api.app.state.engine  # type: ignore[attr-defined]
    told = engine.on_run_over
    looked_at: set[str] = set()

    async def watching(task_id: str, execution_id: str) -> None:
        if gate is not None and task_id in gated:
            await gate.wait()
        await told(task_id, execution_id)
        looked_at.add(execution_id)

    engine.on_run_over = watching
    return looked_at


def _every_end_looked_at(api: TestClient, tasks: list[dict[str, Any]], looked_at: set[str]) -> bool:
    """Every execution of ``tasks`` is done and the service of the wakes has looked at its end: what a run that ended without parking left remembered
    for its card is dropped then, and not when the card has moved to its done lane (the run is still ending), and not when the card above has closed."""
    for task in tasks:
        found = api.get(f"/api/tasks/{task['id']}/executions").json()["items"]
        if not found or {str(e["status"]) for e in found} != {"done"}:
            return False
        if not {str(e["id"]) for e in found} <= looked_at:
            return False
    return True


@pytest.mark.parametrize(
    "names",
    [("Report", "Chapter", "Section"), ("Delivery", "Parcel", "Item")],
    ids=["one family", "a second family with other names"],
)
def test_three_levels_close_from_the_bottom_and_the_top_card_closes_exactly_once(
    api: TestClient, names: tuple[str, str, str]
) -> None:
    assert put_rules(api, "done", meaning("done")).status_code == 200
    top, middles, leaves, pipeline = _tree(api, names)
    looked_at = _watch_ends(api)
    assert (
        api.post(f"/api/tasks/{top['id']}/run", json={"pipeline_id": pipeline["id"]}).status_code
        == 201
    )
    _closed(api, top)
    # the top card closes while the run of a card in the middle that woke it is still ending: what it left remembered is dropped at that end, after the close
    wait_until(lambda: _every_end_looked_at(api, [top, *middles], looked_at), bool, timeout=90)
    assert _comments(api, top) == [CLOSED], "once, not once for each of the four cards below"
    # how many runs a card needed depends on who was faster: a card whose children were all done when it reached the node went on at once (one run), the
    # others parked and were continued by the wake (two); what must hold is that none needed more, and that each closed once
    assert _executions(api, top) in (1, 2)
    for middle in middles:
        assert _executions(api, middle) in (1, 2)
        assert _lane(api, middle) == "done"
    for leaf in leaves:
        assert _executions(api, leaf) == 1 and _lane(api, leaf) == "done"
    for task in (top, *middles):
        assert _row(api, task) is None, "nothing is left parked or remembered"
    progress = read(api, top)
    assert (progress["children_done"], progress["children_total"]) == (2, 2)
    assert progress["waiting_for_children"] is False


def test_a_card_in_the_middle_still_ends_its_run_when_the_top_card_has_closed(
    api: TestClient,
) -> None:
    """The order in which the row of a middle card was read too early: the top card is continued by the wake that a middle card sends from inside its run, so it
    can close before that run is over. The end of the runs of the middle cards is held back here: the top card closes, the wait for the end of every run is not
    met, and it is met when the ends go on (and then nothing is left parked or remembered)."""
    assert put_rules(api, "done", meaning("done")).status_code == 200
    top, middles, _leaves, pipeline = _tree(api, ("Report", "Chapter", "Section"))
    gate = asyncio.Event()
    looked_at = _watch_ends(api, gate=gate, gated=frozenset(m["id"] for m in middles))
    api.post(f"/api/tasks/{top['id']}/run", json={"pipeline_id": pipeline["id"]}).raise_for_status()
    _closed(api, top)
    assert not _every_end_looked_at(api, [top, *middles], looked_at), "the ends are held back"

    async def let_go() -> None:
        gate.set()

    _in_app(api, let_go)
    wait_until(lambda: _every_end_looked_at(api, [top, *middles], looked_at), bool, timeout=90)
    for task in (top, *middles):
        assert _row(api, task) is None, "nothing is left parked or remembered"


def test_two_families_with_other_names_run_side_by_side_in_one_application(api: TestClient) -> None:
    assert put_rules(api, "done", meaning("done")).status_code == 200
    first = _tree(api, ("Report", "Chapter", "Section"))
    second = _tree(api, ("Delivery", "Parcel", "Item"))
    for top, _middles, _leaves, pipeline in (first, second):
        api.post(
            f"/api/tasks/{top['id']}/run", json={"pipeline_id": pipeline["id"]}
        ).raise_for_status()
    for top, _middles, _leaves, _pipeline in (first, second):
        _closed(api, top)
        assert _comments(api, top) == [CLOSED]


def test_wakes_that_come_at_the_same_moment_lose_none_and_each_card_goes_on_once(
    api: TestClient,
) -> None:
    """The four cards at the bottom are done at one moment and wake their parents at one moment: each of the two cards in the middle goes on once, and
    the top card closes once, however the wakes of the two middle cards cross."""
    assert put_rules(api, "done", meaning("done")).status_code == 200
    holding = slow_pipeline(
        api, seconds=30, stage_name="Hold {}"
    )  # a leaf stays at its work until the test says so
    top, middles, leaves, pipeline = _tree(api, ("Report", "Chapter", "Section"), holding)
    assert (
        api.post(f"/api/tasks/{top['id']}/run", json={"pipeline_id": pipeline["id"]}).status_code
        == 201
    )
    for leaf in leaves:
        wait_for_run(
            api, leaf, "running"
        )  # every leaf is at its work: the cards in the middle have parked
    for waiting in (*middles, top):
        wait_until(partial(_is_parked, api, waiting), bool)
    for leaf in leaves:
        api.post(f"/api/tasks/{leaf['id']}/run/stop").raise_for_status()
        api.patch(f"/api/tasks/{leaf['id']}", json={"status": "done"}).raise_for_status()
    service = _service(api)

    async def at_once() -> list[Any]:
        return list(
            await asyncio.gather(
                *(service.wake_parent(leaf["id"]) for leaf in leaves),
                *(service.wake_parent(leaf["id"]) for leaf in leaves),
            )
        )

    answers = _in_app(api, at_once)
    assert len(answers) == 8
    assert {a.outcome for a in answers} <= {
        "continued",
        "remembered",
        "still_waiting",
        "not_waiting",
    }
    assert sum(a.outcome == "continued" for a in answers) >= 2, (
        "each middle card was continued by one of the wakes"
    )
    _closed(api, top)
    assert _comments(api, top) == [CLOSED]
    assert _executions(api, top) == 2
    for middle in middles:
        assert _executions(api, middle) == 2, "once, not once for each of the wakes that reached it"
        assert _lane(api, middle) == "done"
