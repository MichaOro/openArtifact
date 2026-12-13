"""The Artifact node and the family of a card (ADR-182): *Get Children*, *Start Processing* and *Wake Parent*.

Every test runs the node in a real run on a real database. The wake itself (what a wake does by the state of the parent) is in ``tests/test_wakes_service.py``; here
the node is the caller: what it reads, what it starts, what it says of the wake, that a refused wake never fails the step and that a dry run writes nothing."""

from __future__ import annotations

import sys
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.graph import artifact_operations as ops
from openartifact.tasks import wakes
from openartifact.tasks.service import ArtifactService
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
)
from tests.test_integration import HEADERS, TOKEN
from tests.test_lane_meaning import card, meaning, put_rules
from tests.test_wait_children import _comments, _row
from tests.test_wakes_service import _entries, _in_app, _later, _parked, _plain

DONE = {"operator": "Update", "object": "Lane", "value": "done"}


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(
        update={"api_token": TOKEN, "secret_key": "k" * 40, "card_sweep_interval_seconds": 0}
    )
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


def _chain(api: Any, *configs: dict[str, Any], name: str = "Family") -> dict[str, Any]:
    """An action definition: trigger -> an Artifact node for each config (named ``Step 1``, ``Step 2``, ...) -> Output (On Pass and On Fail)."""
    definition = post(api, "/api/actions", name=name)
    trigger, output = kind_of(api, definition, "trigger"), kind_of(api, definition, "output")
    for edge in api.get(graph_url(definition)).json()["edges"]:
        api.delete(f"{graph_url(definition)}/edges/{edge['id']}")
    api.patch(f"{graph_url(definition)}/nodes/{output['id']}", json={"fail_enabled": True})
    source, port = trigger, "out"
    for number, config in enumerate(configs, 1):
        made = node(api, definition, "artifact", name=f"Step {number}", config=config)
        connect(api, definition, source, port, made, "in")
        connect(api, definition, made, "fail", output, "fail")
        source, port = made, "pass"
    connect(api, definition, source, port, output, "pass")
    return definition


def _run_chain(
    api: TestClient,
    task: dict[str, Any],
    *configs: dict[str, Any],
    status: str = "done",
    name: str = "Family",
    **body: Any,
) -> list[dict[str, Any]]:
    """Run the chain on ``task``; the steps of its Artifact nodes (``Step 1``, ...), in order."""
    pipeline = build_pipeline(api, stages=1, name=f"{name} pipeline")
    link(api, pipeline, pipeline["stages"][0][1], _chain(api, *configs, name=name))
    started = api.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"], **body})
    assert started.status_code == 201, started.text
    run = wait_for_run(api, task, status)
    steps: list[dict[str, Any]] = [r for r in run["node_results"] if r["kind"] == "artifact"]
    return steps


def _other(number: int) -> dict[str, Any]:
    return {"which_card": "Another artifact", "card_number": str(number)}


def _start_of(number: int) -> dict[str, Any]:
    return {"operator": "Start", "object": "Processing", **_other(number)}


WAKE = {"operator": "Wake", "object": "Parent"}


def _give_pipeline(api: TestClient, target: dict[str, Any], pipeline: dict[str, Any]) -> None:
    api.patch(f"/api/tasks/{target['id']}", json={"pipeline_id": pipeline["id"]}).raise_for_status()


# ── Get Children ──────────────────────────────────────────────────────────────────────


def test_get_children_counts_the_done_ones_and_lists_the_children_that_are_not_archived(
    api: TestClient,
) -> None:
    assert put_rules(api, "done", meaning("done")).status_code == 200
    parent = make_task(api, "Parent")
    card(api, "finished", "done", parent_id=parent["id"])
    card(api, "open", "backlog", parent_id=parent["id"])
    away = card(api, "archived while done", "done", parent_id=parent["id"])
    api.post(f"/api/tasks/{away['id']}/archive").raise_for_status()
    (step,) = _run_chain(api, parent, {"operator": "Get", "object": "Children"})
    assert step["outcome"] == "pass"
    assert step["output"] == "2 of 3 done"
    data = step["data"]
    assert (data["children_total"], data["children_done"], data["all_children_done"]) == (
        3,
        2,
        False,
    ), "an archived child counts as it did when it was archived (ADR-109)"
    assert [(c["title"], c["done"]) for c in data["children"]] == [
        ("finished", True),
        ("open", False),
    ], "the archived child is not listed"
    assert all(c["number"] and c["url"] and c["lane"] for c in data["children"])
    assert data["left_out"] == 0


def test_get_children_says_when_every_child_is_done_and_when_there_are_none(
    api: TestClient,
) -> None:
    assert put_rules(api, "done", meaning("done")).status_code == 200
    parent, alone = make_task(api, "Parent"), make_task(api, "Alone")
    card(api, "a", "done", parent_id=parent["id"])
    card(api, "b", "done", parent_id=parent["id"])
    (all_done,) = _run_chain(api, parent, {"operator": "Get", "object": "Children"})
    assert all_done["output"] == "2 of 2 done" and all_done["data"]["all_children_done"] is True
    (none,) = _run_chain(api, alone, {"operator": "Get", "object": "Children"}, name="Alone")
    assert none["output"] == "No children yet"
    assert (none["data"]["children_total"], none["data"]["all_children_done"]) == (0, False)
    assert none["data"]["children"] == []


def test_get_children_of_another_card_by_its_number(api: TestClient) -> None:
    parent, reader = make_task(api, "Parent"), make_task(api, "Reader")
    card(api, "only child", "backlog", parent_id=parent["id"])
    (step,) = _run_chain(
        api, reader, {"operator": "Get", "object": "Children", **_other(parent["number"])}
    )
    assert step["data"]["number"] == parent["number"] and step["data"]["children_total"] == 1


def test_get_children_is_a_read_so_a_dry_run_reads_for_real(api: TestClient) -> None:
    parent = make_task(api, "Parent")
    card(api, "child", "backlog", parent_id=parent["id"])
    (step,) = _run_chain(
        api, parent, {"operator": "Get", "object": "Children"}, dry_run=True, status="done"
    )
    assert step["data"]["children_total"] == 1 and "dry_run" not in step["data"]


# ── Start Processing ──────────────────────────────────────────────────────────────────


def test_start_processing_starts_another_card_with_the_pipeline_it_has(api: TestClient) -> None:
    plain, _ = _plain(api)
    target, starter = make_task(api, "Target"), make_task(api, "Starter")
    _give_pipeline(api, target, plain)
    (step,) = _run_chain(api, starter, _start_of(target["number"]))
    assert step["outcome"] == "pass"
    assert step["output"] == f"Started #{target['number']} Target"
    assert (step["data"]["number"], step["data"]["queued"]) == (target["number"], False)
    assert step["data"]["run"] == 1
    wait_for_run(api, target, "done")
    assert _comments(api, target) == ["plain"]


def test_start_processing_refuses_the_card_of_the_run_and_the_cards_above_it(
    api: TestClient,
) -> None:
    grand = make_task(api, "Grand")
    parent = card(api, "Parent", "backlog", parent_id=grand["id"])
    child = card(api, "Child", "backlog", parent_id=parent["id"])
    (own,) = _run_chain(api, child, _start_of(child["number"]), status="failed", name="Own")
    assert own["outcome"] == "fail" and own["error_kind"] == "invalid_input"
    assert (
        own["reason"]
        == f"Card #{child['number']} is the card of this run: a card does not start itself"
    )
    for above in (parent, grand):
        (step,) = _run_chain(
            api, child, _start_of(above["number"]), status="failed", name=f"Up {above['number']}"
        )
        assert step["outcome"] == "fail"
        assert step["reason"] == (
            f"Card #{above['number']} is above the card of this run: Start processing does not go up, wake the parent instead"
        )
    assert api.get(f"/api/tasks/{parent['id']}/executions").json()["items"] == [], (
        "nothing was started"
    )


def test_start_processing_goes_down_and_sideways_but_not_up(api: TestClient) -> None:
    plain, _ = _plain(api)
    parent = make_task(api, "Parent")
    child = card(api, "Child", "backlog", parent_id=parent["id"])
    sibling = card(api, "Sibling", "backlog", parent_id=parent["id"])
    _give_pipeline(api, child, plain)
    _give_pipeline(api, sibling, plain)
    (down,) = _run_chain(api, parent, _start_of(child["number"]), name="Down")
    (sideways,) = _run_chain(api, child, _start_of(sibling["number"]), name="Sideways")
    assert (down["outcome"], sideways["outcome"]) == ("pass", "pass")
    wait_for_run(api, sibling, "done")


def test_start_processing_of_this_card_is_a_broken_setting_and_says_which(
    api: TestClient,
) -> None:
    message = "Start processing works on another card: choose Another artifact and name its number"
    assert ops.problem({"operator": "Start", "object": "Processing"}) == message
    assert ops.problem({"operator": "Start", "object": "Processing", **_other(7)}) is None
    assert (
        ops.problem({"operator": "Start", "object": "Processing", "which_card": "Another artifact"})
        == "Name the other card by its number"
    )
    task = make_task(api, "Starter")
    (step,) = _run_chain(
        api, task, {"operator": "Start", "object": "Processing"}, status="failed", name="Broken"
    )
    assert step["outcome"] == "fail" and step["reason"] == message
    assert step["error_kind"] == "invalid_input"


def test_start_processing_of_a_card_with_no_pipeline_or_one_that_runs_already_is_refused(
    api: TestClient,
) -> None:
    bare, busy, starter = make_task(api, "Bare"), make_task(api, "Busy"), make_task(api, "Starter")
    (no_pipeline,) = _run_chain(api, starter, _start_of(bare["number"]), status="failed", name="A")
    assert no_pipeline["outcome"] == "fail" and no_pipeline["reason"] == "Choose a pipeline first"
    slow = slow_pipeline(api, stage_name="S{}")
    _give_pipeline(api, busy, slow)
    assert api.post(f"/api/tasks/{busy['id']}/run", json={}).status_code == 201
    wait_for_run(api, busy, "running")
    (running,) = _run_chain(api, starter, _start_of(busy["number"]), status="failed", name="B")
    assert running["outcome"] == "fail"
    assert "already being processed" in running["reason"]
    api.post(f"/api/tasks/{busy['id']}/run/stop").raise_for_status()


def test_start_processing_at_the_limit_is_queued_and_the_step_says_so(api: TestClient) -> None:
    plain, _ = _plain(api)
    target, starter, busy = make_task(api, "Target"), make_task(api, "Starter"), make_task(api, "B")
    _give_pipeline(api, target, plain)
    assert (
        api.post(
            f"/api/tasks/{busy['id']}/run",
            json={"pipeline_id": slow_pipeline(api, stage_name="S{}")["id"]},
        ).status_code
        == 201
    )
    wait_for_run(api, busy, "running")
    api.put("/api/settings/personal", json={"max_parallel_executions": 2}).raise_for_status()
    (step,) = _run_chain(api, starter, _start_of(target["number"]))
    assert step["outcome"] == "pass" and step["data"]["queued"] is True
    assert step["output"] == f"Queued the start of #{target['number']} Target"
    api.post(f"/api/tasks/{busy['id']}/run/stop").raise_for_status()
    wait_for_run(api, target, "done")  # the entry began by itself
    assert _comments(api, target) == ["plain"]


# ── Wake Parent ───────────────────────────────────────────────────────────────────────


def test_wake_parent_of_a_card_that_has_no_parent_passes_and_says_so(api: TestClient) -> None:
    loner = make_task(api, "Loner")
    (step,) = _run_chain(api, loner, WAKE)
    assert step["outcome"] == "pass"
    assert step["data"] == {"outcome": "no_parent", "parent": "", "counted": False}
    assert step["output"] == "This card has no parent: nobody was woken"
    assert step["reason"] is None, "no parent, so nothing to count the card for"


def test_wake_parent_of_a_parent_that_waits_for_nothing_passes_and_is_not_kept(
    api: TestClient,
) -> None:
    assert put_rules(api, "done", meaning("done")).status_code == 200
    parent = make_task(api, "Parent")
    child = card(api, "child", "backlog", parent_id=parent["id"])
    (_, wake) = _run_chain(api, child, DONE, WAKE)
    assert wake["outcome"] == "pass", "a wake that finds nothing to wake is no error of the child"
    assert wake["data"]["outcome"] == "not_waiting"
    assert wake["data"]["parent"] == str(parent["number"]) and wake["data"]["counted"] is True
    assert (
        wake["output"] == f"The parent #{parent['number']} waits for nothing: the wake was not kept"
    )
    assert wake["reason"] is None
    assert _row(api, parent) is None
    assert _entries(api, parent) == [{"outcome": "not_waiting", "from": child["number"]}]


def test_the_last_child_of_a_waiting_parent_wakes_it_from_its_own_pipeline(
    api: TestClient,
) -> None:
    """The way a user builds it: each child moves its card to a done lane, then wakes the parent; the parent goes on when the last one has."""
    parent, _, (one, two), first = _parked(api, done=0, open_=2)
    (_, early) = _run_chain(api, one, DONE, WAKE, name="First child")
    assert early["data"]["outcome"] == "still_waiting"
    assert early["output"] == (
        f"Woke the parent #{parent['number']}: not every child is done, it keeps waiting"
    )
    assert _comments(api, parent) == []
    (_, last) = _run_chain(api, two, DONE, WAKE, name="Last child")
    assert last["data"]["outcome"] == "continued" and last["data"]["counted"] is True
    assert last["output"] == f"Woke the parent #{parent['number']}: it goes on"
    _later(api, parent, first)
    assert _comments(api, parent) == [
        f"Then ran: 2 of 2 done; waited true; by {two['number']}; wakes 1; done 2 of 2"
    ]


def test_a_child_that_wakes_before_it_is_in_a_done_lane_is_told_so_in_a_note(
    api: TestClient,
) -> None:
    parent, _, (child, _other_child), _first = _parked(api, done=0, open_=2)
    (wake,) = _run_chain(api, child, WAKE, name="Too early")
    assert wake["outcome"] == "pass"
    assert wake["data"]["counted"] is False
    assert wake["reason"] is not None
    assert "does not lie in a done lane" in wake["reason"]
    assert "move it to a done lane first, then wake the parent" in wake["reason"]
    assert wake["data"]["outcome"] == "still_waiting"
    assert _entries(api, parent)[-1]["outcome"] == "still_waiting"


def test_a_wake_for_an_archived_parent_is_an_outcome_and_not_an_error_of_the_child(
    api: TestClient,
) -> None:
    parent, _, (child,), _first = _parked(api, done=0, open_=1)
    api.post(f"/api/tasks/{parent['id']}/archive").raise_for_status()
    (_, wake) = _run_chain(api, child, DONE, WAKE)
    assert wake["outcome"] == "pass"
    assert wake["data"]["outcome"] == "not_woken"
    assert wake["data"]["reason"] == "the card is archived"
    assert wake["output"] == f"The parent #{parent['number']} was not woken: the card is archived"


def test_a_wake_that_meets_a_failing_database_is_an_outcome_and_not_an_error_of_the_child(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The node relies on the wake never raising (ADR-182): whatever goes wrong inside it, the step of the child passes and says ``not_woken``; the wake is kept
    as well as it can be, so that the next pass delivers it."""
    parent, _, (child,), first = _parked(api, done=0, open_=1)

    async def broken(self: wakes.CardWakes, task_id: str) -> None:
        raise OperationalError("SELECT", {}, Exception("database is locked"))

    monkeypatch.setattr(wakes.CardWakes, "_row", broken)
    (_, wake) = _run_chain(api, child, DONE, WAKE)
    monkeypatch.undo()
    assert wake["outcome"] == "pass"
    assert wake["data"]["outcome"] == "not_woken"
    assert "OperationalError" in wake["data"]["reason"]
    assert wake["output"].startswith(f"The parent #{parent['number']} was not woken: ")
    row = _row(api, parent)
    assert row is not None and row["block"] and row["wake_count"] == 1, "kept for the pass"
    _in_app(api, api.app.state.wakes.sweep)  # type: ignore[attr-defined]
    _later(api, parent, first)


def test_a_card_that_cannot_be_read_before_it_wakes_its_parent_still_wakes_it_uncounted(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The read of the card of the run (does it lie in a done lane?) happens in the node before the wake service is asked; its failure is no error of the
    child either: the wake goes on and the step says that the card was not counted."""
    parent, _, (child,), first = _parked(api, done=0, open_=1)
    original = ArtifactService.get

    async def flaky(self: ArtifactService, ref: str) -> Any:
        if (
            sys._getframe(1).f_code.co_name == "wake_parent"
        ):  # the read of the node, not the reads of the others
            raise OperationalError("SELECT", {}, Exception("database is locked"))
        return await original(self, ref)

    monkeypatch.setattr(ArtifactService, "get", flaky)
    (_, wake) = _run_chain(api, child, DONE, WAKE)
    monkeypatch.undo()
    assert wake["outcome"] == "pass", "the step of the child passes"
    assert wake["data"]["counted"] is False
    assert wake["data"]["outcome"] == "continued", "the wake was made all the same"
    _later(api, parent, first)


def test_a_place_that_cannot_be_read_is_an_outcome_of_the_wake_and_no_error_of_the_child(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    parent, _, (child,), _first = _parked(api, done=0, open_=1)
    plain, place = _plain(api)
    named = {
        **WAKE,
        "place_pipeline": plain["name"],
        "place_stage": place["stage_id"],
        "place_action": place["action_id"],
    }

    async def broken(self: ArtifactService) -> Any:
        raise OperationalError("SELECT", {}, Exception("database is locked"))

    monkeypatch.setattr(ArtifactService, "pipelines", broken)
    (_, wake) = _run_chain(api, child, DONE, named)
    monkeypatch.undo()
    assert wake["outcome"] == "pass"
    assert wake["data"]["outcome"] == "not_woken"
    assert wake["data"]["reason"] == "the place of the wake could not be read"
    row = _row(api, parent)
    assert row is not None and row["block"], "nothing was started, the parent still waits"
    assert _comments(api, parent) == []


def test_a_wake_for_a_busy_parent_is_remembered_and_the_child_goes_on(api: TestClient) -> None:
    assert put_rules(api, "done", meaning("done")).status_code == 200
    parent = make_task(api, "Parent")
    child = card(api, "child", "backlog", parent_id=parent["id"])
    _give_pipeline(api, parent, slow_pipeline(api, seconds=3, stage_name="S{}"))
    assert api.post(f"/api/tasks/{parent['id']}/run", json={}).status_code == 201
    wait_for_run(api, parent, "running")
    (_, wake) = _run_chain(api, child, DONE, WAKE)
    assert wake["outcome"] == "pass" and wake["data"]["outcome"] == "remembered"
    assert _entries(api, parent)[0]["outcome"] == "remembered"
    wait_for_run(api, parent, "done")


def test_a_wake_with_a_named_place_starts_the_parent_there(api: TestClient) -> None:
    parent, _, (child,), first = _parked(api, done=0, open_=1)
    plain, place = _plain(api)
    named = {
        **WAKE,
        "place_pipeline": plain["name"],
        "place_stage": place["stage_id"],
        "place_action": place["action_id"],
    }
    (_, wake) = _run_chain(api, child, DONE, named)
    assert wake["data"]["outcome"] == "started"
    assert wake["output"] == f"Started the parent #{parent['number']} at the place named"
    _later(api, parent, first)
    assert _comments(api, parent) == ["plain"]
    assert _row(api, parent) is None, "a start ends the waiting"


def test_a_place_that_is_not_there_is_a_broken_setting_and_the_only_wake_error(
    api: TestClient,
) -> None:
    parent, _, (child,), _first = _parked(api, done=0, open_=1)
    (_, wake) = _run_chain(
        api, child, DONE, {**WAKE, "place_pipeline": "No such pipeline"}, status="failed"
    )
    assert wake["outcome"] == "fail" and wake["error_kind"] == "invalid_input"
    assert wake["reason"] is not None and "Unknown pipeline 'No such pipeline'" in wake["reason"]
    assert _entries(api, parent) == [], "nobody was woken"


def test_a_stage_or_an_action_of_the_parent_needs_what_is_above_it() -> None:
    assert (
        ops.problem({**WAKE, "place_stage": "Review"})
        == "A stage or an action of the parent needs its pipeline"
    )
    assert (
        ops.problem({**WAKE, "place_pipeline": "P", "place_action": "A"})
        == "An action of the parent needs its stage"
    )
    assert ops.problem({**WAKE, "place_pipeline": "P", "place_stage": "S"}) is None
    assert ops.problem(WAKE) is None


# ── a dry run ─────────────────────────────────────────────────────────────────────────


def test_a_dry_run_skips_start_and_wake_and_says_what_they_would_have_done(
    api: TestClient,
) -> None:
    parent, _, (child,), _first = _parked(api, done=0, open_=1)
    plain, _ = _plain(api)
    target = make_task(api, "Target")
    _give_pipeline(api, target, plain)
    steps = _run_chain(
        api,
        child,
        DONE,
        _start_of(target["number"]),
        WAKE,
        dry_run=True,
    )
    _, start, wake = steps
    for step in (start, wake):
        assert step["outcome"] == "pass" and step["data"]["dry_run"] is True
    assert start["data"]["would_have"] == (
        f"started the processing of artifact #{target['number']} (with the pipeline, stage and action it has)"
    )
    assert wake["data"]["would_have"].startswith("woke the parent of the artifact of this run")
    assert api.get(f"/api/tasks/{target['id']}/executions").json()["items"] == [], (
        "nothing was started"
    )
    assert _entries(api, parent) == [], "nobody was woken"
    assert api.get(f"/api/tasks/{child['id']}").json()["status"] != "done", "the lane was not set"
    assert _row(api, parent) is not None, "the parent still waits"


def test_a_dry_run_refuses_the_start_that_the_real_run_would_refuse(api: TestClient) -> None:
    task = make_task(api, "Starter")
    (step,) = _run_chain(
        api, task, {"operator": "Start", "object": "Processing"}, dry_run=True, status="failed"
    )
    assert step["outcome"] == "fail" and "works on another card" in step["reason"]
