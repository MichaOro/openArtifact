"""The chapter ``docs/handbook/execution-nodes*.md`` and ``node-*.md`` (execution nodes: Core and Flow): the front matter follows the contract, every
example runs and gives the output the page states, and the lists, labels and messages a page quotes are the ones of the code.

A pipeline example is declared on a page by a block ``text example=NAME`` (its connections, one ``Node.port -> Node.port`` per line) and the texts of
the nodes by ``text setting=NAME.Node.key`` blocks. The ``conditions`` setting of an If node is written as a block of lines: ``all of`` or ``any of``,
then one condition per line as ``type | left | operator | right``. An ``expected`` block that has ``card=TITLE`` belongs to the run started on a card
with that title; one without belongs to every run."""

from __future__ import annotations

import json
import re
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.engine import conditions, executors, switch_rules
from openartifact.engine.branching import OLD_FORMAT
from openartifact.engine.context import RunView
from openartifact.engine.error_kinds import ERROR_KINDS
from openartifact.engine.executors import (
    CODE_DISABLED_REASON,
    OPEN_MODE_CODE_REASON,
    OPEN_MODE_SCRIPT_REASON,
)
from openartifact.engine.script_runner import SCRIPT_REQUIRES_RUNNER, SCRIPTS_DISABLED_REASON
from openartifact.graph import node_types
from openartifact.graph.node_types import (
    NODE_TYPES,
    TIMER_MAX_SECONDS,
    TIMER_MIN_SECONDS,
)
from openartifact.runtime.sandbox import SandboxRuntime
from tests.handbook_examples import HandbookError, check_example, check_page, examples
from tests.handbook_pipeline_example import wiring
from tests.handbook_recipe_support import rules_list
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    kind_of,
    link,
    make_task,
    node,
    post,
    wait_for_run,
)
from tests.script_support import HostRuntime, use_runtime

ROOT = Path(__file__).parent.parent
HANDBOOK = ROOT / "docs" / "handbook"
APP = ROOT / "openartifact"
EN = json.loads((APP / "i18n" / "locales" / "en.json").read_text(encoding="utf-8"))

PAGES: dict[str, tuple[int, str]] = {
    "execution-nodes": (800, "0.1.0"),
    "execution-nodes-failures": (802, "0.1.0"),
    "execution-nodes-conditions": (806, "0.3.0"),
    "node-script": (810, "0.1.0"),
    "node-code": (820, "0.1.0"),
    "node-if": (830, "0.1.0"),
    "node-switch": (840, "0.1.0"),
    "node-timer": (850, "0.1.0"),
    "node-for-each": (860, "0.2.0"),
    "node-repeat": (870, "0.2.0"),
}
TEXTS = {name: (HANDBOOK / f"{name}.md").read_text(encoding="utf-8") for name in PAGES}
EXAMPLES = {name: examples(HANDBOOK / f"{name}.md") for name in PAGES}


# ── helpers ──────────────────────────────────────────────────────────


def conditions_tree(text: str) -> dict[str, Any]:
    """The tree of a ``conditions`` block of a page: ``all of`` / ``any of`` and one ``type | left | operator | right`` per line."""
    first, *rest = [line for line in text.strip().splitlines() if line.strip()]
    mode = {"all of": "all", "any of": "any"}[first.strip()]
    items = []
    for line in rest:
        kind, left, operator, right = line.split(" | ")
        items.append(
            {
                "type": "condition",
                "value_type": kind,
                "operator": operator,
                "left": left,
                "right": right,
            }
        )
    return {"type": "group", "mode": mode, "items": items}


#: ``name -> (kind, fixed settings, columns of the node such as seconds)``.
Spec = dict[str, tuple[str, dict[str, Any], dict[str, Any]]]


def build(client: TestClient, page: str, name: str, spec: Spec) -> dict[str, Any]:
    """The action definition the example draws, with the texts of the page as the settings of its nodes."""
    example = EXAMPLES[page][name]
    action = post(client, "/api/actions", name=name)
    nodes = {
        "Trigger": kind_of(client, action, "trigger"),
        "Output": kind_of(client, action, "output"),
    }
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    lines = wiring(example.code)
    used = {n for edge in lines for n in (edge[0], edge[2])} - set(nodes)
    assert used == set(spec), (
        f"{name}: the page connects {sorted(used)}, the test builds {sorted(spec)}"
    )
    written = example.settings()
    for item, (kind, fixed, columns) in spec.items():
        config = dict(fixed)
        for key, text in written.items():
            if key.startswith(f"{item}."):
                setting = key.partition(".")[2]
                config[setting] = (
                    conditions_tree(text)
                    if setting == "conditions"
                    else rules_list(text)
                    if setting == "rules"
                    else text.rstrip("\n")
                )
        nodes[item] = node(client, action, kind, name=item, config=config, **columns)
    for source, source_port, target, target_port in lines:
        connect(client, action, nodes[source], source_port, nodes[target], target_port)
    return action


def run(
    client: TestClient, action: dict[str, Any], title: str = "Item", status: str = "done"
) -> dict[str, Any]:
    pipeline = build_pipeline(client, stages=1)
    link(client, pipeline, pipeline["stages"][0][1], action)
    task = make_task(client, title)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    return wait_for_run(client, task, status, timeout=30)


def step(run_: dict[str, Any], name: str) -> dict[str, Any]:
    found: dict[str, Any] = [s for s in run_["node_results"] if s["node_name"] == name][-1]
    return found


def check(page: str, name: str, run_: dict[str, Any], card: str | None = None) -> int:
    """Compare the ``expected`` blocks of the example (those of this card) with the steps of the run; returns how many were checked."""
    seen = 0
    for kind, block in EXAMPLES[page][name].observed:
        if "card" in block.attrs and block.attrs["card"] != card:
            continue
        got = step(run_, block.attrs["step"])
        field = {"expected": "output", "expected-error": "reason"}[kind]
        assert (got[field] or "").rstrip() == block.text.rstrip(), (page, name, block.line)
        seen += 1
    return seen


def table(text: str, heading: str) -> list[list[str]]:
    """The rows (cells, backticks removed) of the first table after the line ``heading`` of a page."""
    lines = text.split("\n")
    start = next(i for i, line in enumerate(lines) if line.strip() == heading)
    rows: list[list[str]] = []
    for line in lines[start + 1 :]:
        if line.startswith("|"):
            cells = [c.strip().strip("`") for c in line.strip().strip("|").split("|")]
            rows.append(cells)
        elif rows:
            break
    return rows[1:]  # the rule under the header


# ── the pages ────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", sorted(PAGES))
def test_the_front_matter_follows_the_contract_of_the_handbook(name: str) -> None:
    meta = check_page(HANDBOOK / f"{name}.md")
    assert (meta["order"], meta["since"]) == PAGES[name]


def test_the_node_pages_name_their_kind_in_the_reference_block() -> None:
    kinds = {
        "node-script": "script",
        "node-code": "code",
        "node-if": "if",
        "node-switch": "switch",
        "node-timer": "timer",
        "node-for-each": "for_each",
        "node-repeat": "repeat",
    }
    for page, kind in kinds.items():
        assert f"<!-- node-reference: {kind} -->" in TEXTS[page]
        assert 810 <= PAGES[page][0] <= 899


def test_the_chapter_page_lists_the_menu_groups_and_their_kinds() -> None:
    rows = {
        cells[0]: cells[1]
        for cells in table(TEXTS["execution-nodes"], "| Group | Kinds | Described in |")
    }
    by_group: dict[str, set[str]] = {}
    for entry in NODE_TYPES.values():
        described = entry.describe()
        if described["addable"]:
            by_group.setdefault(described["menu"]["group"], set()).add(described["label"])
    for group in ("Core", "Flow", "Data", "Apps and data", "AI"):
        assert set(rows[group].split(", ")) == by_group[group], group
    assert set(by_group) == {
        "Core",
        "Flow",
        "Data",
        "Apps and data",
        "AI",
        "Agent tools",
        "Agent MCP",
        "Structure",
    }
    assert {"Stage", "Pipeline"} == by_group["Structure"]


def test_the_captions_of_the_chapter_are_the_ones_of_the_manifests() -> None:
    def caption(kind: str) -> Any:
        return NODE_TYPES[kind].describe()["ui"]["caption"]

    assert caption("timer")["template"] == "{@seconds} s" and "`30 s`" in TEXTS["execution-nodes"]
    assert caption("script")["template"].startswith("Python · ")
    assert caption("code")["template"].startswith("{language|default:sh} · ")
    assert caption("if")["fn"] == "if_summary" and caption("switch")["fn"] == "switch_summary"
    assert caption("for_each")["template"] == "each of {list|short|default:no list yet}"
    assert caption("repeat")["template"] == "up to {max_rounds|default:5} rounds"
    assert "`5 s`" in TEXTS["node-timer"]
    functions = (APP / "static" / "js" / "editor" / "view-functions.js").read_text(encoding="utf-8")
    assert "`${text} (+${more})`" in functions or "(+${more})" in functions
    assert '${rules === 1 ? "rule" : "rules"}' in functions
    assert "`${card.title} contains urgent (+1)`" in TEXTS["node-if"]
    assert "`3 rules · Else`" in TEXTS["node-switch"]


def test_the_port_names_the_pages_use_are_those_of_the_manifests() -> None:
    def outputs(kind: str) -> list[str]:
        return [p["name"] for p in NODE_TYPES[kind].describe()["outputs"]]

    assert outputs("if")[:2] == ["pass", "not_pass"]
    assert outputs("switch") == [
        *(f"case_{n}" for n in range(1, switch_rules.MAX_RULES + 1)),
        "else",
        "fail",
    ]
    assert outputs("timer") == ["out"]
    assert outputs("for_each")[:2] == ["each", "done"]
    assert outputs("repeat")[:2] == ["round", "limit"]
    assert switch_rules.MAX_RULES == 20


# ── failures and their kinds ─────────────────────────────────────────


def test_the_page_lists_exactly_the_failure_kinds_of_the_code() -> None:
    rows = table(TEXTS["execution-nodes-failures"], "| Keyword | Label in the history | Meaning |")
    assert [row[0] for row in rows] == list(ERROR_KINDS)
    for keyword, label, meaning in rows:
        assert label == EN[f"error_kinds.{keyword}"], keyword
        assert meaning.strip(), keyword


def test_the_kind_of_a_failure_can_be_read_in_a_condition(client: TestClient) -> None:
    spec: Spec = {
        "Fill": ("set", {"on_failure": "continue"}, {}),
        "Check": ("if", {}, {}),
        "Note": ("set", {}, {}),
    }
    page = "execution-nodes-failures"
    action = build(client, page, "kind-branch", spec)
    finished = run(client, action)
    assert check(page, "kind-branch", finished) == 1
    assert step(finished, "Fill")["error_kind"] == "invalid_input"
    assert step(finished, "Check")["output"] == "pass"


# ── conditions in detail ─────────────────────────────────────────────

CONDITIONS = "execution-nodes-conditions"
_HEADINGS = {
    "String": "string",
    "Number": "number",
    "Boolean": "boolean",
    "Date & Time": "datetime",
    "Array": "array",
    "Object": "object",
}


def test_the_operators_of_every_type_are_the_ones_of_the_code() -> None:
    text = TEXTS[CONDITIONS]
    for heading, kind in _HEADINGS.items():
        section = text.split(f"### {heading}\n", 1)[1].split("\n##", 1)[0]
        line = next(
            line
            for line in section.splitlines()
            if line.startswith("Operators:") or "Operators: " in line
        )
        listed = re.findall(r"`([^`]+)`", line.split("Operators:", 1)[1].split(".", 1)[0])
        wanted = [o.name for o in conditions.operators_by_type()[kind]]
        assert listed == wanted, heading


def test_the_types_and_labels_of_the_editor_are_the_ones_of_the_page() -> None:
    assert set(_HEADINGS.values()) == set(conditions.VALUE_TYPES)
    assert [EN[f"editor.conditions.type.{t}"] for t in conditions.VALUE_TYPES] == list(_HEADINGS)
    assert EN["components.rule_builder.all_of"] == "All of these (AND)"
    assert EN["components.rule_builder.any_of"] == "Any of these (OR)"
    text = TEXTS[CONDITIONS]
    assert "All of these (AND)" in text and "Any of these (OR)" in text
    assert OLD_FORMAT in text


def _evaluate(kind: str, left: str, operator: str, right: str) -> bool:
    return conditions.evaluate_condition(conditions.Condition(kind, operator, left, right))


def test_every_example_condition_of_the_page_gives_its_result() -> None:
    rows = table(TEXTS[CONDITIONS], "| Type | Left | Operator | Right | Result |")
    assert len(rows) == 10
    for kind, left, operator, right, result in rows:
        assert _evaluate(kind, left, operator, right) is (result == "true"), (kind, left, operator)


def test_every_error_of_the_page_is_the_message_the_code_gives() -> None:
    rows = table(TEXTS[CONDITIONS], "| Type | Left | Operator | Right | Message |")
    assert len(rows) == 9
    for kind, left, operator, right, message in rows:
        with pytest.raises(conditions.ValueConversionError) as error:
            _evaluate(kind, left, operator, right)
        assert str(error.value) == message, (kind, left)


def test_the_limits_of_the_page_are_the_ones_of_the_code() -> None:
    text = TEXTS[CONDITIONS]
    assert (conditions.MAX_DEPTH, conditions.MAX_CONDITIONS, conditions.MAX_VALUE_LENGTH) == (
        10,
        200,
        500,
    )
    assert (conditions.MAX_JSON_LENGTH, conditions.MAX_JSON_DEPTH) == (1_000_000, 20)
    for number in ("10 levels", "| 200 |", "| 500 |", "1,000,000 characters", "20 levels"):
        assert number in text
    assert "from the fourth" in text
    assert (APP / "static" / "js" / "editor" / "conditions-schema.js").read_text().count(
        "CONFIRM_DEPTH = 4"
    ) == 1
    with pytest.raises(conditions.ConditionTreeError) as error:
        conditions.parse_tree(
            {
                "type": "group",
                "mode": "all",
                "items": [
                    {
                        "type": "condition",
                        "value_type": "string",
                        "operator": "equals",
                        "left": "a",
                        "right": "b",
                    }
                ]
                * 201,
            }
        )
    assert "more than 200 conditions" in str(error.value)
    assert "more than 200 conditions" in text


def test_a_node_with_the_old_rows_fails_with_the_message_of_the_page(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Old")
    item = node(
        client,
        action,
        "if",
        name="Old if",
        config={"conditions": conditions_tree("all of\nstring | a | equals | a")},
    )
    assert item["config"]["conditions"]["mode"] == "all"
    from openartifact.engine.branching import evaluate_if

    result = evaluate_if({"left_1": "x", "operator_1": "equals", "right_1": "x"}, RunView())
    assert result.reason == OLD_FORMAT and result.error_kind == "invalid_input"


# ── If ───────────────────────────────────────────────────────────────


def test_the_if_example_goes_each_way_by_the_title(client: TestClient) -> None:
    spec: Spec = {
        "Check": ("if", {"case_sensitive": False}, {}),
        "Urgent": ("set", {}, {}),
        "Normal": ("set", {}, {}),
    }
    page = "node-if"
    action = build(client, page, "if-route", spec)
    total = 0
    for title in ("Urgent: fix the login", "Write the notes"):
        total += check(page, "if-route", run(client, action, title), title)
    assert total == 4
    assert "Case sensitive is switched off for this node" in TEXTS[page]


def _if_run(
    client: TestClient, tree: dict[str, Any], *, status: str, wire: str = "pass"
) -> dict[str, Any]:
    action = post(client, "/api/actions", name="If probe")
    nodes = {
        "Trigger": kind_of(client, action, "trigger"),
        "Output": kind_of(client, action, "output"),
        "Check": node(client, action, "if", name="Check", config={"conditions": tree}),
    }
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    connect(client, action, nodes["Trigger"], "out", nodes["Check"], "in")
    if wire:
        connect(client, action, nodes["Check"], wire, nodes["Output"], "pass")
    return run(client, action, "Probe", status)


def test_the_messages_of_the_if_page_are_the_ones_the_step_shows(client: TestClient) -> None:
    text = TEXTS["node-if"]
    number = conditions_tree("all of\nnumber | abc | = | 1")
    finished = _if_run(client, number, status="failed")
    reason = step(finished, "Check")["reason"]
    assert reason == "Condition items[0]: left value 'abc' is not a number"
    assert f"`{reason}`" in text
    assert step(finished, "Check")["error_kind"] == "invalid_input"

    empty = conditions_tree("all of\nnumber | ${card.body} | = | 1")
    reason = step(_if_run(client, empty, status="failed"), "Check")["reason"]
    assert reason == "Condition items[0]: left value is empty (an empty value is not a number)"
    assert f"`{reason}`" in text

    unset = conditions_tree("all of\nnumber | ${var.level} | = | 1")
    reason = step(_if_run(client, unset, status="failed"), "Check")["reason"]
    assert reason == "Condition items[0]: ${var.level}: variable 'level' is not set"
    assert f"`{reason}`" in text

    dead = _if_run(client, conditions_tree("all of\nstring | a | equals | b"), status="failed")
    assert dead["note"] == '"If probe" failed: not_pass'
    assert '`"Name" failed: not_pass`' in text
    assert step(dead, "Check")["output"] == "not_pass"
    assert step(dead, "Check")["data"]["condition"] is False


def test_the_if_node_has_no_retry_and_two_failure_choices() -> None:
    settings = {s["key"]: s for s in NODE_TYPES["if"].describe()["settings"]}
    assert "retry" not in settings
    assert settings["on_failure"]["options"] == ["fail", "error_output"]
    assert settings["case_sensitive"]["default"] is True


# ── Switch ───────────────────────────────────────────────────────────


def test_the_switch_example_goes_each_way_by_the_title(client: TestClient) -> None:
    spec: Spec = {
        "Pick": ("switch", {}, {}),
        "First": ("set", {}, {}),
        "Second": ("set", {}, {}),
        "Third": ("set", {}, {}),
        "Other": ("set", {}, {}),
    }
    page = "node-switch"
    action = build(client, page, "switch-route", spec)
    total = sum(
        check(page, "switch-route", run(client, action, t), t)
        for t in ("high", "immediate", "lowest", "Medium")
    )
    assert total == 8
    rules = {n["name"]: n for n in client.get(graph_url(action)).json()["nodes"]}["Pick"]["config"][
        "rules"
    ]
    assert [(r["id"], r["name"]) for r in rules] == [
        ("r1", "High"),
        ("r2", "Medium"),
        ("r3", "Low"),
    ]


def _rules(*texts: str, **more: Any) -> dict[str, Any]:
    """The config of a Switch of this test: a rule for each ``name = value`` of the title (the rule holds when the title equals the value)."""
    rules = []
    for text in texts:
        name, _, value = text.partition(" = ")
        rules.append(
            {
                "name": name,
                "conditions": conditions_tree(
                    f"all of\nstring | ${{card.title}} | equals | {value}"
                ),
            }
        )
    return {"rules": rules, **more}


def _switch_run(
    client: TestClient, config: dict[str, Any], title: str = "Probe", status: str = "done"
) -> dict[str, Any]:
    action = post(client, "/api/actions", name="Switch probe")
    nodes = {
        "Trigger": kind_of(client, action, "trigger"),
        "Output": kind_of(client, action, "output"),
        "Pick": node(client, action, "switch", name="Pick", config=config),
    }
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    connect(client, action, nodes["Trigger"], "out", nodes["Pick"], "in")
    for port in ("case_1", "case_2", "else", "fail"):
        if port == "else" and config.get("fallback") != "else":
            continue
        if port == "case_2" and len(config.get("rules", [])) < 2:
            continue
        if port == "fail" and config.get("on_failure") != "error_output":
            continue
        connect(client, action, nodes["Pick"], port, nodes["Output"], "pass")
    return run(client, action, title, status)


def test_the_rules_of_the_switch_page_hold(client: TestClient) -> None:
    text = TEXTS["node-switch"]
    # the first rule that holds wins, also when a later one holds too; the rules after it are not evaluated
    first = step(
        _switch_run(client, _rules("A = Probe", "B = Probe", fallback="else"), title="Probe"),
        "Pick",
    )
    assert first["output"] == "case_1" and first["data"]["matched"] == "case_1"
    assert [c["case"] for c in first["data"]["cases"]] == ["case_1"]
    # an unreadable reference in a rule after the first that holds is no error
    skipped = _rules("A = Probe")
    skipped["rules"].append(
        {
            "name": "Never",
            "conditions": conditions_tree("all of\nstring | ${var.nope} | equals | x"),
        }
    )
    assert step(_switch_run(client, skipped), "Pick")["output"] == "case_1"
    # case matters unless it is switched off, and it applies to the rules
    assert (
        step(_switch_run(client, _rules("A = probe", fallback="else")), "Pick")["output"] == "else"
    )
    off = _rules("A = probe", fallback="else", case_sensitive=False)
    assert step(_switch_run(client, off), "Pick")["output"] == "case_1"
    # no rule holds: the fallback decides
    nothing = step(_switch_run(client, _rules("A = x", "B = y", fallback="else"), "Probe"), "Pick")
    assert (nothing["outcome"], nothing["output"], nothing["data"]["matched"]) == (
        "pass",
        "else",
        None,
    )
    assert nothing["data"]["fallback"] == "else"
    taken = step(
        _switch_run(client, _rules("A = x", "B = y", fallback="rule", fallback_rule="r2")),
        "Pick",
    )
    assert (taken["output"], taken["data"]["fallback"]) == ("case_2", "rule")
    # None is the default: nothing leaves, the step passes with the note, the action ends here
    ended = step(_switch_run(client, _rules("A = x")), "Pick")
    assert (ended["outcome"], ended["port"], ended["output"]) == ("pass", "none", "none")
    assert ended["reason"] == "No rule held and the fallback is None: the action ends here"
    assert ended["data"]["fallback"] == "none"
    assert "`No rule held and the fallback is None: the action ends here`" in text
    # an output that was taken but has no connection is a dead end, as for every node
    action = post(client, "/api/actions", name="Dead end")
    stub = node(client, action, "switch", name="Pick", config=_rules("A = Probe"))
    connect(client, action, kind_of(client, action, "trigger"), "out", stub, "in")
    dead = run(client, action, "Probe", status="failed")
    assert dead["note"] == '"Dead end" failed: case_1'
    assert '`"Name" failed: else`' in text
    # a condition that cannot be decided is an error of the node that names the rule
    broken = {
        "rules": [
            {"name": "", "conditions": conditions_tree("all of\nnumber | x | > | 1")},
        ]
    }
    got = step(_switch_run(client, broken, status="failed"), "Pick")
    assert (got["outcome"], got["port"], got["error_kind"]) == ("fail", "fail", "invalid_input")
    assert got["reason"].startswith("Rule 1: Condition items[0]")
    assert "`Rule 1: Condition items[0]: ...`" in text
    assert "Rule 2 (Medium): Condition items[0]" in text
    # the old format is refused, not converted (its run is pinned in tests/test_switch_rules.py)
    assert f"`{switch_rules.OLD_FORMAT}`" in text
    # the editor's refusal of an output the node does not have
    action = post(client, "/api/actions", name="Unused output")
    unused = node(client, action, "switch", name="Pick", config=_rules("A = x"))
    answer = client.post(
        f"{graph_url(action)}/edges",
        json={
            "source_id": unused["id"],
            "source_port": "case_3",
            "target_id": kind_of(client, action, "output")["id"],
            "target_port": "pass",
        },
    )
    assert (
        answer.status_code == 422
        and answer.json()["detail"] == "Case 3 is unused: add a rule first"
    )
    assert "`Case 3 is unused: add a rule first`" in text
    # the limits and the settings of the page are those of the manifest
    settings = {s["key"]: s for s in NODE_TYPES["switch"].describe()["settings"]}
    assert settings["rules"]["max_rules"] == switch_rules.MAX_RULES == 20
    assert settings["rules"]["max_name_length"] == switch_rules.MAX_NAME_LENGTH == 80
    assert "20 rules, 80 characters" in text
    assert settings["fallback"]["options"] == ["none", "else", "rule"]
    assert settings["fallback"]["default"] == "none"
    assert settings["on_failure"]["options"] == ["fail", "error_output"]
    assert "retry" not in settings


# ── Timer ────────────────────────────────────────────────────────────


def test_the_timer_example_waits_and_goes_on(client: TestClient) -> None:
    spec: Spec = {
        "First": ("set", {}, {}),
        "Wait": ("timer", {}, {"seconds": 1}),
        "Second": ("set", {}, {}),
    }
    page = "node-timer"
    action = build(client, page, "timer-wait", spec)
    started = time.monotonic()
    finished = run(client, action)
    assert time.monotonic() - started >= 1.0
    assert check(page, "timer-wait", finished) == 1
    assert (
        step(finished, "Wait")["duration_ms"] >= 1000
        if "duration_ms" in step(finished, "Wait")
        else True
    )


def test_the_limits_of_the_timer_page_are_the_ones_of_the_application(client: TestClient) -> None:
    text = TEXTS["node-timer"]
    assert (TIMER_MIN_SECONDS, TIMER_MAX_SECONDS) == (1, 86400)
    assert "1 to 86400" in text
    settings = NODE_TYPES["timer"].describe()["settings"]
    assert [(s["key"], s["default"], s["minimum"], s["maximum"]) for s in settings] == [
        ("seconds", 5, 1, 86400)
    ]
    action = post(client, "/api/actions", name="Timer limits")
    for seconds in (0, 86401):
        answer = client.post(
            f"{graph_url(action)}/nodes", json={"kind": "timer", "name": "T", "seconds": seconds}
        )
        assert answer.status_code == 422, seconds
    assert client.post(
        f"{graph_url(action)}/nodes", json={"kind": "timer", "name": "T", "seconds": 86400}
    ).status_code in (200, 201)
    for key in ("on_failure", "retry"):
        assert key not in [s["key"] for s in settings]


@pytest.mark.asyncio
async def test_a_dry_run_does_not_wait() -> None:
    seen = await executors._timer({"seconds": 5}, executors.Limits(), RunView(dry_run=True))
    assert seen.reason == "Dry run: would have waited 5 s"
    assert seen.data is not None and seen.data["skipped_seconds"] == 5
    assert "`Dry run: would have waited 5 s`" in TEXTS["node-timer"]
    assert "Interrupted by restart" in TEXTS["node-timer"]
    from openartifact.engine.runner import INTERRUPTED_NOTE

    assert INTERRUPTED_NOTE == "Interrupted by restart"
    assert "Time limit per execution" in TEXTS["node-timer"]
    assert EN["run_limits.time_limit_per_execution"] == "Time limit per execution"


# ── Code ─────────────────────────────────────────────────────────────


def test_the_code_example_gives_the_output_and_the_data_of_the_page() -> None:
    check_example(EXAMPLES["node-script"]["words"])


def _script_chain(client: TestClient, tmp_path: Path) -> dict[str, Any]:
    action = post(client, "/api/actions", name="Script gate")
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    item = node(client, action, "script", name="Code", config={"code": "result = {'output': 'ok'}"})
    connect(client, action, trigger, "out", item, "in")
    connect(client, action, item, "pass", output, "pass")
    return action


def test_the_code_node_says_why_it_may_not_run(client: TestClient, tmp_path: Path) -> None:
    text = TEXTS["node-script"]
    action = _script_chain(client, tmp_path)
    engine = client.app.state.engine  # type: ignore[attr-defined]
    # the test instance runs without the runner
    reason = step(run(client, action, status="failed"), "Code")
    assert (reason["reason"], reason["error_kind"]) == (SCRIPT_REQUIRES_RUNNER, "unavailable")
    # the runner is there and the instance is open without a token
    use_runtime(client, HostRuntime(tmp_path))
    engine._limits = replace(engine._limits, code_blocked_in_open_mode=True)
    reason = step(run(client, action, status="failed"), "Code")
    assert (reason["reason"], reason["error_kind"]) == (
        OPEN_MODE_SCRIPT_REASON,
        "permission_denied",
    )
    # the switch of the instance is off
    engine._limits = replace(
        engine._limits, code_blocked_in_open_mode=False, code_scripts_enabled=False
    )
    reason = step(run(client, action, status="failed"), "Code")
    assert (reason["reason"], reason["error_kind"]) == (
        SCRIPTS_DISABLED_REASON,
        "permission_denied",
    )
    # and when everything holds it runs
    engine._limits = replace(engine._limits, code_scripts_enabled=True)
    assert step(run(client, action), "Code")["output"] == "ok"
    for message in (SCRIPT_REQUIRES_RUNNER, OPEN_MODE_SCRIPT_REASON, SCRIPTS_DISABLED_REASON):
        assert message in text


def test_the_input_files_limits_of_the_code_page_are_the_manifests() -> None:
    settings = {s["key"]: s for s in NODE_TYPES["script"].describe()["settings"]}
    assert "Up to 50 files and 2 MiB" in settings["input_files"]["help"]
    assert "up to 50 files and 2 MiB" in TEXTS["node-script"]
    assert (
        settings["code"]["max_length"],
        settings["timeout_seconds"]["maximum"],
        settings["timeout_seconds"]["default"],
    ) == (100000, 600, 30)
    assert "100000 characters" in TEXTS["node-script"]


# ── Execute Command ──────────────────────────────────────────────────


def test_the_execute_command_example_gives_its_output_and_variable(client: TestClient) -> None:
    spec: Spec = {"Run": ("code", {"language": "sh"}, {}), "Note": ("set", {}, {})}
    page = "node-code"
    action = build(client, page, "cmd-run", spec)
    assert check(page, "cmd-run", run(client, action)) == 2


def _command(client: TestClient, config: dict[str, Any]) -> dict[str, Any]:
    action = post(client, "/api/actions", name="Command")
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    item = node(client, action, "code", name="Run", config={"language": "sh", **config})
    connect(client, action, trigger, "out", item, "in")
    connect(client, action, item, "pass", output, "pass")
    finished = run(client, action, status="failed")
    return step(finished, "Run")


def test_the_mistakes_of_the_execute_command_page_show_their_messages(client: TestClient) -> None:
    text = TEXTS["node-code"]
    cases = (
        ({"code": "exit 3"}, "Exit code 3", "script_failed"),
        ({"code": 'echo \'{"ok": false, "reason": "nope"}\''}, "nope", "script_failed"),
        ({"code": "sleep 5", "timeout_seconds": 1}, "Timeout after 1 s", "timeout"),
        ({"code": ""}, "The code is empty", "invalid_input"),
        (
            {"code": "echo $API_KEY", "secrets": "API_KEY"},
            "Secret API_KEY does not exist",
            "credentials_missing",
        ),
        (
            {"code": "echo hi", "network": True},
            "This node asks for network access, which the instance does not allow (OPENARTIFACT_CODE_NETWORK_ALLOWED)",
            "permission_denied",
        ),
    )
    for config, reason, kind in cases:
        got = _command(client, config)
        assert (got["reason"], got["error_kind"]) == (reason, kind), config
        assert reason in text


def test_execute_command_says_when_it_is_not_allowed(client: TestClient, tmp_path: Path) -> None:
    text = TEXTS["node-code"]
    engine = client.app.state.engine  # type: ignore[attr-defined]
    original = engine._limits
    engine._limits = replace(original, code_nodes_enabled=False)
    got = _command(client, {"code": "echo hi"})
    assert (got["reason"], got["error_kind"]) == (CODE_DISABLED_REASON, "permission_denied")
    engine._limits = replace(original, code_blocked_in_open_mode=True)
    got = _command(client, {"code": "echo hi"})
    assert (got["reason"], got["error_kind"]) == (OPEN_MODE_CODE_REASON, "permission_denied")
    engine._limits = replace(original, runtime=SandboxRuntime(tmp_path / "no-runner.sock"))
    got = _command(client, {"code": "echo hi"})
    assert got["error_kind"] == "unavailable"
    assert (
        got["reason"]
        == "The sandbox runner is not reachable: Execute Command and the Code node need it (see the security guide)"
    )
    engine._limits = original
    for message in (CODE_DISABLED_REASON, OPEN_MODE_CODE_REASON, got["reason"]):
        assert f"`{message}`" in text
    for variable in (
        "OPENARTIFACT_CODE_NODES_ENABLED",
        "OPENARTIFACT_CODE_NODES_WITHOUT_TOKEN",
        "OPENARTIFACT_CODE_NETWORK_ALLOWED",
        "OPENARTIFACT_API_TOKEN",
    ):
        assert variable in text


def test_the_defaults_of_the_settings_that_decide_are_the_ones_of_the_page() -> None:
    from openartifact.config import Settings

    fields = Settings.model_fields
    assert fields["code_nodes_enabled"].default is False
    assert fields["code_nodes_without_token"].default is False
    assert fields["code_scripts_enabled"].default is True
    assert fields["code_runtime"].default == "sandbox"
    assert fields["code_network_allowed"].default is False
    assert "The default is off" in TEXTS["node-code"] and "on by default" in TEXTS["node-script"]
    settings = {s["key"]: s for s in NODE_TYPES["code"].describe()["settings"]}
    assert (
        settings["timeout_seconds"]["minimum"],
        settings["timeout_seconds"]["maximum"],
        settings["timeout_seconds"]["default"],
    ) == (1, 600, 30)
    assert settings["language"]["options"] == ["sh", "python"]
    assert "1 to 600" in TEXTS["node-code"] and "[output truncated]" in TEXTS["node-code"]
    assert EN["editor.add_menu.switched_off"] == "Switched off"
    assert "**Switched off**" in TEXTS["node-code"]


# ── For Each and Repeat ──────────────────────────────────────────────


def test_the_for_each_example_collects_its_entries(client: TestClient) -> None:
    spec: Spec = {
        "Each": ("for_each", {"fence": "none"}, {}),
        "Mark": ("set", {}, {}),
    }
    page = "node-for-each"
    action = build(client, page, "each-number", spec)
    finished = run(client, action)
    assert check(page, "each-number", finished) == 1
    data = step(finished, "Each")["data"]
    assert (data["count"], data["collected"], data["skipped"], data["failed"]) == (3, 3, 0, [])
    assert "`Interrupted by restart`" in TEXTS[page]


def test_the_repeat_example_ends_by_its_condition(client: TestClient) -> None:
    spec: Spec = {
        "Again": ("repeat", {}, {}),
        "Work": ("set", {}, {}),
        "Enough": ("if", {}, {}),
    }
    page = "node-repeat"
    action = build(client, page, "repeat-two", spec)
    assert check(page, "repeat-two", run(client, action)) == 2


def test_the_limits_of_the_loop_pages_are_the_ones_of_the_manifests() -> None:
    each = {s["key"]: s for s in NODE_TYPES["for_each"].describe()["settings"]}
    repeat = {s["key"]: s for s in NODE_TYPES["repeat"].describe()["settings"]}
    assert (each["max_minutes"]["default"], each["max_minutes"]["maximum"]) == (60, 1440)
    assert (
        each["item_limit"]["default"],
        each["size_limit"]["default"],
        each["size_limit"]["maximum"],
    ) == (983040, 983040, 983040)
    assert (
        repeat["max_rounds"]["default"],
        repeat["max_rounds"]["minimum"],
        repeat["max_rounds"]["maximum"],
    ) == (5, 1, 100)
    assert repeat["max_minutes"]["default"] == 60
    assert (repeat["patience"]["default"], repeat["patience"]["maximum"]) == (2, 10)
    each_text, repeat_text = TEXTS["node-for-each"], TEXTS["node-repeat"]
    for needle in (
        "up to 1440 minutes",
        "960 KiB each, by default and at most",
        "`Cut it`",
        "960 KiB as JSON",
        "200 by default",
    ):
        assert needle in each_text, needle
    for needle in ("1 to 100, default 5", "60 minutes", "`no_progress`", "`time`"):
        assert needle in repeat_text, needle
    labels = {each["on_overflow"]["options"][1]: each["on_overflow"]["option_labels"]["cut"]}
    assert labels == {"cut": "Cut it"}
    assert (node_types.NODE_TYPES["repeat"].describe()["ui"]["caption"]["template"]).startswith(
        "up to"
    )
    assert HandbookError is not None


def test_the_postgres_node_reports_a_refused_login_as_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The failures page says that the Postgres node reports a refused user or password as ``unavailable``, unlike the table's general
    description of ``permission_denied``: a failed connection, whatever its cause, has that kind."""
    import asyncio

    import psycopg

    from openartifact.engine import postgres_runner

    async def refuse(*args: Any, **kwargs: Any) -> Any:
        raise psycopg.OperationalError('FATAL:  password authentication failed for user "oa"')

    monkeypatch.setattr(psycopg.AsyncConnection, "connect", refuse)
    target = postgres_runner.parse_connection("postgresql://oa:wrong@db.example.org:5432/shop")
    with pytest.raises(postgres_runner.PostgresError) as caught:
        asyncio.run(postgres_runner._connect(target, ["192.0.2.10"], 5.0))
    assert (
        str(caught.value)
        == "Could not connect to the database: the user or the password was refused"
    )
    assert caught.value.kind == "unavailable"
    page = (HANDBOOK / "execution-nodes-failures.md").read_text(encoding="utf-8")
    assert (
        "The **Postgres** node reports every failed connection as `unavailable`, a refused user or password too"
        in page
    )
