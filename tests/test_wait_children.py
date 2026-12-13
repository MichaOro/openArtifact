"""The node *Wait for children* (ADR-182): it ends the run at the node when the card has children that are not all done, and a run that is started after a
wake goes on from its *On Pass* connection with the node's own result. It passes at once when every child is done (or, at every wake, when a wake was remembered
while the card was busy), and it is refused where the run cannot end for it.

The wake service itself is in ``tests/test_wakes_*.py``; here the continuation is started the way the service starts it (an ordinary start of the same pipeline
and action with the block that was stored when the card was parked)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact import database
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import card_waits
from openartifact.exceptions import ArtifactError
from openartifact.models import StartedBy
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    kind_of,
    link,
    make_task,
    node,
    post,
    wait_for_run,
)
from tests.test_execution_nodes import _definition as _single_action
from tests.test_integration import HEADERS, TOKEN
from tests.test_lane_meaning import card, meaning, put_rules, read

NOTE = 'Waiting for children at "Wait": {}'


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(
        update={"api_token": TOKEN, "secret_key": "k" * 40, "card_sweep_interval_seconds": 0}
    )
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


def _wait_definition(
    api: Any, mode: str | None = None, name: str = "Wait and go on"
) -> dict[str, Any]:
    """Trigger -> Wait for children -> Then (writes what it read of the wait) -> Output."""
    definition = post(api, "/api/actions", name=name)
    trigger, output = kind_of(api, definition, "trigger"), kind_of(api, definition, "output")
    for edge in api.get(graph_url(definition)).json()["edges"]:
        api.delete(f"{graph_url(definition)}/edges/{edge['id']}")
    wait = node(
        api,
        definition,
        "wait_children",
        name="Wait",
        config={} if mode is None else {"go_on": mode},
    )
    then = node(
        api,
        definition,
        "artifact",
        name="Then",
        config={
            "operation": "Add comment",
            "text": "Then ran: ${node.Wait.output}; waited ${node.Wait.data.waited}; by ${node.Wait.data.woken_by}; "
            "wakes ${node.Wait.data.wakes}; done ${node.Wait.data.done} of ${node.Wait.data.total}",
        },
    )
    connect(api, definition, trigger, "out", wait, "in")
    connect(api, definition, wait, "pass", then, "in")
    connect(api, definition, then, "pass", output, "pass")
    return definition


def _pipeline(api: Any, mode: str | None = None) -> dict[str, Any]:
    pipeline = build_pipeline(api, stages=1, name="Wait pipeline")
    link(api, pipeline, pipeline["stages"][0][1], _wait_definition(api, mode))
    return pipeline


def _run(api: TestClient, task: dict[str, Any], pipeline: dict[str, Any], **body: Any) -> Any:
    return api.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"], **body})


def _comments(api: TestClient, task: dict[str, Any]) -> list[str]:
    found = api.get(f"/api/tasks/{task['id']}/comments").json()
    return [c["body"] for c in found if c["kind"] == "comment"]


def _steps(api: TestClient, task: dict[str, Any], execution_id: str) -> list[dict[str, Any]]:
    detail = api.get(f"/api/tasks/{task['id']}/executions/{execution_id}").json()
    steps: list[dict[str, Any]] = detail["steps"]
    return steps


def _row(api: TestClient, task: dict[str, Any]) -> dict[str, Any] | None:
    """The row of ``card_waits`` of the card, as it is in the database."""
    settings = api.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as conn:
        conn.row_factory = sqlite3.Row
        found = conn.execute("SELECT * FROM card_waits WHERE task_id = ?", (task["id"],)).fetchone()
    return None if found is None else dict(found)


def _children(api: TestClient, parent: dict[str, Any], done: int, open_: int) -> None:
    """Children of ``parent``: ``done`` of them in the lane that means done, ``open_`` in the backlog."""
    assert put_rules(api, "done", meaning("done")).status_code == 200
    for n in range(done):
        card(api, f"done {n}", "done", parent_id=parent["id"])
    for n in range(open_):
        card(api, f"open {n}", "backlog", parent_id=parent["id"])


def _wake(api: TestClient, task: dict[str, Any], **wake: Any) -> dict[str, Any]:
    """Start the continuation of a parked card the way the wake service does: the same pipeline, stage and action, the stored block, no decision."""
    row = _row(api, task)
    assert row is not None and row["block"], "the card is not parked"
    block = json.loads(row["block"])
    resume = {"block": block, "approved": None, "text": "", "wake": wake}

    async def start() -> Any:
        return await api.app.state.artifacts.start(  # type: ignore[attr-defined]
            task["id"],
            block["pipeline_id"],
            block["stage_id"],
            block["action_id"],
            StartedBy.SYSTEM,
            retarget=False,
            resume=resume,
        )

    started: dict[str, Any] = api.portal.call(start).model_dump(mode="json")  # type: ignore[union-attr]
    return started


# ── the run ends at the node and a wake goes on after it ──────────────────────────────


def test_a_card_with_children_that_are_not_all_done_parks_and_the_run_ends_at_the_node(
    api: TestClient,
) -> None:
    parent = make_task(api, "Parent")
    _children(api, parent, done=1, open_=2)
    assert _run(api, parent, _pipeline(api)).status_code == 201
    run = wait_for_run(api, parent, "done")
    assert run["note"] == NOTE.format("1 of 3 done")
    names = [s["node_name"] for s in _steps(api, parent, run["execution_id"])]
    assert names == ["Trigger", "Wait"], "nothing after the node ran: the run ends here"
    assert _comments(api, parent) == []
    row = _row(api, parent)
    assert row is not None
    assert (row["mode"], row["execution_id"]) == ("all_done", run["execution_id"])
    block = json.loads(row["block"])
    assert (block["answer"], block["node_name"]) == ("wake", "Wait")
    step = _steps(api, parent, run["execution_id"])[1]
    assert step["outcome"] == "pass"
    assert step["data"] == {"waiting": True, "mode": "all_done", "done": 1, "total": 3}


def test_a_wake_starts_a_new_run_that_goes_on_after_the_node_with_its_result(
    api: TestClient,
) -> None:
    parent = make_task(api, "Parent")
    _children(api, parent, done=1, open_=1)
    pipeline = _pipeline(api)
    assert _run(api, parent, pipeline).status_code == 201
    first = wait_for_run(api, parent, "done")["execution_id"]
    started = _wake(api, parent, **{"from": 7, "count": 2, "done": 2, "total": 2})
    assert started["pipeline_id"] == pipeline["id"]
    run = wait_for_run(api, parent, "done", lambda r: r["execution_id"] != first)
    steps = _steps(api, parent, run["execution_id"])
    assert [s["node_name"] for s in steps] == ["Wait", "Then", "Output"], (
        "the new run starts at the node: what ran before it counts as run"
    )
    wait = steps[0]
    assert wait["outcome"] == "pass" and wait["port"] == "pass"
    assert wait["output"] == "2 of 2 done"
    assert wait["data"]["waited"] is True and wait["data"]["woken_by"] == 7
    assert (wait["data"]["wakes"], wait["data"]["done"], wait["data"]["total"]) == (2, 2, 2)
    assert "answer_to_question" not in wait["data"], "it is a wake, not the answer to a question"
    assert _comments(api, parent) == [
        "Then ran: 2 of 2 done; waited true; by 7; wakes 2; done 2 of 2"
    ], "a later node reads the result of the node that waited"
    assert _row(api, parent) is None, "the continuation took what the card was parked with"


def test_a_second_wake_for_the_same_parking_is_refused_because_the_first_took_it(
    api: TestClient,
) -> None:
    parent = make_task(api, "Parent")
    _children(api, parent, done=0, open_=1)
    pipeline = _pipeline(api)
    assert _run(api, parent, pipeline).status_code == 201
    first = wait_for_run(api, parent, "done")["execution_id"]
    row = _row(api, parent)
    assert row is not None
    block = json.loads(row["block"])
    _wake(api, parent, done=1, total=1)
    wait_for_run(api, parent, "done", lambda r: r["execution_id"] != first)

    async def again() -> Any:
        return await api.app.state.artifacts.start(  # type: ignore[attr-defined]
            parent["id"],
            block["pipeline_id"],
            block["stage_id"],
            block["action_id"],
            StartedBy.SYSTEM,
            retarget=False,
            resume={"block": block, "approved": None, "text": "", "wake": {"done": 1, "total": 1}},
        )

    with pytest.raises(ArtifactError, match="not waiting for its children any more") as refused:
        api.portal.call(again)  # type: ignore[union-attr]
    assert (refused.value.status, refused.value.code) == (409, card_waits.GONE_CODE)
    assert len(_comments(api, parent)) == 1, "the node after the wait ran once, not twice"


# ── it passes at once ────────────────────────────────────────────────────────────────


def test_a_card_whose_children_are_all_done_passes_at_once_and_leaves_nothing_parked(
    api: TestClient,
) -> None:
    parent = make_task(api, "Parent")
    _children(api, parent, done=2, open_=0)
    assert _run(api, parent, _pipeline(api)).status_code == 201
    run = wait_for_run(api, parent, "done")
    assert run["note"] in (None, "")
    wait = _steps(api, parent, run["execution_id"])[1]
    assert wait["output"] == "2 of 2 done"
    assert wait["data"] == {"waited": False, "woken_by": None, "wakes": 0, "done": 2, "total": 2}
    assert _comments(api, parent) == [
        "Then ran: 2 of 2 done; waited false; by null; wakes 0; done 2 of 2"
    ]
    assert _row(api, parent) is None


def test_at_every_wake_a_wake_that_was_remembered_while_the_card_was_busy_passes_at_once(
    api: TestClient,
) -> None:
    parent = make_task(api, "Parent")
    _children(api, parent, done=0, open_=2)

    async def remember_two() -> None:
        async with database.new_session() as session:
            await card_waits.remember(session, parent["id"], sender=12)
            await card_waits.remember(session, parent["id"], sender=13)
            await session.commit()

    api.portal.call(remember_two)  # type: ignore[union-attr]
    assert _run(api, parent, _pipeline(api, "every_wake")).status_code == 201
    run = wait_for_run(api, parent, "done")
    wait = _steps(api, parent, run["execution_id"])[1]
    assert (wait["data"]["waited"], wait["data"]["woken_by"], wait["data"]["wakes"]) == (
        False,
        12,
        2,
    ), "the first sender is named and the two wakes are one"
    assert _comments(api, parent) != [], "the node after it ran"
    assert _row(api, parent) is None, "taken: nothing is remembered any more"


def test_at_every_wake_a_card_with_every_child_done_passes_at_once_and_says_why(
    api: TestClient,
) -> None:
    """No child is left that could wake it, and a wake that came while the card was free was not kept: parking would wait for ever (ADR-182 section 2.2)."""
    parent = make_task(api, "Parent")
    _children(api, parent, done=2, open_=0)
    assert _run(api, parent, _pipeline(api, "every_wake")).status_code == 201
    run = wait_for_run(api, parent, "done")
    assert run["note"] in (None, "")
    wait = _steps(api, parent, run["execution_id"])[1]
    assert wait["output"] == "every child is already done: 2 of 2 done"
    assert wait["data"] == {"waited": False, "woken_by": None, "wakes": 0, "done": 2, "total": 2}
    assert _row(api, parent) is None, "nothing is parked"
    assert len(_comments(api, parent)) == 1, "the node after it ran"


def test_at_every_wake_a_card_with_open_children_and_no_wake_still_parks(api: TestClient) -> None:
    parent = make_task(api, "Parent")
    _children(api, parent, done=1, open_=1)
    assert _run(api, parent, _pipeline(api, "every_wake")).status_code == 201
    run = wait_for_run(api, parent, "done")
    assert run["note"] == NOTE.format("1 of 2 done")
    row = _row(api, parent)
    assert row is not None and row["mode"] == "every_wake" and row["block"]
    assert _comments(api, parent) == []


def test_at_every_wake_a_card_without_children_still_parks(api: TestClient) -> None:
    """No children is not "every child is done": the first child that is made wakes it."""
    parent = make_task(api, "Parent")
    assert _run(api, parent, _pipeline(api, "every_wake")).status_code == 201
    run = wait_for_run(api, parent, "done")
    assert run["note"] == NOTE.format("no children yet")
    row = _row(api, parent)
    assert row is not None and row["mode"] == "every_wake"


def test_when_all_children_are_done_a_remembered_wake_is_taken_and_does_not_pass_the_node(
    api: TestClient,
) -> None:
    parent = make_task(api, "Parent")
    _children(api, parent, done=1, open_=2)

    async def remember() -> None:
        async with database.new_session() as session:
            await card_waits.remember(session, parent["id"], sender=5)
            await session.commit()

    api.portal.call(remember)  # type: ignore[union-attr]
    assert _run(api, parent, _pipeline(api)).status_code == 201
    run = wait_for_run(api, parent, "done")
    assert run["note"] == NOTE.format("1 of 3 done"), "a wake does not make the children done"
    row = _row(api, parent)
    assert row is not None and row["block"]
    assert (row["wake_count"], row["wake_from"]) == (0, None), "the wake was counted by the node"


# ── no children yet ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("mode", [None, "every_wake"])
def test_a_card_without_children_parks_and_says_that_it_has_none_yet(
    api: TestClient, mode: str | None
) -> None:
    parent = make_task(api, "Parent")
    assert _run(api, parent, _pipeline(api, mode)).status_code == 201
    run = wait_for_run(api, parent, "done")
    assert run["note"] == NOTE.format("no children yet"), (
        "nothing can wake it before a child exists"
    )
    assert _row(api, parent) is not None
    assert _comments(api, parent) == []


# ── where it is refused ──────────────────────────────────────────────────────────────


def test_the_node_works_in_the_pipeline_that_was_started_and_not_in_one_it_calls(
    api: TestClient,
) -> None:
    inner = _pipeline(api)
    outer = build_pipeline(api, stages=1, name="Outer")
    complete = kind_of(api, outer, "complete")
    call = node(api, outer, "pipeline")
    connect(api, outer, outer["stages"][0][0], "end", call, "in")
    connect(api, outer, call, "out", complete, "in")
    api.patch(
        f"{graph_url(outer)}/nodes/{call['id']}", json={"definition_id": inner["id"]}
    ).raise_for_status()
    parent = make_task(api, "Parent")
    _children(api, parent, done=0, open_=1)
    assert _run(api, parent, outer).status_code == 201
    run = wait_for_run(api, parent, "failed")
    assert "not in a pipeline it calls" in (run["note"] or "")
    assert _row(api, parent) is None, "nothing was parked"


def test_a_wait_in_the_branch_of_a_loop_is_an_error_before_it_is_a_failure(
    api: TestClient,
) -> None:
    from tests.test_for_each import _check, _messages, _wired

    wired = _wired(api, "Wait in a loop")
    action = wired["action"]
    wait = node(api, action, "wait_children", name="Wait")
    api.delete(
        f"{graph_url(action)}/edges/"
        + next(
            e["id"]
            for e in api.get(graph_url(action)).json()["edges"]
            if e["source_id"] == wired["step"]["id"]
        )
    )
    connect(api, action, wired["step"], "pass", wait, "in")
    connect(api, action, wait, "pass", wired["each"], "next")
    assert ("error", "loop_wait", "Wait") in _check(api, action)
    assert _messages(api, action, "loop_wait") == [
        "'Wait' waits for children in the branch of 'Each': a wait cannot be inside a loop "
        "(the wake starts a new run, which does not have the loop)"
    ]
    pipeline = build_pipeline(api, stages=1)
    link(api, pipeline, pipeline["stages"][0][1], action)
    parent = make_task(api, "Parent")
    _children(api, parent, done=0, open_=1)
    started = _run(api, parent, pipeline)
    assert started.status_code == 201, started.text
    run = wait_for_run(api, parent, "failed")
    step = next(s for s in _steps(api, parent, run["execution_id"]) if s["node_name"] == "Wait")
    assert (step["outcome"], step["error_kind"]) == ("fail", "invalid_input")
    assert "cannot be used inside a loop" in step["reason"]
    assert _row(api, parent) is None, "nothing was parked"


def test_a_setting_that_is_none_of_the_two_is_refused_when_it_is_saved_and_by_the_node_itself(
    api: TestClient,
) -> None:
    from openartifact.engine.wait_runner import run_wait_children

    definition = post(api, "/api/actions", name="Wrong setting")
    refused = api.post(
        f"{graph_url(definition)}/nodes",
        json={"kind": "wait_children", "config": {"go_on": "sometimes"}},
    )
    assert refused.status_code == 422
    assert "'go_on' must be one of: all_done, every_wake" in refused.text
    result = run_wait_children({"go_on": "sometimes"})  # a stored value that the check missed
    assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
    assert 'Go on is "sometimes"' in (result.reason or "") and "every_wake" in (result.reason or "")


# ── a dry run and the pipeline of before ──────────────────────────────────────────────


def test_a_dry_run_neither_parks_nor_takes_a_wake_and_says_what_it_would_have_done(
    api: TestClient,
) -> None:
    parent = make_task(api, "Parent")
    _children(api, parent, done=0, open_=1)
    assert _run(api, parent, _pipeline(api), dry_run=True).status_code == 201
    run = wait_for_run(
        api, parent, "failed"
    )  # what reads its result fails with the hint, as for every skipped write
    wait = _steps(api, parent, run["execution_id"])[1]
    assert wait["data"]["dry_run"] is True
    assert "waited for the children of the card" in wait["data"]["would_have"]
    assert _row(api, parent) is None
    assert read(api, parent)["children_total"] == 1


def test_the_other_actions_of_a_pipeline_that_has_no_such_node_run_as_before(
    api: TestClient,
) -> None:
    pipeline = build_pipeline(api, stages=1, name="Plain")
    link(
        api,
        pipeline,
        pipeline["stages"][0][1],
        _single_action(api, "artifact", operation="Add comment", text="plain"),
    )
    task = make_task(api, "Plain")
    assert _run(api, task, pipeline).status_code == 201
    run = wait_for_run(api, task, "done")
    assert run["note"] in (None, "")
    assert _comments(api, task) == ["plain"]
    assert _row(api, task) is None


# ── the pipeline lost the node, a start in another way, the action of a guard ─────────


def test_a_wake_for_a_pipeline_that_lost_the_node_is_refused_and_starts_nothing(
    api: TestClient,
) -> None:
    parent = make_task(api, "Parent")
    _children(api, parent, done=0, open_=1)
    pipeline = _pipeline(api)
    assert _run(api, parent, pipeline).status_code == 201
    wait_for_run(api, parent, "done")
    definition = pipeline["stages"][0][1]
    graph = api.get(graph_url(pipeline)).json()
    used = next(n for n in graph["nodes"] if n["id"] == definition["id"])["definition_id"]
    waiting = next(
        n for n in api.get(f"/api/actions/{used}").json()["nodes"] if n["name"] == "Wait"
    )
    api.delete(f"/api/actions/{used}/nodes/{waiting['id']}").raise_for_status()
    with pytest.raises(ArtifactError, match='no longer has the node "Wait"') as refused:
        _wake(api, parent, done=1, total=1)
    assert (refused.value.status, refused.value.code) == (409, "resume_gone")
    assert _comments(api, parent) == []
    assert _row(api, parent) is not None, (
        "the refusal does not touch the row; the wake service removes it"
    )


def test_a_start_in_another_way_ends_the_waiting_and_says_so_in_the_history_of_the_card(
    api: TestClient,
) -> None:
    parent = make_task(api, "Parent")
    _children(api, parent, done=0, open_=1)
    assert _run(api, parent, _pipeline(api)).status_code == 201
    first = wait_for_run(api, parent, "done")["execution_id"]
    assert _row(api, parent) is not None
    plain = build_pipeline(api, stages=1, name="Plain")
    link(
        api,
        plain,
        plain["stages"][0][1],
        _single_action(api, "artifact", operation="Add comment", text="plain"),
    )
    assert _run(api, parent, plain).status_code == 201
    wait_for_run(api, parent, "done", lambda r: r["execution_id"] != first)
    assert _row(api, parent) is None, "the card is not parked any more"
    entries = [
        e
        for e in api.get(f"/api/tasks/{parent['id']}/activity").json()["items"]
        if e["kind"] == "wake"
    ]
    assert [(e["actor_kind"], e["data"]) for e in entries] == [("system", {"outcome": "released"})]


def test_a_dry_run_leaves_a_parked_card_parked(api: TestClient) -> None:
    parent = make_task(api, "Parent")
    _children(api, parent, done=0, open_=1)
    pipeline = _pipeline(api)
    assert _run(api, parent, pipeline).status_code == 201
    first = wait_for_run(api, parent, "done")["execution_id"]
    before = _row(api, parent)
    assert _run(api, parent, pipeline, dry_run=True).status_code == 201
    wait_for_run(api, parent, "failed", lambda r: r["execution_id"] != first)
    assert _row(api, parent) == before


def test_the_action_a_guard_runs_refuses_the_node_because_there_is_no_run_to_end(
    api: TestClient,
) -> None:
    from tests.test_guards import _guard_on, _looping_pipeline

    definition = post(api, "/api/actions", name="Waiting judge", purpose="guard")
    trigger, out = kind_of(api, definition, "trigger"), kind_of(api, definition, "output")
    for edge in api.get(graph_url(definition)).json()["edges"]:
        api.delete(f"{graph_url(definition)}/edges/{edge['id']}")
    wait = node(api, definition, "wait_children", name="Wait")
    connect(api, definition, trigger, "out", wait, "in")
    connect(api, definition, wait, "pass", out, "pass")
    pipeline, stage = _looping_pipeline(api)
    _guard_on(
        api,
        pipeline,
        "stage",
        stage["id"],
        consequence="run_action",
        fallback="pause",
        action_id=definition["id"],
        escalation=[{"from_firing": 1, "every_runs": 5}],
    )
    task = make_task(api)
    _children(api, task, done=0, open_=1)
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(api, task, "stopped", timeout=20)
    assert _row(api, task) is None, "nothing was parked by the action of a guard"
    fired = [
        e
        for e in api.get(f"/api/tasks/{task['id']}/activity").json()["items"]
        if e["kind"] == "guard"
    ]
    assert fired, "the guard fired"
    assert "action of a guard" in json.dumps(fired[0]["data"]), fired[0]["data"]
