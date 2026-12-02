"""What the Build Context node reads of the cards and their history (ADR-078), on the real database: related cards without the archived ones,
their lanes, the count of comments and the finished executions with the last step that gave text."""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from typing import Any

from fastapi.testclient import TestClient

from openartifact import database
from openartifact.engine.cards_gateway import SqlCardsGateway
from tests.helpers import build_pipeline, make_task, wait_for_run
from tests.test_execution_nodes import _definition, _start, _use


def _read[T](client: TestClient, work: Callable[[SqlCardsGateway], Coroutine[Any, Any, T]]) -> T:
    async def run() -> T:
        return await work(SqlCardsGateway(database.new_session))

    assert client.portal is not None
    result: T = client.portal.call(run)
    return result


def _child(client: TestClient, parent: dict[str, Any], title: str) -> dict[str, Any]:
    child = make_task(client, title)
    assert client.patch(f"/api/tasks/{child['id']}", json={"parent_id": parent["id"]}).is_success
    return child


def test_a_card_without_a_parent_has_no_parent_and_no_siblings(client: TestClient) -> None:
    alone = make_task(client, "Alone")
    assert _read(client, lambda g: g.parent(alone["id"])) is None
    assert _read(client, lambda g: g.siblings(alone["id"], 5)) == ([], 0)
    assert _read(client, lambda g: g.children(alone["id"], 5)) == ([], 0)
    assert _read(client, lambda g: g.parent("no-such-card")) is None
    assert _read(client, lambda g: g.siblings("no-such-card", 5)) == ([], 0)


def test_the_parent_comes_with_its_lane_title_and_an_archived_parent_is_none(
    client: TestClient,
) -> None:
    parent = make_task(client, "Epic")
    child = _child(client, parent, "Part")
    info = _read(client, lambda g: g.parent(child["id"]))
    assert info is not None and (info.number, info.title) == (parent["number"], "Epic")
    assert info.lane == next(
        lane["title"]
        for lane in client.get("/api/lanes").json()
        if lane["title"].lower() == "backlog"
    )
    assert client.post(f"/api/tasks/{parent['id']}/archive").status_code == 200
    assert _read(client, lambda g: g.parent(child["id"])) is None


def test_children_and_siblings_skip_archived_cards_count_all_and_honour_the_limit(
    client: TestClient,
) -> None:
    parent = make_task(client, "Epic")
    first, second, third = (_child(client, parent, f"Part {i}") for i in (1, 2, 3))
    gone = _child(client, parent, "Gone")
    assert client.post(f"/api/tasks/{gone['id']}/archive").status_code == 200

    children, total = _read(client, lambda g: g.children(parent["id"], 2))
    assert [c.number for c in children] == [first["number"], second["number"]]
    assert total == 3  # the archived card is not counted, the limit does not shorten the count

    siblings, total = _read(client, lambda g: g.siblings(second["id"], 5))
    assert [c.number for c in siblings] == [first["number"], third["number"]]
    assert total == 2  # the card itself is not its own sibling


def test_the_comments_of_a_card_are_counted(client: TestClient) -> None:
    task = make_task(client, "Talk")
    other = make_task(client, "Quiet")
    for body in ("one", "two"):
        client.post(f"/api/tasks/{task['id']}/comments", json={"body": body})
    assert _read(client, lambda g: g.comment_count(task["id"])) == 2
    assert _read(client, lambda g: g.comment_count(other["id"])) == 0


def test_earlier_executions_are_oldest_first_with_the_last_step_that_gave_text(
    client: TestClient,
) -> None:
    task = make_task(client, "Fix the login")
    pipeline = build_pipeline(client, stages=1, name="Context flow")
    _use(client, pipeline, _definition(client, "context", sources=[{"source": "card"}]))
    for _ in range(2):
        _start(client, pipeline, task)
        wait_for_run(client, task, "done")

    found, total = _read(client, lambda g: g.executions(task["id"], None, 5))
    assert total == 2 and [e.number for e in found] == sorted(e.number for e in found)
    assert {e.pipeline for e in found} == {"Context flow"}
    assert all(e.last_step is not None and "Fix the login" in e.last_output for e in found)

    newest, total = _read(client, lambda g: g.executions(task["id"], None, 1))
    assert total == 2 and [e.number for e in newest] == [found[-1].number]


def test_an_execution_can_be_left_out_and_a_card_without_runs_has_none(client: TestClient) -> None:
    task = make_task(client, "Once")
    pipeline = build_pipeline(client, stages=1)
    _start(client, pipeline, task)
    wait_for_run(client, task, "done")
    only = client.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]

    assert _read(client, lambda g: g.executions(task["id"], only["id"], 5)) == ([], 0)
    found, total = _read(client, lambda g: g.executions(task["id"], None, 5))
    assert total == 1 and found[0].last_step is None and found[0].last_output == ""
    new = make_task(client, "New")
    assert _read(client, lambda g: g.executions(new["id"], None, 5)) == ([], 0)
