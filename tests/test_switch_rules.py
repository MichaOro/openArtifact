"""The Switch on a list of rules (ADR-167): the rules and their ids, the decision, the fallbacks, the ports, the connections that follow the rules, the
run and the dry run, the check before publishing and the old six-case format. The conditions themselves are tested in ``test_conditions.py``."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.engine import switch_rules
from openartifact.engine.branching import decide_switch, evaluate_switch
from openartifact.engine.results import NodeResult
from openartifact.graph.node_types import Setting, SettingError, node_type
from openartifact.models import NodeKind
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
from tests.test_branching import _steps
from tests.test_if_node import _view
from tests.test_preflight import _codes, _findings


def rule(name: str, *items: dict[str, Any], id: str | None = None) -> dict[str, Any]:
    """A rule of a Switch: its name and the conditions of its group (all of them)."""
    found: dict[str, Any] = {"name": name, "conditions": tree(*items)}
    if id is not None:
        found["id"] = id
    return found


def on(
    left: str, right: str, operator: str = "equals", value_type: str = "string"
) -> dict[str, Any]:
    return condition(left, operator, right, value_type)


def classes(source: str = "${var.classification}") -> list[dict[str, Any]]:
    """Three named rules on the one value the Sentinel leaves (or another source), the example of the handbook; Else is the fallback."""
    return [
        rule(name, on(source, value), id=f"r{n}")
        for n, (name, value) in enumerate(
            [("Epic", "epic"), ("User story", "user_story"), ("Work package", "work_package")],
            start=1,
        )
    ]


CLASSES = classes()


def _classified(value: str) -> Any:
    return _view({"classification": value})


# ── the setting: what is stored and what is refused ──────────────────

RULES = next(s for s in node_type(NodeKind.SWITCH).settings if s.key == "rules")


def test_the_rules_setting_keeps_the_rules_as_written() -> None:
    kept = RULES.validate([rule("Epic", on("a", "b"), id="r4"), rule("", on("c", "d"))])
    assert [(r.get("id"), r["name"]) for r in kept] == [
        ("r4", "Epic"),
        (None, ""),
    ]
    assert RULES.default == switch_rules.default_rules() and len(RULES.default) == 1


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("rules", "'Rules' must be a list of rules"),
        ([], "'Rules' needs at least one rule"),
        ([rule("", on("a", "b"))] * 21, "'Rules' holds at most 20 rules"),
        (["x"], "Rule 1: must be an object"),
        ([{"name": "x"}], "Rule 1: has no conditions"),
        ([{"conditions": tree(on("a", "b")), "color": "red"}], "Rule 1: unknown key 'color'"),
        ([rule("x" * 81, on("a", "b"))], "Rule 1: the name is longer than 80 characters"),
        ([rule("two\nlines", on("a", "b"))], "Rule 1: the name is a single line"),
        ([rule("", on("a", "b"), id="x1")], "Rule 1: the id 'x1' is not an id of a rule"),
        (
            [rule("", on("a", "b"), id="r1"), rule("", on("a", "b"), id="r1")],
            "Rule 2: the id 'r1' is used by rule 1 as well",
        ),
        ([{"name": "", "conditions": {"type": "group", "mode": "all", "items": []}}], "Rule 1: "),
        ([rule("", on("${secret:K}", "b"))], "${secret:NAME} cannot be used"),
        ([rule("ghp_" + "a" * 36, on("a", "b"))], "looks like a GitHub token"),
    ],
)
def test_a_list_that_is_no_list_of_rules_is_refused_and_says_why(value: Any, message: str) -> None:
    with pytest.raises(SettingError, match=message.replace("$", r"\$").replace("{", r"\{")):
        RULES.validate(value)


def test_a_rule_without_an_id_gets_the_next_one_above_every_id_the_node_had() -> None:
    old = [{"id": "r1", "name": "", "conditions": {}}, {"id": "r3", "name": "", "conditions": {}}]
    new = [rule("a", on("a", "b"), id="r3"), rule("b", on("a", "b")), rule("c", on("a", "b"))]
    assert [r["id"] for r in switch_rules.assign_ids(old, new)] == ["r3", "r4", "r5"]
    assert [r["id"] for r in switch_rules.assign_ids(None, [rule("", on("a", "b"))] * 2)] == [
        "r1",
        "r2",
    ]


def test_the_ports_of_rules_that_moved_or_went_are_told() -> None:
    old = [{"id": "r1"}, {"id": "r2"}, {"id": "r3"}]
    assert switch_rules.moved_ports(old, [{"id": "r1"}, {"id": "r2"}, {"id": "r3"}]) == {}
    assert switch_rules.moved_ports(old, [{"id": "r3"}, {"id": "r1"}, {"id": "r2"}]) == {
        "case_1": "case_2",
        "case_2": "case_3",
        "case_3": "case_1",
    }
    assert switch_rules.moved_ports(old, [{"id": "r1"}, {"id": "r3"}]) == {
        "case_2": None,
        "case_3": "case_2",
    }
    assert (
        switch_rules.moved_ports(old, [{"id": "r1"}, {"id": "r2"}, {"id": "r3"}, {"id": "r4"}])
        == {}
    )
    assert (
        switch_rules.moved_ports(None, [{"id": "r2"}]) == {}
    )  # nothing stored: the connections stay


# ── the decision ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("value", "port", "matched"),
    [
        ("epic", "case_1", "case_1"),
        ("user_story", "case_2", "case_2"),
        ("work_package", "case_3", "case_3"),
        ("bug", "else", None),
        ("", "else", None),
    ],
)
def test_the_first_rule_that_holds_takes_the_run(
    value: str, port: str, matched: str | None
) -> None:
    result = evaluate_switch({"rules": CLASSES, "fallback": "else"}, _classified(value))
    assert (result.outcome, result.port, result.output) == ("pass", port, port)
    assert result.data is not None and result.data["matched"] == matched
    assert result.data["fallback"] == (None if matched else "else")


def test_the_data_lists_the_rules_up_to_the_one_that_held_with_their_names_and_conditions() -> None:
    result = evaluate_switch({"rules": CLASSES}, _classified("user_story"))
    assert result.data is not None
    cases = result.data["cases"]
    assert [(c["case"], c["name"], c["result"]) for c in cases] == [
        ("case_1", "Epic", False),
        ("case_2", "User story", True),
    ]
    assert cases[1]["conditions"][0] == {
        "path": "items[0]",
        "type": "string",
        "operator": "equals",
        "left": "user_story",
        "right": "user_story",
        "result": True,
        "error": None,
    }
    assert "value" not in result.data  # there is no one value compared any more


def test_the_rules_after_the_one_that_held_are_not_evaluated() -> None:
    rules = [
        rule("", on("${var.a}", "1"), id="r1"),
        rule("", on("${var.nowhere}", "1"), id="r2"),  # a reference that cannot be read
    ]
    result = evaluate_switch({"rules": rules}, _view({"a": "1"}))
    assert (result.outcome, result.port) == ("pass", "case_1")
    broken = evaluate_switch({"rules": rules}, _view({"a": "2"}))
    assert (broken.outcome, broken.port, broken.error_kind) == ("fail", "fail", "invalid_input")


def test_a_rule_may_look_at_another_value_than_the_rule_before_it() -> None:
    rules = [rule("", on("${var.a}", "1"), id="r1"), rule("", on("${var.b}", "2"), id="r2")]
    assert evaluate_switch({"rules": rules}, _view({"a": "0", "b": "2"})).port == "case_2"


def test_a_rule_is_a_group_all_or_any_and_the_types_are_the_conditions() -> None:
    both = rule("", on("${var.score}", "5", ">", "number"), on("${var.tier}", "gold"), id="r1")
    either = {
        "name": "",
        "id": "r2",
        "conditions": tree(
            on("${var.tier}", "gold"), on("${var.score}", "9", ">", "number"), mode="any"
        ),
    }
    config = {"rules": [both, either], "fallback": "else"}
    assert evaluate_switch(config, _view({"score": "7", "tier": "gold"})).port == "case_1"
    assert (
        evaluate_switch(config, _view({"score": "7", "tier": "tin"})).port == "else"
    )  # above 5 but not gold: the first rule needs both
    assert evaluate_switch(config, _view({"score": "3", "tier": "gold"})).port == "case_2"
    assert evaluate_switch(config, _view({"score": "3", "tier": "tin"})).port == "else"


def test_text_is_compared_with_case_unless_the_option_is_off() -> None:
    config = {"rules": [rule("", on("${var.x}", "Gold"), id="r1")], "fallback": "else"}
    assert evaluate_switch(config, _view({"x": "gold"})).port == "else"
    assert (
        evaluate_switch({**config, "case_sensitive": False}, _view({"x": "gold"})).port == "case_1"
    )


# ── the fallback ─────────────────────────────────────────────────────


def test_the_fallback_none_is_the_default_and_ends_the_action_as_passed() -> None:
    assert evaluate_switch({"rules": CLASSES}, _classified("bug")).port == "none"
    nothing = {"rules": CLASSES, "fallback": "none"}
    result = evaluate_switch(nothing, _classified("bug"))
    assert (result.outcome, result.port, result.output, result.ends_action) == (
        "pass",
        "none",
        "none",
        True,
    )
    assert (
        result.reason is not None
        and "No rule held" in result.reason
        and "ends here" in result.reason
    )
    assert result.data is not None and (result.data["matched"], result.data["fallback"]) == (
        None,
        "none",
    )
    held = evaluate_switch(nothing, _classified("epic"))
    assert (held.port, held.ends_action, held.reason) == ("case_1", False, None)


def test_the_fallback_may_be_the_output_of_a_rule() -> None:
    config = {"rules": CLASSES, "fallback": "rule", "fallback_rule": "r2"}
    result = evaluate_switch(config, _classified("bug"))
    assert (result.outcome, result.port, result.output, result.ends_action) == (
        "pass",
        "case_2",
        "case_2",
        False,
    )
    assert result.data is not None and (result.data["matched"], result.data["fallback"]) == (
        None,
        "rule",
    )
    # the rule that holds is still the rule, not the fallback
    held = evaluate_switch(config, _classified("epic"))
    assert held.port == "case_1" and held.data is not None and held.data["fallback"] is None


def test_the_fallback_follows_the_rule_by_its_id_when_the_rules_move() -> None:
    config = {
        "rules": [CLASSES[2], CLASSES[0], CLASSES[1]],
        "fallback": "rule",
        "fallback_rule": "r2",
    }
    assert evaluate_switch(config, _classified("bug")).port == "case_3"


@pytest.mark.parametrize(
    ("config", "reason"),
    [
        (
            {"rules": CLASSES, "fallback": "rule", "fallback_rule": "r9"},
            "The fallback is the output of rule 'r9', which is not there",
        ),
        (
            {"rules": CLASSES, "fallback": "rule"},
            "The fallback is the output of a rule: choose which",
        ),
        ({"rules": CLASSES, "fallback": "elsewhere"}, "The fallback must be else, none or rule"),
        ({"rules": []}, "The Switch has no rule"),
        ({"rules": "x"}, "The Switch has no rule"),
    ],
)
def test_a_node_that_is_not_set_up_is_an_error_of_the_node(
    config: dict[str, Any], reason: str
) -> None:
    result = evaluate_switch(config, _classified("epic"))
    assert (result.outcome, result.port, result.error_kind, result.reason) == (
        "fail",
        "fail",
        "invalid_input",
        reason,
    )
    assert result.data is not None and result.data["matched"] is None


def test_an_undecidable_rule_is_an_error_that_names_the_rule_and_the_condition() -> None:
    rules = [
        rule("", on("${var.classification}", "x"), id="r1"),
        rule("Big", on("${var.classification}", "5", ">", "number"), id="r2"),
    ]
    result = evaluate_switch({"rules": rules}, _classified("epic"))
    assert (result.outcome, result.port, result.error_kind) == ("fail", "fail", "invalid_input")
    assert result.reason is not None and result.reason.startswith(
        "Rule 2 (Big): Condition items[0]"
    )
    assert [(c["case"], c["result"]) for c in (result.data or {})["cases"]] == [
        ("case_1", False),
        ("case_2", None),
    ]
    unread = evaluate_switch({"rules": [rule("", on("${var.nope}", "x"), id="r1")]}, _view())
    assert unread.reason is not None and unread.reason.startswith("Rule 1: Condition items[0]")


def test_the_old_six_case_format_is_not_read() -> None:
    old = {"value": "${var.x}", "case_1": "a", "case_operator_1": "equals"}
    result = evaluate_switch(old, _view({"x": "a"}))
    assert (result.outcome, result.port, result.error_kind) == ("fail", "fail", "invalid_input")
    assert result.reason == "Old Switch format is no longer supported: set the rules again"
    assert (
        evaluate_switch({**old, "rules": CLASSES}, _classified("epic")).port == "fail"
    )  # until the old settings are cleared


def test_the_decision_is_a_function_of_its_own_with_no_result_of_a_step() -> None:
    decision = decide_switch({"rules": CLASSES, "fallback": "none"}, _classified("bug"))
    assert (decision.port, decision.matched, decision.fallback, decision.error) == (
        None,
        None,
        "none",
        None,
    )
    assert not isinstance(decision, NodeResult)
    held = decide_switch({"rules": CLASSES}, _classified("epic"))
    assert (held.port, held.matched, held.fallback) == ("case_1", "case_1", None)
    assert decide_switch({"rules": CLASSES}, _view()).error is not None


# ── the kind, its ports and its settings ─────────────────────────────


def test_the_kind_describes_rules_ports_and_the_fallback_settings(client: TestClient) -> None:
    described = {t["kind"]: t for t in client.get("/api/node-types").json()}["switch"]
    assert [p["name"] for p in described["outputs"]] == [
        *(f"case_{n}" for n in range(1, 21)),
        "else",
        "fail",
    ]
    settings = {s["key"]: s for s in described["settings"]}
    assert list(settings)[:5] == [
        "rules",
        "fallback",
        "fallback_rule",
        "fallback_name",
        "case_sensitive",
    ]
    assert (settings["rules"]["type"], settings["rules"]["max_rules"]) == ("rules", 20)
    assert settings["rules"]["value_types"].keys() >= {"string", "number", "datetime"}
    assert settings["rules"]["default"] == switch_rules.default_rules()
    assert (settings["fallback"]["default"], settings["fallback"]["options"]) == (
        "none",
        ["none", "else", "rule"],
    )
    assert settings["case_sensitive"]["default"] is True
    assert [o for o in settings["on_failure"]["options"]] == ["fail", "error_output"]
    assert not [k for k in settings if k.startswith("case_operator") or k == "value"]
    else_port = next(p for p in described["outputs"] if p["name"] == "else")
    assert else_port["visible_when"] == {"setting": "fallback", "equals": "else"}


def test_a_new_switch_has_one_rule_with_an_id_and_its_first_output(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Fresh")
    switch = node(client, action, "switch")
    output = kind_of(client, action, "output")
    connect(client, action, switch, "case_1", output, "pass")
    off = client.post(
        f"{graph_url(action)}/edges",
        json={
            "source_id": switch["id"],
            "source_port": "else",
            "target_id": output["id"],
            "target_port": "pass",
        },
    )
    assert (
        off.status_code == 422 and "'Fallback output'" in off.json()["detail"]
    )  # the fallback is None until it is Else
    client.patch(f"{graph_url(action)}/nodes/{switch['id']}", json={"config": {"fallback": "else"}})
    connect(client, action, switch, "else", output, "pass")
    refused = client.post(
        f"{graph_url(action)}/edges",
        json={
            "source_id": switch["id"],
            "source_port": "case_2",
            "target_id": output["id"],
            "target_port": "pass",
        },
    )
    assert (
        refused.status_code == 422
        and refused.json()["detail"] == "Case 2 is unused: add a rule first"
    )


def test_rules_are_validated_when_they_are_saved(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Validated")
    switch = node(client, action, "switch")
    url = f"{graph_url(action)}/nodes/{switch['id']}"
    too_many = client.patch(url, json={"config": {"rules": [rule("", on("a", "b"))] * 21}})
    assert too_many.status_code == 422 and "at most 20 rules" in too_many.json()["detail"]
    secret = client.patch(url, json={"config": {"rules": [rule("", on("${secret:K}", "b"))]}})
    assert secret.status_code == 422 and "cannot be used" in secret.json()["detail"]
    old = client.patch(url, json={"config": {"case_1": "x"}})
    assert old.status_code == 422 and "has no setting 'case_1'" in old.json()["detail"]
    assert client.patch(url, json={"config": {"fallback": "maybe"}}).status_code == 422
    saved = client.patch(
        url, json={"config": {"rules": [rule("Epic", on("a", "b")), rule("", on("a", "c"))]}}
    )
    assert saved.status_code == 200, saved.text
    assert [r["id"] for r in saved.json()["config"]["rules"]] == ["r1", "r2"]


def test_reference_hints_look_into_every_rule(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Hints")
    node(client, action, "code", name="Fetch")
    switch = node(client, action, "switch")
    saved = client.patch(
        f"{graph_url(action)}/nodes/{switch['id']}",
        json={
            "config": {
                "rules": [
                    rule("", on("${node.Fetch.output}", "x")),
                    rule("", on("${node.Ghost.data}", "x")),
                ]
            }
        },
    ).json()
    assert any("Ghost" in w for w in saved["warnings"]) and not any(
        "Fetch" in w for w in saved["warnings"]
    )


# ── the connections follow the rules ─────────────────────────────────


def _switch_with_three_connected(
    client: TestClient,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, dict[str, Any]]]:
    action = post(client, "/api/actions", name="Wired")
    switch = node(client, action, "switch", config={"rules": CLASSES, "fallback": "else"})
    targets = {}
    for port in ("case_1", "case_2", "case_3", "else"):
        target = node(
            client, action, "code", name=f"To {port}", config={"language": "sh", "code": "true"}
        )
        connect(client, action, switch, port, target, "in")
        targets[port] = target
    return action, switch, node(client, action, "if"), targets


def _wired(
    client: TestClient,
    action: dict[str, Any],
    switch: dict[str, Any],
    targets: dict[str, dict[str, Any]],
) -> dict[str, str]:
    """The name of the node each output of the Switch leads to, by port."""
    names = {t["id"]: name for name, t in targets.items()}
    edges = client.get(graph_url(action)).json()["edges"]
    return {
        e["source_port"]: names[e["target_id"]] for e in edges if e["source_id"] == switch["id"]
    }


def test_a_rule_that_moves_takes_its_connection_with_it(client: TestClient) -> None:
    action, switch, _, targets = _switch_with_three_connected(client)
    url = f"{graph_url(action)}/nodes/{switch['id']}"
    moved = client.patch(url, json={"config": {"rules": [CLASSES[2], CLASSES[0], CLASSES[1]]}})
    assert moved.status_code == 200, moved.text
    assert _wired(client, action, switch, targets) == {
        "case_1": "case_3",
        "case_2": "case_1",
        "case_3": "case_2",
        "else": "else",
    }


def test_a_rule_that_is_removed_loses_its_connection_and_the_ones_after_it_move_up(
    client: TestClient,
) -> None:
    action, switch, _, targets = _switch_with_three_connected(client)
    url = f"{graph_url(action)}/nodes/{switch['id']}"
    stored = client.get(graph_url(action)).json()["nodes"]
    before = next(n for n in stored if n["id"] == switch["id"])["config"]["rules"]
    assert [r["id"] for r in before] == ["r1", "r2", "r3"]
    assert client.patch(url, json={"config": {"rules": [before[0], before[2]]}}).status_code == 200
    assert _wired(client, action, switch, targets) == {
        "case_1": "case_1",
        "case_2": "case_3",
        "else": "else",
    }


def test_a_new_rule_has_no_connection_and_a_rename_changes_none(client: TestClient) -> None:
    action, switch, _, targets = _switch_with_three_connected(client)
    url = f"{graph_url(action)}/nodes/{switch['id']}"
    renamed = [
        {**CLASSES[0], "name": "Big one"},
        CLASSES[1],
        CLASSES[2],
        rule("Fresh", on("${var.x}", "1")),
    ]
    assert client.patch(url, json={"config": {"rules": renamed}}).status_code == 200
    assert _wired(client, action, switch, targets) == {
        "case_1": "case_1",
        "case_2": "case_2",
        "case_3": "case_3",
        "else": "else",
    }
    saved = next(
        n for n in client.get(graph_url(action)).json()["nodes"] if n["id"] == switch["id"]
    )
    assert [r["id"] for r in saved["config"]["rules"]] == ["r1", "r2", "r3", "r4"]


def test_a_fallback_without_else_takes_the_connection_at_else_away(client: TestClient) -> None:
    action, switch, _, targets = _switch_with_three_connected(client)
    url = f"{graph_url(action)}/nodes/{switch['id']}"
    changed = client.patch(url, json={"config": {"fallback": "none"}})
    assert changed.status_code == 200
    assert "else" not in _wired(client, action, switch, targets)
    output = kind_of(client, action, "output")
    refused = client.post(
        f"{graph_url(action)}/edges",
        json={
            "source_id": switch["id"],
            "source_port": "else",
            "target_id": output["id"],
            "target_port": "pass",
        },
    )
    assert refused.status_code == 422 and "off" in refused.json()["detail"]


def test_the_error_output_is_there_only_when_it_is_switched_on(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Errors")
    switch = node(client, action, "switch")
    output = kind_of(client, action, "output")
    edge = {
        "source_id": switch["id"],
        "source_port": "fail",
        "target_id": output["id"],
        "target_port": "pass",
    }
    assert client.post(f"{graph_url(action)}/edges", json=edge).status_code == 422
    connect(
        client, action, switch, "fail", output, "pass"
    )  # the helper switches the error output on first


# ── the run and the dry run ──────────────────────────────────────────

SET_CLASS = """echo '{"ok": true, "vars": {"classification": "%s"}}'"""


def _routed(
    client: TestClient,
    value: str,
    config: dict[str, Any],
    wired: tuple[str, ...],
    *,
    dry: bool = False,
    status: str = "done",
) -> list[dict[str, Any]]:
    """Trigger -> Code 'Sentinel' (sets the classification) -> Switch 'Decide' -> a Code node per wired output -> Output; the steps of the run.

    A dry run does not run the Sentinel (it writes a variable), so there the value is the title of the card and the rules read it from there."""
    pipeline = build_pipeline(client, stages=1)
    action = post(client, "/api/actions", name="Route")
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    decide = node(client, action, "switch", name="Decide", config=config)
    if dry:
        connect(client, action, trigger, "out", decide, "in")
    else:
        sentinel = node(
            client,
            action,
            "code",
            name="Sentinel",
            config={
                "language": "sh",
                "code": SET_CLASS % value,
                "sets_variables": "classification",
            },
        )
        connect(client, action, trigger, "out", sentinel, "in")
        connect(client, action, sentinel, "pass", decide, "in")
    for port in wired:
        step = node(
            client,
            action,
            "code",
            name=f"Went {port}",
            config={"language": "sh", "code": f"echo reached-{port}"},
        )
        connect(client, action, decide, port, step, "in")
        connect(client, action, step, "pass", output, "pass")
    link(client, pipeline, pipeline["stages"][0][1], action)
    task = make_task(client, title=value)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"], dry_run=dry)
    wait_for_run(client, task, status)
    return _steps(client, task)


def _source(dry: bool) -> str:
    return "${card.title}" if dry else "${var.classification}"


@pytest.mark.parametrize("dry", [False, True], ids=["run", "dry run"])
@pytest.mark.parametrize(
    ("value", "port"),
    [("epic", "case_1"), ("user_story", "case_2"), ("work_package", "case_3"), ("bug", "else")],
)
def test_three_named_rules_and_else_route_to_the_right_outputs(
    client: TestClient, value: str, port: str, dry: bool
) -> None:
    steps = _routed(
        client,
        value,
        {"rules": classes(_source(dry)), "fallback": "else"},
        ("case_1", "case_2", "case_3", "else"),
        dry=dry,
    )
    decide = next(s for s in steps if s["node_name"] == "Decide")
    assert (decide["outcome"], decide["port"]) == ("pass", port)
    assert decide["data"]["matched"] == (None if port == "else" else port)
    assert [s["node_name"] for s in steps][-2:] == [f"Went {port}", "Output"]


def test_the_fallback_rule_routes_what_no_rule_holds_to_that_rules_output(
    client: TestClient,
) -> None:
    config = {"rules": CLASSES, "fallback": "rule", "fallback_rule": "r3"}
    steps = _routed(client, "bug", config, ("case_1", "case_3"))
    decide = next(s for s in steps if s["node_name"] == "Decide")
    assert (decide["port"], decide["data"]["fallback"]) == ("case_3", "rule")
    assert [s["node_name"] for s in steps][-2:] == ["Went case_3", "Output"]


@pytest.mark.parametrize("dry", [False, True], ids=["run", "dry run"])
def test_the_fallback_none_ends_the_action_as_passed_with_a_note(
    client: TestClient, dry: bool
) -> None:
    config = {"rules": classes(_source(dry)), "fallback": "none"}
    steps = _routed(client, "bug", config, ("case_1",), dry=dry)
    assert [s["node_name"] for s in steps] == ["Trigger", *([] if dry else ["Sentinel"]), "Decide"]
    decide = steps[-1]
    assert (decide["outcome"], decide["port"]) == ("pass", "none")
    assert "No rule held" in decide["reason"] and "ends here" in decide["reason"]
    held = _routed(client, "epic", config, ("case_1",), dry=dry)
    assert [s["node_name"] for s in held][-2:] == ["Went case_1", "Output"]


def test_an_error_of_a_rule_stops_the_run_or_takes_the_error_output(client: TestClient) -> None:
    broken = [rule("", on("${var.classification}", "5", ">", "number"), id="r1")]
    steps = _routed(client, "epic", {"rules": broken}, ("case_1",), status="failed")
    assert steps[-1]["node_name"] == "Decide" and steps[-1]["outcome"] == "fail"
    assert "Rule 1: Condition items[0]" in steps[-1]["reason"]
    steps = _routed(
        client, "epic", {"rules": broken, "on_failure": "error_output"}, ("case_1", "fail")
    )
    decide = next(s for s in steps if s["node_name"] == "Decide")
    assert (decide["outcome"], decide["port"], decide["error_kind"]) == (
        "fail",
        "fail",
        "invalid_input",
    )
    assert [s["node_name"] for s in steps][-2:] == ["Went fail", "Output"]


# ── the check before publishing ──────────────────────────────────────


def _store_raw(client: TestClient, switch: dict[str, Any], config: dict[str, Any]) -> None:
    """What the API refuses cannot be saved by it: write the stored config the way an older version or a hand edit left it."""
    settings = client.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        db.execute(
            "UPDATE graph_nodes SET config = ? WHERE id = ?", (json.dumps(config), switch["id"])
        )


def _action_with_switch(
    client: TestClient, config: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    action = post(client, "/api/actions", name="Checked")
    switch = node(client, action, "switch", name="Decide", config=config)
    return action, switch


def test_a_good_switch_has_no_findings(client: TestClient) -> None:
    action, _ = _action_with_switch(
        client, {"rules": classes("${card.title}"), "fallback": "rule", "fallback_rule": "r2"}
    )
    assert _findings(client, action) == []


def test_a_fallback_that_points_at_a_rule_that_is_not_there_is_an_error(client: TestClient) -> None:
    action, switch = _action_with_switch(client, {"rules": CLASSES})
    _store_raw(client, switch, {"rules": CLASSES, "fallback": "rule", "fallback_rule": "r9"})
    found = [f for f in _findings(client, action) if f["code"] == "switch_fallback_invalid"]
    assert len(found) == 1 and found[0]["level"] == "error" and found[0]["node_name"] == "Decide"
    assert found[0]["message"] == "The fallback is the output of rule 'r9', which is not there"


def test_no_rules_and_an_invalid_rule_are_errors_with_the_place(client: TestClient) -> None:
    action, switch = _action_with_switch(client, {"rules": CLASSES})
    _store_raw(client, switch, {"rules": []})
    assert [
        f["message"] for f in _findings(client, action) if f["code"] == "switch_rules_invalid"
    ] == ["The Switch has no rule"]
    _store_raw(
        client,
        switch,
        {
            "rules": [
                {
                    "id": "r1",
                    "name": "",
                    "conditions": {"type": "group", "mode": "all", "items": []},
                }
            ]
        },
    )
    found = [f for f in _findings(client, action) if f["code"] == "switch_rules_invalid"]
    assert (
        len(found) == 1
        and "rule 1" in found[0]["message"].lower()
        and "no condition" in found[0]["message"]
    )


def test_an_empty_value_in_a_rule_is_a_warning_and_a_secret_is_an_error(client: TestClient) -> None:
    action, switch = _action_with_switch(client, {"rules": CLASSES})
    _store_raw(client, switch, {"rules": [rule("", on("", "x"), id="r1")]})
    found = [f for f in _findings(client, action) if f["code"] == "condition_value_empty"]
    assert [f["level"] for f in found] == ["warning"] and found[0]["message"].startswith(
        "rule 1: items[0]"
    )
    _store_raw(client, switch, {"rules": [rule("", on("${secret:K}", "x"), id="r1")]})
    assert "condition_secret" in _codes(_findings(client, action))


def test_the_references_of_every_rule_are_checked(client: TestClient) -> None:
    action, _ = _action_with_switch(
        client, {"rules": [rule("", on("${node.Ghost.output}", "x"), id="r1")]}
    )
    messages = [f["message"] for f in _findings(client, action) if "Ghost" in f["message"]]
    assert messages, "a reference in a rule is looked up like any other text of the node"


def test_a_switch_of_the_old_format_is_refused_clearly_and_writing_the_rules_clears_it(
    client: TestClient,
) -> None:
    action, switch = _action_with_switch(client, {"rules": CLASSES})
    _store_raw(client, switch, {"value": "${var.x}", "case_1": "a", "case_operator_1": "equals"})
    old = [f for f in _findings(client, action) if f["code"] == "switch_old_format"]
    assert len(old) == 1 and old[0]["level"] == "error"
    assert old[0]["message"] == "Old Switch format is no longer supported: set the rules again"
    response = client.patch(
        f"{graph_url(action)}/nodes/{switch['id']}", json={"config": {"rules": CLASSES}}
    )
    assert response.status_code == 200, response.text
    assert "switch_old_format" not in _codes(_findings(client, action))
    kept = next(
        n for n in client.get(graph_url(action)).json()["nodes"] if n["id"] == switch["id"]
    )["config"]
    assert not {"value", "case_1", "case_operator_1"} & set(kept)


def test_the_setting_describes_its_limits_for_the_editor() -> None:
    described = RULES.describe()
    assert described["max_rules"] == 20 and described["limits"]["max_conditions"] == 200
    assert isinstance(RULES, Setting) and RULES.stored_in == "config"
