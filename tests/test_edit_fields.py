"""The Edit Fields node: variables of the run set from text and references, without code."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.engine import fields as fields_module
from openartifact.engine.context import NodeIndex, RunContext, RunView
from openartifact.engine.fields import (
    FieldsError,
    parse_fields,
    parse_typed_fields,
    run_set,
    variable_names,
)
from openartifact.engine.results import NodeResult
from openartifact.graph.node_types import SettingError, node_type
from tests.helpers import (
    build_pipeline,
    condition,
    connect,
    graph_url,
    kind_of,
    link,
    make_task,
    node,
    post,
    tree,
    wait_for_run,
)


def _view(**variables: Any) -> RunView:
    context = RunContext({"vars": variables, "card": {"tier": "gold"}})
    context.record(
        {"name": "Fetch", "kind": "http"},
        NodeResult("pass", output="Login broken", data={"n": 3}),
        "pass",
    )
    graph = {"name": "A", "nodes": [{"id": "f", "kind": "http", "name": "Fetch"}]}
    return RunView(
        context, NodeIndex.of_graphs([graph]), keeps_files=True
    )  # the step of a run keeps the files of its node


# ── the fields text ──────────────────────────────────────────────────


def test_fields_are_name_equals_value_per_line() -> None:
    assert parse_fields("a = 1\n\n  var.b=x = y \nc =") == {"a": "1", "b": "x = y", "c": ""}
    assert parse_fields("") == {}


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("a", "Line 1 is not 'name = value'"),
        ("ok = 1\nBad = 2", "Line 2: 'Bad' is not a variable name"),
        ("a = 1\na = 2", "Field 'a' is set twice"),
        ("a = ${secret:KEY}", "cannot be a field"),
        ("\n".join(f"f{n} = 1" for n in range(101)), "At most 100 fields"),
    ],
)
def test_a_wrong_fields_text_says_what_is_wrong(text: str, message: str) -> None:
    with pytest.raises(FieldsError, match=message):
        parse_fields(text)
    with pytest.raises(SettingError, match=message):  # the same rule when the node is saved
        node_type("set").merge_config(None, {"fields": text})


# ── running ──────────────────────────────────────────────────────────


def test_values_are_filled_from_the_run_and_become_variables() -> None:
    fields = (
        "summary = ${node.Fetch.output} (${card.tier})\ncount = ${node.Fetch.data.n}\nlabel = plain"
    )
    result = run_set({"fields": fields}, _view())
    assert result.outcome == "pass"
    assert result.variables == {"summary": "Login broken (gold)", "count": "3", "label": "plain"}
    assert result.data == {"summary": "Login broken (gold)", "count": "3", "label": "plain"}
    assert result.output == '{"summary":"Login broken (gold)","count":"3","label":"plain"}'


def test_the_values_are_also_data_of_the_node_while_they_fit_the_variables() -> None:
    """ADR-142, second pass: the copy in ``data`` was held to 8 KiB; it follows the variables of the run (32 KiB), so every set of variables is also data."""
    small = run_set({"fields": "a = 1\nb: number = 2"}, _view())
    assert small.data == {"a": "1", "b": 2} and small.reason is None
    fields = "\n".join(f"v{n} = {'x' * 3000}" for n in range(3))  # 9 KB: it was not data before
    medium = run_set({"fields": fields}, _view())
    assert medium.outcome == "pass" and medium.data == medium.variables and medium.reason is None
    big = run_set(
        {"fields": "\n".join(f"v{n} = {'x' * 12000}" for n in range(3))}, _view(), node_id="n-1"
    )
    assert big.outcome == "pass" and big.variables is not None
    assert sorted(big.variables) == ["v0", "v1", "v2"], "every field keeps its own variable"
    assert [f.path for f in big.files] == ["field_v0.md"], (
        "36 KB are over the variables: the longest value is a file of the node"
    )
    assert big.variables["v0"] == {
        "spilled_to_file": "field_v0.md",
        "characters": 12000,
        "node": "n-1",
    }
    assert big.data == {
        **big.variables,
        "v0": {"spilled_to_file": "field_v0.md", "characters": 12000},
    }
    assert big.variables["v1"] == "x" * 12000 and big.variables["v2"] == "x" * 12000, (
        "what fits stays inline"
    )


def test_a_copy_in_data_beyond_its_limit_is_left_out_and_the_note_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(fields_module, "DATA_COPY_LIMIT_BYTES", 8 * 1024)
    big = run_set({"fields": "\n".join(f"v{n} = {'x' * 3000}" for n in range(3))}, _view())
    assert big.outcome == "pass" and big.data == {}, "the context does not hold a second copy"
    assert big.variables is not None and len(big.variables) == 3
    assert str(big.reason).startswith("Note: the values are over 8 KiB")


def test_detect_stores_json_values_as_what_they_are() -> None:
    fields = "\n".join(
        [
            "n = 3",
            "f = -1.5e3",
            "yes = true",
            "none = null",
            "items = [1, 2]",
            'obj = {"a": {"b": 1}}',
            "text = hello",
            'quoted = "x"',
            "data = ${node.Fetch.data}",
            "almost = 3 apples",
        ]
    )
    result = run_set({"fields": fields, "value_types": "detect"}, _view())
    assert result.variables == {
        "n": 3,
        "f": -1500.0,
        "yes": True,
        "none": None,
        "items": [1, 2],
        "obj": {"a": {"b": 1}},
        "text": "hello",
        "quoted": '"x"',  # a JSON string stays as written: detect never changes text into other text
        "data": {"n": 3},
        "almost": "3 apples",
    }
    as_text = run_set({"fields": "n = 3", "value_types": "text"}, _view())
    assert as_text.variables == {"n": "3"}


@pytest.mark.parametrize(
    ("config", "reason"),
    [
        ({"fields": ""}, "No field is set"),
        (
            {"fields": "a = ${var.missing}"},
            "Field 'a': ${var.missing}: variable 'missing' is not set",
        ),
        (
            {"fields": "a = ${node.Ghost.output}"},
            "Field 'a': ${node.Ghost.output}: no node is named",
        ),
        ({"fields": "broken"}, "Line 1 is not 'name = value'"),
        (
            {"fields": "deep = [[[[1]]]]", "value_types": "detect"},
            "Invalid fields: variable 'deep':",
        ),
    ],
)
def test_what_cannot_be_set_fails_the_node_and_sets_nothing(
    config: dict[str, Any], reason: str
) -> None:
    result = run_set(config, _view())
    assert result.outcome == "fail" and str(result.reason).startswith(reason)
    assert result.variables is None


def test_a_secret_that_got_into_the_config_is_never_replaced() -> None:
    result = run_set({"fields": "a = ${secret:KEY}"}, _view())
    assert result.outcome == "fail" and "cannot be a field" in str(result.reason)


# ── a type for each field ────────────────────────────────────────────


def test_a_row_may_name_a_type_between_the_name_and_the_value() -> None:
    assert parse_fields('a: number = 1\nvar.b :boolean= true\nc = x: y\nd: json = {"k": 1}') == {
        "a": "1",
        "b": "true",
        "c": "x: y",
        "d": '{"k": 1}',
    }
    assert parse_typed_fields("a: number = 1\nb = 2\nc:String=3") == {
        "a": ("number", "1"),
        "b": (None, "2"),
        "c": ("string", "3"),
    }


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("a: text = 1", "Line 1: 'text' is not a type"),
        ("ok = 1\nb: = 2", "Line 2: '' is not a type"),
        ("a: number: json = 1", "Line 1: 'number: json' is not a type"),
        ("A: number = 1", "Line 1: 'A' is not a variable name"),
        ("a: number = 1\na: string = 2", "Field 'a' is set twice"),
    ],
)
def test_a_wrong_type_in_a_row_says_which_line_and_what_the_types_are(
    text: str, message: str
) -> None:
    with pytest.raises(FieldsError, match=message) as caught:
        parse_fields(text)
    if "type" in message:
        assert "string, number, boolean or json" in str(caught.value)
    with pytest.raises(SettingError, match=message):  # the same rule when the node is saved
        node_type("set").merge_config(None, {"fields": text})


def test_a_typed_row_is_stored_as_its_type_whatever_value_types_says() -> None:
    fields = "\n".join(
        [
            "s: string = 3",
            "n: number = ${node.Fetch.data.n}",
            "f: number = -1.5e3",
            "t: boolean = true",
            "u: boolean = FALSE",
            'o: json = {"a": [1, 2]}',
            'q: json = "x"',
            "z: json = null",
            "plain = 4",
        ]
    )
    for value_types in ("text", "detect"):
        result = run_set({"fields": fields, "value_types": value_types}, _view())
        assert result.outcome == "pass", result.reason
        assert result.variables == {
            "s": "3",
            "n": 3,
            "f": -1500.0,
            "t": True,
            "u": False,
            "o": {"a": [1, 2]},
            "q": "x",
            "z": None,
            "plain": "4" if value_types == "text" else 4,  # a row without a type reads as before
        }


@pytest.mark.parametrize(
    ("field", "reason"),
    [
        ("score: number = abc", "Field 'score' (number): 'abc' is not a number"),
        ("score: number =", "Field 'score' (number): '' is not a number"),
        ("score: number = NaN", "Field 'score' (number): 'NaN' is not a number"),
        ("score: number = 1e999", "Field 'score' (number): '1e999' is not a number"),
        ("score: number = true", "Field 'score' (number): 'true' is not a number"),
        ("ok: boolean = yes", "Field 'ok' (boolean): 'yes' is not true or false"),
        ("cfg: json = {oops", "Field 'cfg' (json): '{oops' is not valid JSON"),
        ("cfg: json = NaN", "Field 'cfg' (json): 'NaN' is not valid JSON"),
        (
            "score: number = " + "9" * 60 + "x",
            "Field 'score' (number): '" + "9" * 40 + "...' is not a number",
        ),
    ],
)
def test_a_value_that_does_not_fit_its_type_fails_the_step_naming_field_type_and_value(
    field: str, reason: str
) -> None:
    result = run_set({"fields": f"fine = 1\n{field}"}, _view())
    assert result.outcome == "fail" and result.error_kind == "invalid_input"
    assert result.reason == reason and result.variables is None


def test_the_value_in_the_message_is_the_one_the_references_filled_in() -> None:
    result = run_set({"fields": "n: number = ${node.Fetch.output}"}, _view())
    assert result.reason == "Field 'n' (number): 'Login broken' is not a number"


def test_a_secret_is_still_no_source_in_a_typed_row() -> None:
    with pytest.raises(FieldsError, match="cannot be a field"):
        parse_fields("k: string = ${secret:KEY}")


def test_the_variables_of_the_typed_rows_are_known_to_the_check() -> None:
    assert variable_names({"fields": "a: number = 1\nb = 2"}) == ["a", "b"]


# ── in a run ─────────────────────────────────────────────────────────


def test_an_edit_fields_node_sets_variables_that_later_nodes_read(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Prepare")
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    first = node(
        client,
        action,
        "set",
        name="Set",
        config={"fields": "priority = high\nscore = 7", "value_types": "detect"},
    )
    second = node(
        client, action, "set", name="Use", config={"fields": "line = ${var.priority}/${var.score}"}
    )
    decide = node(
        client,
        action,
        "switch",
        name="Decide",
        config={
            "rules": [
                {"name": "", "conditions": tree(condition("${var.score}", ">", "5", "number"))}
            ]
        },
    )
    connect(client, action, trigger, "out", first, "in")
    connect(client, action, first, "pass", second, "in")
    connect(client, action, second, "pass", decide, "in")
    connect(client, action, decide, "case_1", output, "pass")
    pipeline = build_pipeline(client, stages=1)
    link(client, pipeline, pipeline["stages"][0][1], action)
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(client, task, "done")
    steps = [s for s in run["node_results"] if s["kind"] in ("set", "switch")]
    assert [(s["node_name"], s["outcome"], s["port"]) for s in steps] == [
        ("Set", "pass", "pass"),
        ("Use", "pass", "pass"),
        ("Decide", "pass", "case_1"),
    ]
    context = client.get(f"/api/tasks/{task['id']}/executions/{run['execution_id']}/context").json()
    assert context["vars"] == {"priority": "high", "score": 7, "line": "high/7"}


def test_the_node_is_described_and_warns_about_unknown_references(client: TestClient) -> None:
    described = {t["kind"]: t for t in client.get("/api/node-types").json()}["set"]
    assert (described["label"], described["scopes"], described["addable"]) == (
        "Edit Fields",
        ["action"],
        True,
    )
    assert [p["name"] for p in described["outputs"]] == ["pass", "fail"]
    settings = {s["key"]: s for s in described["settings"]}
    assert (
        settings["value_types"]["options"] == ["text", "detect"]
        and settings["value_types"]["default"] == "text"
    )
    assert settings["fields"]["references"] == "context"
    action = post(client, "/api/actions", name="Hints")
    made = node(client, action, "set", config={"fields": "a = ${node.Nobody.output}"})
    assert made["warnings"] == ['${node.Nobody.output}: no node is named "Nobody"']
    refused = client.patch(
        f"{graph_url(action)}/nodes/{made['id']}", json={"config": {"fields": "a = ${secret:K}"}}
    )
    assert refused.status_code == 422
