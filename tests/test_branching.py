"""The If and Switch nodes (ADR-034): comparison rules, ports, validation and runs through the engine."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Generator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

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


# ── between the actions of a stage of a pipeline (ADR-168) ───────────

CLASSIFICATION = [{"name": "classification", "type": "text", "value": "${var.classification}"}]


def _classify(client: TestClient, value: str) -> dict[str, Any]:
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


def _reaching(client: TestClient, label: str) -> dict[str, Any]:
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


class _Position:
    """What ``_GuardHooks._position`` reads of a run that stands after an action of a stage that has passed."""

    @staticmethod
    def of(next_kind: str) -> dict[str, Any] | None:
        def n(node_id: str, kind: str, stage: str | None = None) -> dict[str, Any]:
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

        def e(source: str, port: str, target: str, target_port: str) -> dict[str, Any]:
            return {
                "source_id": source,
                "source_port": port,
                "target_id": target,
                "target_port": target_port,
            }

        nodes = [
            n("t", "trigger"),
            n("s", "stage"),
            n("a", "action", "s"),
            n("x", next_kind, "s"),
            n("s2", "stage"),
            n("c", "complete"),
        ]
        edges = [
            e("t", "out", "s", "start"),
            e("s", "start", "a", "in"),
            e("a", "pass", "x", "in"),
            e("s", "end", "s2", "start"),
            e("s2", "end", "c", "in"),
        ]
        snapshot = {"nodes": nodes, "edges": edges}
        walk = SimpleNamespace(
            snapshot=snapshot,
            stage_id="s",
            action_id="a",
            action_state="passed",
            action_graph=snapshot,
            begin=(None, None),
            last_done=None,
        )
        return _GuardHooks(None, walk)._position()  # type: ignore[arg-type]


def test_the_handover_of_a_guard_does_not_guess_the_branch_of_an_if_that_follows_the_action() -> (
    None
):
    assert _Position.of("action") == {"stage_id": "s", "action_id": "x"}
    assert _Position.of("if") is None
    assert _Position.of("switch") is None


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
