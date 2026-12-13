"""``${card.*}`` is the card as it is when a node starts (ADR-064, update 2026-12-12): one body, one value, whatever the source.

A run used to read ``${card.body}`` from a copy taken when it started, while an Artifact node (*Get*) and the board tool of an agent read the card as it is.
In a loop that rewrote the run's own card (Gap Analysis, then Gap Resolver) the analyst of round 2 still saw the body of the start. The engine now reads the
card again before each node (``RunEngine._refresh_card``). Every test says why it can only pass when that read happens: the node under test would read the
value of the start otherwise. Nothing here calls a model or the network.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.engine import runner
from openartifact.engine.context import RunContext
from openartifact.engine.limits import RunLimits
from openartifact.engine.runner import _RunFailedError, _Walk
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    kind_of,
    link,
    node,
    post,
    wait_for_run,
)

START_BODY = "Round one: which database?"
SETTLED_BODY = "Settled: PostgreSQL, because of the reports"


def _flow(client: TestClient, *steps: tuple[str, str, dict[str, Any]]) -> dict[str, Any]:
    """A pipeline of one stage whose action runs ``Trigger -> step -> step ... -> Output``; a step is ``(kind, name, what the node is made with)``."""
    pipeline = build_pipeline(client, stages=1)
    definition = post(client, "/api/actions", name="Live card")
    trigger, output = kind_of(client, definition, "trigger"), kind_of(client, definition, "output")
    for edge in client.get(graph_url(definition)).json()["edges"]:
        client.delete(f"{graph_url(definition)}/edges/{edge['id']}")
    previous, port = trigger, "out"
    for kind, name, made_with in steps:
        item = node(client, definition, kind, name=name, **made_with)
        connect(client, definition, previous, port, item, "in")
        previous, port = item, "out" if kind == "timer" else "pass"
    connect(client, definition, previous, port, output, "pass")
    link(client, pipeline, pipeline["stages"][0][1], definition)
    return pipeline


def _show(name: str, what: str) -> tuple[str, str, dict[str, Any]]:
    """An Edit Fields node that writes ``what`` (a reference) as ``value``: its output is what the card was when the node started."""
    return ("set", name, {"config": {"fields": f"value = {what}"}})


def _write_body(name: str, text: str) -> tuple[str, str, dict[str, Any]]:
    change = {"change": "body", "value": text}
    return ("artifact", name, {"config": {"operation": "Update artifact", "changes": [change]}})


def _task(client: TestClient, body: str = START_BODY) -> dict[str, Any]:
    return post(client, "/api/tasks", title="Item", body=body, status="backlog")


def _start(client: TestClient, pipeline: dict[str, Any], task: dict[str, Any], **body: Any) -> None:
    response = client.post(
        f"/api/tasks/{task['id']}/run", json={"pipeline_id": pipeline["id"], **body}
    )
    assert response.status_code == 201, response.text


def _steps(run: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {step["node_name"]: step for step in run["node_results"]}


def _value(step: dict[str, Any]) -> str:
    """What an Edit Fields node of :func:`_show` saw."""
    return str(json.loads(step["output"])["value"])


def _define(client: TestClient, *names: str) -> None:
    fields = [{"name": name, "label": name.title(), "kind": "text"} for name in names]
    assert client.put("/api/artifact-fields", json={"fields": fields}).status_code == 200


def _stored(client: TestClient, task: dict[str, Any]) -> dict[str, Any]:
    card: dict[str, Any] = client.get(f"/api/tasks/{task['id']}").json()
    return card


# ── a node after a node of the run that wrote the card ───────────────


def test_a_node_after_an_artifact_node_that_wrote_the_body_reads_the_new_body(
    client: TestClient,
) -> None:
    """The failure of the loop: a copy of the start would show the second node the body of the first. The Artifact node that reads the body and the node
    that reads ``${card.body}`` must say the same thing."""
    pipeline = _flow(
        client,
        _show("Before", "${card.body}"),
        _write_body("Rewrite", SETTLED_BODY),
        _show("After", "${card.body}"),
        ("artifact", "Read", {"config": {"operator": "Get", "object": "Body"}}),
    )
    task = _task(client)
    _start(client, pipeline, task)
    run = wait_for_run(client, task, "done")
    steps = _steps(run)
    assert _value(steps["Before"]) == START_BODY
    assert steps["Rewrite"]["outcome"] == "pass"
    assert _value(steps["After"]) == SETTLED_BODY, "the copy of the start was read"
    assert _value(steps["After"]) == steps["Read"]["data"]["body"], "one body, one value"
    detail = client.get(f"/api/tasks/{task['id']}/executions/{run['execution_id']}").json()
    assert detail["context"]["card"]["body"] == SETTLED_BODY, (
        "what is stored is what the last node saw"
    )


def test_every_card_reference_of_a_node_is_the_card_of_its_start(client: TestClient) -> None:
    """The title and the text (derived from the number, the title and the body) follow the body as well: the whole ``card`` is read, not one key."""
    pipeline = _flow(
        client,
        _write_body("Rewrite", SETTLED_BODY),
        ("set", "After", {"config": {"fields": "text = ${card.text}\ntitle = ${card.title}"}}),
    )
    task = _task(client)
    _start(client, pipeline, task)
    after = _steps(wait_for_run(client, task, "done"))["After"]
    assert json.loads(after["output"]) == {
        "text": f"#{task['number']} Item\n\n{SETTLED_BODY}",
        "title": "Item",
    }


# ── a change from outside, between two nodes ─────────────────────────


def test_an_edit_of_the_card_by_a_person_between_two_nodes_is_seen_by_the_second(
    client: TestClient,
) -> None:
    """The edit lands while the run waits in the Timer, after the first node read the card and before the second starts."""
    pipeline = _flow(
        client,
        _show("Before", "${card.body}"),
        ("timer", "Wait", {"seconds": 3}),
        _show("After", "${card.body}"),
    )
    task = _task(client)
    _start(client, pipeline, task)
    wait_for_run(
        client,
        task,
        "running",
        where=lambda run: any(s["node_name"] == "Before" for s in run["node_results"]),
    )
    edited = client.patch(f"/api/tasks/{task['id']}", json={"body": "Edited by a person"})
    assert edited.status_code == 200, edited.text
    steps = _steps(wait_for_run(client, task, "done", timeout=20))
    assert _value(steps["Before"]) == START_BODY
    assert _value(steps["After"]) == "Edited by a person", "the copy of the start was read"


@pytest.mark.parametrize("name", ["repository", "bob"])
def test_a_custom_field_changed_by_the_run_is_read_by_the_next_node_whatever_its_name(
    client: TestClient, name: str
) -> None:
    """No field is kept from the start and none is told from the others by its name: the field a coding agent clones from (``repository``) is the same
    as any other (``bob``)."""
    _define(client, "repository", "bob")
    change = {"change": "field", "field": name, "value": "https://github.com/acme/second"}
    pipeline = _flow(
        client,
        _show("Before", "${card." + name + "}"),
        ("artifact", "Change", {"config": {"operation": "Update artifact", "changes": [change]}}),
        _show("After", "${card." + name + "}"),
    )
    task = _task(client)
    _start(client, pipeline, task)
    steps = _steps(wait_for_run(client, task, "done"))
    assert steps["Change"]["outcome"] == "pass", steps["Change"]
    assert _value(steps["Before"]) == ""
    assert _value(steps["After"]) == "https://github.com/acme/second"
    assert _stored(client, task)["fields"][name] == "https://github.com/acme/second"


def _walk_of(task: dict[str, Any], snapshot: dict[str, Any] | None = None) -> _Walk:
    return _Walk(task["id"], None, snapshot or {})


def test_the_values_a_start_recorded_for_the_needed_fields_are_not_read_by_a_node(
    client: TestClient,
) -> None:
    """``snapshot["needed_fields"]`` is a record of what the start checked, nothing more: the engine reads the field as the card has it now."""
    _define(client, "repository")
    task = _task(client)
    assert (
        client.patch(
            f"/api/tasks/{task['id']}",
            json={"fields": {"repository": "https://github.com/acme/now"}},
        ).status_code
        == 200
    )
    engine = client.app.state.engine  # type: ignore[attr-defined]
    context = RunContext({"card": {"repository": "https://github.com/acme/at-the-start"}})
    walk = _walk_of(task, {"needed_fields": {"repository": "https://github.com/acme/at-the-start"}})
    assert client.portal is not None
    client.portal.call(engine._refresh_card, walk, context)
    assert context.card["repository"] == "https://github.com/acme/now"


# ── a card that is gone, unreadable or too large ─────────────────────


def test_a_card_that_is_gone_leaves_the_last_copy_and_the_run_goes_on(client: TestClient) -> None:
    engine = client.app.state.engine  # type: ignore[attr-defined]
    context = RunContext({"card": {"title": "Last copy", "body": "what the run had"}})
    gone = _walk_of({"id": "no-such-card"})
    assert client.portal is not None
    client.portal.call(engine._refresh_card, gone, context)
    assert context.card == {"title": "Last copy", "body": "what the run had"}


def test_a_card_that_cannot_be_read_leaves_the_last_copy_and_does_not_fail_the_run(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise OSError("the database is busy")

    monkeypatch.setattr(runner, "card_of", broken)
    task = _task(client)
    engine = client.app.state.engine  # type: ignore[attr-defined]
    context = RunContext({"card": {"title": "Last copy"}})
    assert client.portal is not None
    client.portal.call(engine._refresh_card, _walk_of(task), context)
    assert context.card == {"title": "Last copy"}


#: A bound of a card lowered for the tests below: the real one (2 MiB) is more than a body can be, so only a body whose references multiply a long field
#: could pass it; a lower bound shows the same path with a body a request can carry.
SMALL_CARD_BOUND = 40 * 1024


def test_a_card_that_grew_past_the_bound_of_a_start_fails_the_run_plainly_and_is_never_cut(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first node wrote a body that no start would have taken. The next node does not start with it, cut or whole, and does not crash: the run fails with
    the message of the start, not with ``Internal error``."""
    monkeypatch.setattr(RunLimits, "card_bytes", property(lambda self: SMALL_CARD_BOUND))
    big = "x" * (SMALL_CARD_BOUND + 5000)
    pipeline = _flow(client, _write_body("Grow", big), _show("After", "${card.body}"))
    task = _task(client)
    _start(client, pipeline, task)
    run = wait_for_run(client, task, "failed")
    steps = _steps(run)
    assert steps["Grow"]["outcome"] == "pass" and "After" not in steps
    assert "The artifact is too large to run" in run["note"], run["note"]
    assert "Internal error" not in run["note"]
    assert _stored(client, task)["body"] == big, "the card itself is what the node wrote"


def test_a_guards_own_action_keeps_its_copy_when_the_card_grew_past_the_bound(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(RunLimits, "card_bytes", property(lambda self: SMALL_CARD_BOUND))
    task = post(client, "/api/tasks", title="Big", body="x" * (SMALL_CARD_BOUND + 5000))
    engine = client.app.state.engine  # type: ignore[attr-defined]
    context = RunContext({"card": {"title": "Small"}})
    assert client.portal is not None
    client.portal.call(lambda: engine._refresh_card(_walk_of(task), context, strict=False))
    assert context.card == {"title": "Small"}
    with pytest.raises(_RunFailedError, match="too large to run"):
        client.portal.call(lambda: engine._refresh_card(_walk_of(task), context))


# ── a dry run ────────────────────────────────────────────────────────


def test_a_dry_run_reads_the_store_and_its_skipped_write_leaves_the_card_as_it_was(
    client: TestClient,
) -> None:
    """A dry run writes no card, so the node after the skipped write sees what the store has: the body of the start, the same a *Get* reads in that dry run."""
    pipeline = _flow(
        client,
        _write_body("Rewrite", SETTLED_BODY),
        _show("After", "${card.body}"),
        ("artifact", "Read", {"config": {"operator": "Get", "object": "Body"}}),
    )
    task = _task(client)
    _start(client, pipeline, task, dry_run=True)
    steps = _steps(wait_for_run(client, task, "done"))
    assert _value(steps["After"]) == START_BODY == steps["Read"]["data"]["body"]
    assert _stored(client, task)["body"] == START_BODY


# ── a run that goes on after a question ──────────────────────────────


def test_the_run_that_goes_on_after_an_answer_reads_the_card_as_it_is_then(
    client: TestClient,
) -> None:
    """The answer starts a new run (ADR-150) of a card a person edited meanwhile: the node after the question sees that edit, not the body of the run that asked.
    A start has always read the card; this keeps it so (nothing carried over from the run that asked brings its card back)."""
    pipeline = _flow(
        client,
        ("artifact", "Ask", {"config": {"operation": "Ask the user", "text": "Which way?"}}),
        _show("After", "${card.body}"),
    )
    task = _task(client)
    _start(client, pipeline, task)
    first = wait_for_run(client, task, "done")
    (question,) = [
        c for c in client.get(f"/api/tasks/{task['id']}/comments").json() if c["kind"] == "question"
    ]
    assert (
        client.patch(
            f"/api/tasks/{task['id']}", json={"body": "Edited while it waited"}
        ).status_code
        == 200
    )
    answered = client.post(
        f"/api/tasks/{task['id']}/questions/{question['id']}/answer", json={"text": "The left one"}
    )
    assert answered.status_code in (200, 201), answered.text
    second = wait_for_run(
        client,
        task,
        "done",
        where=lambda run: (
            run["execution_id"] != first["execution_id"] and bool(run["node_results"])
        ),
        timeout=30,
    )
    assert _value(_steps(second)["After"]) == "Edited while it waited"
