"""Inputs and outputs of actions (ADR-083): what an action takes and hands back, by the node that runs it.

A definition declares its inputs on its Trigger and its outputs on its Output; the action node in a pipeline maps the inputs and later
nodes read the outputs by the id of that node (ADR-082), so one definition placed three times gives three independent results.
"""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine.context import INPUTS_LIMIT_BYTES, ContextError, bind_given
from openartifact.graph.node_types import SettingError, node_type
from tests.helpers import (
    connect,
    graph_url,
    kind_of,
    make_task,
    node,
    post,
    run_of,
    wait_for_run,
)


@pytest.fixture
def ctx_client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"http_allow_private_networks": True})
    with TestClient(_create_app(settings)) as client:
        yield client


def _declare(
    client: TestClient,
    definition: dict[str, Any],
    inputs: list[dict[str, Any]] | None,
    outputs: list[dict[str, Any]] | None,
) -> None:
    for kind, key, value in (("trigger", "inputs", inputs), ("output", "outputs", outputs)):
        if value is None:
            continue
        found = kind_of(client, definition, kind)
        response = client.patch(
            f"{graph_url(definition)}/nodes/{found['id']}", json={"config": {key: value}}
        )
        assert response.status_code == 200, response.text


def _greeting_action(
    client: TestClient,
    inputs: list[dict[str, Any]] | None = None,
    outputs: list[dict[str, Any]] | None = None,
    fields: str = "greeting = Hello ${input.who} x${input.times}",
) -> dict[str, Any]:
    """trigger -> Edit Fields -> output, with the inputs and outputs declared."""
    action = post(client, "/api/actions", name="Greet")
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    step = node(client, action, "set", name="Say", config={"fields": fields})
    connect(client, action, trigger, "out", step, "in")
    connect(client, action, step, "pass", output, "pass")
    _declare(client, action, inputs, outputs)
    return action


INPUTS = [
    {"name": "who", "type": "text", "required": True},
    {"name": "times", "type": "number", "required": False, "default": "2"},
]
OUTPUTS = [
    {"name": "greeting", "type": "text", "value": "${var.greeting}"},
    {"name": "count", "type": "number", "value": "${input.times}"},
]


def _stage_with(
    client: TestClient, definition: dict[str, Any], mappings: list[dict[str, str] | str]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """A pipeline with one stage that places ``definition`` once per entry of ``mappings`` (a dict of input values, or a text for
    the input ``who`` in which ``{0}``, ``{1}`` stand for ``node:<id>`` of the placements before it), in a row."""
    pipeline = post(client, "/api/pipelines", name="Flow")
    trigger, complete = kind_of(client, pipeline, "trigger"), kind_of(client, pipeline, "complete")
    stage = node(client, pipeline, "stage", name="Stage")
    connect(client, pipeline, trigger, "out", stage, "start")
    connect(client, pipeline, stage, "end", complete, "in")
    placed: list[dict[str, Any]] = []
    previous, port = stage, "start"
    for entry in mappings:
        action = node(client, pipeline, "action", stage_id=stage["id"], x=24, y=48)
        connect(client, pipeline, previous, port, action, "in")
        previous, port = action, "pass"
        values = (
            entry
            if isinstance(entry, dict)
            else {"who": entry.format(*[f"node:{p['id']}" for p in placed])}
        )
        response = client.patch(
            f"{graph_url(pipeline)}/nodes/{action['id']}",
            json={"definition_id": definition["id"], "config": {"input_values": values}},
        )
        assert response.status_code == 200, response.text
        placed.append(action)
    connect(client, pipeline, previous, port, stage, "end")
    return pipeline, placed


def _run(client: TestClient, pipeline: dict[str, Any], status: str = "done") -> dict[str, Any]:
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, status)
    execution_id = run_of(client, task)["execution_id"]
    detail = client.get(f"/api/tasks/{task['id']}/executions/{execution_id}").json()
    assert isinstance(detail, dict)
    return detail


def test_one_definition_placed_three_times_gives_three_independent_outputs(
    ctx_client: TestClient,
) -> None:
    definition = _greeting_action(ctx_client, INPUTS, OUTPUTS)
    pipeline, placed = _stage_with(
        ctx_client,
        definition,
        [
            {"who": "Ann"},
            {"who": "Bob", "times": "5"},
            "${{{0}.data.greeting}} / ${{{1}.data.greeting}}",  # the outputs of the first two, by their ids
        ],
    )
    nodes = _run(ctx_client, pipeline)["context"]["nodes"]
    by_id = {entry["id"]: entry for entry in nodes.values() if "id" in entry}
    assert by_id[placed[0]["id"]]["data"] == {"greeting": "Hello Ann x2", "count": 2}
    assert by_id[placed[1]["id"]]["data"] == {"greeting": "Hello Bob x5", "count": 5}
    assert by_id[placed[2]["id"]]["data"]["greeting"] == (
        "Hello Hello Ann x2 / Hello Bob x5 x2"  # inputs of the third: both earlier outputs
    )
    assert all(by_id[p["id"]]["success"] for p in placed)


def test_a_required_input_without_a_value_fails_the_run_and_names_the_input(
    ctx_client: TestClient,
) -> None:
    definition = _greeting_action(ctx_client, INPUTS, OUTPUTS)
    pipeline, _ = _stage_with(ctx_client, definition, [{"times": "3"}])
    run = _run(ctx_client, pipeline, "failed")
    assert run["note"] == "\"Greet\" failed: Greet: input 'who' is required and has no value"


def test_a_value_that_does_not_fit_the_type_fails_with_the_input_and_the_value(
    ctx_client: TestClient,
) -> None:
    definition = _greeting_action(ctx_client, INPUTS, OUTPUTS)
    pipeline, _ = _stage_with(ctx_client, definition, [{"who": "Ann", "times": "many"}])
    run = _run(ctx_client, pipeline, "failed")
    assert (
        run["note"]
        == "\"Greet\" failed: Greet: input 'times': 'times' must be a number, not 'many'"
    )


def test_the_default_of_an_input_applies_when_nothing_is_mapped(ctx_client: TestClient) -> None:
    definition = _greeting_action(ctx_client, INPUTS, OUTPUTS)
    pipeline, placed = _stage_with(ctx_client, definition, [{"who": "Ann"}])
    nodes = _run(ctx_client, pipeline)["context"]["nodes"]
    entry = next(e for e in nodes.values() if e.get("id") == placed[0]["id"])
    assert entry["data"] == {"greeting": "Hello Ann x2", "count": 2}


def test_an_unknown_input_reference_fails_the_node_and_lists_the_inputs(
    ctx_client: TestClient,
) -> None:
    definition = _greeting_action(ctx_client, INPUTS, OUTPUTS, fields="greeting = ${input.nobody}")
    pipeline, _ = _stage_with(ctx_client, definition, [{"who": "Ann"}])
    run = _run(ctx_client, pipeline, "failed")
    assert "there is no input 'nobody' here (the inputs are: who, times)" in str(run["note"])


def test_an_output_that_cannot_be_worked_out_fails_the_action_and_names_the_output(
    ctx_client: TestClient,
) -> None:
    broken = [{"name": "missing", "type": "text", "value": "${var.not_set}"}]
    definition = _greeting_action(ctx_client, INPUTS, broken)
    pipeline, _ = _stage_with(ctx_client, definition, [{"who": "Ann"}])
    run = _run(ctx_client, pipeline, "failed")
    assert "output 'missing': ${var.not_set}: variable 'not_set' is not set" in str(run["note"])


def test_the_step_of_an_output_that_cannot_be_worked_out_carries_the_reason(
    ctx_client: TestClient,
) -> None:
    broken = [{"name": "missing", "type": "text", "value": "${var.not_set}"}]
    definition = _greeting_action(ctx_client, INPUTS, broken)
    pipeline, _ = _stage_with(ctx_client, definition, [{"who": "Ann"}])
    run = _run(ctx_client, pipeline, "failed")
    flow = ctx_client.get(f"/api/tasks/{run['task_id']}/executions/{run['id']}/flow").json()
    (failed,) = [step for step in flow["steps"] if step["outcome"] == "fail"]
    assert failed["kind"] == "output"  # the page shows the reason at this node
    assert failed["reason"] == "output 'missing': ${var.not_set}: variable 'not_set' is not set"
    assert failed["error_kind"] == "invalid_input"


def test_a_definition_without_a_contract_runs_as_before_and_leaves_no_result_of_its_node(
    ctx_client: TestClient,
) -> None:
    definition = _greeting_action(ctx_client, None, None, fields="greeting = plain")
    pipeline, placed = _stage_with(ctx_client, definition, [{}])
    nodes = _run(ctx_client, pipeline)["context"]["nodes"]
    assert list(nodes) == ["Say"]  # only the node inside; the action node has no entry
    assert not any(e.get("id") == placed[0]["id"] for e in nodes.values())


def test_the_settings_of_the_contract_say_what_is_wrong() -> None:
    with pytest.raises(SettingError, match="Field 1 has no option 'type2'"):
        node_type("trigger").merge_config(None, {"inputs": [{"name": "a", "type2": "x"}]})
    with pytest.raises(SettingError, match="Field 'a': the value is a text of at most 100000"):
        node_type("output").merge_config(None, {"outputs": [{"name": "a", "value": "x" * 100_001}]})
    with pytest.raises(
        SettingError, match="'input_values': The name 'beta!' is not valid: letters"
    ):
        node_type("action").merge_config(None, {"input_values": {"beta!": "x"}})
    with pytest.raises(SettingError, match="must be an object of input name: value"):
        node_type("action").merge_config(None, {"input_values": ["x"]})
    # a trigger takes a default, an output a value, and neither takes the other's extra
    assert node_type("trigger").merge_config(None, {"inputs": [{"name": "a", "default": "1"}]})
    with pytest.raises(SettingError, match="Field 1 has no option 'value'"):
        node_type("trigger").merge_config(None, {"inputs": [{"name": "a", "value": "1"}]})


def test_a_called_pipeline_takes_inputs_and_hands_back_outputs_like_an_action(
    ctx_client: TestClient,
) -> None:
    greet = _greeting_action(ctx_client, INPUTS, OUTPUTS)
    inner, placed = _stage_with(ctx_client, greet, [{"who": "${input.who}"}])
    trigger, complete = (
        kind_of(ctx_client, inner, "trigger"),
        kind_of(ctx_client, inner, "complete"),
    )
    for found, key, value in (
        (trigger, "inputs", [{"name": "who", "type": "text", "required": True}]),
        (
            complete,
            "outputs",
            [
                {
                    "name": "msg",
                    "type": "text",
                    "value": f"${{node:{placed[0]['id']}.data.greeting}}",
                }
            ],
        ),
    ):
        response = ctx_client.patch(
            f"{graph_url(inner)}/nodes/{found['id']}", json={"config": {key: value}}
        )
        assert response.status_code == 200, response.text
    outer = post(ctx_client, "/api/pipelines", name="Outer")
    caller = node(ctx_client, outer, "pipeline", name="Call")
    connect(ctx_client, outer, kind_of(ctx_client, outer, "trigger"), "out", caller, "in")
    connect(ctx_client, outer, caller, "out", kind_of(ctx_client, outer, "complete"), "in")
    ctx_client.patch(
        f"{graph_url(outer)}/nodes/{caller['id']}",
        json={"definition_id": inner["id"], "config": {"input_values": {"who": "Ann"}}},
    ).raise_for_status()
    nodes = _run(ctx_client, outer)["context"]["nodes"]
    entry = next(e for e in nodes.values() if e.get("id") == caller["id"])
    assert entry["kind"] == "pipeline" and entry["success"] is True
    assert entry["data"] == {
        "msg": "Hello Ann x2"
    }  # the inner action got 'who' from the pipeline's input


def test_a_called_pipeline_without_its_required_input_fails_the_run_and_names_it(
    ctx_client: TestClient,
) -> None:
    inner = post(ctx_client, "/api/pipelines", name="Inner")
    ctx_client.patch(
        f"{graph_url(inner)}/nodes/{kind_of(ctx_client, inner, 'trigger')['id']}",
        json={"config": {"inputs": [{"name": "who", "type": "text", "required": True}]}},
    ).raise_for_status()
    outer = post(ctx_client, "/api/pipelines", name="Outer needs")
    caller = node(ctx_client, outer, "pipeline", name="Call")
    connect(ctx_client, outer, kind_of(ctx_client, outer, "trigger"), "out", caller, "in")
    connect(ctx_client, outer, caller, "out", kind_of(ctx_client, outer, "complete"), "in")
    ctx_client.patch(
        f"{graph_url(outer)}/nodes/{caller['id']}", json={"definition_id": inner["id"]}
    ).raise_for_status()
    run = _run(ctx_client, outer, "failed")
    assert run["note"] == "Inner: input 'who' is required and has no value"


# ── long texts: the standard length for an input and an output; what the context does not hold is a file ──────────

LONG_IN = [{"name": "who", "type": "text", "required": True}]
LONG_OUT = [{"name": "greeting", "type": "text", "value": "${input.who}"}]


def _entries(detail: dict[str, Any], placed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    nodes = detail["context"]["nodes"]
    by_id = {entry["id"]: entry for entry in nodes.values() if "id" in entry}
    return [by_id[p["id"]] for p in placed]


@pytest.mark.parametrize("length", [9000, 20_000, 100_000])
def test_an_input_and_an_output_may_be_as_long_as_every_other_text(
    ctx_client: TestClient, length: int
) -> None:
    definition = _greeting_action(ctx_client, LONG_IN, LONG_OUT, fields="seen = yes")
    pipeline, placed = _stage_with(ctx_client, definition, [{"who": "x" * length}])
    (first,) = _entries(_run(ctx_client, pipeline), placed)
    assert first["success"] is True
    greeting = first["data"]["greeting"]
    if length <= 9000:  # fits the document the context keeps: the text is the data
        assert greeting == "x" * length
    else:  # it does not: the text is a file of the action's node and the data says so
        assert greeting == {
            "spilled_to_file": "output_greeting.md",
            "characters": length,
        }


def test_a_later_node_reads_the_long_output_from_its_file_whole(ctx_client: TestClient) -> None:
    definition = _greeting_action(ctx_client, LONG_IN, LONG_OUT, fields="seen = yes")
    pipeline, placed = _stage_with(
        ctx_client,
        definition,
        [
            {"who": "ä" * 100_000},
            "${{{0}.file:output_greeting.md}}",
        ],  # the second takes the file of the first
    )
    first, second = _entries(_run(ctx_client, pipeline), placed)
    assert first["data"]["greeting"]["characters"] == 100_000
    assert second["success"] is True and second["data"]["greeting"]["characters"] == 100_000


def test_the_data_of_a_long_output_is_the_whole_text_for_the_next_action(
    ctx_client: TestClient,
) -> None:
    definition = _greeting_action(ctx_client, LONG_IN, LONG_OUT, fields="seen = yes")
    pipeline, placed = _stage_with(
        ctx_client, definition, [{"who": "ä" * 30_000}, "${{{0}.data.greeting}}"]
    )
    first, second = _entries(_run(ctx_client, pipeline), placed)
    assert first["data"]["greeting"] == {
        "spilled_to_file": "output_greeting.md",
        "characters": 30_000,
    }
    # the second action got the text, not the marker: it hands the same 30,000 characters on (ADR-146)
    assert second["success"] is True
    assert second["data"]["greeting"] == {
        "spilled_to_file": "output_greeting.md",
        "characters": 30_000,
    }


def test_an_input_over_the_standard_length_fails_with_the_input_and_the_limit() -> None:
    declared = [{"name": "who", "type": "text", "required": True}]
    with pytest.raises(
        ContextError,
        match=(
            r"^Greet: input 'who': 'who' is longer than 100000 characters "
            r"\(the content length, Settings > Personal > Execution, Content length\)$"
        ),
    ):
        bind_given("Greet", declared, {"who": "x" * 100_001})
    assert bind_given("Greet", declared, {"who": "x" * 100_000}) == {"who": "x" * 100_000}


def test_ten_inputs_of_the_standard_length_of_the_widest_utf8_are_held_whole() -> None:
    """ADR-142, second pass: the inputs of one call were held to 512 KiB, which is one text of 100,000 characters of 4 bytes (and a half). Ten of them are 4 MB."""
    assert INPUTS_LIMIT_BYTES == 8 * 1024 * 1024
    declared = [{"name": f"t{n}", "type": "text", "required": True} for n in range(10)]
    given = {f"t{n}": "\U0001f600" * 100_000 for n in range(10)}  # 4 bytes each in UTF-8
    bound = bind_given("Greet", declared, given)
    assert bound == given and sum(len(v.encode()) for v in bound.values()) == 4_000_000


def test_the_inputs_of_one_call_are_held_to_one_size_together() -> None:
    declared = [{"name": f"t{n}", "type": "text", "required": True} for n in range(30)]
    given = {f"t{n}": "\U0001f600" * 100_000 for n in range(30)}  # 12 MB, more than the 8 MiB
    with pytest.raises(
        ContextError,
        match=r"^Greet: the inputs together are \d+ KiB, more than the 8192 KiB a run keeps$",
    ):
        bind_given("Greet", declared, given)
    with pytest.raises(
        ContextError, match=r"more than the 64 KiB a run keeps$"
    ):  # the operator's setting moves it
        bind_given("Greet", declared[:1], {"t0": "x" * 70_000}, 64 * 1024)
