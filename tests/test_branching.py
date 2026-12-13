"""The If and Switch nodes (ADR-034): comparison rules, ports, validation and runs through the engine."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Generator
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from alembic import command
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine.context import NodeIndex, RunContext, RunView
from openartifact.engine.executors import _note_variables
from openartifact.engine.results import NodeResult
from openartifact.engine.runner import _GuardHooks
from openartifact.graph.node_types import node_type
from openartifact.models import NodeKind
from tests.helpers import (
    alembic_config,
    build_pipeline,
    condition,
    connect,
    graph_url,
    if_config,
    kind_of,
    link,
    make_task,
    node,
    post,
    run_of,
    switch_config,
    switch_rule,
    tree,
    wait_for_run,
)
from tests.test_dry_run import _comment_then_read
from tests.test_observe_mode import _observe_and_publish, _start

TOKEN = "branching-token-" + "x" * 30
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json, text/event-stream"}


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
        assert described[kind]["pipeline_places"] == ["line", "stage"]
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


def _steps(client: httpx.Client | TestClient, task: dict[str, Any]) -> list[dict[str, Any]]:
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


# ── between the actions of a stage of a pipeline (ADR-168) ───────────

CLASSIFICATION = [{"name": "classification", "type": "text", "value": "${var.classification}"}]


def _classify(client: httpx.Client | TestClient, value: str) -> dict[str, Any]:
    """An action that hands back its outputs: ``classification`` is ``value``. Only an action with an Output contract has a result to read."""
    action = post(client, "/api/actions", name="Classify")
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    step = node(client, action, "set", name="Say", config={"fields": f"classification = {value}"})
    connect(client, action, trigger, "out", step, "in")
    connect(client, action, step, "pass", output, "pass")
    patched = client.patch(
        f"{graph_url(action)}/nodes/{output['id']}", json={"config": {"outputs": CLASSIFICATION}}
    )
    assert patched.status_code == 200, patched.text
    return action


def _reaching(client: httpx.Client | TestClient, label: str) -> dict[str, Any]:
    """An action whose one Code node says it was reached."""
    action = post(client, "/api/actions", name=f"Reach {label}")
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    step = node(client, action, "code", name=f"Went {label}", config=_echo(label))
    connect(client, action, trigger, "out", step, "in")
    connect(client, action, step, "pass", output, "pass")
    return action


class Routed:
    """A pipeline of one stage: ``Classify`` -> an If or a Switch (``Decide``) -> one action per port that is wired."""

    def __init__(self, client: TestClient, pipeline: dict[str, Any]) -> None:
        self.client, self.pipeline = client, pipeline
        self.stage, self.first = pipeline["stages"][0]
        self.branch: dict[str, Any] = {}
        self.placed: dict[str, dict[str, Any]] = {}

    def reference(self) -> str:
        """What the branch reads: the ``classification`` of the first action, by the id of its node."""
        return f"${{node:{self.first['id']}.data.classification}}"

    def add_branch(self, kind: str, config: dict[str, Any], name: str = "Decide") -> dict[str, Any]:
        self.branch = node(
            self.client,
            self.pipeline,
            kind,
            name=name,
            stage_id=self.stage["id"],
            x=220,
            y=48,
            config=config,
        )
        connect(self.client, self.pipeline, self.first, "pass", self.branch, "in")
        return self.branch

    def lead(self, port: str, label: str, source: dict[str, Any] | None = None) -> dict[str, Any]:
        """An action ``Reach <label>`` in the stage, fed by ``port`` of the branch (or another node), that goes on to the end of the stage."""
        action = node(
            self.client,
            self.pipeline,
            "action",
            stage_id=self.stage["id"],
            x=420,
            y=48 + 60 * len(self.placed),
        )
        link(self.client, self.pipeline, action, _reaching(self.client, label))
        connect(self.client, self.pipeline, source or self.branch, port, action, "in")
        connect(self.client, self.pipeline, action, "pass", self.stage, "end")
        self.placed[label] = action
        return action

    def start(self, **body: Any) -> dict[str, Any]:
        task = make_task(self.client)
        post(self.client, f"/api/tasks/{task['id']}/run", pipeline_id=self.pipeline["id"], **body)
        self.task = task
        return task

    def finish(self, status: str = "done", **body: Any) -> dict[str, Any]:
        return wait_for_run(self.client, self.start(**body), status)

    def steps(self) -> list[dict[str, Any]]:
        return _steps(self.client, self.task)

    def reached(self) -> list[str]:
        """The names of the ``Went ...`` steps of the run, in order."""
        return [s["node_name"] for s in self.steps() if s["kind"] == "code"]


def _routed(client: TestClient, value: str = "urgent") -> Routed:
    pipeline = build_pipeline(client, stages=1)
    routed = Routed(client, pipeline)
    link(client, pipeline, routed.first, _classify(client, value))
    return routed


@pytest.mark.parametrize(
    ("value", "port", "went"), [("urgent", "pass", "B"), ("normal", "not_pass", "C")]
)
def test_an_if_between_two_actions_leaves_by_the_value_the_first_action_handed_back(
    client: TestClient, value: str, port: str, went: str
) -> None:
    routed = _routed(client, value)
    routed.add_branch("if", if_config(routed.reference(), "equals", "urgent"))
    routed.lead("pass", "B")
    routed.lead("not_pass", "C")
    run = routed.finish()
    assert [s["status"] for s in run["stages"]] == ["passed"]
    assert routed.reached() == [f"Went {went}"], "only the action of the port that was taken ran"
    (decide,) = [s for s in routed.steps() if s["node_name"] == "Decide"]
    assert (decide["kind"], decide["outcome"], decide["port"]) == ("if", "pass", port)
    assert decide["data"]["condition"] is (value == "urgent")
    assert (decide["definition_id"], decide["action_id"]) == (None, None), "no action around it"
    assert decide["stage_id"] == routed.stage["id"]
    names = [s["node_name"] for s in routed.steps()]
    assert names.index("Decide") > names.index("Say")
    assert names.index("Decide") < names.index(f"Went {went}")


@pytest.mark.parametrize(
    ("value", "went"), [("gold", "Gold"), ("silver", "Silver"), ("tin", "Rest")]
)
def test_a_switch_between_actions_takes_the_output_of_the_first_rule_that_holds_or_its_else(
    client: TestClient, value: str, went: str
) -> None:
    routed = _routed(client, value)
    routed.add_branch(
        "switch",
        switch_config(
            switch_rule("Gold", routed.reference(), "equals", "gold"),
            switch_rule("Silver", routed.reference(), "equals", "silver"),
            fallback="else",
        ),
    )
    routed.lead("case_1", "Gold")
    routed.lead("case_2", "Silver")
    routed.lead("else", "Rest")
    routed.finish()
    assert routed.reached() == [f"Went {went}"]
    (decide,) = [s for s in routed.steps() if s["node_name"] == "Decide"]
    assert decide["kind"] == "switch" and decide["outcome"] == "pass"
    assert decide["port"] == {"Gold": "case_1", "Silver": "case_2", "Rest": "else"}[went]


def test_the_result_of_a_branch_node_is_read_by_its_id_and_a_branch_may_lead_to_another(
    client: TestClient,
) -> None:
    routed = _routed(client, "urgent")
    routed.add_branch("if", if_config(routed.reference(), "equals", "urgent"))
    again = node(
        client,
        routed.pipeline,
        "if",
        name="Confirm",
        stage_id=routed.stage["id"],
        x=300,
        y=120,
        config=if_config(f"${{node:{routed.branch['id']}.output}}", "equals", "pass"),
    )
    connect(client, routed.pipeline, routed.branch, "pass", again, "in")
    routed.lead("pass", "Confirmed", again)
    routed.lead("not_pass", "Doubted", again)
    routed.finish()
    assert routed.reached() == ["Went Confirmed"]
    confirm = next(s for s in routed.steps() if s["node_name"] == "Confirm")
    assert confirm["outcome"] == "pass" and confirm["port"] == "pass"


# a port that is taken and not connected ends the run as failed, whatever the port is


def _failed_message(client: TestClient, task: dict[str, Any]) -> str:
    run = run_of(client, task)
    return str(run["note"])


def test_an_if_port_that_is_taken_and_has_no_connection_fails_the_run_and_names_the_port(
    client: TestClient,
) -> None:
    routed = _routed(client, "normal")
    routed.add_branch("if", if_config(routed.reference(), "equals", "urgent"))
    routed.lead("pass", "B")  # Not pass is not connected
    routed.finish("failed")
    assert routed.reached() == []
    note = _failed_message(client, routed.task)
    assert note == '"Decide": the port "Not pass" has no connection', note
    (decide,) = [s for s in routed.steps() if s["node_name"] == "Decide"]
    assert (decide["outcome"], decide["port"]) == ("pass", "not_pass"), (
        "the step is that of the decision"
    )


@pytest.mark.parametrize(
    ("value", "port_text"), [("silver", 'the port "Case 2 (Silver)"'), ("tin", 'the port "Else"')]
)
def test_a_switch_port_that_is_taken_and_has_no_connection_fails_the_run_and_names_the_port(
    client: TestClient, value: str, port_text: str
) -> None:
    routed = _routed(client, value)
    routed.add_branch(
        "switch",
        switch_config(
            switch_rule("Gold", routed.reference(), "equals", "gold"),
            switch_rule("Silver", routed.reference(), "equals", "silver"),
            fallback="else",
        ),
    )
    routed.lead("case_1", "Gold")  # the other ports lead nowhere
    routed.finish("failed")
    assert _failed_message(client, routed.task) == f'"Decide": {port_text} has no connection'


def test_a_switch_with_no_rule_that_holds_and_the_fallback_none_ends_the_stage_as_passed(
    client: TestClient,
) -> None:
    routed = _routed(client, "tin")
    routed.add_branch(
        "switch",
        switch_config(switch_rule("Gold", routed.reference(), "equals", "gold"), fallback="none"),
    )
    routed.lead("case_1", "Gold")
    run = routed.finish()
    assert [s["status"] for s in run["stages"]] == ["passed"] and routed.reached() == []
    (decide,) = [s for s in routed.steps() if s["node_name"] == "Decide"]
    assert (decide["outcome"], decide["port"]) == ("pass", "none")
    assert decide["reason"] == "No rule held and the fallback is None: the action ends here"


# a node that cannot decide fails, and the setting If the node fails says what happens


def test_an_if_that_cannot_decide_stops_the_run_unless_its_error_output_leads_on(
    client: TestClient,
) -> None:
    broken = if_config("${var.never_set}", "equals", "x")
    stopped = _routed(client)
    stopped.add_branch("if", broken)
    stopped.lead("pass", "B")
    stopped.lead("not_pass", "C")
    stopped.finish("failed")
    assert stopped.reached() == []
    assert _failed_message(client, stopped.task).startswith('"Decide" failed: Condition ')
    (decide,) = [s for s in stopped.steps() if s["node_name"] == "Decide"]
    assert (decide["outcome"], decide["port"], decide["error_kind"]) == (
        "fail",
        "fail",
        "invalid_input",
    )
    assert decide["data"]["error"]["mode"] == "fail"

    caught = _routed(client)
    caught.add_branch("if", {**broken, "on_failure": "error_output"})
    caught.lead("pass", "B")
    caught.lead("fail", "Caught")
    caught.finish()
    assert caught.reached() == ["Went Caught"], "On Fail leads on like On Error of an action"


def test_a_dry_run_decides_for_real_and_takes_the_branch(client: TestClient) -> None:
    routed = _routed(client, "normal")
    routed.add_branch("if", if_config(routed.reference(), "equals", "urgent"))
    routed.lead("pass", "B")
    routed.lead("not_pass", "C")
    run = routed.finish(dry_run=True)
    assert run["dry_run"] is True and routed.reached() == ["Went C"]
    (decide,) = [s for s in routed.steps() if s["node_name"] == "Decide"]
    assert decide["port"] == "not_pass" and "skipped" not in str(decide["data"])


# ── between the stages of a pipeline (ADR-168) ───────────────────────


def _rows(run: dict[str, Any]) -> list[tuple[str, str]]:
    return [(s["name"], s["status"]) for s in run["stages"]]


def _setting(client: TestClient, field: str, value: str) -> dict[str, Any]:
    """An action whose one Set node sets the run variable ``field`` to ``value`` (a reference to the variable itself reads what it was)."""
    action = post(client, "/api/actions", name=f"Set {field}")
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    step = node(client, action, "set", name="Set", config={"fields": f"{field} = {value}"})
    connect(client, action, trigger, "out", step, "in")
    connect(client, action, step, "pass", output, "pass")
    return action


class Lined:
    """A pipeline whose line branches between the stages: ``Stage 1`` (its action hands back a classification) -> a branch node (``Decide``) ->
    one stage ``Stage <label>`` for each output that is wired, each with an action that reaches ``<label>`` and leads on to the Complete."""

    def __init__(
        self,
        client: httpx.Client | TestClient,
        value: str = "urgent",
        *,
        from_trigger: bool = False,
    ) -> None:
        """``from_trigger``: no ``Stage 1``, the Trigger leads to the branch node."""
        self.client = client
        self.pipeline = build_pipeline(client, stages=0 if from_trigger else 1)
        graph = client.get(graph_url(self.pipeline)).json()
        self.complete = next(n for n in graph["nodes"] if n["kind"] == "complete")
        self.before = kind_of(client, self.pipeline, "trigger")
        self.first_stage: dict[str, Any] = {}
        if not from_trigger:
            self.first_stage, self.first = self.pipeline["stages"][0]
            self.before = self.first_stage
            link(client, self.pipeline, self.first, _classify(client, value))
            done = next(e for e in graph["edges"] if e["target_id"] == self.complete["id"])
            client.delete(f"{graph_url(self.pipeline)}/edges/{done['id']}").raise_for_status()
        self.branch: dict[str, Any] = {}
        self.stages: dict[str, dict[str, Any]] = {}

    def reference(self) -> str:
        return f"${{node:{self.first['id']}.data.classification}}"

    def add_branch(self, kind: str, config: dict[str, Any], name: str = "Decide") -> dict[str, Any]:
        self.branch = node(self.client, self.pipeline, kind, name=name, x=400, y=40, config=config)
        connect(
            self.client,
            self.pipeline,
            self.before,
            "out" if self.before["kind"] == "trigger" else "end",
            self.branch,
            "in",
        )
        return self.branch

    def stage(self, label: str, *, to_complete: bool = True) -> dict[str, Any]:
        """A stage ``Stage <label>`` that reaches ``<label>``; it is not connected to the branch node yet."""
        stage = node(self.client, self.pipeline, "stage", name=f"Stage {label}")
        action = node(self.client, self.pipeline, "action", stage_id=stage["id"], x=24, y=48)
        link(self.client, self.pipeline, action, _reaching(self.client, label))
        connect(self.client, self.pipeline, stage, "start", action, "in")
        connect(self.client, self.pipeline, action, "pass", stage, "end")
        if to_complete:
            connect(self.client, self.pipeline, stage, "end", self.complete, "in")
        self.stages[label] = stage
        return stage

    def lead(self, port: str, label: str) -> dict[str, Any]:
        stage = self.stage(label)
        connect(self.client, self.pipeline, self.branch, port, stage, "start")
        return stage

    def start(self, **body: Any) -> dict[str, Any]:
        task = make_task(self.client)
        post(self.client, f"/api/tasks/{task['id']}/run", pipeline_id=self.pipeline["id"], **body)
        self.task = task
        return task

    def finish(self, status: str = "done", **body: Any) -> dict[str, Any]:
        return wait_for_run(self.client, self.start(**body), status)

    def steps(self) -> list[dict[str, Any]]:
        return _steps(self.client, self.task)

    def reached(self) -> list[str]:
        return [s["node_name"] for s in self.steps() if s["kind"] == "code"]


def _lined_if(client: TestClient, value: str) -> Lined:
    lined = Lined(client, value)
    lined.add_branch("if", if_config(lined.reference(), "equals", "urgent"))
    lined.lead("pass", "B")
    lined.lead("not_pass", "C")
    return lined


@pytest.mark.parametrize(
    ("value", "port", "went", "rows"),
    [
        (
            "urgent",
            "pass",
            "B",
            [("Stage 1", "passed"), ("Stage B", "passed"), ("Stage C", "skipped")],
        ),
        (
            "normal",
            "not_pass",
            "C",
            [("Stage 1", "passed"), ("Stage B", "skipped"), ("Stage C", "passed")],
        ),
    ],
)
def test_an_if_between_two_stages_leads_to_the_stage_of_its_port_and_skips_the_other(
    client: TestClient, value: str, port: str, went: str, rows: list[tuple[str, str]]
) -> None:
    lined = _lined_if(client, value)
    run = lined.finish()
    assert _rows(run) == rows, "the rows are in the order of the places: the first output first"
    assert lined.reached() == [f"Went {went}"], "only the stage of the port that was taken ran"
    assert (run["stage_name"], run["status"]) == (f"Stage {went}", "done")
    (decide,) = [s for s in lined.steps() if s["node_name"] == "Decide"]
    assert (decide["kind"], decide["outcome"], decide["port"]) == ("if", "pass", port)
    assert (decide["definition_id"], decide["action_id"], decide["stage_id"]) == (None, None, None)
    names = [s["node_name"] for s in lined.steps()]
    assert names.index("Say") < names.index("Decide") < names.index(f"Went {went}")


@pytest.mark.parametrize(
    ("value", "went"), [("gold", "Gold"), ("silver", "Silver"), ("tin", "Rest")]
)
def test_a_switch_between_stages_takes_the_output_of_the_first_rule_that_holds_or_its_else(
    client: TestClient, value: str, went: str
) -> None:
    lined = Lined(client, value)
    lined.add_branch(
        "switch",
        switch_config(
            switch_rule("Gold", lined.reference(), "equals", "gold"),
            switch_rule("Silver", lined.reference(), "equals", "silver"),
            fallback="else",
        ),
    )
    lined.lead("case_1", "Gold")
    lined.lead("case_2", "Silver")
    lined.lead("else", "Rest")
    run = lined.finish()
    assert lined.reached() == [f"Went {went}"]
    assert dict(_rows(run)) == {
        "Stage 1": "passed",
        **{
            f"Stage {name}": "passed" if name == went else "skipped"
            for name in ("Gold", "Silver", "Rest")
        },
    }
    assert run["stage_name"] == f"Stage {went}"


def test_a_port_that_is_taken_and_has_no_connection_fails_the_run_at_the_node_not_in_a_stage(
    client: TestClient,
) -> None:
    lined = Lined(client, "normal")
    lined.add_branch("if", if_config(lined.reference(), "equals", "urgent"))
    lined.lead("pass", "B")  # Not pass is not connected
    run = lined.finish("failed")
    assert run["note"] == '"Decide": the port "Not pass" has no connection', run["note"]
    assert _rows(run) == [("Stage 1", "passed"), ("Stage B", "pending")], (
        "the stage before the node passed: no row says failed, and what was not reached stays pending"
    )
    assert run["stage_name"] == "Stage 1", "the run row keeps the last stage, never the branch node"
    (decide,) = [s for s in lined.steps() if s["node_name"] == "Decide"]
    assert (decide["outcome"], decide["port"]) == ("pass", "not_pass")


@pytest.mark.parametrize(
    ("value", "port_text"), [("silver", 'the port "Case 2 (Silver)"'), ("tin", 'the port "Else"')]
)
def test_a_switch_port_between_stages_that_is_taken_and_not_connected_names_the_port(
    client: TestClient, value: str, port_text: str
) -> None:
    lined = Lined(client, value)
    lined.add_branch(
        "switch",
        switch_config(
            switch_rule("Gold", lined.reference(), "equals", "gold"),
            switch_rule("Silver", lined.reference(), "equals", "silver"),
            fallback="else",
        ),
    )
    lined.lead("case_1", "Gold")
    run = lined.finish("failed")
    assert run["note"] == f'"Decide": {port_text} has no connection'


def test_a_switch_between_stages_with_no_rule_that_holds_and_the_fallback_none_ends_the_run_as_passed(
    client: TestClient,
) -> None:
    lined = Lined(client, "tin")
    lined.add_branch(
        "switch",
        switch_config(switch_rule("Gold", lined.reference(), "equals", "gold"), fallback="none"),
    )
    lined.lead("case_1", "Gold")
    run = lined.finish()
    assert run["status"] == "done" and lined.reached() == []
    assert _rows(run) == [("Stage 1", "passed"), ("Stage Gold", "skipped")], (
        "the stages behind the node did not run and will not"
    )
    assert run["stage_name"] == "Stage 1"
    assert run["note"] == '"Decide": no rule held and the fallback is None, so the run ends here'
    (decide,) = [s for s in lined.steps() if s["node_name"] == "Decide"]
    assert (decide["outcome"], decide["port"]) == ("pass", "none")
    assert decide["reason"] == "No rule held and the fallback is None: the action ends here"


def test_a_dry_run_decides_between_stages_for_real(client: TestClient) -> None:
    lined = _lined_if(client, "normal")
    run = lined.finish(dry_run=True)
    assert run["dry_run"] is True and lined.reached() == ["Went C"]
    assert _rows(run) == [("Stage 1", "passed"), ("Stage B", "skipped"), ("Stage C", "passed")]


def test_the_result_of_a_branch_node_between_the_stages_is_read_by_its_id_like_one_in_a_stage(
    client: TestClient,
) -> None:
    """The second If sits on the line too and asks the first for the port it left by: the index of the run knows a node that stands outside a stage."""
    lined = Lined(client, "urgent")
    first = lined.add_branch("if", if_config(lined.reference(), "equals", "urgent"), name="First")
    second = node(
        client,
        lined.pipeline,
        "if",
        name="Second",
        x=700,
        y=40,
        config=if_config(f"${{node:{first['id']}.output}}", "equals", "pass"),
    )
    connect(client, lined.pipeline, first, "pass", second, "in")
    lined.branch = second
    lined.lead("pass", "B")
    lined.lead("not_pass", "C")
    assert lined.finish()["status"] == "done"
    assert lined.reached() == ["Went B"]
    (step,) = [s for s in lined.steps() if s["node_name"] == "Second"]
    assert (step["outcome"], step["port"]) == ("pass", "pass")


def test_a_node_index_lists_a_branch_node_of_a_pipeline_by_its_id_in_a_stage_and_outside_one() -> (
    None
):
    pipeline = {
        "name": "P",
        "nodes": [
            {"id": "s1", "kind": "stage", "name": "S"},
            {"id": "in-stage", "kind": "if", "name": "Inside", "stage_id": "s1"},
            {"id": "on-line", "kind": "switch", "name": "Outside"},
            {"id": "waits", "kind": "timer", "name": "Waits"},
            {"id": "done", "kind": "complete", "name": "Complete"},
        ],
    }
    index = NodeIndex.of_graphs([], [pipeline])
    assert sorted(index.by_id) == ["in-stage", "on-line", "waits"]


def test_both_branches_may_end_at_the_complete_and_may_lead_to_the_same_stage(
    client: TestClient,
) -> None:
    lined = Lined(client, "normal")
    lined.add_branch("if", if_config(lined.reference(), "equals", "urgent"))
    joined = lined.stage("Joined")
    connect(client, lined.pipeline, lined.branch, "pass", joined, "start")
    connect(client, lined.pipeline, lined.branch, "not_pass", joined, "start")
    run = lined.finish()
    assert _rows(run) == [("Stage 1", "passed"), ("Stage Joined", "passed")]
    assert lined.reached() == ["Went Joined"], (
        "the stage ran once, nothing waited for a second branch"
    )


def test_a_branch_leads_into_a_called_pipeline_and_the_walk_comes_back(client: TestClient) -> None:
    lined = Lined(client, "urgent")
    lined.add_branch("if", if_config(lined.reference(), "equals", "urgent"))
    inner = build_pipeline(client, stages=1, name="Inner")
    link(client, inner, inner["stages"][0][1], _reaching(client, "Inner"))
    call = node(client, lined.pipeline, "pipeline", name="Inner call")
    patched = client.patch(
        f"{graph_url(lined.pipeline)}/nodes/{call['id']}", json={"definition_id": inner["id"]}
    )
    assert patched.status_code == 200, patched.text
    connect(client, lined.pipeline, lined.branch, "pass", call, "in")
    connect(client, lined.pipeline, call, "out", lined.complete, "in")
    lined.lead("not_pass", "C")
    run = lined.finish()
    assert lined.reached() == ["Went Inner"]
    assert dict(_rows(run)) == {"Stage 1": "passed", "Inner": "passed", "Stage C": "skipped"}


def test_a_start_at_a_stage_behind_a_branch_begins_there_and_marks_the_rest_as_before(
    client: TestClient,
) -> None:
    lined = _lined_if(client, "urgent")
    run = lined.finish(stage_id=lined.stages["C"]["id"])
    assert lined.reached() == ["Went C"], "the If was not run: the run began in the stage"
    assert "Decide" not in [s["node_name"] for s in lined.steps()]
    assert _rows(run) == [("Stage 1", "skipped"), ("Stage B", "skipped"), ("Stage C", "passed")]


def test_a_stage_that_a_branch_does_not_lead_to_cannot_be_started_at(client: TestClient) -> None:
    lined = _lined_if(client, "urgent")
    lonely = lined.stage("Lonely", to_complete=False)
    refused = client.post(
        f"/api/tasks/{make_task(client)['id']}/run",
        json={"pipeline_id": lined.pipeline["id"], "stage_id": lonely["id"]},
    )
    assert refused.status_code == 422 and "not part of the pipeline" in refused.text
    chain = client.get(f"{graph_url(lined.pipeline)}/stages").json()
    assert [e["name"] for e in chain] == ["Stage 1", "Stage B", "Stage C"]


def _lapping(client: TestClient) -> SimpleNamespace:
    """``Start`` sets ``n`` to ``x``; ``Lap`` appends an ``x``; the If ``Enough`` lets the run out to ``Final`` when ``n`` is ``xxx`` and sends it
    back to ``Lap`` otherwise. The run is done: ``Lap`` ran twice."""
    pipeline = build_pipeline(client, stages=2)
    (start, start_action), (lap, lap_action) = pipeline["stages"]
    for stage, name in ((start, "Start"), (lap, "Lap")):
        client.patch(f"{graph_url(pipeline)}/nodes/{stage['id']}", json={"name": name})
    link(client, pipeline, start_action, _setting(client, "n", "x"))
    link(client, pipeline, lap_action, _setting(client, "n", "${var.n}x"))
    graph = client.get(graph_url(pipeline)).json()
    complete = next(n for n in graph["nodes"] if n["kind"] == "complete")
    for edge in graph["edges"]:
        if edge["source_id"] == start["id"] and edge["source_port"] == "end":
            client.delete(f"{graph_url(pipeline)}/edges/{edge['id']}").raise_for_status()
    enough = node(
        client, pipeline, "if", name="Enough", config=if_config("${var.n}", "equals", "xxx")
    )
    final = node(client, pipeline, "stage", name="Final")
    final_action = node(client, pipeline, "action", stage_id=final["id"], x=24, y=48)
    link(client, pipeline, final_action, _reaching(client, "Final"))
    connect(client, pipeline, final, "start", final_action, "in")
    connect(client, pipeline, final_action, "pass", final, "end")
    connect(client, pipeline, start, "end", enough, "in")
    connect(client, pipeline, enough, "pass", final, "start")
    connect(client, pipeline, enough, "not_pass", lap, "start")
    connect(client, pipeline, lap, "end", enough, "in")
    connect(client, pipeline, final, "end", complete, "in")
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(client, task, "done")
    return SimpleNamespace(
        pipeline=pipeline, task=task, run=run, start=start, lap=lap, final=final, enough=enough
    )


def test_a_loop_back_through_a_branch_runs_a_stage_twice_and_ends_when_the_branch_says_so(
    client: TestClient,
) -> None:
    lapping = _lapping(client)
    names = [s["node_name"] for s in _steps(client, lapping.task)]
    assert (names.count("Set"), names.count("Enough"), names.count("Went Final")) == (3, 3, 1), (
        names
    )
    assert dict(_rows(lapping.run)) == {"Start": "passed", "Final": "passed", "Lap": "passed"}
    assert len(lapping.run["stages"]) == 3, "a stage that runs twice has one row"
    assert lapping.run["stage_name"] == "Final"


def test_a_loop_that_does_not_end_is_stopped_by_the_step_limit(client: TestClient) -> None:
    client.put("/api/settings/run-limits", json={"max_steps": 10}).raise_for_status()
    lined = Lined(client, "urgent")
    lined.add_branch("if", if_config("1", "equals", "1"))
    connect(client, lined.pipeline, lined.branch, "pass", lined.first_stage, "start")
    connect(client, lined.pipeline, lined.branch, "not_pass", lined.complete, "in")
    run = lined.finish("failed")
    assert "more than 10 steps" in run["note"], run["note"]


def test_a_pipeline_whose_trigger_leads_to_a_branch_node_begins_with_that_node(
    client: TestClient,
) -> None:
    lined = Lined(client, from_trigger=True)
    pipeline = lined.pipeline
    lined.add_branch("if", if_config("${card.title}", "equals", "Go"))
    lined.lead("pass", "Go")
    lined.lead("not_pass", "Wait")
    for title, went in (("Go", "Go"), ("Stop", "Wait")):
        task = post(client, "/api/tasks", title=title, status="backlog")
        lined.task = task
        post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
        run = wait_for_run(client, task, "done")
        assert lined.reached() == [f"Went {went}"]
        assert lined.steps()[0]["node_name"] == "Decide"
        assert run["stage_name"] == f"Stage {went}"
    started = client.get(f"/api/tasks/{task['id']}").json()
    assert (started["stage_id"], started["action_id"]) == (None, None), (
        "the artifact keeps no stage"
    )
    explicit = post(client, "/api/tasks", title="Stop", status="backlog")
    lined.task = explicit
    post(
        client,
        f"/api/tasks/{explicit['id']}/run",
        pipeline_id=pipeline["id"],
        stage_id=lined.stages["Go"]["id"],
    )
    wait_for_run(client, explicit, "done")
    assert lined.reached() == ["Went Go"], (
        "a start at a stage is a start at that stage: the If does not run"
    )


def _position_of(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    *,
    begin: tuple[str | None, str | None],
) -> dict[str, Any] | None:
    snapshot = {"nodes": nodes, "edges": edges}
    walk = SimpleNamespace(
        snapshot=snapshot,
        stage_id="s" if begin == (None, None) or begin[0] == "s" else None,
        action_id="a",
        action_state="passed",
        action_graph=snapshot,
        begin=begin,
        last_done=None,
    )
    return _GuardHooks(None, walk)._position()  # type: ignore[arg-type]


def _n(node_id: str, kind: str, stage: str | None = None) -> dict[str, Any]:
    return {
        "id": node_id,
        "kind": kind,
        "stage_id": stage,
        "name": node_id,
        "label": node_id,
        "definition_id": None,
        "seconds": None,
        "x": 0.0,
        "y": 0.0,
    }


def _e(source: str, port: str, target: str, target_port: str) -> dict[str, Any]:
    return {
        "source_id": source,
        "source_port": port,
        "target_id": target,
        "target_port": target_port,
    }


class _Position:
    """What ``_GuardHooks._position`` reads of a run that stands after an action of a stage that has passed."""

    @staticmethod
    def of(next_kind: str) -> dict[str, Any] | None:
        nodes = [
            _n("t", "trigger"),
            _n("s", "stage"),
            _n("a", "action", "s"),
            _n("x", next_kind, "s"),
            _n("s2", "stage"),
            _n("c", "complete"),
        ]
        edges = [
            _e("t", "out", "s", "start"),
            _e("s", "start", "a", "in"),
            _e("a", "pass", "x", "in"),
            _e("s", "end", "s2", "start"),
            _e("s2", "end", "c", "in"),
        ]
        return _position_of(nodes, edges, begin=(None, None))

    @staticmethod
    def after_the_stage(next_kind: str) -> dict[str, Any] | None:
        """The action ``a`` passed and leads to the end of its stage ``s``, which leads on to a node of ``next_kind`` outside any stage; behind it
        there is a stage ``s2``, and an If ``d`` after ``s2`` makes the line a graph."""
        nodes = [
            _n("t", "trigger"),
            _n("s", "stage"),
            _n("a", "action", "s"),
            _n("x", next_kind),
            _n("s2", "stage"),
            _n("d", "if"),
            _n("c", "complete"),
        ]
        edges = [
            _e("t", "out", "s", "start"),
            _e("s", "start", "a", "in"),
            _e("a", "pass", "s", "end"),
            _e("s", "end", "x", "start"),
            _e("x", "end", "d", "in"),
            _e("d", "pass", "s2", "start"),
            _e("d", "not_pass", "c", "in"),
        ]
        return _position_of(nodes, edges, begin=("s", "a"))


def test_the_handover_of_a_guard_does_not_guess_the_branch_of_an_if_that_follows_the_action() -> (
    None
):
    assert _Position.of("action") == {"stage_id": "s", "action_id": "x"}
    assert _Position.of("if") is None
    assert _Position.of("switch") is None


def test_the_handover_of_a_guard_goes_on_with_the_stage_that_follows_but_does_not_guess_a_branch_between_stages() -> (
    None
):
    assert _Position.after_the_stage("stage") == {"stage_id": "x", "action_id": None}
    assert _Position.after_the_stage("if") is None
    assert _Position.after_the_stage("switch") is None
    assert _Position.after_the_stage("complete") is None


def test_the_handover_of_a_guard_does_not_guess_where_a_run_that_began_at_a_branch_node_goes() -> (
    None
):
    nodes = [_n("t", "trigger"), _n("d", "if"), _n("b", "stage")]
    edges = [_e("t", "out", "d", "in"), _e("d", "pass", "b", "start")]
    snapshot = {"nodes": nodes, "edges": edges}
    walk = SimpleNamespace(snapshot=snapshot, stage_id=None, begin=(None, None))
    assert _GuardHooks(None, walk)._position() is None  # type: ignore[arg-type]


# ── a Timer between the actions of a stage and between the stages (ADR-168) ──


def _timer(
    client: TestClient, pipeline: dict[str, Any], name: str, seconds: int, **place: Any
) -> dict[str, Any]:
    return node(client, pipeline, "timer", name=name, seconds=seconds, **place)


class Waiting:
    """``Stage 1`` (``Went A`` -> Timer ``Wait 1`` -> ``Went B``) -> Timer ``Wait 2`` -> ``Stage 2`` (``Went C``) -> the Complete: a Timer between
    two actions of a stage and one between two stages."""

    def __init__(self, client: TestClient, first: int = 1, second: int = 1) -> None:
        self.client = client
        self.pipeline = pipeline = build_pipeline(client, stages=2)
        (self.stage_1, self.a), (self.stage_2, self.c) = pipeline["stages"]
        self.b = node(
            client, pipeline, "action", stage_id=self.stage_1["id"], x=420, y=48, name="Action B"
        )
        self.inside = _timer(
            client, pipeline, "Wait 1", first, stage_id=self.stage_1["id"], x=220, y=48
        )
        self.between = _timer(client, pipeline, "Wait 2", second, x=400, y=40)
        for action, label in ((self.a, "A"), (self.b, "B"), (self.c, "C")):
            link(client, pipeline, action, _reaching(client, label))
        connect(client, pipeline, self.a, "pass", self.inside, "in")  # replaces a -> end
        connect(client, pipeline, self.inside, "out", self.b, "in")
        connect(client, pipeline, self.b, "pass", self.stage_1, "end")
        connect(
            client, pipeline, self.stage_1, "end", self.between, "in"
        )  # replaces end -> stage 2
        connect(client, pipeline, self.between, "out", self.stage_2, "start")

    def finish(self, status: str = "done", **body: Any) -> dict[str, Any]:
        task = make_task(self.client)
        post(self.client, f"/api/tasks/{task['id']}/run", pipeline_id=self.pipeline["id"], **body)
        self.task = task
        return wait_for_run(self.client, task, status)

    def steps(self) -> list[dict[str, Any]]:
        return _steps(self.client, self.task)


def test_a_timer_between_two_actions_and_between_two_stages_waits_and_the_step_shows_the_wait(
    client: TestClient,
) -> None:
    waiting = Waiting(client)
    run = waiting.finish()
    assert _rows(run) == [("Stage 1", "passed"), ("Stage 2", "passed")]
    steps = waiting.steps()
    assert [s["node_name"] for s in steps if s["kind"] in ("code", "timer")] == [
        "Went A",
        "Wait 1",
        "Went B",
        "Wait 2",
        "Went C",
    ]
    inside, between = (next(s for s in steps if s["node_name"] == n) for n in ("Wait 1", "Wait 2"))
    for step in (inside, between):
        assert (step["kind"], step["outcome"], step["port"]) == ("timer", "pass", "out")
        assert (step["definition_id"], step["action_id"]) == (None, None), "no action around it"
        assert step["reason"] == "Waited 1 s"
        waited = datetime.fromisoformat(step["finished_at"]) - datetime.fromisoformat(
            step["started_at"]
        )
        assert 0.9 <= waited.total_seconds() < 5, "the step spans the time the node waited"
    assert inside["stage_id"] == waiting.stage_1["id"] and between["stage_id"] is None


def test_a_dry_run_does_not_wait_in_a_pipeline_and_the_step_says_how_long_it_would_have(
    client: TestClient,
) -> None:
    waiting = Waiting(client, first=3600, second=86400)
    run = waiting.finish(dry_run=True)
    assert run["dry_run"] is True and _rows(run) == [("Stage 1", "passed"), ("Stage 2", "passed")]
    inside, between = (
        next(s for s in waiting.steps() if s["node_name"] == n) for n in ("Wait 1", "Wait 2")
    )
    assert inside["reason"] == "Dry run: would have waited 3600 s"
    assert between["reason"] == "Dry run: would have waited 86400 s"
    assert (inside["data"]["skipped_seconds"], between["data"]["skipped_seconds"]) == (3600, 86400)
    assert [s["outcome"] for s in (inside, between)] == ["pass", "pass"]


def test_a_timer_in_a_stage_whose_output_has_no_connection_ends_the_stage_as_passed(
    client: TestClient,
) -> None:
    pipeline = build_pipeline(client, stages=2)
    (stage_1, a), (_, c) = pipeline["stages"]
    link(client, pipeline, a, _reaching(client, "A"))
    link(client, pipeline, c, _reaching(client, "C"))
    wait = _timer(client, pipeline, "Wait", 1, stage_id=stage_1["id"], x=220, y=48)
    connect(client, pipeline, a, "pass", wait, "in")  # Wait has no connection: it is an open end
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(client, task, "done")
    assert _rows(run) == [("Stage 1", "passed"), ("Stage 2", "passed")]
    names = [s["node_name"] for s in _steps(client, task)]
    assert [n for n in names if n.startswith(("Went", "Wait"))] == ["Went A", "Wait", "Went C"]
    assert not run["note"], "an open end is no failure and says nothing"


def test_a_timer_on_the_line_whose_output_has_no_connection_ends_the_run_as_done(
    client: TestClient,
) -> None:
    lined = Lined(client)
    wait = _timer(client, lined.pipeline, "Wait", 1, x=400, y=40)
    connect(client, lined.pipeline, lined.before, "end", wait, "in")
    lined.stage("Unreached")  # not led to by anything
    run = lined.finish()
    assert run["status"] == "done" and not run["note"], run["note"]
    assert _rows(run)[0] == ("Stage 1", "passed")
    assert [s["node_name"] for s in lined.steps() if s["kind"] == "timer"] == ["Wait"]
    assert lined.reached() == [], "nothing runs after the open end"
    assert run["stage_name"] == "Stage 1", "the run row keeps the last stage, never the Timer"


def test_an_if_in_a_stage_next_to_a_timer_still_fails_a_taken_port_with_no_connection(
    client: TestClient,
) -> None:
    routed = _routed(client, "normal")
    routed.add_branch("if", if_config(routed.reference(), "equals", "urgent"))
    wait = _timer(client, routed.pipeline, "Wait", 1, stage_id=routed.stage["id"], x=420, y=140)
    connect(
        client, routed.pipeline, routed.branch, "pass", wait, "in"
    )  # Not pass has no connection
    routed.finish("failed")
    assert _failed_message(client, routed.task) == '"Decide": the port "Not pass" has no connection'


def test_a_timer_that_follows_the_trigger_makes_the_run_begin_at_the_trigger_and_wait_first(
    client: TestClient,
) -> None:
    pipeline = build_pipeline(client, stages=1)
    stage, action = pipeline["stages"][0]
    link(client, pipeline, action, _reaching(client, "A"))
    wait = _timer(client, pipeline, "Wait", 3600, x=100, y=40)
    connect(client, pipeline, kind_of(client, pipeline, "trigger"), "out", wait, "in")
    connect(client, pipeline, wait, "out", stage, "start")
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"], dry_run=True)
    run = wait_for_run(client, task, "done")
    assert _rows(run) == [("Stage 1", "passed")]
    names = [s["node_name"] for s in _steps(client, task) if s["kind"] in ("code", "timer")]
    assert names == ["Wait", "Went A"], "the Timer ran before the first stage"


def _timer_loop(client: TestClient) -> dict[str, Any]:
    """Trigger -> ``Stage 1`` -> a Timer -> back to the start of ``Stage 1``: a way round with no decision on it."""
    pipeline = build_pipeline(client, stages=1)
    stage, action = pipeline["stages"][0]
    link(client, pipeline, action, _reaching(client, "A"))
    wait = _timer(client, pipeline, "Wait", 1, x=400, y=40)
    connect(client, pipeline, stage, "end", wait, "in")  # replaces end -> complete
    connect(client, pipeline, wait, "out", stage, "start")
    return pipeline


def test_a_loop_through_a_timer_alone_is_cut_where_it_comes_back_as_before_there_was_a_timer(
    client: TestClient,
) -> None:
    """A Timer decides nothing, so it does not make a loop valid: a way back with no decision on it never ends, and the walk stops there. The
    run is a dry run, which does not wait; with the step limit at its smallest a walk that went round would fail on it."""
    assert client.put("/api/settings/run-limits", json={"max_steps": 10}).status_code == 200
    pipeline = _timer_loop(client)
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"], dry_run=True)
    run = wait_for_run(client, task, "done")
    assert _rows(run) == [("Stage 1", "passed")]
    steps = _steps(client, task)
    assert [s["node_name"] for s in steps if s["kind"] in ("code", "timer")] == ["Went A", "Wait"]


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


def _after_a_skipped_write(api: TestClient) -> Routed:
    """The action before the If adds a comment (what a dry run skips); the If reads that comment by the id of its node."""
    pipeline = build_pipeline(api, stages=1)
    routed = Routed(api, pipeline)
    definition = _comment_then_read(api, "x")
    link(api, pipeline, routed.first, definition)
    comment = next(
        n for n in api.get(graph_url(definition)).json()["nodes"] if n["name"] == "Comment"
    )
    routed.add_branch("if", if_config(f"${{node:{comment['id']}.output}}", "equals", "x"))
    routed.lead("pass", "B")
    routed.lead("not_pass", "C")
    return routed


def test_an_if_that_needs_a_skipped_write_fails_a_manual_dry_run_and_ends_an_observed_run_as_done(
    api: TestClient,
) -> None:
    manual = _after_a_skipped_write(api)
    manual.finish("failed", dry_run=True)
    (decide,) = [s for s in manual.steps() if s["node_name"] == "Decide"]
    assert decide["outcome"] == "fail" and "was skipped in the dry run" in decide["reason"]
    assert manual.reached() == []

    observed = _after_a_skipped_write(api)
    _observe_and_publish(api, observed.pipeline)
    task = make_task(api)
    observed.task = task
    _start(api, observed.pipeline, task).raise_for_status()
    run = wait_for_run(api, task, "done")
    assert run["observed"] is True and "Observed up to 'Decide'" in run["note"]
    (decide,) = [s for s in observed.steps() if s["node_name"] == "Decide"]
    assert decide["outcome"] == "pass" and decide["data"]["not_observable"] is True
    assert "Not observable from here" in decide["reason"]
    assert observed.reached() == [], "the run stopped at the If"
