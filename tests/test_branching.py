"""The If and Switch nodes (ADR-034): comparison rules, ports, validation and runs through the engine."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from alembic import command
from openartifact.engine.branching import (
    UnevaluableError,
    compare,
    evaluate_switch,
)
from openartifact.engine.context import NodeIndex, RunContext, RunView
from openartifact.engine.executors import _note_variables
from openartifact.engine.results import NodeResult
from openartifact.graph.node_types import OPERATORS, UNARY_OPERATORS, node_type
from openartifact.models import NodeKind
from tests.helpers import (
    alembic_config,
    build_pipeline,
    condition,
    connect,
    graph_url,
    kind_of,
    link,
    make_task,
    node,
    post,
    run_of,
    tree,
    wait_for_run,
)


def _view(
    variables: dict[str, Any] | None = None, nodes: dict[str, NodeResult] | None = None
) -> RunView:
    context = RunContext()
    context.set_vars(variables or {})
    graph = {"name": "A", "nodes": []}
    for name, result in (nodes or {}).items():
        context.record({"name": name, "kind": "code"}, result, "pass")
        graph["nodes"].append({"id": name, "kind": "code", "name": name})  # type: ignore[attr-defined]
    return RunView(context, NodeIndex.of_graphs([graph]))


# ── comparison rules ─────────────────────────────────────────────────

TRUE_CASES = [
    ("a", "equals", "a"),
    ("1.0", "equals", "1"),  # both numbers: numeric
    ("1e2", "equals", "100"),
    (" a \n", "equals", "a"),  # white space around is ignored
    ("a", "not equals", "b"),
    ("abc", "contains", "b"),
    ("abc", "not contains", "x"),
    ("abc", "starts with", "ab"),
    ("abc", "ends with", "bc"),
    ("", "is empty", ""),
    ("  ", "is empty", ""),
    ("null", "is empty", ""),
    ("[]", "is empty", ""),
    ("{ }", "is empty", ""),
    ("0", "is not empty", ""),
    ("[1]", "is not empty", ""),
    ("nullable", "is not empty", ""),
    ("10", "greater than", "9"),  # numbers, not text: "10" > "9"
    ("-1.5", "less than", "+2"),
    ("3", "greater or equal", "3"),
    ("3", "less or equal", "3.0"),
    ("true", "is true", ""),
    ("false", "is false", ""),
]
FALSE_CASES = [
    ("a", "equals", "b"),
    ("1", "equals", "1.5"),
    ("a", "not equals", "a"),
    ("abc", "contains", "x"),
    ("abc", "not contains", "b"),
    ("abc", "starts with", "bc"),
    ("abc", "ends with", "ab"),
    ("x", "is empty", ""),
    ("", "is not empty", ""),
    ("9", "greater than", "10"),
    ("2", "less than", "2"),
    ("2", "greater or equal", "3"),
    ("4", "less or equal", "3"),
    ("false", "is true", ""),
    ("true", "is false", ""),
]
ELSE_CASES = [
    ("abc", "greater than", "1"),
    ("1", "less than", "abc"),
    ("", "greater or equal", "1"),
    ("1", "less or equal", ""),
    ("yes", "is true", ""),
    ("True", "is false", ""),
    ("1", "is true", ""),
]


def test_every_operator_is_in_the_matrix() -> None:
    covered = {o for _, o, _ in TRUE_CASES} | {o for _, o, _ in FALSE_CASES}
    assert covered == set(OPERATORS)
    assert set(OPERATORS) >= UNARY_OPERATORS


@pytest.mark.parametrize(("left", "operator", "right"), TRUE_CASES)
def test_operators_that_hold(left: str, operator: str, right: str) -> None:
    assert compare(left, operator, right) is True


@pytest.mark.parametrize(("left", "operator", "right"), FALSE_CASES)
def test_operators_that_do_not_hold(left: str, operator: str, right: str) -> None:
    assert compare(left, operator, right) is False


@pytest.mark.parametrize(("left", "operator", "right"), ELSE_CASES)
def test_numbers_and_booleans_are_parsed_strictly(left: str, operator: str, right: str) -> None:
    with pytest.raises(UnevaluableError):
        compare(left, operator, right)


def test_case_sensitivity_is_on_by_default_and_can_be_switched_off() -> None:
    assert compare("Gold", "equals", "gold") is False
    assert compare("Gold", "equals", "gold", case_sensitive=False) is True
    assert compare("Gold", "contains", "OL", case_sensitive=False) is True
    assert compare("Gold", "starts with", "go") is False


def test_text_that_looks_like_a_number_only_on_one_side_compares_as_text() -> None:
    assert compare("1", "equals", "one") is False
    assert compare("007", "equals", "7") is True  # both numbers


# ── the If node ──────────────────────────────────────────────────────


# ── the Switch node ──────────────────────────────────────────────────


def test_switch_takes_the_first_matching_case_or_else() -> None:
    config = {"value": "${var.tier}", "case_1": "silver", "case_2": "gold", "case_4": "gold"}
    gold = evaluate_switch(config, _view({"tier": "gold"}))
    # a case without an operator compares with "equals", as Switches did before operators existed
    assert (gold.outcome, gold.port, gold.data) == (
        "pass",
        "case_2",
        {
            "value": "gold",
            "matched": "case_2",
            "cases": [
                {"case": "case_1", "operator": "equals", "right": "silver", "result": False},
                {"case": "case_2", "operator": "equals", "right": "gold", "result": True},
            ],
        },
    )
    none = evaluate_switch(config, _view({"tier": "bronze"}))
    assert (none.outcome, none.port) == ("pass", "else")
    assert none.data == {
        "value": "bronze",
        "matched": None,
        "cases": [
            {"case": "case_1", "operator": "equals", "right": "silver", "result": False},
            {"case": "case_2", "operator": "equals", "right": "gold", "result": False},
            {"case": "case_4", "operator": "equals", "right": "gold", "result": False},
        ],
    }
    assert evaluate_switch(config, _view({"tier": " silver\n"})).port == "case_1"
    assert evaluate_switch(config, _view({"tier": "GOLD"})).port == "else"
    assert (
        evaluate_switch({**config, "case_sensitive": False}, _view({"tier": "GOLD"})).port
        == "case_2"
    )


def test_an_empty_case_never_matches_and_an_unresolvable_value_is_an_error() -> None:
    assert evaluate_switch({"value": "${var.x}", "case_1": ""}, _view({"x": ""})).port == "else"
    broken = evaluate_switch({"value": "${var.x}", "case_1": "a"}, _view())
    assert (broken.outcome, broken.port, broken.data) == (
        "fail",
        "else",
        {"value": None, "matched": None, "cases": []},
    )
    assert "${var.x}" in str(broken.reason)


def test_each_case_has_its_own_operator() -> None:
    config = {
        "value": "${var.score}",
        "case_1": "90",
        "case_operator_1": "greater or equal",
        "case_2": "50",
        "case_operator_2": "greater than",
        "case_operator_3": "is not empty",
    }
    assert evaluate_switch(config, _view({"score": "95"})).port == "case_1"
    assert evaluate_switch(config, _view({"score": "70"})).port == "case_2"
    assert evaluate_switch(config, _view({"score": "10"})).port == "case_3"  # needs no value
    assert evaluate_switch(config, _view({"score": ""})).port == "else"
    contains = {"value": "${var.text}", "case_1": "urgent", "case_operator_1": "contains"}
    assert evaluate_switch(contains, _view({"text": "this is URGENT"})).port == "else"
    assert evaluate_switch(
        {**contains, "case_sensitive": False}, _view({"text": "URGENT!"})
    ).port == ("case_1")


def test_a_case_may_read_the_run_and_a_case_that_cannot_be_compared_is_an_error() -> None:
    config = {"value": "${var.score}", "case_1": "${var.threshold}", "case_operator_1": "less than"}
    held = evaluate_switch(config, _view({"score": "3", "threshold": "5"}))
    assert held.port == "case_1" and (held.data or {})["cases"][0]["right"] == "5"
    not_a_number = evaluate_switch(config, _view({"score": "many", "threshold": "5"}))
    assert (not_a_number.outcome, not_a_number.port) == ("fail", "else")
    assert not_a_number.reason == "Case 1: both sides must be numbers for less than"
    missing = evaluate_switch(config, _view({"score": "3"}))
    assert missing.outcome == "fail" and "${var.threshold}" in str(missing.reason)


def test_a_case_is_used_when_it_has_a_value_or_an_operator_that_needs_none() -> None:
    from openartifact.graph.node_types import switch_case_used

    assert switch_case_used({"case_1": "x"}, "case_1")
    assert not switch_case_used({"case_1": "  "}, "case_1")
    assert not switch_case_used({}, "case_1")
    assert switch_case_used({"case_operator_2": "is empty"}, "case_2")
    assert not switch_case_used({"case_operator_2": "contains"}, "case_2")


# ── registry, settings and connection rules ──────────────────────────


def test_the_registry_describes_the_branching_nodes(client: TestClient) -> None:
    described = {t["kind"]: t for t in client.get("/api/node-types").json()}
    kinds = list(described)
    assert (
        kinds.index("if") > kinds.index("http") and kinds.index("switch") == kinds.index("if") + 1
    )
    for kind in ("if", "switch"):
        assert (
            described[kind]["scopes"],
            described[kind]["addable"],
            described[kind]["chain"],
        ) == (
            ["action"],
            True,
            True,
        )
        assert [p["name"] for p in described[kind]["inputs"]] == ["in"]
    assert not any(
        s["key"] == "on_failure" for s in described["switch"]["settings"]
    )  # the Switch cannot fail open
    assert any(
        s["key"] == "on_failure" for s in described["if"]["settings"]
    )  # the If has the error output (card #450)
    assert [p["name"] for p in described["switch"]["outputs"]] == [
        *(f"case_{n}" for n in range(1, 7)),
        "else",
    ]
    settings = {s["key"]: s for s in described["switch"]["settings"]}
    assert settings["case_operator_6"]["options"] == list(OPERATORS)
    assert settings["case_sensitive"]["default"] is True
    assert described["code"]["settings"][3]["key"] == "sets_variables"


def test_switch_settings_are_validated_on_save_and_a_secret_is_refused(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Rules")
    switch = node(client, action, "switch")
    assert (
        client.patch(
            f"{graph_url(action)}/nodes/{switch['id']}", json={"config": {"value": "${secret:K}"}}
        ).status_code
        == 422
    )
    assert (
        client.patch(
            f"{graph_url(action)}/nodes/{switch['id']}", json={"config": {"case_7": "x"}}
        ).status_code
        == 422
    )


def test_reference_hints_come_back_as_warnings(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Hints")
    node(client, action, "code", name="Fetch")
    switch = node(client, action, "switch")
    hint = client.patch(
        f"{graph_url(action)}/nodes/{switch['id']}",
        json={"config": {"value": "${node.Ghost.data}"}},
    ).json()
    assert any("Ghost" in w for w in hint["warnings"])


def test_only_declared_ports_exist_and_unused_cases_have_no_edge(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Ports")
    output = kind_of(client, action, "output")
    branch, switch = (
        node(client, action, "if"),
        node(client, action, "switch", config={"case_2": "gold"}),
    )
    for source, port in (
        (branch, "yes"),
        (branch, "no"),
        (branch, "else"),
        (branch, "out"),
        (branch, "fail"),  # there only with If the node fails = Error output
        (switch, "case_7"),
        (switch, "yes"),
    ):
        response = client.post(
            f"{graph_url(action)}/edges",
            json={
                "source_id": source["id"],
                "source_port": port,
                "target_id": output["id"],
                "target_port": "pass",
            },
        )
        assert response.status_code == 422, (port, response.text)
    unused = client.post(
        f"{graph_url(action)}/edges",
        json={
            "source_id": switch["id"],
            "source_port": "case_1",
            "target_id": output["id"],
            "target_port": "pass",
        },
    )
    assert unused.status_code == 422 and "unused" in unused.text
    for source, port in (
        (branch, "pass"),
        (branch, "not_pass"),
        (switch, "case_2"),
        (switch, "else"),
    ):
        connect(client, action, source, port, output, "pass")
    again = client.post(
        f"{graph_url(action)}/edges",
        json={
            "source_id": branch["id"],
            "source_port": "pass",
            "target_id": branch["id"],
            "target_port": "in",
        },
    )
    assert again.status_code == 422  # not to itself
    assert node_type(NodeKind.IF).input_names() == ("in",)
    before = len(client.get(graph_url(action)).json()["edges"])
    cleared = client.patch(
        f"{graph_url(action)}/nodes/{switch['id']}", json={"config": {"case_2": ""}}
    )
    assert cleared.status_code == 200
    edges = client.get(graph_url(action)).json()["edges"]
    assert len(edges) == before - 1  # the connection of the emptied case went with its output
    assert not any(e["source_id"] == switch["id"] and e["source_port"] == "case_2" for e in edges)


# ── sets_variables ───────────────────────────────────────────────────


def test_sets_variables_is_checked_on_save(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Declared")
    made = node(client, action, "code")
    url = f"{graph_url(action)}/nodes/{made['id']}"
    assert client.patch(url, json={"config": {"sets_variables": "a\nb_2\n"}}).status_code == 200
    assert client.patch(url, json={"config": {"sets_variables": "Bad Name"}}).status_code == 422


def test_a_difference_from_the_declared_variables_is_noted_but_never_fails() -> None:
    config = {"sets_variables": "tier\nscore"}
    done = _note_variables(NodeResult("pass", variables={"tier": 1, "extra": 2}), config)
    assert done.outcome == "pass"
    assert done.reason == "undeclared variable 'extra'; declared variable 'score' was not set"
    same = _note_variables(NodeResult("pass", variables={"tier": 1, "score": 2}), config)
    assert same.reason is None
    failed = _note_variables(NodeResult("fail", reason="boom"), config)
    assert failed.reason == "boom"
    nothing_declared = _note_variables(
        NodeResult("pass", variables={"x": 1}), {"sets_variables": ""}
    )
    assert nothing_declared.reason is None


# ── engine: runs through a definition ────────────────────────────────


def _echo(port: str) -> dict[str, Any]:
    return {"language": "sh", "code": f"echo reached-{port}"}


def _branching_run(
    client: TestClient,
    setter: str,
    branch_kind: str,
    branch_config: dict[str, Any],
    wired: tuple[str, ...],
    *,
    declared: str = "",
    status: str = "done",
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Trigger -> Code 'Classify' -> If/Switch 'Decide' -> a Code node per wired port -> Output.

    Ports in ``wired`` get a node ``Went <port>``; the others are dead ends. Returns the pipeline,
    the task and the definition; the run has finished.
    """
    pipeline = build_pipeline(client, stages=1)
    action = post(client, "/api/actions", name="Triage")
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    classify = node(
        client,
        action,
        "code",
        name="Classify",
        config={"language": "sh", "code": setter, "sets_variables": declared},
    )
    decide = node(client, action, branch_kind, name="Decide", config=branch_config)
    connect(client, action, trigger, "out", classify, "in")
    connect(client, action, classify, "pass", decide, "in")
    for port in wired:
        step = node(client, action, "code", name=f"Went {port}", config=_echo(port))
        connect(client, action, decide, port, step, "in")
        connect(client, action, step, "pass", output, "pass")
    link(client, pipeline, pipeline["stages"][0][1], action)
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    wait_for_run(client, task, status)
    return pipeline, task, action


def _steps(client: TestClient, task: dict[str, Any]) -> list[dict[str, Any]]:
    execution_id = run_of(client, task)["execution_id"]
    detail = client.get(f"/api/tasks/{task['id']}/executions/{execution_id}").json()
    return detail["steps"]  # type: ignore[no-any-return]


SET_PRIORITY = """echo '{"ok": true, "vars": {"priority": "high", "score": 7}}'"""


def test_a_switch_with_three_cases_and_an_else(client: TestClient) -> None:
    config = {"value": "${var.priority}", "case_1": "low", "case_2": "high", "case_3": "urgent"}
    _, task, _ = _branching_run(
        client, SET_PRIORITY, "switch", config, ("case_1", "case_2", "case_3", "else")
    )
    steps = _steps(client, task)
    decide = steps[2]
    assert (decide["port"], decide["data"]["value"], decide["data"]["matched"]) == (
        "case_2",
        "high",
        "case_2",
    )
    assert [c["case"] for c in decide["data"]["cases"]] == [
        "case_1",
        "case_2",
    ]  # stops at the match
    assert steps[3]["node_name"] == "Went case_2"
    nothing = {**config, "case_2": "medium"}
    _, task2, _ = _branching_run(
        client, SET_PRIORITY, "switch", nothing, ("case_1", "case_2", "else")
    )
    steps2 = _steps(client, task2)
    assert (steps2[2]["outcome"], steps2[2]["port"]) == ("pass", "else")
    assert steps2[3]["node_name"] == "Went else"


def test_a_difference_from_sets_variables_is_noted_in_the_step(client: TestClient) -> None:
    config = {
        "conditions": tree(
            condition("${var.priority}", "equals", "high"),
            condition("${var.score}", ">", "5", "number"),
        )
    }
    _, task, _ = _branching_run(
        client, SET_PRIORITY, "if", config, ("pass",), declared="priority\nlevel"
    )
    classify = _steps(client, task)[1]
    assert classify["outcome"] == "pass"
    assert (
        classify["reason"] == "undeclared variable 'score'; declared variable 'level' was not set"
    )


def test_migration_0029_allows_if_and_switch_and_the_downgrade_removes_them(
    at_revision: Callable[[str], Path],
) -> None:
    db = at_revision("0028")
    insert = "INSERT INTO graph_nodes (id, graph_id, kind, name) VALUES (?, 'g', ?, ?)"
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO graphs (id, name, slug, kind) VALUES ('g', 'G', 'g', 'action')")
        with pytest.raises(sqlite3.IntegrityError, match="ck_graph_nodes_kind"):
            conn.execute(insert, ("i", "if", "If"))
    command.upgrade(alembic_config(), "0029")
    with sqlite3.connect(db) as conn:
        for node_id, kind in (("i", "if"), ("s", "switch"), ("c", "code")):
            conn.execute(insert, (node_id, kind, kind))
    command.downgrade(alembic_config(), "0028")
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT id FROM graph_nodes").fetchall() == [("c",)]


def test_a_case_with_an_operator_that_needs_no_value_has_an_output(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Rules")
    switch = node(client, action, "switch", config={"case_operator_3": "is empty"})
    output = kind_of(client, action, "output")
    url = f"{graph_url(action)}/nodes/{switch['id']}"
    edge = {"source_id": switch["id"], "target_id": output["id"], "target_port": "pass"}
    assert (
        client.post(
            f"{graph_url(action)}/edges", json={**edge, "source_port": "case_3"}
        ).status_code
        == 201
    )
    refused = client.post(f"{graph_url(action)}/edges", json={**edge, "source_port": "case_1"})
    assert (
        refused.status_code == 422
        and refused.json()["detail"] == "Case 1 is unused: give it a value first"
    )
    # back to "equals" without a value: the case is unused again and its connection goes
    client.patch(url, json={"config": {"case_operator_3": "equals"}})
    edges = client.get(graph_url(action)).json()["edges"]
    assert not any(e["source_id"] == switch["id"] and e["source_port"] == "case_3" for e in edges)
    described = {t["kind"]: t for t in client.get("/api/node-types").json()}["switch"]
    keys = [s["key"] for s in described["settings"]]
    assert keys[:5] == ["value", "case_operator_1", "case_1", "case_operator_2", "case_2"]
    operator = next(s for s in described["settings"] if s["key"] == "case_operator_1")
    assert (operator["default"], operator["group"]) == ("equals", "Case 1")
    assert client.patch(url, json={"config": {"case_operator_1": "matches"}}).status_code == 422
    assert client.patch(url, json={"config": {"case_1": "${secret:K}"}}).status_code == 422
