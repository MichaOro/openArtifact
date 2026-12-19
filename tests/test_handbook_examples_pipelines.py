"""The chapter "Pipelines and the pipeline editor" (``docs/handbook/pipelines*.md``): every page follows the contract of the handbook, every pipeline example
on a page is built through the application and gives the output the page states, and every message, label and limit a page quotes is the one the
application has.

A pipeline example is declared on a page by a block ``text example=NAME`` that holds its connections (``Node.port -> Node.port``). Here a stage is
every name that is the ``start`` or ``end`` of a connection, an action is every other name between the Trigger and the Complete; the action runs the
action definition of the same name, which another example of the page draws. The ``setting=NAME.Node.key`` blocks give the settings of the nodes."""
# ruff: noqa: RUF001  (the interface texts quoted here have en dashes and angle quotes)

from __future__ import annotations

import json
import re
from collections.abc import Generator
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from tests.handbook_examples import Example, HandbookError, check_page, examples
from tests.handbook_pipeline_example import build_action, check_observed, step_of, wiring
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    kind_of,
    link,
    make_task,
    node,
    page_tags,
    post,
    wait_for_run,
)

ROOT = Path(__file__).parent.parent
NODES = ROOT / "openartifact" / "graph" / "nodes"
HANDBOOK = ROOT / "docs" / "handbook"
EN: dict[str, str] = json.loads(
    (ROOT / "openartifact" / "i18n" / "locales" / "en.json").read_text(encoding="utf-8")
)

#: The pages of the chapter: ``id -> order``.
PAGES: dict[str, int] = {
    "pipelines": 500,
    "pipelines-page": 510,
    "pipelines-editor": 520,
    "pipelines-nodes": 530,
    "pipelines-order": 540,
    "pipelines-versions": 550,
    "pipelines-starting": 560,
    "pipelines-dry-run": 570,
    "pipelines-mistakes": 580,
}
TEXT = {name: (HANDBOOK / f"{name}.md").read_text(encoding="utf-8") for name in PAGES}
SET: tuple[str, dict[str, Any]] = ("set", {})


def _examples(page: str) -> dict[str, Example]:
    return examples(HANDBOOK / f"{page}.md")


def _mapping(text: str) -> dict[str, str]:
    """The lines ``name = value`` of a setting block as the mapping an action or a Pipeline node stores."""
    found: dict[str, str] = {}
    for line in text.splitlines():
        name, equals, value = line.partition(" = ")
        if equals:
            found[name.strip()] = value.strip()
    return found


def definitions_of(
    client: TestClient, page: str, names: dict[str, str]
) -> dict[str, dict[str, Any]]:
    """The action definitions the examples ``names`` (``action name -> example name``) draw, each made of one Edit Fields node and named like the action."""
    found = _examples(page)
    made = {}
    for action, name in names.items():
        inner = wiring(found[name].code)[0][2]  # the first node after the Trigger
        made[action] = build_action(client, found[name], {inner: SET}, action)
    return made


def build_flow(
    client: TestClient,
    example: Example,
    stages: dict[str, list[str]],
    definitions: dict[str, dict[str, Any]],
    *,
    name: str,
) -> dict[str, Any]:
    """The pipeline the example draws: the stages with their actions, each action running the definition of its name, the connections of the page."""
    pipeline = post(client, "/api/pipelines", name=name)
    nodes = {
        "Trigger": kind_of(client, pipeline, "trigger"),
        "Complete": kind_of(client, pipeline, "complete"),
    }
    for edge in client.get(graph_url(pipeline)).json()["edges"]:
        client.delete(f"{graph_url(pipeline)}/edges/{edge['id']}")
    lines = wiring(example.code)
    used = {n for edge in lines for n in (edge[0], edge[2])}
    made = {"Trigger", "Complete", *stages, *(a for acts in stages.values() for a in acts)}
    if used != made:
        raise HandbookError(
            f"{example.name}: the page connects {sorted(used)}, the test builds {sorted(made)}"
        )
    written = example.settings()
    for stage, actions in stages.items():
        nodes[stage] = node(client, pipeline, "stage", name=stage)
        for index, action in enumerate(actions):
            config: dict[str, Any] = {}
            for key, text in written.items():
                item, _, setting = key.partition(".")
                if item == action:
                    config[setting] = _mapping(text) if setting == "input_values" else text
            nodes[action] = node(
                client,
                pipeline,
                "action",
                stage_id=nodes[stage]["id"],
                x=24 + 200 * index,
                y=48,
                config=config,
            )
            link(client, pipeline, nodes[action], definitions[action])
    for source, source_port, target, target_port in lines:
        connect(client, pipeline, nodes[source], source_port, nodes[target], target_port)
    return pipeline


def start_and_wait(
    client: TestClient, pipeline: dict[str, Any], *, title: str, status: str = "done"
) -> dict[str, Any]:
    task = make_task(client, title)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    return wait_for_run(client, task, status, timeout=30)


# ── the pages follow the contract ────────────────────────────────────


@pytest.mark.parametrize("page", sorted(PAGES))
def test_the_front_matter_follows_the_contract_of_the_handbook(page: str) -> None:
    meta = check_page(HANDBOOK / f"{page}.md")
    assert (meta["id"], meta["order"], meta["since"]) == (page, PAGES[page], "0.1.0")


def test_every_page_of_the_chapter_is_listed_in_the_cover_and_the_chapter_page() -> None:
    cover = (HANDBOOK / "index.md").read_text(encoding="utf-8")
    assert "## 5 Pipelines and the pipeline editor" in cover
    for page in PAGES:
        assert f"]({page}.md)" in cover
        if page != "pipelines":
            assert f"]({page}.md)" in TEXT["pipelines"]
    assert "](pipelines.md)" in (HANDBOOK / "task-index.md").read_text(encoding="utf-8")


# ── the examples ─────────────────────────────────────────────────────


def test_the_way_through_two_stages_runs_in_the_order_of_the_connections(
    client: TestClient,
) -> None:
    page = "pipelines-order"
    found = _examples(page)
    definitions = definitions_of(client, page, {"Greet": "greet", "Shout": "shout", "Sign": "sign"})
    flow = build_flow(
        client,
        found["walk"],
        {"Prepare": ["Greet", "Shout"], "Finish": ["Sign"]},
        definitions,
        name="Walk",
    )
    run = start_and_wait(client, flow, title="Release notes")
    assert check_observed(found["walk"], run) == 3
    order = [s["node_name"] for s in run["node_results"] if s["kind"] == "set"]
    assert order == ["Hello", "Loud", "Mark"]


def test_a_failed_action_goes_through_on_error_when_the_setting_says_so(client: TestClient) -> None:
    page = "pipelines-order"
    found = _examples(page)
    definitions = definitions_of(client, page, {"Risky": "risky", "Rescue": "recover"})
    flow = build_flow(
        client, found["rescue"], {"Work": ["Risky", "Rescue"]}, definitions, name="Rescue"
    )
    run = start_and_wait(client, flow, title="Release notes")
    assert check_observed(found["rescue"], run) == 2
    assert step_of(run, "Check")["outcome"] == "fail"
    assert "`error_output`" in TEXT[page]


def test_a_pipeline_that_calls_a_pipeline_hands_its_input_in_and_its_output_back(
    client: TestClient,
) -> None:
    page = "pipelines-nodes"
    found = _examples(page)
    hello = build_action(client, found["hello"], {"Hello": SET}, "Hello")
    declared = [{"name": "who", "type": "text", "required": True}]
    trigger = kind_of(client, hello, "trigger")
    patch = client.patch(
        f"{graph_url(hello)}/nodes/{trigger['id']}", json={"config": {"inputs": declared}}
    )
    assert patch.status_code == 200
    inner = build_pipeline(client, stages=1, name="Greeter")
    link(client, inner, inner["stages"][0][1], hello)
    mapping = {"config": {"input_values": {"who": "${input.who}"}}}
    client.patch(f"{graph_url(inner)}/nodes/{inner['stages'][0][1]['id']}", json=mapping)
    inner_trigger = kind_of(client, inner, "trigger")
    client.patch(
        f"{graph_url(inner)}/nodes/{inner_trigger['id']}", json={"config": {"inputs": declared}}
    )
    outputs = [{"name": "greeting", "type": "text", "value": "Hello ${input.who}"}]
    client.patch(
        f"{graph_url(inner)}/nodes/{kind_of(client, inner, 'complete')['id']}",
        json={"config": {"outputs": outputs}},
    )
    outer = post(client, "/api/pipelines", name="Outer")
    for edge in client.get(graph_url(outer)).json()["edges"]:
        client.delete(f"{graph_url(outer)}/edges/{edge['id']}")
    call = node(
        client,
        outer,
        "pipeline",
        config={"input_values": _mapping(found["call"].settings()["Greeter.input_values"])},
    )
    link(client, outer, call, inner)
    connect(client, outer, kind_of(client, outer, "trigger"), "out", call, "in")
    connect(client, outer, call, "out", kind_of(client, outer, "complete"), "in")
    assert set(wiring(found["call"].code)) == {
        ("Trigger", "out", "Greeter", "in"),
        ("Greeter", "out", "Complete", "in"),
    }
    task = make_task(client, "Release notes")
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=outer["id"])
    run = wait_for_run(client, task, "done", timeout=30)
    assert check_observed(found["call"], run) == 1
    assert step_of(run, "Hello")["depth"] == 1  # one level deeper than the outer pipeline
    context = client.get(f"/api/tasks/{task['id']}/executions/{run['execution_id']}/context").json()
    assert '"greeting": "Hello Release notes"' in json.dumps(context)
    assert '{"greeting": "Hello Release notes"}' in TEXT[page]


def test_a_dry_run_skips_a_node_that_writes_and_says_what_it_would_have_done(
    client: TestClient,
) -> None:
    page = "pipelines-dry-run"
    found = _examples(page)
    action = build_action(client, found["notify"], {"Send": ("http", {})}, "Notify")
    flow = build_pipeline(client, stages=1, name="Hook")
    link(client, flow, flow["stages"][0][1], action)
    task = make_task(client, "Release")
    check = client.post(f"/api/graphs/{flow['id']}/dry-run/check", json={"task_id": task["id"]})
    assert check.json() == {"problems": []}
    post(client, f"/api/graphs/{flow['id']}/dry-run", task_id=task["id"])
    run = wait_for_run(client, task, "done", timeout=30)
    assert run["dry_run"] is True
    seen = 0
    for kind, block in found["notify"].observed:
        assert kind == "expected-data"
        assert step_of(run, block.attrs["step"])["data"] == json.loads(block.text)
        seen += 1
    assert seen == 1
    execution = client.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]
    assert (execution["dry_run"], execution["pipeline_version"]) == (True, 0)  # the draft
    # a dry run leaves the card's own target alone and needs no card at all
    assert client.get(f"/api/tasks/{task['id']}").json()["pipeline_id"] is None
    hidden = client.post(f"/api/graphs/{flow['id']}/dry-run", json={})
    assert hidden.status_code == 201 and hidden.json()["dry_run"] is True


# ── building ─────────────────────────────────────────────────────────


def _flow(client: TestClient, name: str = "Flow", stages: int = 1) -> dict[str, Any]:
    """A pipeline of ``stages`` stages whose actions run an empty definition (Trigger -> Output)."""
    from tests.helpers import build_definition

    pipeline = build_pipeline(client, stages=stages, name=name)
    definition = build_definition(client, f"Def {name}")
    for _stage, action in pipeline["stages"]:
        link(client, pipeline, action, definition)
    return pipeline


def _quoted(page: str, message: str) -> None:
    assert message in TEXT[page], f"{page} does not quote: {message}"


def _on_page(page: str, actual: str) -> None:
    """The page quotes ``actual`` in backticks or quotation marks, apart from the numbers in it (a page says version 4 where a test has version 1)."""
    plain = re.sub(r"\d+", "N", actual)
    quoted = re.findall(r"`([^`\n]+)`|\"([^\"\n]+)\"", TEXT[page])
    shown = {re.sub(r"\d+", "N", a or b) for a, b in quoted}
    assert plain in shown, f"{page} does not quote: {actual}"


def test_the_trigger_and_the_complete_stay_and_a_pipeline_cannot_call_itself(
    client: TestClient,
) -> None:
    flow = post(client, "/api/pipelines", name="Fixed")
    for kind, message in (
        ("trigger", "The trigger of a pipeline stays"),
        ("complete", "The complete of a pipeline stays"),
    ):
        answer = client.delete(f"{graph_url(flow)}/nodes/{kind_of(client, flow, kind)['id']}")
        assert (answer.status_code, answer.json()["detail"]) == (422, message)
        _quoted("pipelines-nodes", message)
        _quoted("pipelines-mistakes", message.split(" / ")[0])
    other = post(client, "/api/pipelines", name="Other")
    call = node(client, flow, "pipeline")
    link(client, flow, call, other)  # a pipeline may call another one
    back = node(client, other, "pipeline")
    answer = client.patch(
        f"{graph_url(other)}/nodes/{back['id']}", json={"definition_id": flow["id"]}
    )
    message = "A pipeline cannot call itself, not even through other pipelines"
    assert (answer.status_code, answer.json()["detail"]) == (422, message)
    own = client.patch(f"{graph_url(flow)}/nodes/{call['id']}", json={"definition_id": flow["id"]})
    assert own.json()["detail"] == message
    _quoted("pipelines-nodes", message)


def _chain(client: TestClient, length: int) -> dict[str, Any]:
    """``length`` pipelines, each calling the next one; the last holds a stage. Returns the first."""
    made = [_flow(client, f"Level {n}") for n in range(length)]
    for outer, inner in pairwise(made):
        edges = client.get(graph_url(outer)).json()["edges"]
        for edge in edges:
            client.delete(f"{graph_url(outer)}/edges/{edge['id']}")
        call = node(client, outer, "pipeline")
        link(client, outer, call, inner)
        connect(client, outer, kind_of(client, outer, "trigger"), "out", call, "in")
        connect(client, outer, call, "out", kind_of(client, outer, "complete"), "in")
    return made[0]


def test_pipelines_nest_to_a_chain_of_five_and_the_sixth_is_refused_at_the_start(
    client: TestClient,
) -> None:
    task = make_task(client)
    five = client.post(
        f"/api/tasks/{task['id']}/run", json={"pipeline_id": _chain(client, 5)["id"]}
    )
    assert five.status_code == 201, five.text
    wait_for_run(client, task, "done", timeout=30)
    six = client.post(f"/api/tasks/{task['id']}/run", json={"pipeline_id": _chain(client, 6)["id"]})
    assert (six.status_code, six.json()["detail"]) == (422, "Pipelines are nested too deeply")
    _quoted("pipelines-starting", "Pipelines are nested too deeply")


# ── starting ─────────────────────────────────────────────────────────


def _run(client: TestClient, task: dict[str, Any], **body: Any) -> Any:
    return client.post(f"/api/tasks/{task['id']}/run", json=body)


def _refused(answer: Any, status: int, message: str, page: str = "pipelines-starting") -> None:
    assert (answer.status_code, answer.json()["detail"]) == (status, message)
    _quoted(page, message)


def test_a_start_is_refused_with_the_messages_of_the_page(client: TestClient) -> None:
    flow = _flow(client, "Two stages", stages=2)
    stray = node(client, flow, "stage", name="Stray")  # on no line
    task = make_task(client)
    _refused(client.post(f"/api/tasks/{task['id']}/run"), 422, "Choose a pipeline first")
    definition = build_action(client, _examples("pipelines-order")["greet"], {"Hello": SET}, "D")
    _refused(_run(client, task, pipeline_id=definition["id"]), 422, "That pipeline does not exist")
    _refused(
        _run(client, task, pipeline_id=flow["id"], stage_id=stray["id"]),
        422,
        "That stage is not part of the pipeline",
    )
    first_stage = flow["stages"][0][0]
    second_action = flow["stages"][1][1]
    _refused(
        _run(
            client,
            task,
            pipeline_id=flow["id"],
            stage_id=first_stage["id"],
            action_id=second_action["id"],
        ),
        422,
        "That action is not in the stage",
    )
    bare = post(client, "/api/pipelines", name="Bare")
    _refused(
        _run(client, task, pipeline_id=bare["id"]),
        422,
        "The pipeline has no stages from its trigger on",
    )
    _refused(
        _run(client, task, pipeline_id=flow["id"], inputs={}),
        422,
        "inputs and version are for a dry run",
    )
    # the list of the page: a pipeline started in the middle begins at that stage
    started = _run(client, task, pipeline_id=flow["id"], stage_id=flow["stages"][1][0]["id"])
    assert started.status_code == 201
    wait_for_run(client, task, "done", timeout=30)
    assert (
        client.get(f"/api/tasks/{task['id']}").json()["pipeline_id"] == flow["id"]
    )  # the card remembers


def test_a_card_with_a_run_or_in_the_archive_cannot_be_started(client: TestClient) -> None:
    from tests.helpers import slow_pipeline

    slow = slow_pipeline(client)
    task = make_task(client)
    assert _run(client, task, pipeline_id=slow["id"]).status_code == 201
    _refused(
        _run(client, task, pipeline_id=slow["id"]), 409, "The artifact is already being processed"
    )
    client.post(f"/api/tasks/{task['id']}/run/stop")
    wait_for_run(client, task, "stopped")
    client.post(f"/api/tasks/{task['id']}/archive")
    answer = _run(client, task, pipeline_id=slow["id"])
    assert (answer.status_code, answer.json()["detail"]) == (409, "archived")
    assert "| `archived` |" in TEXT["pipelines-starting"]


def test_the_emergency_stop_refuses_a_start_with_the_message_of_the_page(
    client: TestClient,
) -> None:
    flow = _flow(client)
    task = make_task(client)
    assert client.put("/api/settings/personal", json={"show_stop_switch": True}).status_code == 200
    assert client.put("/api/settings/stop", json={"active": True}).status_code == 200
    message = "The emergency stop is on: pipeline processing is stopped. Switch it off to start executions."
    _refused(_run(client, task, pipeline_id=flow["id"]), 409, message)
    dry = client.post(f"/api/graphs/{flow['id']}/dry-run", json={"task_id": task["id"]})
    assert dry.status_code == 409
    assert EN["editor.dry_run.error_stopped"] in TEXT["pipelines-dry-run"]
    client.put("/api/settings/stop", json={"active": False})


def test_a_start_at_the_limit_is_queued_with_202_and_a_stop_cancels_it(client: TestClient) -> None:
    from tests.helpers import slow_pipeline

    slow = slow_pipeline(client)
    first, second = make_task(client), make_task(client)
    assert (
        client.put("/api/settings/personal", json={"max_parallel_executions": 1}).status_code == 200
    )
    assert _run(client, first, pipeline_id=slow["id"]).status_code == 201
    queued = _run(client, second, pipeline_id=slow["id"])
    assert (queued.status_code, queued.json()["status"], queued.json()["queue_position"]) == (
        202,
        "queued",
        1,
    )
    _refused(_run(client, second, pipeline_id=slow["id"]), 409, "The artifact is already queued")
    stopped = client.post(f"/api/tasks/{second['id']}/run/stop").json()
    assert (stopped["status"], stopped["note"]) == ("stopped", "Cancelled while queued")
    assert "Cancelled while queued" in TEXT["pipelines-starting"]
    # a dry run is never queued
    dry = client.post(f"/api/graphs/{slow['id']}/dry-run", json={"task_id": second["id"]})
    assert dry.status_code == 201
    client.post(f"/api/tasks/{first['id']}/run/stop")


def test_a_run_fails_with_the_messages_of_the_page(client: TestClient) -> None:
    # a Pipeline node without a pipeline
    empty = post(client, "/api/pipelines", name="Empty call")
    for edge in client.get(graph_url(empty)).json()["edges"]:
        client.delete(f"{graph_url(empty)}/edges/{edge['id']}")
    call = node(client, empty, "pipeline", name="Call")
    connect(client, empty, kind_of(client, empty, "trigger"), "out", call, "in")
    connect(client, empty, call, "out", kind_of(client, empty, "complete"), "in")
    run = start_and_wait(client, empty, title="x", status="failed")
    assert run["note"] == '"Call" has no pipeline chosen'
    assert '`"NAME" has no pipeline chosen`' in TEXT["pipelines-starting"]
    # an action whose On Pass leads nowhere
    flow = _flow(client, "No pass")
    for edge in client.get(graph_url(flow)).json()["edges"]:
        if edge["source_port"] == "pass":
            client.delete(f"{graph_url(flow)}/edges/{edge['id']}")
    run = start_and_wait(client, flow, title="x", status="failed")
    assert run["note"] == '"Def No pass" has no On Pass connection'
    assert '`"NAME" has no On Pass connection`' in TEXT["pipelines-order"]


def test_a_loop_without_an_exit_ends_at_the_limit_of_steps(client: TestClient) -> None:
    assert client.put("/api/settings/run-limits", json={"max_steps": 10}).status_code == 200
    flow = _flow(client, "Loop")
    action = flow["stages"][0][1]
    for edge in client.get(graph_url(flow)).json()["edges"]:
        if edge["source_port"] == "pass":
            client.delete(f"{graph_url(flow)}/edges/{edge['id']}")
    connect(client, flow, action, "pass", action, "in")
    run = start_and_wait(client, flow, title="x", status="failed")
    assert run["note"] == (
        "The pipeline does not come to an end: more than 10 steps (Settings > Personal > Execution)"
    )
    for page in ("pipelines-order", "pipelines-mistakes"):
        _quoted(
            page,
            "`The pipeline does not come to an end: more than N steps (Settings > Personal > Execution)`",
        )


# ── the way through a pipeline ───────────────────────────────────────


def _two_actions(client: TestClient) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """A stage with the actions ``Left`` and ``Right`` (each sets a variable), connected Left -> Right -> End, and no connection at First action."""

    def definition(name: str, node_name: str) -> dict[str, Any]:
        made = Example(
            name, Path("x"), f"Trigger.out -> {node_name}.in\n{node_name}.pass -> Output.pass", 1
        )
        made._settings[f"{node_name}.fields"] = f"{node_name.lower()} = yes"
        return build_action(client, made, {node_name: SET}, name)

    left, right = definition("Left", "First"), definition("Right", "Second")
    pipeline = post(client, "/api/pipelines", name="Left and right")
    for edge in client.get(graph_url(pipeline)).json()["edges"]:
        client.delete(f"{graph_url(pipeline)}/edges/{edge['id']}")
    stage = node(client, pipeline, "stage", name="Stage")
    # Right is made first and stands further to the right than Left
    a_right = node(client, pipeline, "action", stage_id=stage["id"], x=300, y=48)
    a_left = node(client, pipeline, "action", stage_id=stage["id"], x=24, y=48)
    link(client, pipeline, a_left, left)
    link(client, pipeline, a_right, right)
    connect(client, pipeline, kind_of(client, pipeline, "trigger"), "out", stage, "start")
    connect(client, pipeline, a_left, "pass", a_right, "in")
    connect(client, pipeline, a_right, "pass", stage, "end")
    connect(client, pipeline, stage, "end", kind_of(client, pipeline, "complete"), "in")
    return pipeline, stage, a_right


def test_the_first_action_is_the_connected_one_else_the_one_furthest_left(
    client: TestClient,
) -> None:
    pipeline, stage, a_right = _two_actions(client)
    run = start_and_wait(client, pipeline, title="Release notes")
    assert [s["node_name"] for s in run["node_results"] if s["kind"] == "set"] == [
        "First",
        "Second",
    ]
    assert "furthest to the left" in TEXT["pipelines-order"]
    # with a connection at First action only that action and what follows it run
    connect(client, pipeline, stage, "start", a_right, "in")
    run = start_and_wait(client, pipeline, title="Release notes")
    assert [s["node_name"] for s in run["node_results"] if s["kind"] == "set"] == ["Second"]
    assert "**First action**" in TEXT["pipelines-order"]


def test_an_action_without_a_definition_passes_at_once_and_leaves_no_step(
    client: TestClient,
) -> None:
    flow = build_pipeline(client, stages=1, name="Shell")
    run = start_and_wait(client, flow, title="x")
    assert run["node_results"] == []
    assert "passes at once and leaves no step" in TEXT["pipelines-order"]


def test_if_the_action_fails_decides_between_stop_continue_and_error_output(
    client: TestClient,
) -> None:
    found = _examples("pipelines-order")
    risky = build_action(client, found["risky"], {"Check": SET}, "Risky")
    reason = "Field 'x': ${var.missing}: variable 'missing' is not set"

    def flow(on_failure: str, **more: Any) -> dict[str, Any]:
        pipeline = build_pipeline(client, stages=1, name=f"Risky {on_failure}")
        action = pipeline["stages"][0][1]
        link(client, pipeline, action, risky)
        config = {"on_failure": on_failure, **more}
        client.patch(f"{graph_url(pipeline)}/nodes/{action['id']}", json={"config": config})
        return pipeline

    stopped = start_and_wait(client, flow("fail"), title="x", status="failed")
    assert stopped["note"] == f'"Risky" failed: {reason}'
    carried_on = start_and_wait(client, flow("continue"), title="x")
    assert step_of(carried_on, "Check")["outcome"] == "fail"
    # Error output without a connection at On Error: the failure is not caught
    uncaught = start_and_wait(client, flow("error_output"), title="x", status="failed")
    assert uncaught["note"] == f'"Risky" failed: {reason}'
    # Retry on fail: the reason says how often it was tried
    retried = start_and_wait(
        client,
        flow("fail", retry={"enabled": True, "max_tries": 2, "wait_ms": 0}),
        title="x",
        status="failed",
    )
    assert retried["note"] == f'"Risky" failed: {reason} (after 2 tries)'
    for fact in ("(after N tries)", '"NAME" failed: REASON'):
        assert fact in TEXT["pipelines-order"]


def test_the_error_output_of_an_action_switches_on_the_fail_output_of_its_definition(
    client: TestClient,
) -> None:
    pipeline, other = _flow(client, "Notice"), _flow(client, "Other use")
    shared = client.get(graph_url(pipeline)).json()["nodes"]
    definition_id = next(n["definition_id"] for n in shared if n["kind"] == "action")
    link(
        client, other, other["stages"][0][1], {"id": definition_id}
    )  # the definition has a second use
    action = pipeline["stages"][0][1]
    answer = client.patch(
        f"{graph_url(pipeline)}/nodes/{action['id']}",
        json={"config": {"on_failure": "error_output"}},
    ).json()
    assert answer["notices"] == [{"kind": "definition_on", "definition": "Def Notice", "uses": 1}]
    assert answer["definition_fail_enabled"] is True
    assert "Also switched on in the action" in EN["editor.sync.definition_on.one"]


def test_the_trigger_takes_at_most_thirty_inputs_with_names_of_letters_of_either_case(
    client: TestClient,
) -> None:
    flow = post(client, "/api/pipelines", name="Inputs")
    path = f"{graph_url(flow)}/nodes/{kind_of(client, flow, 'trigger')['id']}"

    def declare(*names: str) -> Any:
        fields = [{"name": n, "type": "text", "required": False} for n in names]
        return client.patch(path, json={"config": {"inputs": fields}})

    assert declare(*(f"input_{n}" for n in range(30))).status_code == 200
    assert declare(*(f"input_{n}" for n in range(31))).status_code == 422
    # ADR-186: a name holds letters of either case (the page says so); a sign such as - is no letter
    assert declare("Upper").status_code == 200
    assert declare("Up-per").status_code == 422
    assert declare("a" * 33).status_code == 422
    assert declare("a" * 32).status_code == 200


def test_a_stage_off_the_line_never_runs_and_a_second_connection_replaces_the_first(
    client: TestClient,
) -> None:
    pipeline = _flow(client, "Line")
    off = node(client, pipeline, "stage", name="Off the line")
    off_action = node(client, pipeline, "action", stage_id=off["id"], x=24, y=48)
    link(
        client,
        pipeline,
        off_action,
        build_action(client, _examples("pipelines-order")["greet"], {"Hello": SET}, "Off"),
    )
    run = start_and_wait(client, pipeline, title="x")
    assert [s["node_name"] for s in run["node_results"] if s["kind"] == "set"] == []
    # the run does not need a connection to the Complete to finish
    for edge in client.get(graph_url(pipeline)).json()["edges"]:
        if edge["target_id"] == kind_of(client, pipeline, "complete")["id"]:
            client.delete(f"{graph_url(pipeline)}/edges/{edge['id']}")
    start_and_wait(client, pipeline, title="x")
    # drawing a second connection from the same output replaces the first
    trigger = kind_of(client, pipeline, "trigger")
    connect(client, pipeline, trigger, "out", off, "start")
    edges = [
        e
        for e in client.get(graph_url(pipeline)).json()["edges"]
        if e["source_id"] == trigger["id"]
    ]
    assert [e["target_id"] for e in edges] == [off["id"]]


# ── draft, versions and publishing ───────────────────────────────────


def _findings(client: TestClient, graph: dict[str, Any]) -> list[tuple[str, str]]:
    answer = client.get(f"{graph_url(graph)}/check")
    assert answer.status_code == 200, answer.text
    return [(f["level"], f["message"]) for f in answer.json()["findings"]]


def _needs_who(client: TestClient) -> dict[str, Any]:
    made = Example("who", Path("x"), "Trigger.out -> Hello.in\nHello.pass -> Output.pass", 1)
    made._settings["Hello.fields"] = "m = ${input.who}"
    action = build_action(client, made, {"Hello": SET}, "Needs who")
    trigger = kind_of(client, action, "trigger")
    declared = [{"name": "who", "type": "text", "required": True}]
    client.patch(
        f"{graph_url(action)}/nodes/{trigger['id']}", json={"config": {"inputs": declared}}
    )
    return action


def test_the_check_before_publishing_says_what_the_page_says(client: TestClient) -> None:
    pipeline = build_pipeline(client, stages=1, name="Check")
    action = pipeline["stages"][0][1]
    link(client, pipeline, action, _needs_who(client))
    path = f"{graph_url(pipeline)}/nodes/{action['id']}"

    def given(**values: str) -> list[tuple[str, str]]:
        client.patch(path, json={"config": {"input_values": values}})
        return _findings(client, pipeline)

    assert _findings(client, pipeline) == [
        (
            "error",
            "'Needs who' needs the input 'who' (required) and it has no value here; give it one on this node",
        )
    ]
    assert given(who="${card.zzz}", other="x") == [
        ("error", "${card.zzz}: the artifact has no field 'zzz'"),
        ("warning", "'Needs who' gives a value to 'other', which the action does not declare"),
    ]
    assert given(who="${(Nope).output}") == [("error", "${(Nope).output}: no node is named 'Nope'")]
    assert given(who="Ada") == []
    shown = TEXT["pipelines-versions"]
    for message in (
        "`${card.zzz}: the artifact has no field 'zzz'`",
        "`${(Nope).output}: no node is named 'Nope'`",
        "`'NAME' needs the input 'who' (required) and it has no value here; give it one on this node`",
        "`'NAME' gives a value to 'x', which the action does not declare`",
    ):
        assert message in shown, message


def test_publishing_asks_for_an_acknowledgement_over_problems_and_never_over_a_secret(
    client: TestClient,
) -> None:
    pipeline = build_pipeline(client, stages=1, name="Publish")
    action = pipeline["stages"][0][1]
    link(client, pipeline, action, _needs_who(client))
    refused = client.post(f"{graph_url(pipeline)}/publish")
    assert refused.status_code == 409
    assert refused.json()["detail"] == (
        "The check found 1 thing(s) to look at before publishing; publish again with acknowledge to publish anyway"
    )
    _on_page("pipelines-versions", refused.json()["detail"])
    assert (
        client.post(f"{graph_url(pipeline)}/publish", json={"acknowledge": True}).status_code == 200
    )


@pytest.fixture
def secured(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    """An instance with an access token and a secret key of its own, where the credential store works (as ``tests/test_plaintext_secret_check.py``)."""
    token = "pipelines-chapter-token-" + "x" * 20
    settings = migrated_settings.model_copy(
        update={"api_token": token, "secret_key": "k" * 40, "http_allow_private_networks": True}
    )
    with TestClient(_create_app(settings), headers={"Authorization": f"Bearer {token}"}) as client:
        yield client


def test_a_secret_in_plain_text_in_a_node_of_a_definition_is_never_published(
    secured: TestClient,
) -> None:
    client = secured
    assert client.put(
        "/api/secrets/SERVICE_KEY", json={"value": "Zx9-stored-VALUE-4711"}
    ).status_code in (200, 201)
    definition = post(client, "/api/actions", name="Calls")
    item = node(
        client,
        definition,
        "http",
        name="Call",
        config={"url": "http://example.test/?key=Zx9-stored-VALUE-4711"},
    )
    connect(client, definition, kind_of(client, definition, "trigger"), "out", item, "in")
    for body in (None, {"acknowledge": True}):
        blocked = client.post(f"{graph_url(definition)}/publish", json=body)
        assert blocked.status_code == 409, blocked.text
        assert blocked.json()["code"] == "secret_in_plaintext", blocked.text
    _on_page("pipelines-versions", EN["graph_versions.blocked_message"].replace("{count}", "1"))


def test_a_mock_is_a_warning_when_its_action_definition_is_published(client: TestClient) -> None:
    definition = post(client, "/api/actions", name="Mocked")
    item = node(client, definition, "http", name="Call", config={"url": "http://example.test/"})
    connect(client, definition, kind_of(client, definition, "trigger"), "out", item, "in")
    mock = {"enabled": True, "outcome": "pass", "output": "ok", "data": {}}
    assert (
        client.patch(f"{graph_url(definition)}/nodes/{item['id']}", json={"mock": mock}).status_code
        == 200
    )
    assert (
        "warning",
        "1 mock(s) are set in this draft; they are not published and a real run never uses them",
    ) in _findings(client, definition)
    _quoted(
        "pipelines-dry-run",
        '"N mock(s) are set in this draft; they are not published and a real run never uses them"',
    )


def test_versions_are_numbered_frozen_and_only_what_runs_counts(client: TestClient) -> None:
    pipeline = _flow(client, "Versions")
    path = graph_url(pipeline)
    assert client.get(f"{path}/versions").json() == []
    assert client.post(f"{path}/draft/discard").json()["detail"] == (
        "Nothing is published yet: there is no version to go back to"
    )
    assert client.post(f"{path}/publish").status_code == 200
    again = client.post(f"{path}/publish")
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "Nothing changed since version 1: there is nothing new to publish",
    )
    # moving a node is no change; a new stage is
    stage = pipeline["stages"][0][0]
    client.patch(f"{path}/nodes/{stage['id']}", json={"x": 500.0, "y": 90.0})
    assert client.get(path).json()["graph"]["draft_changed"] is False
    assert client.post(f"{path}/publish").status_code == 409
    extra = node(client, pipeline, "stage", name="Extra")
    assert client.get(path).json()["graph"]["draft_changed"] is True
    listed = client.get("/api/pipelines").json()[0]
    assert (listed["published_version"], listed["draft_changed"]) == (1, True)
    # discard: the draft becomes version 1 again
    assert client.post(f"{path}/draft/discard").status_code == 200
    assert extra["id"] not in [n["id"] for n in client.get(path).json()["nodes"]]
    equal = client.post(f"{path}/draft/discard")
    assert equal.json()["detail"] == "The draft equals version 1: there is nothing to discard"
    # publish again: a new version with the old content; the one in use is refused
    second = node(client, pipeline, "stage", name="Second")
    connect(
        client, pipeline, pipeline["stages"][0][0], "end", second, "start"
    )  # on the line: the check has nothing to say
    assert client.post(f"{path}/publish").json()["version"]["number"] == 2
    back = client.post(f"{path}/versions/1/republish").json()["version"]
    assert (back["number"], back["source_number"], back["current"]) == (3, 1, True)
    refused = client.post(f"{path}/versions/3/republish")
    assert refused.json()["detail"] == "Version 3 is the published one already"
    assert (
        client.post(f"{path}/versions/9/republish").json()["detail"] == "Version 9 does not exist"
    )
    rows = client.get(f"{path}/versions").json()
    assert [(v["number"], v["current"]) for v in rows] == [(3, True), (2, False), (1, False)]
    for message in (
        "Nothing changed since version 1: there is nothing new to publish",
        "Nothing is published yet: there is no version to go back to",
        "The draft equals version 1: there is nothing to discard",
        "Version 3 is the published one already",
    ):
        _on_page("pipelines-versions", message)


def test_a_running_execution_keeps_its_version_and_a_definition_runs_its_newest_version(
    client: TestClient,
) -> None:
    from tests.helpers import slow_pipeline

    slow = slow_pipeline(client)
    assert client.post(f"{graph_url(slow)}/publish").status_code == 200
    task = make_task(client)
    assert _run(client, task, pipeline_id=slow["id"]).status_code == 201
    later = node(client, slow, "stage", name="Later")  # a change of the draft ...
    connect(
        client, slow, slow["stages"][0][0], "end", later, "start"
    )  # (on the line: the check has nothing to say)
    assert client.post(f"{graph_url(slow)}/publish").json()["version"]["number"] == 2
    listed = client.get(f"/api/tasks/{task['id']}/executions").json()["items"]
    assert (listed[0]["pipeline_version"], listed[0]["pipeline_current_version"]) == (1, 2)
    client.post(f"/api/tasks/{task['id']}/run/stop")
    wait_for_run(client, task, "stopped")
    # a start now reads version 2
    assert _run(client, task, pipeline_id=slow["id"]).status_code == 201
    listed = client.get(f"/api/tasks/{task['id']}/executions").json()["items"]
    assert listed[0]["pipeline_version"] == 2
    client.post(f"/api/tasks/{task['id']}/run/stop")
    wait_for_run(client, task, "stopped")
    # a pipeline names its definitions, not their versions
    found = _examples("pipelines-order")
    greet = build_action(client, found["greet"], {"Hello": SET}, "Greet")
    assert client.post(f"{graph_url(greet)}/publish").status_code == 200
    flow = build_pipeline(client, stages=1, name="Names")
    link(client, flow, flow["stages"][0][1], greet)
    assert client.post(f"{graph_url(flow)}/publish").status_code == 200
    first = start_and_wait(client, flow, title="Release notes")
    assert step_of(first, "Hello")["output"] == '{"message":"Hello from Release notes"}'
    changed = kind_of(client, greet, "set")
    client.patch(
        f"{graph_url(greet)}/nodes/{changed['id']}",
        json={"config": {"fields": "message = Changed"}},
    )
    assert client.post(f"{graph_url(greet)}/publish").json()["version"]["number"] == 2
    second = start_and_wait(client, flow, title="Release notes")  # the pipeline is still version 1
    assert step_of(second, "Hello")["output"] == '{"message":"Changed"}'
    assert client.get(f"{graph_url(flow)}/versions").json()[0]["number"] == 1
    assert "runs version 5 of it" in TEXT["pipelines-versions"]


def test_a_rerun_needs_a_published_version(client: TestClient) -> None:
    flow = _flow(client, "Rerun")
    task = make_task(client)
    _run(client, task, pipeline_id=flow["id"])
    wait_for_run(client, task, "done")
    execution = client.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]
    answer = client.post(f"/api/executions/{execution['id']}/rerun")
    assert (answer.status_code, answer.json()["detail"]) == (
        409,
        '"Rerun" has never been published: a rerun runs the published version, so publish it first',
    )
    _on_page("pipelines-versions", answer.json()["detail"].replace('"Rerun"', '"NAME"'))
    assert client.post(f"{graph_url(flow)}/publish").status_code == 200
    again = client.post(f"/api/executions/{execution['id']}/rerun")
    assert again.status_code == 201
    wait_for_run(client, task, "done")
    items = client.get(f"/api/tasks/{task['id']}/executions").json()["items"]
    assert (items[0]["number"], items[0]["pipeline_version"]) == (2, 1)


def test_a_dry_run_check_names_the_node_and_the_problem(client: TestClient) -> None:
    made = Example("zzz", Path("x"), "Trigger.out -> Hello.in\nHello.pass -> Output.pass", 1)
    made._settings["Hello.fields"] = "m = ${card.zzz}"
    action = build_action(client, made, {"Hello": SET}, "Hello")
    flow = build_pipeline(client, stages=1, name="Problem")
    link(client, flow, flow["stages"][0][1], action)
    task = make_task(client)
    problems = client.post(
        f"/api/graphs/{flow['id']}/dry-run/check", json={"task_id": task["id"]}
    ).json()["problems"]
    assert problems == ["Hello: ${card.zzz}: the artifact has no field 'zzz'"]
    # the same dry run of what is published passes: the published version of nothing is the draft, so publish it first
    assert EN["editor.dry_run.check_problems"] in TEXT["pipelines-dry-run"]
    assert EN["editor.dry_run.check_ok"] in TEXT["pipelines-dry-run"]


def test_observe_makes_every_run_a_dry_run_until_it_ends(client: TestClient) -> None:
    flow = _flow(client, "Observed")
    put = client.put(
        f"/api/pipelines/{flow['id']}/observe", json={"enabled": True, "runs": 1, "publish": True}
    )
    assert put.status_code == 200, put.text
    task = make_task(client)
    assert _run(client, task, pipeline_id=flow["id"]).json()["observed"] is True
    run = wait_for_run(client, task, "done")
    assert (run["dry_run"], run["observed"]) == (True, True)
    listed = client.get("/api/pipelines").json()[0]
    assert listed["observe"] == "ended"
    ended = _run(client, task, pipeline_id=flow["id"])
    message = "Observation of the pipeline 'Observed' has ended: 1 of 1 runs were observed. Decide: observe it again or release it to run for real."
    assert (ended.status_code, ended.json()["detail"]) == (409, message)
    _on_page(
        "pipelines-dry-run", message.replace("'Observed'", "'NAME'").replace("1 of 1", "3 of 3")
    )
    assert client.post(f"/api/pipelines/{flow['id']}/observe/release").status_code == 200
    assert _run(client, task, pipeline_id=flow["id"]).json()["observed"] is False
    for limit in ({"days": 366}, {"runs": 100001}):
        refused = client.put(
            f"/api/pipelines/{flow['id']}/observe", json={"enabled": True, **limit}
        )
        assert refused.status_code == 422


def test_a_start_by_the_rest_interface_is_recorded_as_api_and_a_dry_run_there_reads_the_published_version(
    secured: TestClient,
) -> None:
    client = secured
    flow = _flow(client, "Rest")
    task = make_task(client)
    started = client.post(
        f"/api/v1/artifacts/{task['number']}/run", json={"pipeline_id": flow["id"]}
    )
    assert (started.status_code, started.json()["started_by"]) == (201, "api")
    wait_for_run(client, task, "done")
    assert client.post(f"{graph_url(flow)}/publish").status_code == 200
    node(client, flow, "stage", name="Only in the draft")
    dry = client.post(
        f"/api/v1/graphs/{flow['id']}/dry-run", json={"task_id": task["id"]}
    )  # the published version unless asked for the draft
    assert dry.status_code == 201
    wait_for_run(client, task, "done")
    editor = client.post(f"/api/graphs/{flow['id']}/dry-run", json={"task_id": task["id"]})
    assert editor.status_code == 201
    wait_for_run(client, task, "done")
    versions = [
        e["pipeline_version"]
        for e in client.get(f"/api/tasks/{task['id']}/executions").json()["items"]
    ]
    assert versions[:2] == [
        0,
        1,
    ]  # newest first: the editor's dry run read the draft, the v1 one the published version
    page = TEXT["pipelines-starting"]
    for fact in ("POST /api/v1/artifacts/REF/run", "`api`", "`mcp`", "`system`", "`user`"):
        assert fact in page
    assert "POST /api/v1/graphs/REF/dry-run" in TEXT["pipelines-dry-run"]
    assert "POST /api/graphs/REF/dry-run" in TEXT["pipelines-dry-run"]


def test_nothing_but_the_ways_of_the_page_starts_a_pipeline(client: TestClient) -> None:
    """The page says that a lane, a schedule or a webhook starts nothing: the lane rules have no action that starts, and no such route exists."""
    from openartifact.tasks.card_rules import ACTIONS

    assert not {n for n in ACTIONS if "start" in n or "run" in n or "pipeline" in n}
    paths = " ".join(str(getattr(route, "path", "")) for route in client.app.routes).lower()  # type: ignore[attr-defined]
    for word in ("webhook", "schedule", "cron", "trigger"):
        assert word not in paths, word
    assert not (ROOT / "openartifact" / "engine" / "scheduler.py").exists()


# ── the pipelines page ───────────────────────────────────────────────


def test_a_new_pipeline_is_born_with_a_trigger_and_a_complete_and_has_the_limits_of_the_page(
    client: TestClient,
) -> None:
    page_tags(
        client, "pipelines", "a" * 32, *(f"t{n}" for n in range(20))
    )  # the pool of the page (ADR-176)
    flow = post(
        client, "/api/pipelines", name="  First pipeline  ", description="x" * 1000, tags=["a" * 32]
    )
    detail = client.get(graph_url(flow)).json()
    assert flow["name"] == "First pipeline"  # spaces at both ends are cut off
    assert [n["kind"] for n in detail["nodes"]] == ["trigger", "complete"]
    assert len(detail["edges"]) == 1  # connected
    assert detail["graph"]["published_version"] is None
    for body in (
        {"name": ""},
        {"name": "x" * 256},
        {"name": "ok", "description": "x" * 1001},
        {"name": "ok", "tags": [f"t{n}" for n in range(21)]},
        {"name": "ok", "tags": ["a" * 33]},
    ):
        assert client.post("/api/pipelines", json=body).status_code == 422, body
    assert client.post("/api/pipelines", json={"name": "x" * 255}).status_code == 201
    assert (
        client.post(
            "/api/pipelines", json={"name": "ok", "tags": [f"t{n}" for n in range(20)]}
        ).status_code
        == 201
    )


def test_two_pipelines_may_share_a_name_and_the_address_follows_the_name(
    client: TestClient,
) -> None:
    first = post(client, "/api/pipelines", name="Release")
    second = _flow(client, "Release")
    assert (first["slug"], second["slug"]) == ("release", "release-2")
    task = make_task(client)
    ran = post(client, f"/api/tasks/{task['id']}/run", pipeline_id=second["id"])
    assert ran["pipeline_name"] == "Release"
    renamed = client.patch(graph_url(second), json={"name": "Other"}).json()
    assert renamed["slug"] == "other"
    wait_for_run(client, task, "done")
    executions = client.get(f"/api/tasks/{task['id']}/executions").json()["items"]
    assert (
        executions[0]["pipeline_name"] == "Release"
    )  # an execution keeps the name it started with
    assert client.get(f"/api/tasks/{task['id']}").json()["pipeline_id"] == second["id"]
    assert "`-2`" in TEXT["pipelines-page"]


def test_the_list_orders_filters_and_searches_as_the_page_says(client: TestClient) -> None:
    page_tags(client, "pipelines", "x")
    post(client, "/api/pipelines", name="Beta", tags=["x"], description="finds me")
    post(client, "/api/pipelines", name="Alpha")
    names = [g["name"] for g in client.get("/api/pipelines").json()]
    assert names == ["Alpha", "Beta"]  # the one changed last first
    assert [g["name"] for g in client.get("/api/pipelines?q=finds").json()] == ["Beta"]
    assert [g["name"] for g in client.get("/api/pipelines?tag=x").json()] == ["Beta"]
    # the list bar's orders (ADR-176 addendum 2), filtered and ordered on the server; AND over tags, and the status
    assert [g["name"] for g in client.get("/api/pipelines?sort=name_desc").json()] == [
        "Beta",
        "Alpha",
    ]
    assert [g["name"] for g in client.get("/api/pipelines?tag=x&status=published").json()] == []
    for word in (
        "**Changed, newest first**",
        "**Name A–Z**",
        "**Name Z–A**",
        "**Most nodes**",
        "**Published**",
        "**Unpublished**",
        "**Reset**",
    ):
        assert word in TEXT["pipelines-page"]


def test_deleting_a_pipeline_leaves_the_cards_the_executions_and_the_callers_without_it(
    client: TestClient,
) -> None:
    inner = _flow(client, "Inner")
    outer = post(client, "/api/pipelines", name="Outer")
    for edge in client.get(graph_url(outer)).json()["edges"]:
        client.delete(f"{graph_url(outer)}/edges/{edge['id']}")
    call = node(client, outer, "pipeline", name="Call")
    link(client, outer, call, inner)
    connect(client, outer, kind_of(client, outer, "trigger"), "out", call, "in")
    connect(client, outer, call, "out", kind_of(client, outer, "complete"), "in")
    task = make_task(client)
    _run(client, task, pipeline_id=inner["id"])
    wait_for_run(client, task, "done")
    usage = client.get(f"{graph_url(inner)}/uses").json()
    assert [(u["kind"], u["name"]) for u in usage["uses"]] == [("pipeline", "Outer")]
    assert (usage["artifacts"], usage["executions"]) == (1, 1)
    assert client.delete(graph_url(inner)).status_code == 204
    assert "Def Inner" in [
        a["name"] for a in client.get("/api/actions").json()
    ]  # the definitions stay
    assert client.get(f"/api/tasks/{task['id']}").json()["pipeline_id"] is None
    _refused(_run(client, task), 422, "Choose a pipeline first")
    assert len(client.get(f"/api/tasks/{task['id']}/executions").json()["items"]) == 1
    other = make_task(client)
    run = _run(client, other, pipeline_id=outer["id"])
    assert run.status_code == 201
    failed = wait_for_run(client, other, "failed")
    assert failed["note"] == '"Call" has no pipeline chosen'
    changes = client.get(f"{graph_url(outer)}/changes").json()
    assert changes  # the tab Changes has entries
    for fact in ("**Artifacts in it**", "**Runs**", "**Used by**", "**Called by**"):
        assert fact in TEXT["pipelines-page"]


def test_the_changes_of_a_pipeline_name_what_was_done(client: TestClient) -> None:
    flow = post(client, "/api/pipelines", name="Logged")
    client.patch(graph_url(flow), json={"name": "Renamed"})
    new = node(client, flow, "stage", name="New stage")
    connect(
        client, flow, kind_of(client, flow, "trigger"), "out", new, "start"
    )  # on the line: the check has nothing to say
    client.post(f"{graph_url(flow)}/publish")
    client.post(f"/api/pipelines/{flow['id']}/versions/1/republish")
    listed = client.get(f"{graph_url(flow)}/changes").json()
    items = listed["items"] if isinstance(listed, dict) else listed
    kinds = {c.get("kind") or c.get("action") for c in items}
    assert {"created", "renamed", "published"} <= kinds, kinds


# ── what the pages call things is what the application calls them ────

#: The words and sentences of the interface that a page quotes, by page. Each must be a text of the English interface (a ``{placeholder}`` stands for
#: whatever the page shows in its place) and must stand on the page as it is.
UI: dict[str, tuple[str, ...]] = {
    "pipelines-page": (
        "No pipelines yet. Create the first one to start designing it.",
        "Pipelines could not be loaded.",
        "Search pipelines …",
        "Changed, newest first",
        "Name A–Z",
        "Name Z–A",
        "Most nodes",
        "Manage tags",
        "Published",
        "Unpublished",
        "Per page",
        "Cards",
        "Overview",
        "Versions",
        "Changes",
        "Usage",
        "Properties",
        "Used by",
        "Called by",
        "Artifacts in it",
        "Not used anywhere yet.",
        "Back to the draft",
        "Publish again",
        "Draft has changes",
        "v3 published",
        "Observing",
        "Starts refused",
        "New pipeline",
        "Edit pipeline",
        "Delete pipeline",
        'Delete "NAME" with all its stages and actions? This cannot be undone.',
    ),
    "pipelines-editor": (
        "Pipeline tools",
        "Pipeline canvas",
        "Add to the canvas",
        "All pipelines",
        "Back to pipeline",
        "Zoom out",
        "Zoom in",
        "Fit",
        "Search nodes…",
        "No node matches.",
        "Add to stage",
        "Discard changes?",
        "What you changed in this window is not saved and will be lost.",
        "The changes could not be saved.",
        "The draft was changed by NAME.",
        "Refresh",
        "Disconnected 1 connection (Flow › Stage 1 › Action).",
        "This pipeline or action does not exist.",
        "The editor could not be loaded.",
        "The trigger, the output and the end cannot be deleted.",
        "Stage – Prepare",
    ),
    "pipelines-nodes": (
        "The trigger, the output and the end cannot be deleted.",
        "Not defined",
        "Not chosen",
        "Empty action",
        "Max. tries",
        "Wait between tries",
        "Calls",
        "True or false",
        "List of texts",
        "Also switched on in the action 'NAME'; it applies to N other use.",
    ),
    "pipelines-order": ("Max. tries", "Wait between tries"),
    "pipelines-versions": (
        "Publish the draft as a new version? Executions that start from now on use it.",
        "Nothing is published: executions run the draft.",
        "The draft equals the published version 3.",
        "The draft differs from the published version 3: executions use version 3 until the draft is published.",
        "The check found 2 error(s) and 0 warning(s) in the draft. An error cannot work and fails a run where it is; a warning may not work. Publish anyway, or cancel and keep editing?",
        "Publish anyway",
        "A secret is written in plain text",
        "Discard the draft? The changes since version 3 are lost; the draft becomes version 3 again.",
        "Showing version 2, read-only.",
        "Publish version 2 again? This makes a new version with its content; the history stays as it is, the draft is not changed.",
        "In use",
        "Published by User",
        "Rollback to version 2, published by User",
        "Discard draft",
    ),
    "pipelines-dry-run": (
        "Nothing in the way.",
        "This would not start:",
        "Checking...",
        "Start dry run",
        "Test card",
        "Save as test case",
        "Delete test case",
        "All dry runs in the history",
        "The emergency stop is on, nothing can be started.",
        "This card is being processed right now. Try again when it is done.",
        "The dry run could not be started.",
        "Mock active",
        "Use the result of the last run",
        "Applies when you publish.",
        "Stop after (days)",
        "Stop after (runs)",
        "No limit",
        "Observe again",
        "Stop observing",
    ),
    "pipelines-starting": ("Cancelled while queued",),
}


def _is_ui_text(phrase: str) -> bool:
    for value in EN.values():
        pattern = re.escape(value)
        pattern = re.sub(r"\\\{[a-z_0-9]+\\\}", ".+?", pattern)
        if re.fullmatch(pattern, phrase):
            return True
    return False


@pytest.mark.parametrize("page", sorted(UI))
def test_the_words_a_page_quotes_are_the_words_of_the_interface(page: str) -> None:
    for phrase in UI[page]:
        assert phrase in TEXT[page], f"{page} does not say: {phrase}"
        # the page says NAME or a number where the interface has a name or a number
        assert _is_ui_text(phrase) or _is_ui_text(re.sub(r"\bNAME\b", "x", phrase)), phrase


def test_the_five_nodes_have_the_labels_and_ports_the_pages_give() -> None:
    nodes_page = TEXT["pipelines-nodes"]
    found = {}
    for kind in ("trigger", "stage", "action", "pipeline", "complete"):
        found[kind] = yaml.safe_load((NODES / f"{kind}.yaml").read_text(encoding="utf-8"))
        assert found[kind]["label"] in nodes_page
        assert found[kind].get("scopes", True)
    ports = {
        kind: (
            [(p["name"], p["label"]) for p in spec.get("ports", {}).get("inputs", [])],
            [(p["name"], p["label"]) for p in spec.get("ports", {}).get("outputs", [])],
        )
        for kind, spec in found.items()
    }
    assert ports == {
        "trigger": ([], [("out", "Next")]),
        "stage": (
            [("start", "Start"), ("end", "End")],
            [("start", "First action"), ("end", "Next")],
        ),
        "action": ([("in", "Input")], [("pass", "On Pass"), ("error", "On Error")]),
        "pipeline": ([("in", "Input")], [("out", "Next")]),
        "complete": ([("in", "Input")], []),
    }
    for label in ("Next", "Start", "End", "First action", "Input", "On Pass", "On Error"):
        assert f"**{label}**" in nodes_page
    # the settings the page names: the Trigger's Inputs, the Action's three, the Pipeline's Inputs, the Complete's Outputs
    settings = {
        kind: [s.get("label") for s in found[kind].get("settings", [])]
        for kind in ("trigger", "action", "pipeline", "complete")
    }
    assert settings["trigger"] == ["Inputs"]
    assert settings["action"] == ["If the action fails", "Retry on fail", "Inputs"]
    assert settings["pipeline"] == ["Inputs"]
    assert settings["complete"] == ["Outputs"]
    assert [s["use"] for s in found["action"]["settings"][:2]] == ["on_failure", "retry"]
    assert [s["label"] for s in found["action"]["settings"][:2]] == [
        "If the action fails",
        "Retry on fail",
    ]
    assert found["action"]["ports"]["outputs"][1]["visible_when"] == {
        "setting": "on_failure",
        "equals": "error_output",
    }
    for key, label in (
        ("fail", "Stop the run"),
        ("continue", "Continue"),
        ("error_output", "Error output"),
    ):
        shared = yaml.safe_load((NODES / "_shared.yaml").read_text(encoding="utf-8"))
        assert shared["settings"]["on_failure"]["option_labels"][key] == label
    # only these five kinds are a pipeline's own (the If, the Switch and the Timer also have a place in it, between the actions of a stage and
    # between the stages: their manifests name it, ADR-168), and Stage and Pipeline are in the group Structure
    scoped = sorted(
        path.stem
        for path in NODES.glob("*.yaml")
        if "pipeline" in (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("scopes", [])
    )
    assert scoped == ["action", "complete", "if", "pipeline", "stage", "switch", "timer", "trigger"]
    for kind in ("stage", "pipeline"):
        assert found[kind]["menu"]["group"] == "Structure"
    assert [found[k].get("fixed", False) for k in ("trigger", "complete")] == [True, True]
