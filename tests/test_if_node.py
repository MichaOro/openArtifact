"""The If node on the condition tree (card #450, amends ADR-034): ports Pass / Not pass, the error output of *If the node fails*, no Else and no
old format. The comparison itself is tested in ``test_conditions.py``; here are the node, its settings, its ports, the run and the check before
publishing."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.engine import clock
from openartifact.engine.branching import SHOWN_CHARS, evaluate_if
from openartifact.engine.context import NodeIndex, RunContext, RunView
from openartifact.engine.results import NodeResult
from openartifact.graph.node_types import FailureMode, node_type
from openartifact.models import NodeKind
from tests.helpers import connect, graph_url, kind_of, node, post
from tests.test_branching import SET_PRIORITY, _branching_run, _steps
from tests.test_preflight import _codes, _findings


def group(*items: dict[str, Any], mode: str = "all") -> dict[str, Any]:
    return {"type": "group", "mode": mode, "items": list(items)}


def cond(
    left: str, operator: str = "equals", right: str = "", value_type: str = "string"
) -> dict[str, Any]:
    return {
        "type": "condition",
        "value_type": value_type,
        "operator": operator,
        "left": left,
        "right": right,
    }


def _view(
    variables: dict[str, Any] | None = None,
    nodes: dict[str, NodeResult] | None = None,
    **options: Any,
) -> RunView:
    context = RunContext()
    context.set_vars(variables or {})
    graph = {"name": "A", "nodes": []}
    for name, result in (nodes or {}).items():
        context.record({"name": name, "kind": "code"}, result, "pass")
        graph["nodes"].append({"id": name, "kind": "code", "name": name})  # type: ignore[attr-defined]
    return RunView(context, NodeIndex.of_graphs([graph]), **options)


def _run(tree: dict[str, Any], view: RunView | None = None, **config: Any) -> NodeResult:
    return evaluate_if({"conditions": tree, **config}, view or _view())


# ── the evaluation: all, any, nested ─────────────────────────────────


def test_an_all_group_passes_only_when_every_condition_holds() -> None:
    view = _view({"priority": "high", "n": 7})
    both = _run(
        group(cond("${var.priority}", "equals", "high"), cond("${var.n}", ">", "5", "number")), view
    )
    assert (both.outcome, both.port, both.output) == ("pass", "pass", "pass")
    one_fails = _run(
        group(cond("${var.priority}", "equals", "high"), cond("${var.n}", ">", "9", "number")), view
    )
    assert (one_fails.outcome, one_fails.port, one_fails.output) == ("pass", "not_pass", "not_pass")


def test_an_any_group_passes_when_one_condition_holds() -> None:
    view = _view({"a": "1"})
    tree = group(cond("${var.a}", "equals", "2"), cond("${var.a}", "equals", "1"), mode="any")
    assert _run(tree, view).port == "pass"
    none = group(cond("${var.a}", "equals", "2"), cond("${var.a}", "equals", "3"), mode="any")
    assert _run(none, view).port == "not_pass"


def test_nested_groups_combine_by_their_own_mode() -> None:
    view = _view({"tier": "gold", "n": "3"})
    # tier is gold AND (n > 10 OR n < 5)
    tree = group(
        cond("${var.tier}", "equals", "gold"),
        group(
            cond("${var.n}", ">", "10", "number"), cond("${var.n}", "<", "5", "number"), mode="any"
        ),
    )
    result = _run(tree, view)
    assert result.port == "pass" and result.data is not None
    assert [c["path"] for c in result.data["conditions"]] == [
        "items[0]",
        "items[1].items[0]",
        "items[1].items[1]",
    ]
    assert [c["result"] for c in result.data["conditions"]] == [True, False, True]
    flipped = _run(tree, _view({"tier": "silver", "n": "3"}))
    assert flipped.port == "not_pass"


def test_the_data_has_the_overall_result_and_each_condition_with_cut_values() -> None:
    view = _view({"long": "x" * 500})
    result = _run(group(cond("${var.long}", "contains", "x")), view)
    assert result.data is not None and result.data["condition"] is True
    (only,) = result.data["conditions"]
    assert (only["type"], only["operator"], only["result"], only["error"]) == (
        "string",
        "contains",
        True,
        None,
    )
    assert only["left"] == "x" * SHOWN_CHARS + "…" and only["right"] == "x"
    assert "rows" not in result.data  # the flat rows are gone


def test_references_are_resolved_before_the_comparison() -> None:
    view = _view(
        {"threshold": "5"},
        nodes={"Check": NodeResult("pass", output="42\n", data={"tier": "gold", "n": [1]})},
    )
    tree = group(
        cond("${node.Check.output}", "equals", "42"),
        cond("${node.Check.data.tier}", "equals", "gold"),
        cond("${node.Check.data.n}", "equals", "[1]"),
        cond("${node.Check.outcome}", "equals", "pass"),
        cond("${var.threshold}", "<", "${node.Check.output}", "number"),
    )
    assert _run(tree, view).port == "pass"


def test_case_sensitive_is_a_setting_of_the_node_for_strings() -> None:
    tree = group(cond("Gold", "equals", "gold"))
    assert _run(tree).port == "not_pass"
    assert _run(tree, case_sensitive=False).port == "pass"


def test_a_right_side_the_operator_ignores_is_not_resolved() -> None:
    result = _run(group(cond("x", "is empty", "${var.missing}")))
    assert (result.outcome, result.port) == ("pass", "not_pass")


# ── the evaluation: arrays and objects (JSON text, card #453) ────────


def _fetched() -> RunView:
    """A node whose data holds a list and an object, and variables that hold JSON text."""
    data = {
        "items": [{"id": 7, "tags": ["a", "b"]}, {"id": 8, "tags": []}],
        "tags": ["red", "green"],
        "meta": {"page": 1, "next": None, "owner": {"name": "ada"}},
        "empty": [],
        "count": 3,
    }
    return _view(
        {"raw": '{"a": [1, 2.50, true]}', "bad": "{oops", "blank": "", "path": "owner.name"},
        nodes={"Fetch": NodeResult("pass", output="done", data=data)},
    )


def test_the_data_of_a_node_is_read_as_json_by_array_and_object() -> None:
    tree = group(
        cond("${node.Fetch.data.tags}", "contains", "red", "array"),
        cond("${node.Fetch.data.tags}", "not contains", "blue", "array"),
        cond("${node.Fetch.data.tags}", "length equals", "2", "array"),
        cond("${node.Fetch.data.items}", "length greater than", "1", "array"),
        cond("${node.Fetch.data.items}", "length less than", "3", "array"),
        cond("${node.Fetch.data.items}", "contains", '{"id": 8, "tags": []}', "array"),
        cond("${node.Fetch.data.empty}", "is empty", "", "array"),
        cond("${node.Fetch.data.items}", "is not empty", "", "array"),
        cond("${node.Fetch.data.meta}", "has key", "owner.name", "object"),
        cond("${node.Fetch.data.meta}", "has key", "next", "object"),  # null is a value
        cond("${node.Fetch.data.meta}", "does not have key", "owner.mail", "object"),
        cond("${node.Fetch.data.meta}", "is not empty", "", "object"),
        cond("${var.raw}", "has key", "a.2", "object"),  # an index into an array in it
        cond("${var.raw}", "has key", "a.3", "object"),
        cond("${var.raw}", "has key", "${var.path}", "object"),
    )
    result = _run(tree, _fetched())
    assert (result.outcome, result.port) == ("pass", "not_pass")
    assert result.data is not None
    verdicts = [c["result"] for c in result.data["conditions"]]
    # only index 3 of an array of three and the path owner.name of the raw text are not there
    assert verdicts == [True] * 13 + [False, False]


def test_a_json_condition_that_holds_passes_and_the_trace_shows_the_text() -> None:
    tree = group(
        cond("${var.raw}", "has key", "a.2", "object"),
        cond("${node.Fetch.data.tags}", "contains", "green", "array"),
        mode="any",
    )
    result = _run(tree, _fetched())
    assert (result.outcome, result.port) == ("pass", "pass")
    assert result.data is not None
    assert result.data["conditions"][1]["left"] == '["red","green"]'
    assert result.data["conditions"][1]["type"] == "array"


@pytest.mark.parametrize(
    ("value_type", "operator", "left", "right", "reason"),
    [
        ("array", "is empty", "${var.bad}", "", "left value '{oops' is not valid JSON"),
        ("array", "is empty", "${var.blank}", "", "left value is empty"),
        (
            "array",
            "length equals",
            "${node.Fetch.data.meta}",
            "1",
            "left value is an object, not an array",
        ),
        (
            "object",
            "has key",
            "${node.Fetch.data.tags}",
            "a",
            "left value is an array, not an object",
        ),
        (
            "object",
            "is empty",
            "${node.Fetch.data.count}",
            "",
            "left value is a number, not an object",
        ),
        (
            "array",
            "length greater than",
            "${node.Fetch.data.tags}",
            "two",
            "right value 'two' is not a whole number",
        ),
        ("object", "has key", "${node.Fetch.data.meta}", "owner..name", "is not a key path"),
        ("object", "has key", "${var.raw}", "${var.blank}", "is not a key path"),
    ],
)
def test_a_json_text_that_does_not_fit_is_an_error_of_the_node_with_its_path(
    value_type: str, operator: str, left: str, right: str, reason: str
) -> None:
    tree = group(cond("a", "equals", "a"), cond(left, operator, right, value_type))
    result = _run(tree, _fetched())
    assert (result.outcome, result.port, result.error_kind) == ("fail", "fail", "invalid_input")
    assert result.reason is not None and "items[1]" in result.reason and reason in result.reason
    assert result.data is not None and result.data["condition"] is None
    assert [c["result"] for c in result.data["conditions"]] == [True, None]


def test_the_right_side_of_is_empty_on_an_array_is_not_resolved() -> None:
    result = _run(group(cond("[]", "is empty", "${var.missing}", "array")))
    assert (result.outcome, result.port) == ("pass", "pass")


def test_a_key_path_may_be_a_reference() -> None:
    tree = group(cond("${node.Fetch.data.meta}", "has key", "${var.path}", "object"))
    assert _run(tree, _fetched()).port == "pass"


# ── the evaluation: things that go wrong are an error of the node ────


def test_a_value_that_cannot_be_converted_is_an_error_with_its_path() -> None:
    tree = group(cond("a", "equals", "a"), cond("many", ">", "5", "number"))
    result = _run(tree)
    assert (result.outcome, result.port, result.error_kind) == ("fail", "fail", "invalid_input")
    assert result.reason is not None and "items[1]" in result.reason
    assert "left value 'many' is not a number" in result.reason
    assert result.data is not None and result.data["condition"] is None
    assert [c["result"] for c in result.data["conditions"]] == [True, None]


def test_a_reference_that_cannot_be_resolved_is_an_error_that_names_it() -> None:
    result = _run(group(cond("${var.missing}", "equals", "x")))
    assert (result.outcome, result.port, result.error_kind) == ("fail", "fail", "invalid_input")
    assert result.reason is not None and "${var.missing}" in result.reason
    assert "items[0]" in result.reason
    ghost = _run(group(cond("${node.Nobody.output}", "is empty")))
    assert ghost.port == "fail" and 'no node is named "Nobody"' in str(ghost.reason)


def test_an_invalid_tree_is_an_error_with_the_path_of_the_problem() -> None:
    bad = group(cond("a"), {**cond("b"), "operator": "matches"})
    result = _run(bad)
    assert (result.outcome, result.port, result.error_kind) == ("fail", "fail", "invalid_input")
    assert result.reason is not None and "items[1]" in result.reason
    assert "operator 'matches' does not belong to type 'string'" in result.reason
    assert _run({"type": "group", "mode": "all", "items": []}).reason is not None


def test_a_node_of_the_old_format_is_not_read() -> None:
    result = evaluate_if(
        {"left_1": "a", "operator_1": "equals", "right_1": "a", "combine": "all"}, _view()
    )
    assert (result.outcome, result.port, result.error_kind) == ("fail", "fail", "invalid_input")
    assert result.reason == "old If format is no longer supported: set the conditions again"


# ── numbers and times ────────────────────────────────────────────────


def test_numbers_are_read_with_the_decimal_separator_of_the_run() -> None:
    comma = _view({"price": "1,5"}, decimal_separator=",")
    assert _run(group(cond("${var.price}", ">", "1,25", "number")), comma).port == "pass"
    wrong = _run(group(cond("${var.price}", ">", "1.25", "number")), comma)
    assert wrong.port == "fail" and "the decimal separator is ','" in str(wrong.reason)
    point = _view({"price": "1,5"})  # the default is the point: a comma is an error
    assert _run(group(cond("${var.price}", ">", "1", "number")), point).port == "fail"


class _Ticking:
    def __init__(self) -> None:
        self.at = datetime(2026, 12, 3, 9, 15, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.at


def test_now_is_compared_as_the_time_of_the_evaluation(monkeypatch: pytest.MonkeyPatch) -> None:
    ticking = _Ticking()
    monkeypatch.setattr(clock, "utcnow", ticking)
    tree = group(cond("${now}", "is before", "2026-12-03T10:00:00", "datetime"))
    assert _run(tree).port == "pass"
    ticking.at += timedelta(hours=1)  # the clock moves, the same node decides otherwise
    assert _run(tree).port == "not_pass"
    first = _run(group(cond("${now}", "is equal to", "2026-12-03T10:15:00Z", "datetime")))
    assert first.data is not None and first.data["conditions"][0]["left"] == "2026-12-03T10:15:00Z"
    assert first.port == "pass"


# ── the kind: settings and ports ─────────────────────────────────────

DEFAULT_TREE = group(cond(""))


def test_the_kind_describes_its_settings_and_ports(client: TestClient) -> None:
    described = {t["kind"]: t for t in client.get("/api/node-types").json()}["if"]
    assert [(p["name"], p["label"]) for p in described["outputs"]] == [
        ("pass", "Pass"),
        ("not_pass", "Not pass"),
        ("fail", "On Fail"),
    ]
    fail = described["outputs"][2]
    assert fail["visible_when"] == {"setting": "on_failure", "equals": "error_output"}
    settings = {s["key"]: s for s in described["settings"]}
    assert list(settings) == ["conditions", "case_sensitive", "on_failure"]
    assert settings["conditions"]["type"] == "conditions"
    assert settings["conditions"]["default"] == DEFAULT_TREE
    assert settings["conditions"]["stored_in"] == "config"
    assert list(settings["conditions"]["value_types"]) == [
        "string",
        "number",
        "boolean",
        "datetime",
        "array",
        "object",
    ]
    assert [o["name"] for o in settings["conditions"]["value_types"]["object"]] == [
        "has key",
        "does not have key",
        "is empty",
        "is not empty",
    ]
    assert settings["on_failure"]["options"] == ["fail", "error_output"]  # no Continue
    assert settings["on_failure"]["option_labels"] == {
        "fail": "Stop the run",
        "error_output": "Error output",
    }
    assert settings["on_failure"]["default"] == "fail"
    assert settings["case_sensitive"]["default"] is True
    assert "retry" not in settings
    assert not any(
        k.startswith(("left_", "right_", "operator_")) or k == "combine" for k in settings
    )


def test_a_new_node_starts_with_one_empty_condition(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Rules")
    made = node(client, action, "if")
    assert made["config"]["conditions"] == DEFAULT_TREE
    assert made["config"]["on_failure"] == "fail"


def test_the_conditions_are_validated_on_save(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Rules")
    made = node(client, action, "if")
    url = f"{graph_url(action)}/nodes/{made['id']}"

    def patch(config: dict[str, Any]) -> Any:
        return client.patch(url, json={"config": config})

    nested = group(cond("${var.a}", "is empty"), group(cond("1", ">", "0", "number"), mode="any"))
    saved = patch({"conditions": nested})
    assert saved.status_code == 200 and saved.json()["config"]["conditions"] == nested
    bad_mode = patch({"conditions": {**nested, "mode": "some"}})
    assert bad_mode.status_code == 422 and "'mode' must be 'all' or 'any'" in bad_mode.text
    bad_operator = patch({"conditions": group(cond("a", ">", "1"))})
    assert bad_operator.status_code == 422 and "items[0]" in bad_operator.text
    assert "does not belong to type 'string'" in bad_operator.text
    not_an_object = patch({"conditions": "a = b"})
    assert not_an_object.status_code == 422 and "must be an object" in not_an_object.text
    deep: dict[str, Any] = group(cond("a"))
    for _ in range(10):
        deep = group(deep)
    too_deep = patch({"conditions": deep})
    assert too_deep.status_code == 422 and "nested too deep" in too_deep.text
    many = patch({"conditions": group(*[cond("a")] * 201)})
    assert many.status_code == 422 and "more than 200 conditions" in many.text
    four_deep = group(group(group(cond("a"))))  # depth 4 is allowed; only the interface asks
    assert patch({"conditions": four_deep}).status_code == 200
    secret = patch({"conditions": group(cond("x", "equals", "${secret:API_KEY}"))})
    assert secret.status_code == 422 and "cannot be used in a condition" in secret.text
    assert "API_KEY" not in secret.text  # the refusal never repeats the name that was written
    assert patch({"on_failure": "continue"}).status_code == 422
    assert patch({"on_failure": "error_output"}).status_code == 200
    assert patch({"retry": {"enabled": True}}).status_code == 422
    assert patch({"left_1": "x"}).status_code == 422
    assert patch({"combine": "any"}).status_code == 422


def test_reference_hints_look_into_every_condition_of_the_tree(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Hints")
    node(client, action, "code", name="Fetch")
    made = node(client, action, "if")
    url = f"{graph_url(action)}/nodes/{made['id']}"
    ok = client.patch(
        url,
        json={"config": {"conditions": group(cond("${node.Fetch.output}", "is empty"))}},
    ).json()
    assert ok["warnings"] == []
    nested = group(
        cond("a"), group(cond("b", "equals", "${node.Nobody.output} ${node.x}"), mode="any")
    )
    bad = client.patch(url, json={"config": {"conditions": nested}}).json()
    assert any("no node is named" in w for w in bad["warnings"])
    assert any("malformed" in w for w in bad["warnings"])


def test_ports_are_pass_not_pass_and_the_error_output_only_when_switched_on(
    client: TestClient,
) -> None:
    action = post(client, "/api/actions", name="Ports")
    output = kind_of(client, action, "output")
    branch = node(client, action, "if")

    def edge(port: str) -> Any:
        return client.post(
            f"{graph_url(action)}/edges",
            json={
                "source_id": branch["id"],
                "source_port": port,
                "target_id": output["id"],
                "target_port": "pass",
            },
        )

    for gone in ("yes", "no", "else", "out"):
        assert edge(gone).status_code == 422, gone
    assert edge("fail").status_code == 422  # the error output is not there yet
    assert edge("pass").status_code == 201
    assert edge("not_pass").status_code == 201
    client.patch(
        f"{graph_url(action)}/nodes/{branch['id']}", json={"config": {"on_failure": "error_output"}}
    )
    assert edge("fail").status_code == 201
    assert node_type(NodeKind.IF).input_names() == ("in",)
    assert node_type(NodeKind.IF).output_names() == ("pass", "not_pass", "fail")
    assert FailureMode.CONTINUE not in node_type(NodeKind.IF).settings[-1].options  # type: ignore[operator]


# ── the run: Stop the run or the error output ────────────────────────

IF_HIGH = group(cond("${var.priority}", "equals", "high"), cond("${var.score}", ">", "5", "number"))
IF_BROKEN = group(cond("${var.priority}", ">", "5", "number"))


def test_a_pass_goes_through_pass_and_the_flow_shows_it(client: TestClient) -> None:
    _, task, _ = _branching_run(
        client,
        SET_PRIORITY,
        "if",
        {"conditions": IF_HIGH},
        ("pass", "not_pass"),
        declared="priority\nscore",
    )
    steps = _steps(client, task)
    assert [s["node_name"] for s in steps] == [
        "Trigger",
        "Classify",
        "Decide",
        "Went pass",
        "Output",
    ]
    decide = steps[2]
    assert (decide["outcome"], decide["port"]) == ("pass", "pass")
    assert decide["data"]["condition"] is True
    assert [c["result"] for c in decide["data"]["conditions"]] == [True, True]


def test_a_not_pass_goes_through_not_pass(client: TestClient) -> None:
    tree = group(cond("${var.score}", "<", "5", "number"))
    _, task, _ = _branching_run(
        client, SET_PRIORITY, "if", {"conditions": tree}, ("pass", "not_pass")
    )
    steps = _steps(client, task)
    assert [s["node_name"] for s in steps][-2:] == ["Went not_pass", "Output"]
    assert (steps[2]["outcome"], steps[2]["port"]) == ("pass", "not_pass")


def test_an_error_stops_the_run_by_default(client: TestClient) -> None:
    _, task, _ = _branching_run(
        client,
        SET_PRIORITY,
        "if",
        {"conditions": IF_BROKEN},
        ("pass", "not_pass"),
        status="failed",
    )
    decide = _steps(client, task)[-1]
    assert decide["node_name"] == "Decide" and decide["outcome"] == "fail"
    assert "items[0]" in decide["reason"] and "is not a number" in decide["reason"]
    assert decide["data"]["error"]["mode"] == "fail"


def test_an_error_takes_the_error_output_when_it_is_on(client: TestClient) -> None:
    config = {"conditions": IF_BROKEN, "on_failure": "error_output"}
    _, task, _ = _branching_run(client, SET_PRIORITY, "if", config, ("pass", "fail"))
    steps = _steps(client, task)
    assert [s["node_name"] for s in steps] == [
        "Trigger",
        "Classify",
        "Decide",
        "Went fail",
        "Output",
    ]
    assert (steps[2]["outcome"], steps[2]["port"]) == ("fail", "fail")
    assert steps[2]["data"]["error"]["mode"] == "error_output"
    assert steps[2]["error_kind"] == "invalid_input"


def test_the_snapshot_freezes_the_conditions(client: TestClient) -> None:
    _, task, action = _branching_run(
        client, SET_PRIORITY, "if", {"conditions": IF_HIGH}, ("pass", "not_pass")
    )
    decide = next(n for n in client.get(graph_url(action)).json()["nodes"] if n["name"] == "Decide")
    client.patch(
        f"{graph_url(action)}/nodes/{decide['id']}",
        json={"config": {"conditions": group(cond("low"))}},
    )
    execution = client.get(f"/api/tasks/{task['id']}/executions").json()["items"][0]
    flow = client.get(f"/api/tasks/{task['id']}/executions/{execution['id']}/flow").json()
    frozen = next(n for n in flow["graphs"][action["id"]]["nodes"] if n["name"] == "Decide")
    assert frozen["config"]["conditions"] == IF_HIGH


# ── the check before publishing ──────────────────────────────────────


def _action_with_if(
    client: TestClient, tree: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    action = post(client, "/api/actions", name=f"A {uuid.uuid4().hex[:6]}")
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    decide = node(client, action, "if", name="Decide", config={"conditions": tree})
    connect(client, action, trigger, "out", decide, "in")
    connect(client, action, decide, "pass", output, "pass")
    connect(client, action, decide, "not_pass", output, "pass")
    return action, decide


def _store_raw(client: TestClient, decide: dict[str, Any], config: dict[str, Any]) -> None:
    """What the API refuses cannot be saved by it: write the stored config the way an old version or a hand edit left it."""
    settings = client.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        db.execute(
            "UPDATE graph_nodes SET config = ? WHERE id = ?", (json.dumps(config), decide["id"])
        )


def test_a_good_tree_has_no_findings(client: TestClient) -> None:
    action, _ = _action_with_if(
        client,
        group(
            cond("${card.title}", "contains", "x"),
            cond("${now}", "is after", "2026-01-01", "datetime"),
        ),
    )
    assert _findings(client, action) == []


def test_array_and_object_conditions_are_saved_and_have_no_findings(client: TestClient) -> None:
    action, _ = _action_with_if(
        client,
        group(
            cond("${card.title}", "length greater than", "0", "array"),
            cond("${card.title}", "has key", "a.b", "object"),
        ),
    )
    assert _findings(client, action) == []


def test_an_operator_of_another_type_is_refused_for_the_new_types(client: TestClient) -> None:
    action, decide = _action_with_if(client, group(cond("a")))
    _store_raw(client, decide, {"conditions": group(cond("x", "contains", "y", "object"))})
    found = [f for f in _findings(client, action) if f["code"] == "condition_tree_invalid"]
    assert len(found) == 1 and "does not belong to type 'object'" in found[0]["message"]


def test_an_empty_value_is_a_warning_not_an_error(client: TestClient) -> None:
    action, _ = _action_with_if(client, group(cond("${card.title}", "is empty"), cond("")))
    found = _findings(client, action)
    assert [(f["level"], f["code"], f["node_name"]) for f in found] == [
        ("warning", "condition_value_empty", "Decide")
    ]
    assert "items[1]" in found[0]["message"]


def test_a_new_node_is_a_warning_only(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Fresh")
    node(client, action, "if", name="Decide")
    found = _findings(client, action)
    assert [(f["level"], f["code"]) for f in found] == [("warning", "condition_value_empty")]


def test_the_references_of_every_condition_are_checked(client: TestClient) -> None:
    tree = group(
        cond("a", "equals", "${node.Nobody.output}"),
        group(cond("${card.nothing}", "is empty")),
    )
    action, _ = _action_with_if(client, tree)
    found = _findings(client, action)
    codes = _codes(found)
    assert "node_missing" in codes and "card_field_missing" in codes


def test_a_secret_in_a_condition_is_an_error(client: TestClient) -> None:
    action, decide = _action_with_if(client, group(cond("a")))
    _store_raw(client, decide, {"conditions": group(cond("${secret:API_KEY}", "contains", "x"))})
    found = _findings(client, action)
    assert "condition_secret" in _codes(found)
    assert "items[0]" in next(f for f in found if f["code"] == "condition_secret")["message"]


def test_an_invalid_tree_is_an_error_with_its_path(client: TestClient) -> None:
    action, decide = _action_with_if(client, group(cond("a")))
    _store_raw(client, decide, {"conditions": group(cond("a"), {**cond("b"), "operator": ">"})})
    found = [f for f in _findings(client, action) if f["code"] == "condition_tree_invalid"]
    assert len(found) == 1 and found[0]["level"] == "error"
    assert (
        "items[1]" in found[0]["message"]
        and "does not belong to type 'string'" in found[0]["message"]
    )


def test_depth_four_is_no_error_and_the_guard_limits_are(client: TestClient) -> None:
    action, decide = _action_with_if(client, group(group(group(cond("a", "equals", "b")))))
    assert _findings(client, action) == []
    deep: dict[str, Any] = group(cond("a", "equals", "b"))
    for _ in range(10):
        deep = group(deep)
    _store_raw(client, decide, {"conditions": deep})
    found = _findings(client, action)
    assert [(f["level"], f["code"]) for f in found] == [("error", "condition_tree_invalid")]
    assert "nested too deep" in found[0]["message"]
    _store_raw(client, decide, {"conditions": group(*[cond("a", "equals", "b")] * 201)})
    assert "more than 200 conditions" in _findings(client, action)[0]["message"]


def test_a_node_of_the_old_format_is_refused_clearly(client: TestClient) -> None:
    action, decide = _action_with_if(client, group(cond("a", "equals", "b")))
    _store_raw(
        client,
        decide,
        {"left_1": "${var.x}", "operator_1": "equals", "right_1": "1", "combine": "all"},
    )
    found = _findings(client, action)
    old = [f for f in found if f["code"] == "if_old_format"]
    assert len(old) == 1 and old[0]["level"] == "error"
    assert old[0]["message"] == "old If format is no longer supported: set the conditions again"
    assert old[0]["node_name"] == "Decide"


def test_saving_the_conditions_clears_what_the_old_format_left(client: TestClient) -> None:
    action, decide = _action_with_if(client, group(cond("a", "equals", "b")))
    _store_raw(client, decide, {"left_1": "${var.x}", "combine": "any"})
    assert "if_old_format" in _codes(_findings(client, action))
    response = client.patch(
        f"{graph_url(action)}/nodes/{decide['id']}",
        json={"config": {"conditions": group(cond("${var.x}", "equals", "1"))}},
    )
    assert response.status_code == 200, response.text
    assert "if_old_format" not in _codes(_findings(client, action))
