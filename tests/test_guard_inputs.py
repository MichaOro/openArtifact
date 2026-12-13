"""The engine binds the inputs of a guard action from the mapping of the place the guard is attached to (ADR-177, package P3, card #638).

When a guard runs its own action and that action declares inputs on its Trigger, ``_GuardHooks.run_body`` binds the attachment's frozen
``input_values`` with the rules of a placement (``bind_inputs``): on the guard's COPY of the run's context, with the run's nodes and the run's
files, so a long value arrives whole. The action reads ``${input.NAME}`` and nothing of the inputs of the action it watches. A binding that
fails is a failure of the action: the guard's fallback applies (never fail open), and the firing says why with the input's name. The firing
keeps a preview of what was given (name, type, length, 300 characters). The live context of the run is never touched.
"""

from __future__ import annotations

import asyncio
from collections.abc import Generator, Mapping
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine import resume as resume_block
from openartifact.engine.context import INPUTS_LIMIT_BYTES, NodeIndex, RunContext, RunView
from openartifact.engine.limits import RunLimits
from openartifact.engine.results import NodeResult
from openartifact.engine.runner import _GuardHooks
from openartifact.guards.monitor import (
    CONTINUE,
    INPUT_PREVIEW_CHARS,
    FiringFailedError,
    Monitor,
    inputs_shown,
)
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    if_config,
    kind_of,
    link,
    make_task,
    node,
    post,
    wait_for_run,
)
from tests.test_history import HEADERS, TOKEN

GUARDS = "/api/guards"
ATTACHMENTS = "/api/guard-attachments"
GUARD_NAME = "Logic health"
ACTION_NAME = "Logic Health Guard"
HISTORY = [{"name": "history", "type": "text", "required": True}]

#: The watched action's Code node: one more round in ``${var.n}``, and a log line of this round in its data (``WORD`` says how it went).
COUNT = (
    "import json\n"
    "c = json.load(open('context.json'))\n"
    "n = int(c['vars'].get('n', 0)) + 1\n"
    "print(json.dumps({'ok': True, 'vars': {'n': n}, 'data': {'log': f'round {n}: WORD'}}))"
)


@pytest.fixture
def client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    """The application with a short minimum interval (an interval guard fires within a second) and a token."""
    settings = migrated_settings.model_copy(
        update={
            "guard_min_interval_seconds": 0.2,
            "api_token": TOKEN,
            "secret_key": "k" * 40,
        }
    )
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


# ── the world of the tests ───────────────────────────────────────────


def _fresh(
    client: TestClient, name: str, purpose: str = "pipeline"
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """A new action without its default connection, with On Fail on its Output: (action, trigger, output)."""
    action = post(client, "/api/actions", name=name, purpose=purpose)
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    response = client.patch(
        f"{graph_url(action)}/nodes/{output['id']}", json={"fail_enabled": True}
    )
    assert response.status_code == 200, response.text
    return action, trigger, output


def _declare(client: TestClient, action: Any, trigger: Any, inputs: list[dict[str, Any]]) -> None:
    response = client.patch(
        f"{graph_url(action)}/nodes/{trigger['id']}", json={"config": {"inputs": inputs}}
    )
    assert response.status_code == 200, response.text


def _judging_action(
    client: TestClient,
    holds: dict[str, Any],
    inputs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The guard's own action: its Trigger declares ``inputs`` (``history``, required, by default); one If node (``holds``, its conditions)
    sends it to On Pass of the Output (the run goes on) or to On Fail (the fallback)."""
    action, trigger, output = _fresh(client, ACTION_NAME, purpose="guard")
    _declare(client, action, trigger, HISTORY if inputs is None else inputs)
    judge = node(client, action, "if", name="Judge", config=holds)
    connect(client, action, trigger, "out", judge, "in")
    connect(client, action, judge, "pass", output, "pass")
    connect(client, action, judge, "not_pass", output, "fail")
    return action


def _code_judge(client: TestClient, code: str, inputs: list[dict[str, Any]]) -> dict[str, Any]:
    """A guard's own action that judges with a Python Code node: exit 0 goes on, anything else does the fallback."""
    action, trigger, output = _fresh(client, ACTION_NAME, purpose="guard")
    _declare(client, action, trigger, inputs)
    check = node(
        client, action, "code", name="Measure", config={"language": "python", "code": code}
    )
    connect(client, action, trigger, "out", check, "in")
    connect(client, action, check, "pass", output, "pass")
    connect(client, action, check, "fail", output, "fail")
    return action


def _looping(
    client: TestClient, word: str, rounds: int = 8, *, read_only: bool = False
) -> dict[str, Any]:
    """The watched action of the owner's example: Count (a round more, a log line) -> Decide (If ``${var.n} >= rounds``): Not pass loops back
    to Count, Pass goes to Report (an Edit Fields node) and the Output. ``read_only`` lets a dry run run Count."""
    action, trigger, output = _fresh(client, "Analyze")
    count = node(
        client,
        action,
        "code",
        name="Count",
        config={
            "language": "python",
            "code": COUNT.replace("WORD", word),
            "sets_variables": "n",
            **({"read_only": True} if read_only else {}),
        },
    )
    decide = node(
        client,
        action,
        "if",
        name="Decide",
        config=if_config("${var.n}", ">=", str(rounds), "number"),
    )
    report = node(client, action, "set", name="Report", config={"fields": "summary = done"})
    connect(client, action, trigger, "out", count, "in")
    connect(client, action, count, "pass", decide, "in")
    connect(client, action, decide, "not_pass", count, "in")
    connect(client, action, decide, "pass", report, "in")
    connect(client, action, report, "pass", output, "pass")
    action["count"], action["decide"], action["report"] = count, decide, report
    return action


def _guard(client: TestClient, judge: dict[str, Any] | None, **extra: Any) -> dict[str, Any]:
    """A published guard (version 1) that fires at the entry of its scope from the fifth round on and runs ``judge``; its fallback pauses."""
    fields: dict[str, Any] = {
        "name": GUARD_NAME,
        "trigger": {"type": "event", "events": ["enter"]},
        "when": {
            "type": "group",
            "mode": "all",
            "items": [{"type": "condition", "field": "runs", "op": "at_least", "value": 5}],
        },
        "consequence": "run_action",
        "fallback": "pause",
        **extra,
    }
    if judge is not None:
        fields["action_id"] = judge["id"]
    guard = post(client, GUARDS, **fields)
    published = client.post(f"{GUARDS}/{guard['id']}/publish")
    assert published.status_code == 200, published.text
    return published.json()["guard"]  # type: ignore[no-any-return]


def _runs_from(n: int) -> dict[str, Any]:
    return {
        "type": "group",
        "mode": "all",
        "items": [{"type": "condition", "field": "runs", "op": "at_least", "value": n}],
    }


def _attach(
    client: TestClient,
    guard: dict[str, Any],
    holder: dict[str, Any],
    scope_id: str,
    input_values: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Put ``guard`` on the node ``scope_id`` of the action ``holder``, with the values for its action's inputs."""
    body: dict[str, Any] = {
        "guard_id": guard["id"],
        "graph_id": holder["id"],
        "scope_type": "node",
        "scope_id": scope_id,
    }
    if input_values is not None:
        body["input_values"] = input_values
    response = client.post(ATTACHMENTS, json=body)
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def _run(
    client: TestClient, action: dict[str, Any], status: str, task: Any = None, **body: Any
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run ``action`` in a one-stage pipeline and wait until the run has ``status``: (run, card)."""
    pipeline = build_pipeline(client, stages=1, name="Watched")
    link(client, pipeline, pipeline["stages"][0][1], action)
    task = task or make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"], **body)
    return wait_for_run(client, task, status, timeout=30), task


def _firings(client: TestClient, task: dict[str, Any]) -> list[dict[str, Any]]:
    """The firings of the card's guards as the History has them, oldest first."""
    items = client.get(f"/api/tasks/{task['id']}/activity").json()["items"]
    return [e["data"] for e in reversed(items) if e["kind"] == "guard"]


# ── the owner's example ──────────────────────────────────────────────


@pytest.mark.parametrize(
    ("word", "status"),
    [("healthy", "done"), ("stuck", "stopped")],
    ids=["its-action-passes-and-the-run-goes-on", "its-action-fails-and-the-run-pauses"],
)
def test_the_owners_example_a_guard_on_an_if_in_a_loop_judges_a_value_of_the_watched_action(
    client: TestClient, word: str, status: str
) -> None:
    """An action loops over an If node; a guard on the If fires at the fifth round; by mapping, its action gets the log line the watched
    action's Count node wrote (``${node:Count.data.log}``) and decides with its own If: On Pass, the run goes on to its end; On Fail, the
    fallback pauses it, at the fifth round."""
    watched = _looping(client, word)
    judge = _judging_action(client, if_config("${input.history}", "contains", "healthy"))
    place = _attach(
        client,
        _guard(client, judge),
        watched,
        watched["decide"]["id"],
        {"history": "${node:Count.data.log}"},
    )
    assert place["input_values"] == {"history": f"${{node:{watched['count']['id']}.data.log}}"}
    run, task = _run(client, watched, status)

    firings = _firings(client, task)
    first = firings[0]
    assert first["facts"]["runs"] == 5, "it fired at the fifth entry of the If"
    # what the guard's action was given: the value of round 5, read by reference from the watched action
    assert first["inputs"] == [
        {
            "name": "history",
            "type": "text",
            "length": len(f"round 5: {word}"),
            "preview": f"round 5: {word}",
        }
    ]
    if status == "done":
        assert [f["outcome"] for f in firings] == ["continue"] * 4, "rounds 5 to 8, each judged"
        assert [f["inputs"][0]["preview"] for f in firings] == [
            f"round {n}: healthy" for n in (5, 6, 7, 8)
        ]
    else:
        assert len(firings) == 1 and first["outcome"] == "pause"
        assert first["detail"].startswith("its action failed") and first["detail"].endswith(
            "; pause"
        )
        assert run["note"].startswith(
            f"Paused by guard {GUARD_NAME} fired at node 'Decide' of action 'Analyze': round 5"
        )


def test_a_dry_run_binds_as_a_real_run_does_and_pauses_at_the_fifth_round(
    client: TestClient,
) -> None:
    """A dry run binds from the results of the watched nodes (Count only reads, so a dry run runs it) and the fallback acts as in a real run."""
    watched = _looping(client, "stuck", read_only=True)
    judge = _judging_action(client, if_config("${input.history}", "contains", "healthy"))
    _attach(
        client,
        _guard(client, judge),
        watched,
        watched["decide"]["id"],
        {"history": "${node:Count.data.log}"},
    )
    run, task = _run(client, watched, "stopped", dry_run=True)
    (firing,) = _firings(client, task)
    assert firing["outcome"] == "pause" and firing["inputs"][0]["preview"] == "round 5: stuck"
    assert run["note"].startswith(f"Paused by guard {GUARD_NAME} fired at node 'Decide'")


# ── a value that cannot be bound: the fallback, never fail open ──────


def test_a_required_input_without_a_value_pauses_the_run_with_the_inputs_name(
    client: TestClient,
) -> None:
    """The place maps nothing onto ``history``, which is required and has no default: the action does not run, the fallback pauses, and the
    firing says why. A guard that should stop a runaway loop is not silenced by a missing value."""
    watched = _looping(client, "healthy")
    judge = _judging_action(client, if_config("${input.history}", "contains", "healthy"))
    _attach(client, _guard(client, judge), watched, watched["decide"]["id"])
    run, task = _run(client, watched, "stopped")
    (firing,) = _firings(client, task)
    assert firing["outcome"] == "pause"
    assert (
        firing["detail"]
        == f"its action failed: {ACTION_NAME}: input 'history' is required and has no value; pause"
    )
    assert "inputs" not in firing, "nothing was bound, nothing is shown"
    assert "round 5" in run["note"]


def test_a_value_of_the_wrong_type_fails_with_the_inputs_name(client: TestClient) -> None:
    watched = _looping(client, "healthy")
    judge = _judging_action(
        client,
        if_config("${input.rounds}", ">=", "1", "number"),
        inputs=[{"name": "rounds", "type": "number", "required": True}],
    )
    _attach(
        client,
        _guard(client, judge),
        watched,
        watched["decide"]["id"],
        {"rounds": "${node:Count.data.log}"},
    )
    _, task = _run(client, watched, "stopped")
    (firing,) = _firings(client, task)
    assert firing["detail"] == (
        f"its action failed: {ACTION_NAME}: input 'rounds': 'rounds' must be a number, not 'round 5: healthy'; pause"
    )


def test_an_optional_input_of_a_node_that_has_not_run_takes_its_default(
    client: TestClient,
) -> None:
    """Report comes after the If: at the fifth entry of the If it has not run, so the optional ``history`` takes its default (ADR-171)."""
    watched = _looping(client, "healthy")
    judge = _judging_action(
        client,
        if_config("${input.history}", "equals", "no report yet"),
        inputs=[{"name": "history", "type": "text", "required": False, "default": "no report yet"}],
    )
    _attach(
        client,
        _guard(client, judge, fire="once"),
        watched,
        watched["decide"]["id"],
        {"history": "${node:Report.output}"},
    )
    _, task = _run(client, watched, "done")
    (firing,) = _firings(client, task)
    assert firing["outcome"] == "continue"
    assert firing["inputs"][0]["preview"] == "no report yet"


def test_at_the_event_fail_a_mapped_input_of_the_action_fails_plainly_and_reads_no_other_input(
    client: TestClient,
) -> None:
    """A first guard aborts the run at the entry of Count; a second one on the same node hears the ``fail`` of the run. Its mapping names the
    watched action's input ``x``: the action that failed has given its inputs back, so the copy has none, and the binding says so (the
    fallback is recorded; the run fails whatever the guard says)."""
    watched = _looping(client, "healthy", rounds=1)
    _declare(
        client,
        watched,
        kind_of(client, watched, "trigger"),
        [{"name": "x", "type": "text", "required": False}],
    )
    judge = _judging_action(client, if_config("${input.history}", "contains", "leaked"))
    stop = _guard(client, None, name="A stop", consequence="abort", when=_runs_from(1))
    on_fail = _guard(
        client,
        judge,
        name="B on fail",
        trigger={"type": "event", "events": ["fail"]},
        when=_runs_from(1),
    )
    _attach(client, stop, watched, watched["count"]["id"])
    _attach(client, on_fail, watched, watched["count"]["id"], {"history": "${input.x}"})
    pipeline = build_pipeline(client, stages=1, name="Watched")
    stage_action = pipeline["stages"][0][1]
    link(client, pipeline, stage_action, watched)
    mapped = client.patch(
        f"{graph_url(pipeline)}/nodes/{stage_action['id']}",
        json={"config": {"input_values": {"x": "leaked"}}},
    )
    assert mapped.status_code == 200, mapped.text
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(client, task, "failed", timeout=30)
    assert run["note"].startswith("Aborted by guard A stop")
    heard = next(f for f in _firings(client, task) if f["guard"] == "B on fail")
    assert heard["event"] == "fail"
    assert heard["detail"] == (
        f"its action failed: {ACTION_NAME}: input 'history': ${{input.x}}: there is no input 'x' here "
        "(the inputs are: none); pause"
    )


def test_a_guard_on_a_node_reads_an_input_of_the_watched_action_a_variable_and_fixed_text(
    client: TestClient,
) -> None:
    """The owner's sources besides a node's output (§5.6): on a node scope a value of the watched action's Trigger (``${input.x}``, given by
    the stage that runs the action), a variable of the run (``${var.n}``, set by Count) and fixed text, in one value. Each firing gets them as
    they are at that round, and its action passes on them, so the run goes on to its end."""
    watched = _looping(client, "healthy")
    _declare(
        client,
        watched,
        kind_of(client, watched, "trigger"),
        [{"name": "x", "type": "text", "required": True}],
    )
    judge = _judging_action(client, if_config("${input.history}", "contains", "steady"))
    _attach(
        client,
        _guard(client, judge),
        watched,
        watched["decide"]["id"],
        {"history": "${input.x} at round ${var.n}"},
    )
    pipeline = build_pipeline(client, stages=1, name="Watched")
    stage_action = pipeline["stages"][0][1]
    link(client, pipeline, stage_action, watched)
    mapped = client.patch(
        f"{graph_url(pipeline)}/nodes/{stage_action['id']}",
        json={"config": {"input_values": {"x": "steady"}}},
    )
    assert mapped.status_code == 200, mapped.text
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, "done", timeout=30)
    firings = _firings(client, task)
    assert [f["inputs"][0]["preview"] for f in firings] == [
        f"steady at round {n}" for n in (5, 6, 7, 8)
    ]
    assert [f["outcome"] for f in firings] == ["continue"] * 4


# ── a long value arrives whole ───────────────────────────────────────

LONG = "abcdefghij" * 10_000  # 100,000 characters, the length of every content text (ADR-142)
MEASURE = (
    "import json, sys\n"
    "text = json.load(open('context.json'))['inputs']['text']\n"
    "sys.exit(0 if text == 'abcdefghij' * 10000 else 1)"
)


@pytest.mark.parametrize(
    "source",
    ["${card.body}", "${var.long}"],
    ids=["from-the-card", "from-a-variable-the-run-keeps-in-a-file"],
)
def test_a_text_of_100000_characters_reaches_the_guards_action_whole(
    client: TestClient, source: str
) -> None:
    """The card's text, and a variable an Edit Fields node set from it, which is too long for the variables of the run and is kept in a file
    of the node (ADR-142 third pass): the guard's action measures the value it was given (exit 0 only when it is whole). The firing keeps the
    first 300 characters and says it is cut."""
    watched, trigger, output = _fresh(client, "Keep it")
    keep = node(client, watched, "set", name="Keep", config={"fields": "long = ${card.body}"})
    connect(client, watched, trigger, "out", keep, "in")
    connect(client, watched, keep, "pass", output, "pass")
    judge = _code_judge(client, MEASURE, [{"name": "text", "type": "text", "required": True}])
    guard = _guard(client, judge, trigger={"type": "event", "events": ["pass"]}, when=_runs_from(1))
    _attach(client, guard, watched, keep["id"], {"text": source})
    task = post(client, "/api/tasks", title="Long", status="backlog", body=LONG)
    run, task = _run(client, watched, "done", task=task)
    if source == "${var.long}":  # the run really kept it in a file: the variable is a marker
        context = client.get(f"/api/tasks/{task['id']}/executions/{run['execution_id']}").json()[
            "context"
        ]
        assert context["vars"]["long"]["spilled_to_file"] == "field_long.md"
    (firing,) = _firings(client, task)
    assert firing["outcome"] == "continue", firing.get("detail")
    assert firing["inputs"] == [
        {
            "name": "text",
            "type": "text",
            "length": 100_000,
            "preview": LONG[:INPUT_PREVIEW_CHARS],
            "cut": True,
        }
    ]


# ── an action without inputs, an interval guard ──────────────────────


def test_an_action_that_declares_no_inputs_sees_nothing_new(client: TestClient) -> None:
    """No inputs declared: nothing is bound, the firing has no inputs, the action runs as it always did (here: it passes)."""
    watched = _looping(client, "healthy", rounds=1)
    judge = _judging_action(
        client, if_config("${var.guard_firing}", ">=", "1", "number"), inputs=[]
    )
    _attach(client, _guard(client, judge, when=_runs_from(1)), watched, watched["decide"]["id"])
    _, task = _run(client, watched, "done")
    (firing,) = _firings(client, task)
    assert firing["outcome"] == "continue" and "inputs" not in firing


def test_an_interval_guard_binds_from_its_copy_while_the_node_it_watches_is_running(
    client: TestClient,
) -> None:
    """An interval guard fires while its node runs (a Code node that sleeps); it binds a value of an earlier node from the copy it took, and the
    run goes on undisturbed to its end."""
    watched, trigger, output = _fresh(client, "Sleeps")
    prep = node(client, watched, "set", name="Prep", config={"fields": "note = prepared"})
    sleepy = node(
        client, watched, "code", name="Sleepy", config={"language": "sh", "code": "sleep 3"}
    )
    connect(client, watched, trigger, "out", prep, "in")
    connect(client, watched, prep, "pass", sleepy, "in")
    connect(client, watched, sleepy, "pass", output, "pass")
    judge = _judging_action(client, if_config("${input.history}", "equals", "prepared"))
    guard = _guard(
        client,
        judge,
        trigger={"type": "interval", "every_seconds": 1, "for_seconds": 0},
        when=_runs_from(1),
    )
    _attach(client, guard, watched, sleepy["id"], {"history": "${node:Prep.data.note}"})
    _, task = _run(client, watched, "done")
    firings = _firings(client, task)
    assert firings, "the watch fired while Sleepy ran"
    assert all(f["event"] == "interval" and f["outcome"] == "continue" for f in firings)
    assert all(f["inputs"][0]["preview"] == "prepared" for f in firings)


# ── the copy, and only the copy (unit) ───────────────────────────────

#: The id of the watched Count node in the unit tests (a reference names a node by its id, a UUID).
COUNT_ID = "00000000-0000-4000-8000-0000000000c1"
WATCHED = {
    "name": "Analyze",
    "nodes": [{"id": COUNT_ID, "kind": "code", "name": "Count"}],
}


class _Engine:
    """Stands for the engine around ``_GuardHooks``: the card is read as it is now, the files are those given, the walk of the guard's action
    is kept and changes its own context (as an action does), and ``hold`` lets a test change the run while the guard reads the card."""

    def __init__(self) -> None:
        self._limits = SimpleNamespace(inputs_max_bytes=INPUTS_LIMIT_BYTES)
        self.view: RunView | None = None
        self.hold: asyncio.Event | None = None

    async def _refresh_card(self, walk: Any, context: RunContext, *, strict: bool = True) -> None:
        assert strict is False, "a guard's copy never fails the run for its card"
        if self.hold is not None:
            await self.hold.wait()
        context.card = {**context.card, "title": "as it is now"}

    async def _view_with_files(self, walk: Any, view: RunView, node: Mapping[str, Any]) -> RunView:
        return view

    async def _run_definition(
        self, definition_id: str, definition: Mapping[str, Any], walk: Any, view: RunView
    ) -> tuple[bool, str]:
        self.view = view
        view.context.set_vars({"scratch": 1})  # what the action does to its copy
        view.context.inputs["history"] = "changed by the action"
        return True, str(view.context.inputs.get("history"))


def _walk(**extra: Any) -> SimpleNamespace:
    """A run in the middle of the watched action: Count ran (round 5), the action's own input ``topic`` is bound, a variable is set."""
    context = RunContext(
        {
            "vars": {"n": 5},
            "card": {"title": "at the start"},
            "inputs": {"topic": "the watched action's"},
        }
    )
    context.record(
        {"id": COUNT_ID, "name": "Count", "kind": "code"},
        NodeResult("pass", output="", data={"log": "round 5"}),
        "pass",
    )
    definition = {
        "name": ACTION_NAME,
        "nodes": [
            {
                "id": "t",
                "kind": "trigger",
                "name": "Trigger",
                "config": {
                    "inputs": [*HISTORY, {"name": "topic", "type": "text", "required": False}]
                },
            }
        ],
        "edges": [],
    }
    fields: dict[str, Any] = {
        "snapshot": {"guard_definitions": {"body": definition}},
        "context": context,
        "index": NodeIndex.of_graphs([WATCHED]),
        "execution_id": None,
        "task_id": "task-1",
        "dry_run": False,
        "observed": False,
        "limits": RunLimits(),  # the sizes of the run, in effect while the guard's action is bound and runs (ADR-178)
    }
    return SimpleNamespace(**{**fields, **extra})


def _guard_data(**values: str) -> dict[str, Any]:
    return {"name": GUARD_NAME, "definition_id": "body", "input_values": values}


def test_the_live_context_of_the_run_is_unchanged_after_a_guard_action_ran_with_bound_inputs() -> (
    None
):
    engine, walk = _Engine(), _walk()
    before = walk.context.dumps()
    given: list[dict[str, Any]] = []
    passed, answer = asyncio.run(
        _GuardHooks(cast(Any, engine), cast(Any, walk)).run_body(
            _guard_data(history=f"${{node:{COUNT_ID}.data.log}}"),
            {"runs": 5},
            event="enter",
            given=given,
        )
    )
    assert (passed, answer) == (True, "changed by the action")
    assert walk.context.dumps() == before, (
        "the card, the inputs, the variables and the nodes of the run are as they were"
    )
    assert engine.view is not None
    # the copy: exactly the bound inputs (no ``topic`` of the watched action: it is declared, not mapped, so it has no value), the card as now
    assert engine.view.context.inputs == {"history": "changed by the action", "topic": None}
    assert engine.view.context.card["title"] == "as it is now"
    assert [(g["name"], g["preview"], g["length"]) for g in given] == [
        ("history", "round 5", 7),
        ("topic", "", 0),
    ]


def test_an_interval_firing_reads_the_copy_it_took_while_the_run_goes_on() -> None:
    """The guard took its copy; while it reads the card (an await), the run records Count's next round and binds other inputs. The guard
    binds from its copy (round 5, one consistent picture) and the run's context has nothing of the guard."""
    engine, walk = _Engine(), _walk()
    engine.hold = asyncio.Event()
    hooks = _GuardHooks(cast(Any, engine), cast(Any, walk))

    async def both() -> tuple[bool, str]:
        firing = asyncio.create_task(
            hooks.run_body(
                _guard_data(history=f"${{node:{COUNT_ID}.data.log}} of ${{var.n}}"),
                {"runs": 5},
                event="interval",
            )
        )
        await asyncio.sleep(0)  # the guard has its copy and waits for the card
        walk.context.record(
            {"id": COUNT_ID, "name": "Count", "kind": "code"},
            NodeResult("pass", output="", data={"log": "round 6"}),
            "pass",
        )
        walk.context.set_vars({"n": 6})
        walk.context.inputs = {"topic": "the next action's"}
        assert engine.hold is not None
        engine.hold.set()
        return await firing

    asyncio.run(both())
    assert engine.view is not None
    assert engine.view.context.inputs["topic"] is None
    assert engine.view.context.nodes["Count"]["data"] == {"log": "round 5"}
    assert walk.context.nodes["Count"]["data"] == {"log": "round 6"}
    assert walk.context.inputs == {"topic": "the next action's"}
    assert "scratch" not in walk.context.vars and walk.context.card["title"] == "at the start"


def test_the_binding_reads_the_copy_of_round_5_not_a_later_one() -> None:
    """The same race, read from what the action was given: the value of the copy."""
    engine, walk = _Engine(), _walk()
    engine.hold = asyncio.Event()
    hooks = _GuardHooks(cast(Any, engine), cast(Any, walk))
    given: list[dict[str, Any]] = []

    async def both() -> None:
        firing = asyncio.create_task(
            hooks.run_body(
                _guard_data(history=f"${{node:{COUNT_ID}.data.log}} of ${{var.n}}"),
                {"runs": 5},
                event="interval",
                given=given,
            )
        )
        await asyncio.sleep(0)
        walk.context.set_vars({"n": 6})
        assert engine.hold is not None
        engine.hold.set()
        await firing

    asyncio.run(both())
    assert given[0]["preview"] == "round 5 of 5"


def test_at_fail_the_copys_inputs_are_emptied_before_binding() -> None:
    """At ``fail`` the inputs the context still has belong to no action that runs: a mapped ``${input.topic}`` fails plainly, it does not
    read them. At any other event on a node the action's own inputs are the running action's and are read."""
    engine = _Engine()
    walk = _walk()
    passed, why = asyncio.run(
        _GuardHooks(cast(Any, engine), cast(Any, walk)).run_body(
            _guard_data(history="${input.topic}"), {"runs": 1}, event="fail"
        )
    )
    assert (passed, why) == (
        False,
        f"{ACTION_NAME}: input 'history': ${{input.topic}}: there is no input 'topic' here (the inputs are: none)",
    )
    assert engine.view is None, "the action did not run"
    given: list[dict[str, Any]] = []
    asyncio.run(
        _GuardHooks(cast(Any, engine), cast(Any, walk)).run_body(
            _guard_data(history="${input.topic}"), {"runs": 1}, event="enter", given=given
        )
    )
    assert given[0]["preview"] == "the watched action's"


def test_an_action_without_declared_inputs_keeps_the_copy_as_it_was() -> None:
    engine, walk = _Engine(), _walk()
    walk.snapshot["guard_definitions"]["body"]["nodes"][0]["config"] = {}
    given: list[dict[str, Any]] = []
    asyncio.run(
        _GuardHooks(cast(Any, engine), cast(Any, walk)).run_body(
            _guard_data(), {"runs": 1}, event="enter", given=given
        )
    )
    assert engine.view is not None and given == []
    assert engine.view.context.card["title"] == "at the start", "no card read, as before"


def test_in_an_observed_run_a_value_of_a_skipped_write_ends_the_firing_as_failed() -> None:
    """ADR-088: what a skipped write would have made cannot be observed. That is neither the action's decision nor a stop of the run."""
    walk = _walk(observed=True, dry_run=True)
    walk.context.record(
        {"id": COUNT_ID, "name": "Count", "kind": "code"},
        NodeResult("pass", data={"dry_run": True, "would_have": "run the code"}),
        "pass",
    )
    with pytest.raises(
        FiringFailedError,
        match=r"^not observable: .*was skipped in the dry run.*; the flow went on$",
    ):
        asyncio.run(
            _GuardHooks(cast(Any, _Engine()), cast(Any, walk)).run_body(
                _guard_data(history=f"${{node:{COUNT_ID}.data.log}}"), {"runs": 1}, event="enter"
            )
        )


class _Hooks:
    """The monitor's side: the action's binding failed in an observed run."""

    def __init__(self) -> None:
        self.firings: list[dict[str, Any]] = []

    async def run_body(self, guard: Any, facts: Any, *, event: str = "", given: Any = None) -> Any:
        given.append({"name": "history", "type": "text", "length": 0, "preview": ""})
        raise FiringFailedError("not observable: it needs a skipped write; the flow went on")

    async def fired(self, firing: Mapping[str, Any], state: str) -> None:
        self.firings.append(dict(firing))

    async def persist(self, state: str) -> None:
        return None


def test_the_monitor_records_a_firing_that_could_not_be_carried_out_as_failed_and_goes_on() -> None:
    hooks = _Hooks()
    guard = {
        "id": "g",
        "name": GUARD_NAME,
        "scope_type": "node",
        "scope_id": "n",
        "trigger": {"type": "event", "events": ["enter"]},
        "when": _runs_from(1),
        "consequence": "run_action",
        "fallback": "pause",
        "definition_id": "body",
    }
    monitor = Monitor([guard], cast(Any, hooks))
    verdict = asyncio.run(monitor.enter("node", "n", "Decide", "", "Analyze"))
    assert verdict == CONTINUE
    (firing,) = hooks.firings
    assert (firing["outcome"], firing["detail"]) == (
        "failed",
        "not observable: it needs a skipped write; the flow went on",
    )
    assert firing["inputs"][0]["name"] == "history", "what was bound before it failed is shown"


def test_the_preview_of_the_inputs_keeps_300_characters_and_counts_every_value_as_text() -> None:
    declared = [
        {"name": "long", "type": "text"},
        {"name": "n", "type": "number"},
        {"name": "flag", "type": "boolean"},
        {"name": "items", "type": "list"},
        {"name": "none", "type": "text"},
    ]
    shown = inputs_shown(
        declared, {"long": "é" * 301, "n": 12, "flag": True, "items": ["a", "b"], "none": None}
    )
    assert shown == [
        {"name": "long", "type": "text", "length": 301, "preview": "é" * 300, "cut": True},
        {"name": "n", "type": "number", "length": 2, "preview": "12"},
        {"name": "flag", "type": "boolean", "length": 4, "preview": "true"},
        {"name": "items", "type": "list", "length": 10, "preview": '["a", "b"]'},
        {"name": "none", "type": "text", "length": 0, "preview": ""},
    ]


# ── a question carries what a guard's mapping names ──────────────────


def test_a_handover_approval_and_a_yes_no_answer_carry_the_result_a_guard_mapping_names() -> None:
    """``references_needed`` reads the frozen guards' mappings: after an approval the guard that fires in the new run still finds the result
    (and the variable) its mapping names, though no later node of the action names them."""
    from tests.test_approval import _context, _snapshot

    snapshot = _snapshot()
    ids = snapshot.pop("_ids")
    use = snapshot["definitions"]["def1"]["nodes"][3]
    use["config"] = {"text": "nothing of Fetch here"}
    fetch, ask = snapshot["definitions"]["def1"]["nodes"][:2]
    where: dict[str, Any] = {
        "pipeline_id": "pipe1",
        "stage_id": "st1",
        "action_id": "act1",
        "definition_id": "def1",
    }

    def carried() -> tuple[list[str], list[str], dict[str, Any]]:
        asked = resume_block.build(_context(), snapshot, node=ask, **where)
        after = resume_block.build_after(_context(), snapshot, node=fetch, port="pass", **where)
        return list(asked["references"]), list(after["references"]), asked["vars"]

    assert carried()[0] == [], "without the guard nothing names Fetch after Ask"
    snapshot["guards"] = [
        {
            "id": "a1",
            "name": GUARD_NAME,
            "input_values": {"history": f"${{node:{ids['f']}.output}} ${{var.shared}}"},
        }
    ]
    assert resume_block.references_needed(snapshot, "def1", ids["a"]) == ({ids["f"]}, {"shared"})
    asked, after, variables = carried()
    assert asked == [ids["f"]] and after == [ids["f"]]
    assert variables == {"shared": "v"}
