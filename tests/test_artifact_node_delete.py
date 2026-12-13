"""The Artifact node's second shape, the operators Archive and Delete (ADR-157), for a card: the card of the run (done when the run ends) or another card by
its number (done at once). Delete needs its own switch and is refused, in plain words, for a card a run works on, a card whose start waits in the queue, an
archived card and a card that is not there. Both go through the service that a delete or an archive by hand goes through.

Most tests run the node in a real run on a real database. The ones about what the node asks of its gateway use the node's function with a gateway of their
own, because no run can be made to do that on purpose."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.comments.schemas import Author
from openartifact.config import Settings
from openartifact.engine.artifact_runner import DELETED, run_artifact
from openartifact.engine.context import ContextError, NodeIndex, RunContext, RunView
from openartifact.exceptions import ArtifactError
from openartifact.graph import artifact_operations
from openartifact.graph.effects import WRITE, effect_of, writes
from tests.helpers import (
    connect,
    graph_url,
    kind_of,
    make_task,
    node,
    post,
    slow_pipeline,
    wait_for_run,
    wait_until,
)
from tests.test_artifact_node_get import _get
from tests.test_artifact_node_writes import _steps_at_the_end
from tests.test_execution_nodes import _definition, _start, _use
from tests.test_integration import HEADERS, TOKEN
from tests.test_list_nodes import _check, _empty

OFF = "Deleting is off: switch on Allow deleting to delete a card"


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


def _card(client: TestClient, task: dict[str, Any]) -> dict[str, Any]:
    card: dict[str, Any] = client.get(f"/api/tasks/{task['id']}").json()
    return card


def _gone(client: TestClient, task: dict[str, Any]) -> bool:
    return bool(client.get(f"/api/tasks/{task['id']}").status_code == 404)


def _other(**config: Any) -> dict[str, Any]:
    return {"which_card": "Another artifact", **config}


def _delete_own_card(client: TestClient, task: dict[str, Any], **config: Any) -> dict[str, Any]:
    """Run one Delete node with the switch on, on the run's own card: the card goes right after the run, so the step is read from the event that ends it."""
    from tests.helpers import build_pipeline

    pipeline = build_pipeline(client, stages=1)
    settings = {"operator": "Delete", "object": "Card", "allow_deleting": True, **config}
    _use(client, pipeline, _definition(client, "artifact", **settings))
    (step,) = _steps_at_the_end(client, task, "done", lambda: _start(client, pipeline, task))
    return step


# ── Archive ──────────────────────────────────────────────────────────


def test_the_card_of_the_run_is_archived_when_the_run_ends(client: TestClient) -> None:
    task = make_task(client)
    step = _get(client, task, operator="Archive", object="Card")
    assert step["outcome"] == "pass", step
    assert step["output"] == (
        f"Archived #{task['number']} Item (The artifact is archived when the run ends)"
    ), "the service says that the card of the run waits for the end"
    assert step["data"]["number"] == task["number"] and step["data"]["title"] == "Item"
    wait_until(lambda: _card(client, task)["archived_at"], lambda at: at is not None)


def test_another_card_is_archived_at_once_and_the_card_of_the_run_stays(
    client: TestClient,
) -> None:
    task, other = make_task(client), make_task(client, "Other")
    step = _get(
        client, task, operator="Archive", object="Card", **_other(card_number=f"#{other['number']}")
    )
    assert step["outcome"] == "pass", step
    assert step["output"] == f"Archived #{other['number']} Other"
    assert step["data"]["number"] == other["number"]
    assert _card(client, other)["archived_at"] is not None
    assert _card(client, task)["archived_at"] is None


def test_the_number_of_the_other_card_may_be_the_one_a_node_before_made(client: TestClient) -> None:
    from tests.helpers import build_pipeline, link

    definition = post(client, "/api/actions", name="Make and archive")
    trigger, output = kind_of(client, definition, "trigger"), kind_of(client, definition, "output")
    for edge in client.get(graph_url(definition)).json()["edges"]:
        client.delete(f"{graph_url(definition)}/edges/{edge['id']}")
    made = node(
        client,
        definition,
        "artifact",
        name="Make",
        config={
            "operator": "Create",
            "object": "Card",
            "new_card": [{"change": "title", "value": "Short lived"}],
        },
    )
    away = node(
        client,
        definition,
        "artifact",
        name="Away",
        config={
            "operator": "Archive",
            "object": "Card",
            **_other(card_number="${node.Make.data.number}"),
        },
    )
    connect(client, definition, trigger, "out", made, "in")
    connect(client, definition, made, "pass", away, "in")
    connect(client, definition, away, "pass", output, "pass")
    pipeline = build_pipeline(client, stages=1)
    link(client, pipeline, pipeline["stages"][0][1], definition)
    task = make_task(client)
    _start(client, pipeline, task)
    run = wait_for_run(client, task, "done")
    steps = {r["node_name"]: r for r in run["node_results"] if r["kind"] == "artifact"}
    assert steps["Away"]["outcome"] == "pass", steps["Away"]
    number = steps["Make"]["data"]["number"]
    assert client.get(f"/api/tasks/{number}").json()["archived_at"] is not None
    assert _card(client, task)["archived_at"] is None


def test_a_card_that_is_archived_already_or_not_there_or_busy_is_refused_in_words(
    client: TestClient,
) -> None:
    task = make_task(client)
    old = make_task(client, "Old")
    assert client.post(f"/api/tasks/{old['id']}/archive").status_code == 200
    again = _get(
        client,
        task,
        "failed",
        operator="Archive",
        object="Card",
        **_other(card_number=str(old["number"])),
    )
    assert again["outcome"] == "fail" and again["error_kind"] == "refused"
    assert "archived" in again["reason"].lower()
    missing = _get(
        client, task, "failed", operator="Archive", object="Card", **_other(card_number="99999")
    )
    assert missing["error_kind"] == "not_found" and missing["reason"] == "There is no card #99999"
    busy = make_task(client, "Busy")
    _start(client, slow_pipeline(client), busy)
    wait_for_run(client, busy, "running")
    refused = _get(
        client,
        task,
        "failed",
        operator="Archive",
        object="Card",
        **_other(card_number=str(busy["number"])),
    )
    assert refused["error_kind"] == "refused" and "being processed" in refused["reason"]
    assert _card(client, busy)["archived_at"] is None
    client.post(f"/api/tasks/{busy['id']}/run/stop")


# ── Delete: the switch and the card of the run ───────────────────────


def test_delete_is_off_until_the_switch_is_on_and_then_nothing_is_deleted(
    client: TestClient,
) -> None:
    task, other = make_task(client), make_task(client, "Other")
    own = _get(client, task, "failed", operator="Delete", object="Card")
    assert (own["outcome"], own["error_kind"], own["reason"]) == ("fail", "permission_denied", OFF)
    off = _get(
        client,
        task,
        "failed",
        operator="Delete",
        object="Card",
        allow_deleting=False,
        **_other(card_number=str(other["number"])),
    )
    assert (off["error_kind"], off["reason"]) == ("permission_denied", OFF)
    assert _card(client, task)["id"] == task["id"] and _card(client, other)["id"] == other["id"]


def test_the_first_shapes_switch_does_not_turn_the_second_shape_on(client: TestClient) -> None:
    task = make_task(client)
    step = _get(client, task, "failed", operator="Delete", object="Card", allow_delete=True)
    assert step["reason"] == OFF and not _gone(client, task)


def test_the_card_of_the_run_is_deleted_when_the_run_ends(client: TestClient) -> None:
    task = make_task(client, "Short lived")
    step = _delete_own_card(client, task)
    assert step["outcome"] == "pass", step
    assert step["output"] == f"Deleted when the run ends: #{task['number']} Short lived"
    assert step["data"] == {"number": task["number"], "title": "Short lived"}
    wait_until(lambda: client.get(f"/api/tasks/{task['id']}").status_code, lambda s: s == 404)


def test_a_node_after_the_delete_of_the_own_card_is_refused_as_it_always_was(
    client: TestClient,
) -> None:
    from tests.script_support import chain

    pipeline, _definition_made, _made = chain(
        client,
        [
            ("artifact", {"operator": "Delete", "object": "Card", "allow_deleting": True}),
            ("artifact", {"operator": "Update", "object": "Title", "value": "x"}),
        ],
    )
    task = make_task(client)
    steps = _steps_at_the_end(client, task, "failed", lambda: _start(client, pipeline, task))
    assert [s["outcome"] for s in steps] == ["pass", "fail"]
    assert steps[1]["reason"] == DELETED and steps[1]["error_kind"] == "not_found"
    wait_until(lambda: client.get(f"/api/tasks/{task['id']}").status_code, lambda s: s == 404)


# ── Delete: another card ─────────────────────────────────────────────


def test_another_card_is_deleted_at_once_its_children_lose_their_parent_and_the_event_is_sent(
    client: TestClient,
) -> None:
    import asyncio

    task = make_task(client)
    other = make_task(client, "Doomed")
    kid = post(client, "/api/tasks", title="Kid", status="backlog", parent_id=other["id"])
    bus = client.app.state.event_bus  # type: ignore[attr-defined]
    queue = bus.subscribe()

    async def deleted_events() -> list[str]:
        seen: list[str] = []
        try:
            async with asyncio.timeout(0.5):
                while True:
                    event = await queue.get()
                    if event is not None:
                        seen.append(f"{event.type}:{event.data.get('id', '')}")
        except TimeoutError:
            return seen

    try:
        step = _get(
            client,
            task,
            operator="Delete",
            object="Card",
            allow_deleting=True,
            **_other(card_number=f"#{other['number']}"),
        )
        assert client.portal is not None
        events = client.portal.call(deleted_events)
    finally:
        bus.unsubscribe(queue)
    assert step["outcome"] == "pass", step
    assert step["output"] == f"Deleted #{other['number']} Doomed"
    assert step["data"] == {"number": other["number"], "title": "Doomed"}
    assert "is gone" in step["reason"], "the step says the card cannot be read any more"
    assert _gone(client, other) and not _gone(client, task)
    assert _card(client, kid)["parent_id"] is None, "a child becomes parentless"
    assert f"task.deleted:{other['id']}" in events, "the service the delete by hand uses was used"
    assert "board.resync:" in events, "the children are told to be parentless"


def test_the_number_of_the_card_to_delete_may_be_the_one_a_node_before_made(
    client: TestClient,
) -> None:
    from tests.helpers import build_pipeline, link

    definition = post(client, "/api/actions", name="Make and delete")
    trigger, output = kind_of(client, definition, "trigger"), kind_of(client, definition, "output")
    for edge in client.get(graph_url(definition)).json()["edges"]:
        client.delete(f"{graph_url(definition)}/edges/{edge['id']}")
    made = node(
        client,
        definition,
        "artifact",
        name="Make",
        config={
            "operator": "Create",
            "object": "Card",
            "new_card": [{"change": "title", "value": "Short lived"}],
        },
    )
    away = node(
        client,
        definition,
        "artifact",
        name="Away",
        config={
            "operator": "Delete",
            "object": "Card",
            "allow_deleting": True,
            **_other(card_number="${node.Make.data.number}"),
        },
    )
    connect(client, definition, trigger, "out", made, "in")
    connect(client, definition, made, "pass", away, "in")
    connect(client, definition, away, "pass", output, "pass")
    pipeline = build_pipeline(client, stages=1)
    link(client, pipeline, pipeline["stages"][0][1], definition)
    task = make_task(client)
    _start(client, pipeline, task)
    run = wait_for_run(client, task, "done")
    steps = {r["node_name"]: r for r in run["node_results"] if r["kind"] == "artifact"}
    assert steps["Away"]["outcome"] == "pass", steps["Away"]
    number = steps["Make"]["data"]["number"]
    assert steps["Away"]["data"]["number"] == number
    assert client.get(f"/api/tasks/{number}").status_code == 404
    assert not _gone(client, task)


def test_a_card_a_run_works_on_is_not_deleted(client: TestClient) -> None:
    task, busy = make_task(client), make_task(client, "Busy")
    _start(client, slow_pipeline(client), busy)
    wait_for_run(client, busy, "running")
    step = _get(
        client,
        task,
        "failed",
        operator="Delete",
        object="Card",
        allow_deleting=True,
        **_other(card_number=str(busy["number"])),
    )
    assert step["outcome"] == "fail" and step["error_kind"] == "refused"
    assert step["reason"] == f"Card #{busy['number']} is not deleted: a run is working on it"
    assert not _gone(client, busy)
    client.post(f"/api/tasks/{busy['id']}/run/stop")


def test_an_archived_card_is_not_deleted_as_the_service_does_not_delete_it_by_hand(
    client: TestClient,
) -> None:
    task, old = make_task(client), make_task(client, "Old")
    assert client.post(f"/api/tasks/{old['id']}/archive").status_code == 200
    by_hand = client.delete(f"/api/tasks/{old['id']}")
    assert by_hand.status_code == 409, "by hand an archived card is refused as well"
    step = _get(
        client,
        task,
        "failed",
        operator="Delete",
        object="Card",
        allow_deleting=True,
        **_other(card_number=str(old["number"])),
    )
    assert step["outcome"] == "fail" and step["error_kind"] == "refused"
    assert step["reason"] == (
        f"Card #{old['number']} is not deleted: it is archived, and an archived card can only be read"
    )
    assert not _gone(client, old)


def test_a_card_that_is_not_there_is_said_so_and_a_card_that_is_not_a_number_is_refused(
    client: TestClient,
) -> None:
    task = make_task(client)
    config = {"operator": "Delete", "object": "Card", "allow_deleting": True}
    missing = _get(client, task, "failed", **config, **_other(card_number="99999"))
    assert missing["error_kind"] == "not_found" and missing["reason"] == "There is no card #99999"
    word = _get(client, task, "failed", **config, **_other(card_number="${card.title}"))
    assert word["error_kind"] == "invalid_input"
    assert word["reason"] == "'Item' is not the number of a card"
    assert not _gone(client, task)


# ── Delete: a start that waits in the queue ──────────────────────────


def _limit(client: TestClient, value: Any) -> None:
    assert (
        client.put("/api/settings/personal", json={"max_parallel_executions": value}).status_code
        == 200
    )


def _queue(client: TestClient, task: dict[str, Any], pipeline: dict[str, Any]) -> None:
    """Start ``task``, which has to wait (the limit is reached): the answer is 202 and its execution is queued."""
    started = client.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"]})
    assert started.status_code == 202, started.text
    wait_until(
        lambda: client.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]["status"],
        lambda status: status == "queued",
    )


def test_the_service_refuses_a_delete_by_a_run_while_a_start_of_the_card_waits_and_by_hand_it_does_not(
    api: TestClient,
) -> None:
    pipeline = slow_pipeline(api)
    first, second = make_task(api), make_task(api, "Waits")
    _limit(api, 1)
    _start(api, pipeline, first)
    _queue(api, second, pipeline)
    service = api.app.state.artifacts  # type: ignore[attr-defined]
    assert api.portal is not None
    with pytest.raises(ArtifactError, match="waiting in the queue") as refused:
        api.portal.call(lambda: service.delete(second["id"], run="another-execution"))
    assert refused.value.status == 409
    assert not _gone(api, second)
    queued = api.get(f"/api/tasks/{second['id']}/executions").json()["items"][0]
    assert queued["status"] == "queued", "the start still waits"
    assert api.delete(f"/api/tasks/{second['id']}").status_code == 204, (
        "by hand the card goes with its queue entry, as before"
    )
    api.post(f"/api/tasks/{first['id']}/run/stop")


def test_the_node_says_in_words_that_a_start_of_the_card_waits(api: TestClient) -> None:
    from tests.helpers import build_pipeline, link

    definition = post(api, "/api/actions", name="Wait and delete")
    trigger, output = kind_of(api, definition, "trigger"), kind_of(api, definition, "output")
    for edge in api.get(graph_url(definition)).json()["edges"]:
        api.delete(f"{graph_url(definition)}/edges/{edge['id']}")
    runner, waiting = make_task(api, "Runner"), make_task(api, "Waits")
    timer = node(api, definition, "timer", seconds=2)
    away = node(
        api,
        definition,
        "artifact",
        name="Away",
        config={
            "operator": "Delete",
            "object": "Card",
            "allow_deleting": True,
            **_other(card_number=str(waiting["number"])),
        },
    )
    connect(api, definition, trigger, "out", timer, "in")
    connect(api, definition, timer, "out", away, "in")
    connect(api, definition, away, "pass", output, "pass")
    node_pipeline = build_pipeline(api, stages=1)
    link(api, node_pipeline, node_pipeline["stages"][0][1], definition)
    _limit(api, 1)
    _start(api, node_pipeline, runner)  # takes the one place
    wait_for_run(api, runner, "running")
    _queue(api, waiting, slow_pipeline(api))  # waits behind it
    run = wait_for_run(api, runner, "failed", timeout=20)
    (step,) = [r for r in run["node_results"] if r["kind"] == "artifact"]
    assert step["outcome"] == "fail" and step["error_kind"] == "refused"
    assert step["reason"] == (
        f"Card #{waiting['number']} is not deleted: a start of it is waiting in the queue; stop that start first"
    )
    assert not _gone(api, waiting)
    api.post(f"/api/tasks/{waiting['id']}/run/stop")


# ── what the node asks of its gateway ────────────────────────────────


class _Cards:
    """A gateway that remembers what it was asked and answers a card; ``archived``/``refuse`` say what the service would have said."""

    def __init__(self, deleted: bool = False, refuse: ArtifactError | None = None) -> None:
        self.deleted = deleted
        self.refuse = refuse
        self.archives: list[tuple[str, Any, str | None]] = []
        self.deletes: list[tuple[str, Any, str]] = []

    async def archive(self, ref: str, author: Any, run: str | None) -> dict[str, Any]:
        self.archives.append((ref, author, run))
        return {"number": 7, "title": "T", "url": "/?artifact=7", "lane": "Backlog"}

    async def delete(self, ref: str, author: Any, run: str) -> dict[str, Any]:
        self.deletes.append((ref, author, run))
        if self.refuse:
            raise self.refuse
        return {"number": 7, "title": "T", "url": "/?artifact=7", "lane": "Backlog"}

    def is_deleted(self, task_id: str) -> bool:
        return self.deleted


async def _run(
    config: dict[str, Any],
    artifacts: Any,
    context: RunContext | None = None,
    run: str | None = "exec-1",
) -> Any:
    from tests.test_artifact_node_create import _Written

    return await run_artifact(
        config,
        node_name="Tidy",
        node_id="n1",
        view=RunView(context or RunContext(), NodeIndex(), "task-1", run, keeps_files=True),
        gateway=_Written(),  # type: ignore[arg-type]
        author_factory=Author,
        artifacts=artifacts,
    )


async def test_archive_hands_the_card_and_the_run_over_so_the_own_card_waits_for_the_end() -> None:
    cards = _Cards()
    await _run({"operator": "Archive", "object": "Card"}, cards)
    await _run(
        {"operator": "Archive", "object": "Card", **_other(card_number=" #42 ")},
        cards,
    )
    assert [(ref, run) for ref, _author, run in cards.archives] == [
        ("task-1", "exec-1"),
        ("42", "exec-1"),
    ]
    assert (cards.archives[0][1].kind, cards.archives[0][1].name) == ("run", "Tidy")


async def test_delete_hands_the_card_and_the_run_over_and_a_value_may_be_a_reference() -> None:
    cards = _Cards()
    context = RunContext()
    context.set_vars({"victim": "9"})
    switched_on = {"operator": "Delete", "object": "Card", "allow_deleting": True}
    own = await _run(switched_on, cards)
    other = await _run({**switched_on, **_other(card_number="${var.victim}")}, cards, context)
    assert own.outcome == other.outcome == "pass"
    assert [(ref, run) for ref, _author, run in cards.deletes] == [
        ("task-1", "exec-1"),
        ("9", "exec-1"),
    ]
    assert own.output == "Deleted when the run ends: #7 T" and other.output == "Deleted #7 T"


async def test_delete_without_its_switch_does_not_ask_the_gateway_at_all() -> None:
    cards = _Cards()
    for config in (
        {"operator": "Delete", "object": "Card"},
        {"operator": "Delete", "object": "Card", "allow_deleting": False},
        {"operator": "Delete", "object": "Card", **_other(card_number="5")},
    ):
        result = await _run(config, cards)
        assert (result.outcome, result.error_kind, result.reason) == (
            "fail",
            "permission_denied",
            OFF,
        )
    assert cards.deletes == []


async def test_a_card_that_goes_when_the_run_ends_is_not_archived_or_deleted_again_but_another_is() -> (
    None
):
    cards = _Cards(deleted=True)
    on = {"operator": "Delete", "object": "Card", "allow_deleting": True}
    for config in ({"operator": "Archive", "object": "Card"}, on):
        result = await _run(config, cards)
        assert (result.outcome, result.reason, result.error_kind) == ("fail", DELETED, "not_found")
    assert cards.archives == [] and cards.deletes == []
    other = await _run({**on, **_other(card_number="5")}, cards)
    assert other.outcome == "pass" and len(cards.deletes) == 1


async def test_a_refusal_of_the_service_that_the_node_has_no_better_words_for_is_passed_on() -> (
    None
):
    cards = _Cards(refuse=ArtifactError(409, "The artifact is deleted: it goes when the run ends"))
    result = await _run(
        {"operator": "Delete", "object": "Card", "allow_deleting": True, **_other(card_number="5")},
        cards,
    )
    assert (result.outcome, result.error_kind) == ("fail", "refused")
    assert result.reason == "The artifact is deleted: it goes when the run ends"


# ── the dry run ──────────────────────────────────────────────────────


def test_a_dry_run_archives_and_deletes_nothing_and_says_what_it_would_have_done(
    api: TestClient,
) -> None:
    from tests.script_support import chain
    from tests.test_dry_run import _dry

    task, other = make_task(api), make_task(api, "Other")
    number = str(other["number"])
    pipeline, _definition_made, _made = chain(
        api,
        [
            ("artifact", {"operator": "Archive", "object": "Card"}),
            ("artifact", {"operator": "Archive", "object": "Card", **_other(card_number=number)}),
            ("artifact", {"operator": "Delete", "object": "Card", "allow_deleting": True}),
            (
                "artifact",
                {
                    "operator": "Delete",
                    "object": "Card",
                    "allow_deleting": True,
                    **_other(card_number=number),
                },
            ),
        ],
    )
    _dry(api, pipeline, task)
    run = wait_for_run(api, task, "done")
    steps = [r for r in run["node_results"] if r["kind"] == "artifact"]
    assert len(steps) == 4 and all(s["data"]["dry_run"] is True for s in steps)
    assert [s["data"]["would_have"] for s in steps] == [
        "archived the artifact of this run",
        f"archived artifact #{number}",
        "deleted the artifact of this run when the run ends",
        f"deleted artifact #{number} at once",
    ]
    assert _card(api, task)["archived_at"] is None and _card(api, other)["archived_at"] is None
    assert not _gone(api, task) and not _gone(api, other)


def test_a_dry_run_of_a_delete_that_is_off_or_has_no_number_fails_as_the_run_would() -> None:
    from openartifact.engine import dry_run

    def said(config: dict[str, Any]) -> str:
        return dry_run.would_have(
            {"kind": "artifact", "name": "N", "config": config},
            RunView(RunContext(), NodeIndex(), "task-1", "exec-1"),
        )

    with pytest.raises(ContextError, match=OFF):
        said({"operator": "Delete", "object": "Card"})
    with pytest.raises(ContextError, match="Name the other card by its number"):
        said({"operator": "Delete", "object": "Card", "allow_deleting": True, **_other()})
    with pytest.raises(ContextError, match="Nobody"):
        said(
            {
                "operator": "Archive",
                "object": "Card",
                **_other(card_number="${node.Nobody.data.number}"),
            }
        )


# ── what is offered, what the check says, what the effect is ─────────


def test_archive_and_delete_are_offered_for_a_card_and_work_on_a_card_of_the_runs_choice() -> None:
    assert artifact_operations.OFFERED["Archive"] == ("Card",)
    assert artifact_operations.OFFERED["Delete"] == ("Card",)
    assert list(artifact_operations.OFFERED) == [
        "Get",
        "Create",
        "Update",
        "Remove",
        "Archive",
        "Delete",
        "Start",
        "Wake",
    ]
    assert {"Archive", "Delete"} <= set(artifact_operations.CARD_CHOICE)


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({"operator": "Archive", "object": "Card"}, None),
        ({"operator": "Delete", "object": "Card"}, None),
        ({"operator": "Delete", "object": "Card", "allow_deleting": True}, None),
        (
            {"operator": "Delete", "object": "Body"},
            "Delete is not offered for 'Body': use Card",
        ),
        (
            {"operator": "Archive", "object": "Label"},
            "Archive is not offered for 'Label': use Card",
        ),
        (
            {"operator": "Delete", "object": "Card", "which_card": "Another artifact"},
            "Name the other card by its number",
        ),
        (
            {
                "operator": "Archive",
                "object": "Card",
                "which_card": "Another artifact",
                "card_number": "x",
            },
            "'x' is not the number of a card",
        ),
        (
            {
                "operator": "Delete",
                "object": "Card",
                "which_card": "Another artifact",
                "card_number": "${node.A.data.number}",
            },
            None,
        ),
    ],
)
def test_what_the_settings_alone_say_is_wrong_is_said_before_the_run(
    config: dict[str, Any], message: str | None
) -> None:
    found = artifact_operations.problem(config)
    if message is None:
        assert found is None
    else:
        assert found is not None and found.startswith(message), found


def test_the_check_before_publication_does_not_count_a_delete_that_is_off_as_wrong(
    client: TestClient,
) -> None:
    action, trigger, output = _empty(client, "Tidier")
    away = node(
        client,
        action,
        "artifact",
        name="Away",
        config={"operator": "Delete", "object": "Card", "which_card": "Another artifact"},
    )
    connect(client, action, trigger, "out", away, "in")
    connect(client, action, away, "pass", output, "pass")
    assert [(f["level"], f["code"], f["message"]) for f in _check(client, action)] == [
        ("error", "artifact_invalid", "Name the other card by its number")
    ]
    client.patch(
        f"{graph_url(action)}/nodes/{away['id']}", json={"config": {"card_number": "12"}}
    ).raise_for_status()
    assert _check(client, action) == [], "off is not an error before the run: the run says it"


def test_archive_and_delete_are_writes_the_dry_run_skips() -> None:
    for operator in ("Archive", "Delete"):
        config = {"operator": operator, "object": "Card"}
        assert effect_of("artifact", config) == WRITE, operator
        assert writes("artifact", config), operator


def test_the_switch_of_the_second_shape_is_its_own_and_shown_for_delete_only() -> None:
    from openartifact.graph.node_types import NODE_TYPES
    from openartifact.models import NodeKind

    described = {s["key"]: s for s in NODE_TYPES[NodeKind.ARTIFACT].describe()["settings"]}
    switch = described["allow_deleting"]
    assert (switch["type"], switch["default"], switch["label"]) == (
        "switch",
        False,
        "Allow deleting",
    )
    when = switch["shown_when"]
    assert (when["setting"], when["values"]) == ("operator", ["Delete"])
    assert {"setting": "operation", "values": [None]} in when["and"]
    for key in ("which_card", "card_number"):
        shown = described[key]["shown_when"]
        operators = next(c for c in [shown, *shown.get("and", [])] if c["setting"] == "operator")
        assert {"Archive", "Delete"} <= set(operators["values"]), key
    # the first shape keeps its own switch, which no node of the second shape reads
    assert described["allow_delete"]["shown_when"]["values"] == ["Delete artifact"]


# ── the action a guard runs ──────────────────────────────────────────


def _guard_with(
    api: TestClient, name: str, config: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """A pipeline whose stage a guard watches, and the guard's own action: the node given, then a script that fails, so the run stops."""
    from tests.test_guards import _guard_on, _looping_pipeline

    definition = post(api, "/api/actions", name=name, purpose="guard")
    trigger, out = kind_of(api, definition, "trigger"), kind_of(api, definition, "output")
    for edge in api.get(graph_url(definition)).json()["edges"]:
        api.delete(f"{graph_url(definition)}/edges/{edge['id']}")
    api.patch(f"{graph_url(definition)}/nodes/{out['id']}", json={"fail_enabled": True})
    tidy = node(api, definition, "artifact", name="Tidy", config=config)
    check = node(api, definition, "code", name="Check", config={"language": "sh", "code": "exit 1"})
    connect(api, definition, trigger, "out", tidy, "in")
    connect(api, definition, tidy, "pass", check, "in")
    connect(api, definition, check, "pass", out, "pass")
    connect(api, definition, check, "fail", out, "fail")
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
    return pipeline, definition


def test_the_own_action_of_a_guard_archives_another_card_as_the_other_write_operators_do(
    api: TestClient,
) -> None:
    other = make_task(api, "Other")
    pipeline, _definition_made = _guard_with(
        api,
        "Archiving judge",
        {"operator": "Archive", "object": "Card", **_other(card_number=str(other["number"]))},
    )
    task = make_task(api)
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(api, task, "stopped", timeout=20)
    assert _card(api, other)["archived_at"] is not None
    assert _card(api, task)["archived_at"] is None


def test_the_own_action_of_a_guard_deletes_another_card_and_only_with_the_switch(
    api: TestClient,
) -> None:
    kept, doomed = make_task(api, "Kept"), make_task(api, "Doomed")
    off_pipeline, _off = _guard_with(
        api,
        "Careful judge",
        {"operator": "Delete", "object": "Card", **_other(card_number=str(kept["number"]))},
    )
    task = make_task(api)
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=off_pipeline["id"])
    wait_for_run(api, task, "stopped", timeout=20)
    assert not _gone(api, kept), (
        "the switch is off: nothing is deleted in the action of a guard either"
    )
    on_pipeline, _on = _guard_with(
        api,
        "Deleting judge",
        {
            "operator": "Delete",
            "object": "Card",
            "allow_deleting": True,
            **_other(card_number=str(doomed["number"])),
        },
    )
    second = make_task(api)
    post(api, f"/api/tasks/{second['id']}/run", pipeline_id=on_pipeline["id"])
    wait_for_run(api, second, "stopped", timeout=20)
    assert _gone(api, doomed) and not _gone(api, kept)
    assert not _gone(api, second)


def test_the_own_action_of_a_guard_deletes_the_card_of_the_run_when_the_run_ends(
    api: TestClient,
) -> None:
    pipeline, _definition_made = _guard_with(
        api,
        "Self-deleting judge",
        {"operator": "Delete", "object": "Card", "allow_deleting": True},
    )
    task = make_task(api)
    post(api, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_until(
        lambda: api.get(f"/api/tasks/{task['id']}").status_code, lambda s: s == 404, timeout=20
    )
