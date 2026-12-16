"""The declared values and files of a Code node (ADR-185): the input values the application works out and the script reads as ``context["values"]``,
the output values and files the script promises to hand back, and what each says when it does not."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.database import new_session
from openartifact.engine.context import RunContext, RunView
from openartifact.engine.results import NodeResult, ResultFile
from openartifact.engine.script_runner import ScriptResultError
from openartifact.engine.script_values import bind_values, check_declared, declared, with_values
from openartifact.models import GraphNode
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
    # ADR-185 update: the output files are stored as rows; the older text of lines is still taken (and read as these rows), so a test that pinned the
    # text as the stored value now pins the rows it is read as
    assert stored["output_files"] == [
        {"path": "report.md", "name": "", "required": True},
        {"path": "extra.txt", "name": "", "required": False},
    ]


@pytest.mark.parametrize(
    ("config", "why"),
    [
        # ADR-186: "Count" is a name now (upper case is a letter); a sign that breaks a reference never is
        ({"output_values": [_output("Count-1")]}, "The name 'Count-1' is not valid: letters"),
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


# ── output values read from variables of the code (ADR-185 update) ───


def _ran(
    client: TestClient, tmp_path: Path, config: dict[str, Any], state: str = "done"
) -> dict[str, Any]:
    use_runtime(client, HostRuntime(tmp_path))
    pipeline, _, (step,) = chain(client, [("script", config)])
    run = _run(client, pipeline, state)
    return next(r for r in run["node_results"] if r["node_id"] == step["id"])


def test_a_variable_of_the_code_is_offered_under_the_name_of_its_row(
    client: TestClient, tmp_path: Path
) -> None:
    config = {
        "code": "previous = 4\niteration = previous + 1\nresult = {'output': 'x', 'data': {'other': 1}}",
        "output_values": [_output("it_count", "number", variable="iteration")],
    }
    result = _ran(client, tmp_path, config)
    assert result["outcome"] == "pass", result
    assert result["data"]["it_count"] == 5 and result["data"]["other"] == 1
    assert "iteration" not in result["data"], (
        "only the name of the row is offered, not the variable"
    )
    assert "previous" not in result["data"], "a variable that no row names is not read"


def test_a_code_without_any_result_hands_back_its_variables(
    client: TestClient, tmp_path: Path
) -> None:
    config = {"code": "iteration = 7", "output_values": [_output("iteration", "number")]}
    result = _ran(client, tmp_path, config)
    assert result["outcome"] == "pass", result
    assert result["data"]["iteration"] == 7


def test_a_row_with_only_a_variable_is_named_like_it(client: TestClient) -> None:
    stored = _save(client, {"output_values": [{"variable": "iteration", "type": "number"}]})
    assert stored.status_code == 200, stored.text
    row = stored.json()["config"]["output_values"][0]
    assert (row["name"], row["variable"]) == ("iteration", "iteration")


def test_a_row_with_only_a_name_is_read_from_the_variable_of_that_name(
    client: TestClient, tmp_path: Path
) -> None:
    config = {"code": "count = 3", "output_values": [_output("count", "number")]}
    assert _ran(client, tmp_path, config)["data"]["count"] == 3


def test_what_the_code_sets_in_data_itself_wins_over_the_variable(
    client: TestClient, tmp_path: Path
) -> None:
    config = {
        "code": "iteration = 1\nresult = {'data': {'it_count': 99}}",
        "output_values": [_output("it_count", "number", variable="iteration")],
    }
    assert _ran(client, tmp_path, config)["data"]["it_count"] == 99


def test_a_required_row_with_neither_variable_nor_data_names_both(
    client: TestClient, tmp_path: Path
) -> None:
    config = {
        "code": "result = {'data': {}}",
        "output_values": [_output("it_count", "number", variable="iteration")],
    }
    result = _ran(client, tmp_path, config, "failed")
    assert (
        result["reason"]
        == 'Output value "it_count": the code sets neither the variable "iteration" nor result["data"]["it_count"]'
    )


def test_an_optional_row_with_neither_is_empty(client: TestClient, tmp_path: Path) -> None:
    config = {
        "code": "result = {}",
        "output_values": [_output("it_count", "number", variable="iteration", required=False)],
    }
    result = _ran(client, tmp_path, config)
    assert result["outcome"] == "pass" and result["data"]["it_count"] is None


def test_a_variable_that_is_no_plain_json_fails_the_node_naming_variable_and_type(
    client: TestClient, tmp_path: Path
) -> None:
    config = {
        "code": "seen = {1, 2}",
        "output_values": [_output("seen_values", "list", variable="seen")],
    }
    result = _ran(client, tmp_path, config, "failed")
    assert 'Output value "seen_values": the variable "seen" is of type set' in result["reason"]


def test_a_variable_of_the_wrong_type_fails_with_the_type_check_of_the_row(
    client: TestClient, tmp_path: Path
) -> None:
    config = {"code": "n = 'three'", "output_values": [_output("n", "number")]}
    result = _ran(client, tmp_path, config, "failed")
    assert (
        result["reason"] == 'Output value "n" does not fit its type (number): the code set "three"'
    )


def test_the_script_does_not_see_the_declaration_in_its_context(
    client: TestClient, tmp_path: Path
) -> None:
    config = {
        "code": "result = {'output': ','.join(sorted(context))}\nx = 1",
        "output_values": [_output("x", "number")],
    }
    result = _ran(client, tmp_path, config)
    assert "__output_variables__" not in result["output"], result["output"]


@pytest.mark.parametrize("variable", ["context", "result", "__builtins__", "a b", "1x"])
def test_a_variable_that_is_not_a_plain_name_of_the_code_is_refused(
    client: TestClient, variable: str
) -> None:
    response = _save(client, {"output_values": [_output("x", variable=variable)]})
    assert (
        response.status_code == 422
        and "is not valid: letters" in response.text
        and "not a keyword of the code" in response.text
    )


def test_a_declared_variable_name_is_not_read_when_the_row_says_nothing_of_it() -> None:
    assert declared({"output_values": [_output("x")]}, "output_values")[0].get("variable") is None


# ── output files as rows (ADR-185 update) ─────────────────────────────


def test_rows_with_only_a_path_work_as_the_older_lines_did() -> None:
    rows = file_paths.output_rows([{"path": "report.md"}, {"path": "notes.txt", "required": False}])
    assert rows == file_paths.parse_output_lines("report.md\nnotes.txt?")
    assert [(r.path, r.stored_as, r.required) for r in rows] == [
        ("report.md", "report.md", True),
        ("notes.txt", "notes.txt", False),
    ]


def test_the_older_text_of_lines_is_read_as_rows_and_saved_as_rows() -> None:
    assert file_paths.normalise_output_rows("report.md\n\nnotes/extra.txt?") == [
        {"path": "report.md", "name": "", "required": True},
        {"path": "notes/extra.txt", "name": "", "required": False},
    ]


def test_a_name_equal_to_the_path_is_stored_as_no_name() -> None:
    assert file_paths.normalise_output_rows([{"path": "a.md", "name": "a.md"}])[0]["name"] == ""


@pytest.mark.parametrize(
    ("rows", "why"),
    [
        ([{"path": "a.md"}, {"path": "A.md"}], "used twice"),
        ([{"path": "a.md", "name": "x.md"}, {"path": "b.md", "name": "x.md"}], "used twice"),
        ([{"path": "a.md", "name": "b.md"}, {"path": "b.md"}], "used twice"),
        ([{"path": "a.md", "name": "../x"}], r"Row 1: the name: .*'\.\.'"),
        ([{"path": "/abs"}], "Row 1: the file: .*absolute"),
        ([{"path": "a.md", "required": "yes"}], "required is true or false"),
        ([{"path": "a.md", "other": 1}], "no option 'other'"),
        ([{"name": "a.md"}], "Row 1: the file"),
    ],
)
def test_output_rows_that_break_a_rule_are_refused_for_their_reason(
    rows: list[Any], why: str
) -> None:
    with pytest.raises(file_paths.FilePathError, match=why):
        file_paths.output_rows(rows)


def test_a_required_file_is_looked_for_under_its_path_not_its_name() -> None:
    files = file_paths.output_rows([{"path": "out/report.md", "name": "report.md"}])
    result = check_declared(_passed(files=["report.md"]), [], files)
    assert result.outcome == "fail" and 'Output file "out/report.md" is declared' in str(
        result.reason
    )


def test_a_file_that_a_row_names_differently_is_kept_under_its_name() -> None:
    files = file_paths.output_rows(
        [{"path": "out/report.md", "name": "report.md"}, {"path": "keep.txt"}]
    )
    passed = _passed(files=["out/report.md", "keep.txt", "free.txt"])
    passed.data = {
        "files": [
            {"path": p, "size": 1, "sha256": "x"} for p in ("out/report.md", "keep.txt", "free.txt")
        ]
    }
    result = check_declared(passed, [], files)
    assert result.outcome == "pass"
    assert [f.path for f in result.files] == ["report.md", "keep.txt", "free.txt"]
    assert result.data is not None
    assert [f["path"] for f in result.data["files"]] == ["report.md", "keep.txt", "free.txt"]
    assert result.detail is not None and "out/report.md" not in json.dumps(result.detail)


def test_a_name_that_meets_another_returned_file_fails_and_says_so() -> None:
    files = file_paths.output_rows([{"path": "a.md", "name": "b.md"}])
    result = check_declared(_passed(files=["a.md", "b.md"]), [], files)
    assert result.outcome == "fail" and result.error_kind == "result_invalid"
    assert "An output file cannot be kept under its name" in str(result.reason)
    assert "used twice" in str(result.reason)


def test_an_optional_row_that_is_not_returned_is_left_alone() -> None:
    files = file_paths.output_rows([{"path": "a.md", "name": "b.md", "required": False}])
    assert check_declared(_passed(files=[]), [], files).outcome == "pass"


def test_a_renamed_file_is_read_by_the_next_node_under_the_name(
    client: TestClient, tmp_path: Path
) -> None:
    use_runtime(client, HostRuntime(tmp_path))
    pipeline, _, (first, second) = chain(
        client,
        [
            (
                "script",
                {
                    "code": "result = {'files': [{'path': 'out/raw.md', 'content': 'hello file'}]}",
                    "output_files": [{"path": "out/raw.md", "name": "report.md"}],
                },
            ),
            (
                "script",
                lambda made: {
                    "code": "result = {'output': open('in/seen.md').read()}",
                    "input_files": f"seen.md = ${{node:{made[0]['id']}.file:report.md}}",
                },
            ),
        ],
    )
    run = _run(client, pipeline, "done")
    step = next(r for r in run["node_results"] if r["node_id"] == second["id"])
    assert step["outcome"] == "pass", step
    assert step["output"] == "hello file"
    kept = next(r for r in run["node_results"] if r["node_id"] == first["id"])
    assert [f["path"] for f in kept["data"]["files"]] == ["report.md"]


def test_a_stored_old_text_of_output_files_still_runs(client: TestClient, tmp_path: Path) -> None:
    runtime = ScriptedRuntime()
    use_runtime(client, runtime)
    pipeline, _, (step,) = chain(client, [("script", {"code": "result = 1"})])
    # what an older version stored: the text of lines, put into the config as it was (a save would have made rows of it)

    async def store_old_text() -> None:
        async with new_session() as session:
            row = await session.get(GraphNode, step["id"])
            assert row is not None
            row.config = {**row.config, "output_files": "report.md\nextra.txt?"}
            await session.commit()

    client.portal.call(store_old_text)  # type: ignore[union-attr]
    runtime.answers[step["id"]] = script_outcome({"files": [{"path": "extra.txt", "content": "x"}]})
    run = _run(client, pipeline, "failed")
    result = next(r for r in run["node_results"] if r["node_id"] == step["id"])
    assert 'Output file "report.md" is declared' in result["reason"]


# ── the type "data": a list of any entries or an object (ADR-185 update 3) ──

FILES = [
    {"path": "a/review.md", "size": 12, "format": "md", "written": True, "modified": None},
    {"path": "b/other.txt", "size": 3, "format": "txt", "written": False, "modified": "2026-12-01"},
]


def _bound(text: str, kind: str = "data") -> Any:
    return bind_values({"input_values": [_input("files", text, kind)]}, _view())["files"]


def test_a_json_list_of_objects_arrives_as_a_list_of_dicts_with_their_types() -> None:
    assert _bound(json.dumps(FILES)) == FILES


def test_nested_lists_numbers_and_booleans_keep_their_types() -> None:
    text = '[[1, 2.5], {"a": [true, false]}, 3, true, "x"]'
    got = _bound(text)
    assert got == [[1, 2.5], {"a": [True, False]}, 3, True, "x"]
    assert got[2] is not True and got[3] is True


def test_an_object_arrives_as_a_dict() -> None:
    assert _bound('{"a": 1, "b": [null]}') == {"a": 1, "b": [None]}


def test_a_text_without_json_is_one_text_per_line_as_for_a_list() -> None:
    assert _bound("Ada\n\nGrace\n") == ["Ada", "Grace"]


def test_a_list_entry_that_is_null_is_refused_with_its_place() -> None:
    with pytest.raises(
        ScriptResultError,
        match=r"Input value \"files\" does not fit its type \(data\): 'files': entry 3 is null",
    ):
        _bound('[{"a": 1}, "b", null]')


def test_a_text_that_is_not_json_but_looks_like_it_is_refused_for_its_reason() -> None:
    with pytest.raises(
        ScriptResultError, match=r"'files' is not valid JSON \(.*\): give a JSON array"
    ):
        _bound('[{"a": 1}, ')


def test_an_entry_longer_than_a_content_text_is_refused_with_its_place() -> None:
    view = RunView(RunContext({"card": {"title": "x" * (BODY_MAX_LENGTH + 1)}}))
    config = {"input_values": [_input("files", '["ok", "${card.title}"]', "data")]}
    with pytest.raises(
        ScriptResultError, match=r"'files': entry 2 is longer than 100000 characters"
    ):
        bind_values(config, view)
    exact = RunView(RunContext({"card": {"title": "x" * BODY_MAX_LENGTH}}))
    assert len(bind_values(config, exact)["files"][1]) == BODY_MAX_LENGTH


def test_a_list_of_texts_that_is_a_list_type_still_refuses_objects() -> None:
    with pytest.raises(ScriptResultError, match=r"\(list\): 'files' must be a list of texts"):
        _bound(json.dumps(FILES), "list")


def test_the_data_type_is_for_a_code_node_only() -> None:
    from openartifact.graph import field_schema

    assert "data" in field_schema.types_for("value", True) and "data" not in field_schema.TYPES
    with pytest.raises(ValueError, match="the type is one of text, number, boolean, list"):
        field_schema.normalise([{"name": "x", "type": "data", "value": ""}], "value")
    assert (
        field_schema.normalise(
            [{"name": "x", "type": "data", "value": ""}], "value", (), False, False, True
        )[0]["type"]
        == "data"
    )


def test_a_declared_output_of_the_type_data_takes_a_list_of_objects_and_refuses_a_null_entry() -> (
    None
):
    specs = declared({"output_values": [_output("rows", "data")]}, "output_values")
    assert check_declared(_passed({"rows": FILES}), specs, []).outcome == "pass"
    failed = check_declared(_passed({"rows": [1, None]}), specs, [])
    assert failed.outcome == "fail"
    assert (
        failed.reason == 'Output value "rows" does not fit its type (data): the code set [1, null]'
    )


def test_the_code_reads_a_list_of_objects_of_the_node_before_as_a_list_of_dicts(
    client: TestClient, tmp_path: Path
) -> None:
    use_runtime(client, HostRuntime(tmp_path))
    pipeline, _, (_, second) = chain(
        client,
        [
            (
                "script",
                {
                    "code": f"result = {{'data': {{'rows': {FILES!r}}}}}",
                    "output_values": [_output("rows", "data")],
                },
            ),
            (
                "script",
                lambda made: {
                    "code": (
                        "files = context['values']['files']\n"
                        "result = {'output': repr([f['path'] for f in files if 'review' in f['path']])}"
                    ),
                    "input_values": [
                        _input("files", f"${{node:{made[0]['id']}.data.rows}}", "data")
                    ],
                },
            ),
        ],
    )
    run = _run(client, pipeline, "done")
    step = next(r for r in run["node_results"] if r["node_id"] == second["id"])
    assert step["outcome"] == "pass", step
    assert step["output"] == "['a/review.md']"
