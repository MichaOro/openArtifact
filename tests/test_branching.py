"""The If and Switch nodes (ADR-034): comparison rules, ports, validation and runs through the engine."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from alembic import command
from openartifact.engine.context import NodeIndex, RunContext, RunView
from openartifact.engine.executors import _note_variables
from openartifact.engine.results import NodeResult
from openartifact.graph.node_types import node_type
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


def _rule(value: str) -> dict[str, Any]:
    """A rule of a Switch that holds when ``${var.x}`` equals ``value``."""
    return {"name": "", "conditions": tree(condition("${var.x}", "equals", value))}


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
            ["action", "pipeline"],  # in a pipeline between the actions of a stage (ADR-168)
            True,
            True,
        )
        assert described[kind]["pipeline_places"] == ["stage"]
        assert [p["name"] for p in described[kind]["inputs"]] == ["in"]
    for kind in (
        "if",
        "switch",
    ):  # both have the error output and neither can fail open: a rule that does not hold is no failure
        on_failure = next(s for s in described[kind]["settings"] if s["key"] == "on_failure")
        assert on_failure["options"] == ["fail", "error_output"]
    assert [p["name"] for p in described["switch"]["outputs"]] == [
        *(f"case_{n}" for n in range(1, 21)),
        "else",
        "fail",
    ]
    settings = {s["key"]: s for s in described["switch"]["settings"]}
    assert settings["case_sensitive"]["default"] is True
    assert described["code"]["settings"][3]["key"] == "sets_variables"


def test_only_declared_ports_exist_and_unused_cases_have_no_edge(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Ports")
    output = kind_of(client, action, "output")
    branch, switch = (
        node(client, action, "if"),
        node(
            client, action, "switch", config={"rules": [_rule("a"), _rule("b")], "fallback": "else"}
        ),
    )
    for source, port in (
        (branch, "yes"),
        (branch, "no"),
        (branch, "else"),
        (branch, "out"),
        (branch, "fail"),  # there only with If the node fails = Error output
        (switch, "case_21"),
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
            "source_port": "case_3",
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
        f"{graph_url(action)}/nodes/{switch['id']}", json={"config": {"rules": [_rule("a")]}}
    )
    assert cleared.status_code == 200
    edges = client.get(graph_url(action)).json()["edges"]
    assert (
        len(edges) == before - 1
    )  # the connection of the rule that went was taken with its output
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
