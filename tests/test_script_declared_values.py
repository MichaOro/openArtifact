"""The declared values and files of a Code node (ADR-185): the input values the application works out and the script reads as ``context["values"]``,
the output values and files the script promises to hand back, and what each says when it does not."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.engine.context import RunContext, RunView
from openartifact.engine.results import NodeResult, ResultFile
from openartifact.engine.script_runner import ScriptResultError
from openartifact.engine.script_values import bind_values, check_declared, declared, with_values
from openartifact.runtime import file_paths
from openartifact.schemas_common import BODY_MAX_LENGTH
from tests.helpers import graph_url, make_task, node, post, wait_for_run
from tests.script_support import HostRuntime, ScriptedRuntime, chain, script_outcome, use_runtime
from tests.test_file_references import _findings, _two_nodes


def _input(name: str, value: str, kind: str = "text") -> dict[str, Any]:
    return {"name": name, "type": kind, "value": value}


def _output(name: str, kind: str = "text", **extra: Any) -> dict[str, Any]:
    return {"name": name, "type": kind, **extra}


def _view() -> RunView:
    return RunView(RunContext({"card": {"title": "Hello card"}}))


def _passed(data: dict[str, Any] | None = None, files: list[str] | None = None) -> NodeResult:
    result = NodeResult("pass", 0, "printed", None, {**(data or {}), "files": []})
    result.files = [ResultFile(path, "text") for path in files or []]
    return result


# ── input values: worked out, typed, handed to the script ─────────────


def test_each_input_value_is_worked_out_in_the_run_and_read_as_its_type() -> None:
    config = {
        "input_values": [
            _input("title", "${card.title}"),
            _input("count", " 3 ", "number"),
            _input("ratio", "2.5", "number"),
            _input("on", "True", "boolean"),
            _input("names", "Ada\nGrace", "list"),
            _input("json_names", '["a", "b"]', "list"),
        ]
    }
    assert bind_values(config, _view()) == {
        "title": "Hello card",
        "count": 3,
        "ratio": 2.5,
        "on": True,
        "names": ["Ada", "Grace"],
        "json_names": ["a", "b"],
    }


def test_an_empty_value_is_an_empty_text_for_a_text_and_nothing_for_another_type() -> None:
    config = {"input_values": [_input("t", ""), _input("n", "  ", "number")]}
    assert bind_values(config, _view()) == {"t": "", "n": None}


@pytest.mark.parametrize(
    ("kind", "text", "why"),
    [
        ("number", "many", r"Input value \"count\" does not fit its type \(number\): .*'many'"),
        ("boolean", "maybe", r"Input value \"count\" does not fit its type \(boolean\): .*'maybe'"),
        ("list", '["a", 1]', r"Input value \"count\" does not fit its type \(list\)"),
    ],
)
def test_an_input_value_that_does_not_fit_its_type_fails_with_the_name_and_the_value(
    kind: str, text: str, why: str
) -> None:
    with pytest.raises(ScriptResultError, match=why):
        bind_values({"input_values": [_input("count", text, kind)]}, _view())


def test_a_reference_that_cannot_be_worked_out_fails_with_the_name_of_the_value() -> None:
    with pytest.raises(ScriptResultError, match=r'^Input value "later": '):
        bind_values({"input_values": [_input("later", "${var.nobody_set_this}")]}, _view())


def test_a_value_of_a_hundred_thousand_characters_is_handed_over_whole() -> None:
    big = "x" * BODY_MAX_LENGTH
    values = bind_values({"input_values": [_input("big", big)]}, _view())
    assert len(values["big"]) == BODY_MAX_LENGTH
    sent = json.loads(with_values('{"vars":{}}', values))
    assert len(sent["values"]["big"]) == BODY_MAX_LENGTH and sent["vars"] == {}


def test_the_values_together_may_not_be_more_than_the_runner_takes() -> None:
    # 30 values of 100,000 characters of three bytes each: 9 MB of UTF-8
    config = {"input_values": [_input(f"v{i}", "\u20ac" * BODY_MAX_LENGTH) for i in range(30)]}
    with pytest.raises(ScriptResultError, match=r"input values are together more than the 3 MiB"):
        bind_values(config, _view())


def test_a_node_with_no_input_values_gets_the_context_exactly_as_it_was() -> None:
    assert with_values('{"vars":{},"card":{}}', bind_values({}, _view())) == '{"vars":{},"card":{}}'


def test_the_inputs_of_the_action_stay_apart_from_the_values() -> None:
    sent = json.loads(with_values('{"inputs":{"who":"Ada"}}', {"who": "other"}))
    assert sent["inputs"] == {"who": "Ada"} and sent["values"] == {"who": "other"}


# ── output values and files ───────────────────────────────────────────


def test_a_declared_output_is_required_unless_it_says_it_is_not() -> None:
    config = {"output_values": [_output("a"), _output("b", required=False)]}
    assert [(f["name"], f["required"]) for f in declared(config, "output_values")] == [
        ("a", True),
        ("b", False),
    ]


def test_a_required_value_the_code_did_not_set_fails_the_node_and_names_it() -> None:
    result = check_declared(
        _passed({"other": 1}),
        declared({"output_values": [_output("count", "number")]}, "output_values"),
        [],
    )
    assert result.outcome == "fail" and result.error_kind == "result_invalid"
    assert (
        result.reason
        == 'Output value "count" is declared but the code did not set it in result["data"]'
    )
    assert result.output == "printed", "what the code printed stays in the step"


def test_a_value_that_is_null_counts_as_not_set() -> None:
    result = check_declared(
        _passed({"count": None}),
        declared({"output_values": [_output("count", "number")]}, "output_values"),
        [],
    )
    assert result.outcome == "fail" and "is declared but the code did not set it" in str(
        result.reason
    )


def test_a_value_that_is_not_required_and_missing_is_empty() -> None:
    specs = declared({"output_values": [_output("note", required=False)]}, "output_values")
    result = check_declared(_passed({"x": 1}), specs, [])
    assert result.outcome == "pass" and result.data == {"x": 1, "note": None, "files": []}


@pytest.mark.parametrize(
    ("kind", "value", "shown"),
    [
        ("number", "3", '"3"'),
        ("number", True, "true"),
        ("boolean", "yes", '"yes"'),
        ("text", 5, "5"),
        ("list", "a, b", '"a, b"'),
        ("list", [1, 2], "[1, 2]"),
    ],
)
def test_an_output_value_that_does_not_fit_its_type_fails_with_the_name_and_the_value(
    kind: str, value: Any, shown: str
) -> None:
    specs = declared({"output_values": [_output("v", kind)]}, "output_values")
    result = check_declared(_passed({"v": value}), specs, [])
    assert result.outcome == "fail"
    assert result.reason == f'Output value "v" does not fit its type ({kind}): the code set {shown}'


def test_values_of_the_right_types_pass_and_are_kept_as_they_are() -> None:
    specs = declared(
        {
            "output_values": [
                _output("n", "number"),
                _output("b", "boolean"),
                _output("l", "list"),
                _output("t"),
            ]
        },
        "output_values",
    )
    data = {"n": 2.5, "b": False, "l": ["x"], "t": "", "undeclared": {"deep": [1]}}
    result = check_declared(_passed(data), specs, [])
    assert result.outcome == "pass" and result.data == {**data, "files": []}


def test_a_node_that_declares_nothing_is_left_untouched() -> None:
    result = _passed({"anything": object.__name__})
    assert check_declared(result, [], []) is result and result.data == {
        "anything": "object",
        "files": [],
    }


def test_a_failed_node_is_not_judged_again() -> None:
    failed = NodeResult("fail", 1, "", "The script raised ValueError", None)
    specs = declared({"output_values": [_output("count")]}, "output_values")
    assert check_declared(failed, specs, []).reason == "The script raised ValueError"


def test_a_required_file_the_code_did_not_return_fails_the_node_and_names_it() -> None:
    files = file_paths.parse_output_lines("report.md\nnotes/extra.txt?")
    result = check_declared(_passed(files=["notes/extra.txt"]), [], files)
    assert result.outcome == "fail" and result.error_kind == "result_invalid"
    assert (
        result.reason
        == 'Output file "report.md" is declared but the code did not return it in result["files"]'
    )


def test_an_optional_file_may_be_left_out_and_a_returned_one_passes() -> None:
    files = file_paths.parse_output_lines("report.md\nnotes.txt?")
    assert check_declared(_passed(files=["report.md"]), [], files).outcome == "pass"


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("../x", "Line 1: .*'\\.\\.'"),
        ("a.md\n/abs", "Line 2: .*absolute"),
        ("a.md\nA.MD", "used twice"),
        ("a$b", "Line 1: .*not allowed"),
    ],
)
def test_a_name_of_an_output_file_that_breaks_the_path_rules_is_refused_for_its_reason(
    text: str, why: str
) -> None:
    with pytest.raises(file_paths.FilePathError, match=why):
        file_paths.parse_output_lines(text)


# ── the settings ─────────────────────────────────────────────────────


def _save(client: TestClient, config: dict[str, Any]) -> Any:
    action = post(client, "/api/actions", name="Declared")
    code = node(client, action, "script", name="Counter", config={"code": "result = {}"})
    return client.patch(f"{graph_url(action)}/nodes/{code['id']}", json={"config": config})


def test_the_declarations_are_stored_in_the_config_of_the_node(client: TestClient) -> None:
    config = {
        "input_values": [_input("title", "${card.title}")],
        "output_values": [_output("count", "number"), _output("note", required=False)],
        "output_files": "report.md\nextra.txt?",
    }
    response = _save(client, config)
    assert response.status_code == 200, response.text
    stored = response.json()["config"]
    assert stored["input_values"][0]["value"] == "${card.title}"
    assert [(f["name"], f["required"]) for f in stored["output_values"]] == [
        ("count", True),
        ("note", False),
    ], "a declared output that does not say otherwise is required"
    assert stored["output_files"] == "report.md\nextra.txt?"


@pytest.mark.parametrize(
    ("config", "why"),
    [
        ({"output_values": [_output("Count")]}, "the name is lowercase letters"),
        ({"output_values": [_output("a"), _output("a")]}, "'a' is there twice"),
        ({"input_values": [_input("a", "1", "choice")]}, "the type is one of"),
        ({"output_files": "../x"}, "Line 1"),
        ({"output_files": "${node:X.file:a}"}, "no \\$\\{\\.\\.\\.\\} reference"),
    ],
)
def test_a_declaration_that_is_not_valid_is_refused_for_its_reason(
    client: TestClient, config: dict[str, Any], why: str
) -> None:
    response = _save(client, config)
    assert response.status_code == 422 and re.search(why, response.text), response.text


def test_a_reference_to_a_declared_output_passes_the_check_before_publishing(
    client: TestClient,
) -> None:
    action, producer = _two_nodes(client, "script", "${{(Producer).data.count}}", "result = {}")
    client.patch(
        f"{graph_url(action)}/nodes/{producer['id']}",
        json={"config": {"code": "result = {}", "output_values": [_output("count", "number")]}},
    )
    errors = [f for f in _findings(client, action) if f["level"] == "error"]
    assert errors == []


# ── the whole way through the engine ──────────────────────────────────


def _run(client: TestClient, pipeline: dict[str, Any], state: str) -> dict[str, Any]:
    task = make_task(client, title="Hello card")
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    return wait_for_run(client, task, state)


def test_the_code_reads_its_input_values_typed_as_context_values(
    client: TestClient, tmp_path: Path
) -> None:
    use_runtime(client, HostRuntime(tmp_path))
    code = (
        "v = context['values']\n"
        "result = {'output': repr([v['title'], v['count'] + 1, v['on'], v['names'], len(v['big'])]),\n"
        "          'data': {'inputs_apart': context.get('inputs', {})}}"
    )
    pipeline, _, (step,) = chain(
        client,
        [
            (
                "script",
                {
                    "code": code,
                    "input_values": [
                        _input("title", "${card.title}"),
                        _input("count", "41", "number"),
                        _input("on", "true", "boolean"),
                        _input("names", "Ada\nGrace", "list"),
                        _input("big", "z" * BODY_MAX_LENGTH),
                    ],
                },
            )
        ],
    )
    run = _run(client, pipeline, "done")
    result = next(r for r in run["node_results"] if r["node_id"] == step["id"])
    assert result["outcome"] == "pass", result
    assert result["output"] == "['Hello card', 42, True, ['Ada', 'Grace'], 100000]"


def test_a_value_of_one_node_reaches_the_next_node_as_a_typed_input_value(
    client: TestClient, tmp_path: Path
) -> None:
    use_runtime(client, HostRuntime(tmp_path))
    pipeline, _, (first_node, second) = chain(
        client,
        [
            (
                "script",
                {
                    "code": "result = {'data': {'count': 3, 'extra': 'kept'}}",
                    "output_values": [_output("count", "number")],
                },
            ),
            (
                "script",
                lambda made: {
                    "code": "result = {'output': str(context['values']['n'] * 2)}",
                    "input_values": [
                        _input("n", f"${{node:{made[0]['id']}.data.count}}", "number")
                    ],
                },
            ),
        ],
    )
    run = _run(client, pipeline, "done")
    step = next(r for r in run["node_results"] if r["node_id"] == second["id"])
    assert step["output"] == "6"
    first = next(r for r in run["node_results"] if r["node_id"] == first_node["id"])
    assert first["data"]["extra"] == "kept", "a key that is not declared keeps working"


def test_a_value_that_does_not_fit_fails_the_step_before_the_code_runs(client: TestClient) -> None:
    runtime = ScriptedRuntime()
    use_runtime(client, runtime)
    pipeline, _, (step,) = chain(
        client,
        [("script", {"code": "result = 1", "input_values": [_input("count", "many", "number")]})],
    )
    runtime.answers[step["id"]] = script_outcome({})
    run = _run(client, pipeline, "failed")
    result = next(r for r in run["node_results"] if r["node_id"] == step["id"])
    assert result["error_kind"] == "invalid_input"
    assert 'Input value "count" does not fit its type (number)' in result["reason"]
    assert "'many'" in result["reason"]
    assert runtime.jobs == [], "the code did not run"


def test_a_required_output_the_code_did_not_set_fails_the_step_with_the_name(
    client: TestClient,
) -> None:
    runtime = ScriptedRuntime()
    use_runtime(client, runtime)
    pipeline, _, (step,) = chain(
        client,
        [("script", {"code": "result = 1", "output_values": [_output("count", "number")]})],
    )
    runtime.answers[step["id"]] = script_outcome({"data": {"other": 1}})
    run = _run(client, pipeline, "failed")
    result = next(r for r in run["node_results"] if r["node_id"] == step["id"])
    assert result["error_kind"] == "result_invalid"
    assert (
        result["reason"]
        == 'Output value "count" is declared but the code did not set it in result["data"]'
    )


def test_a_required_output_file_the_code_did_not_return_fails_the_step_with_the_name(
    client: TestClient,
) -> None:
    runtime = ScriptedRuntime()
    use_runtime(client, runtime)
    pipeline, _, (step,) = chain(
        client, [("script", {"code": "result = 1", "output_files": "report.md\nextra.txt?"})]
    )
    runtime.answers[step["id"]] = script_outcome({"files": [{"path": "extra.txt", "content": "x"}]})
    run = _run(client, pipeline, "failed")
    result = next(r for r in run["node_results"] if r["node_id"] == step["id"])
    assert (
        result["reason"]
        == 'Output file "report.md" is declared but the code did not return it in result["files"]'
    )


def test_a_node_without_declarations_runs_as_it_always_did(client: TestClient) -> None:
    runtime = ScriptedRuntime()
    use_runtime(client, runtime)
    pipeline, _, (step,) = chain(client, [("script", {"code": "result = 1"})])
    runtime.answers[step["id"]] = script_outcome({"output": "ok", "data": {"free": 1}})
    run = _run(client, pipeline, "done")
    result = next(r for r in run["node_results"] if r["node_id"] == step["id"])
    assert result["outcome"] == "pass" and result["data"]["free"] == 1
    assert "values" not in json.loads(runtime.jobs[0].context_json or "{}")


@pytest.mark.parametrize("key", ["input_values", "output_values"])
@pytest.mark.parametrize("rows", [[], "filled"])
def test_a_declared_list_is_taken_away_again_by_null_and_the_answer_holds_the_default(
    client: TestClient, key: str, rows: Any
) -> None:
    if rows == "filled":
        rows = [_input("a", "1")] if key == "input_values" else [_output("a")]
    action = post(client, "/api/actions", name="Declared")
    code = node(client, action, "script", name="Counter", config={"code": "x", key: rows})
    url = f"{graph_url(action)}/nodes/{code['id']}"
    stored = client.patch(url, json={"config": {key: rows}}).json()["config"]
    assert len(stored[key]) == len(rows), "the list is stored as sent, an empty one too"
    response = client.patch(url, json={"config": {key: None}})
    assert response.status_code == 200, response.text
    # the answer always lists every setting, with the kind's default where nothing is stored: an empty list. The editor must read that as
    # "not set" (settings-plan.js isSet), the server does not keep the rows
    assert response.json()["config"][key] == [], (
        "null removes the rows; the default [] is what the answer shows"
    )
    fresh = _save(client, {"code": "x"}).json()["config"]
    assert fresh[key] == [], "a node that never stored the setting answers with the same default"
