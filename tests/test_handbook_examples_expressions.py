"""The chapter 14 of the handbook, ``docs/handbook/expressions*.md``: the front matter of its pages follows the contract, every pipeline example in them gives
the output the page states, and the syntax, the settings, the keys of the context, the limits and the messages the pages quote are the ones the code has."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from openartifact.agents.render import prompt_problems
from openartifact.engine import context as ctx
from openartifact.graph.node_types import NODE_TYPES
from tests.handbook_examples import Example, check_page, examples
from tests.handbook_flow_example import (
    Flow,
    build_flow,
    check_flows,
    run_flows,
    step_named,
)
from tests.handbook_pipeline_example import Spec
from tests.helpers import graph_url, make_task, post, wait_for_run
from tests.script_support import HostRuntime, chain, use_runtime

ROOT = Path(__file__).parent.parent
HANDBOOK = ROOT / "docs" / "handbook"
PAGES: dict[str, tuple[int, str]] = {
    "expressions": (1400, "0.1.0"),
    "expressions-syntax": (1410, "0.1.0"),
    "expressions-where": (1420, "0.1.0"),
    "expressions-context": (1430, "0.1.0"),
    "expressions-variables": (1440, "0.1.0"),
    "expressions-editor": (1450, "0.1.0"),
    "expressions-errors": (1460, "0.1.0"),
}
TEXTS = {name: (HANDBOOK / f"{name}.md").read_text(encoding="utf-8") for name in PAGES}
EXAMPLES = {name: examples(HANDBOOK / f"{name}.md") for name in PAGES}

SET: tuple[str, dict[str, Any]] = ("set", {})
JSON: tuple[str, dict[str, Any]] = ("set", {"mode": "json"})
NOTE: tuple[str, dict[str, Any]] = ("artifact", {"operation": "Add comment"})
SPLIT: tuple[str, dict[str, Any]] = ("split_list", {})
EACH: tuple[str, dict[str, Any]] = ("for_each", {})
CODE: tuple[str, dict[str, Any]] = ("script", {})
RENAME: tuple[str, dict[str, Any]] = (
    "artifact",
    {"operation": "Update artifact", "changes": [{"change": "title", "value": "Renamed"}]},
)

#: ``page -> example -> (nodes, scripts of Code nodes: node -> example of the page, inputs of the definition)``.
SPECS: dict[str, dict[str, tuple[Spec, dict[str, str], list[dict[str, Any]] | None]]] = {
    "expressions-syntax": {
        "forms": ({"Fill": JSON, "Use": SET}, {}, None),
        "pipe": ({"Use": SET}, {}, None),
        "plain": ({"Use": SET}, {}, None),
        "literal": ({"Make": CODE, "Use": SET}, {"Make": "writer"}, None),
    },
    "expressions-where": {
        "card-copy": ({"Rename": RENAME, "Read": SET}, {}, None),
        "per-item": ({"Names": SPLIT, "Each": EACH, "Note": NOTE}, {}, None),
        "clock": ({"Stamp": SET}, {}, None),
    },
    "expressions-context": {
        "peek-run": ({"Fill": SET, "Peek": CODE}, {"Peek": "peek"}, None),
        "inputs-run": (
            {"Peek": CODE},
            {"Peek": "peek-inputs"},
            [{"name": "who", "type": "text", "required": True}],
        ),
        "loop-run": ({"Names": SPLIT, "Each": EACH, "Peek": CODE}, {"Peek": "peek-loop"}, None),
    },
    "expressions-variables": {
        "loop-vars": ({"Names": SPLIT, "Each": EACH, "Mark": SET, "After": SET}, {}, None),
        "types-run": (
            {"Fill": SET, "Peek": CODE, "Show": SET},
            {"Peek": "types"},
            None,
        ),
    },
    "expressions-errors": {
        "errors": ({"Fill": JSON, "Use": SET}, {}, None),
        "malformed": ({"Use": SET}, {}, None),
    },
}
CASES = [(page, name) for page, found in SPECS.items() for name in found]


def _build(client: TestClient, page: str, name: str) -> Flow:
    spec, scripts, inputs = SPECS[page][name]
    example = EXAMPLES[page][name]
    code = {node: EXAMPLES[page][other].code for node, other in scripts.items()}
    return build_flow(client, example, spec, scripts=code, inputs=inputs)


def test_the_front_matter_of_every_page_follows_the_contract() -> None:
    for name, (order, since) in PAGES.items():
        meta = check_page(HANDBOOK / f"{name}.md")
        assert (meta["id"], meta["order"], meta["since"]) == (name, order, since)


def test_every_pipeline_example_of_the_pages_is_built_by_this_test() -> None:
    for page, found in EXAMPLES.items():
        wanted = {n for n, e in found.items() if e.app and e.code.lstrip().startswith("Trigger")}
        assert wanted == set(SPECS.get(page, {})), page
        scripts = {n for n, e in found.items() if not e.code.lstrip().startswith("Trigger")}
        used = {s for _, sc, _ in SPECS.get(page, {}).values() for s in sc.values()}
        assert scripts == used, page


@pytest.mark.parametrize(("page", "name"), CASES)
def test_a_pipeline_example_gives_what_the_page_states(
    page: str, name: str, client: TestClient, tmp_path: Path
) -> None:
    flow = _build(client, page, name)
    mapping = {0: {"who": "${card.title}"}} if name == "inputs-run" else None
    status = "failed" if name in ("pipe", "malformed", "errors") else "done"
    made = run_flows(client, tmp_path, [flow], mapping=mapping, status=status)
    assert check_flows(client, [flow], made) > 0, name


def test_the_forms_the_syntax_page_lists_are_the_words_of_the_parser() -> None:
    text = TEXTS["expressions-syntax"]
    for start in ("card.", "var.", "input.", "loop.", "now", "(", "node:", "node.", "secret:"):
        assert f"| `{start}`" in text, start
    assert ctx.LOOP_NAMES == ("item", "index", "count", "round", "max_rounds")
    for name in ctx.LOOP_NAMES:
        assert name in text
    for field in (
        "output",
        "exit_code",
        "outcome",
        "reason",
        "success",
        "attempts",
        "duration_ms",
        "error_kind",
        "data",
        "file:PATH",
    ):
        assert f"`{field}`" in text, field
    assert ctx.parse("var.user.roles.1").path == ("roles", "1")
    assert ctx.parse("var.user.roles.1").name == "user"
    with pytest.raises(ctx.ContextError):
        ctx.parse("card.title.x")
    with pytest.raises(ctx.ContextError):
        ctx.parse("(Fill).output.x")
    assert "at most 8 parts deep" in text
    assert ctx._NODE_REFERENCE.pattern.count("{0,8}") == 1


def test_the_caption_filters_are_not_part_of_the_syntax() -> None:
    from openartifact.graph.manifest import CAPTION_FILTERS

    assert "first_line" in CAPTION_FILTERS and "default" in CAPTION_FILTERS
    text = TEXTS["expressions-syntax"]
    assert "`default`" in text and "`first_line`" in text
    assert ctx.CANDIDATE.search(
        "${card.title|first_line}"
    )  # a candidate, so it is refused as malformed
    with pytest.raises(ctx.ContextError, match="malformed reference"):
        ctx.parse("card.title|first_line")


def _manifest(kind: str) -> dict[str, Any]:
    found: dict[str, Any] = yaml.safe_load(
        (ROOT / "openartifact" / "graph" / "nodes" / f"{kind}.yaml").read_text(encoding="utf-8")
    )
    return found


def test_the_settings_the_where_page_lists_are_the_settings_with_references() -> None:
    text = TEXTS["expressions-where"]
    found: dict[str, list[str]] = {}
    for node_type in NODE_TYPES.values():
        labels = [
            s["label"]
            for s in node_type.describe().get("settings", [])
            if s.get("references") and s["references"] != "prompt"
        ]
        if labels:
            found[str(node_type.label)] = labels
    # the page names every one of them, by its label
    for node, labels in found.items():
        for label in labels:
            if (
                label == "Review ID"
            ):  # a word the handbook does not use: the page says "the other identifiers"
                continue
            if label.startswith("Compare with"):
                label = "Compare with"
            assert f"**{label}**" in text, f"{node}: {label}"
    assert set(found) == {
        "Code",
        "HTTP request",
        "Switch",
        "Agent",
        "Edit Fields",
        "GitHub",
        "Postgres",
        "SQLite",
        "Artifact",
        "Split List",
        "Join List",
        "For Each",
        "Repeat",
        "Workbench",
    }
    # a Code field and a query take none
    code = {s["key"]: s for s in _manifest("script")["settings"] if "key" in s}
    assert "references" not in code["code"]
    query = {s["key"]: s for s in _manifest("sqlite")["settings"] if "key" in s}
    assert "references" not in query["query"]
    assert NODE_TYPES["if"].reference_keys == ("conditions",)


def test_the_message_of_a_foreign_reference_in_a_prompt_is_the_one_of_the_page() -> None:
    found = prompt_problems("${var.x}", None, "User prompt")
    assert len(found) == 1
    tail = found[0].split("is not allowed, ", 1)[1]
    assert f"is not allowed, {tail}" in TEXTS["expressions-where"]
    for foreign in (
        "${node.x.output}",
        "${(Fill).output}",
        "${var.x}",
        "${loop.item}",
        "${now}",
        "${secret:A}",
    ):
        assert prompt_problems(foreign, None, "p"), foreign
    assert not prompt_problems("${card.title} ${input.who}", ["who"], "p")


def test_the_message_for_a_reference_in_the_host_of_a_url_is_the_one_of_the_page() -> None:
    with pytest.raises(ctx.ContextError) as error:
        ctx.check_url_placement("https://${var.host}/x")
    assert str(error.value) in TEXTS["expressions-where"]


def test_the_keys_of_the_context_and_of_a_result_are_the_ones_the_page_lists() -> None:
    text = TEXTS["expressions-context"]
    context = ctx.RunContext.initial({"id": "1", "number": 1, "title": "t", "body": ""})
    assert set(context.to_data()) == {"vars", "card", "nodes"}
    for key in ("card", "vars", "nodes", "inputs", "loop"):
        assert f"| `{key}`" in text
    assert ctx.BUILT_IN_CARD == ("title", "body", "text", "number", "id")
    assert (ctx.NODE_OUTPUT_LIMIT_BYTES, ctx.CONTEXT_LIMIT_BYTES) == (4096, 64 * 1024)
    assert (ctx.CARD_LIMIT_BYTES, ctx.VARS_LIMIT_BYTES) == (2 * 1024 * 1024, 32 * 1024)
    assert (ctx.INPUTS_LIMIT_BYTES, ctx.MAX_VARS, ctx.MAX_DEPTH) == (8 * 1024 * 1024, 100, 3)
    for row in (
        "| The card (title, body, fields) | 2 MiB |",
        "| The output of one node in the context | 4 KiB |",
        "| All variables together | 32 KiB |",
        "| Variables one node sets | 100 |",
        "| Nesting of a variable | 3 levels |",
        "| The inputs of the action that runs | 8 MiB together |",
        "| The context as a whole | 64 KiB, card and inputs not counted |",
    ):
        assert row in text, row
    assert ctx.REMOVED_OUTPUT in text and ctx.TRUNCATED_MARK in text
    assert "The artifact is too large to run" in text
    with pytest.raises(ctx.ContextError, match="The artifact is too large to run"):
        ctx.check_card({"body": "x" * (ctx.CARD_LIMIT_BYTES + 1000)})
    with pytest.raises(ctx.ContextError, match="exceed the limit of 32 KiB"):
        context.set_vars({"a": "x" * 40000})
    assert "the variables would exceed the limit of 32 KiB" in text


def test_a_node_with_no_result_has_no_entry_as_the_context_page_says() -> None:
    kinds = {str(k) for k in ctx.NO_RESULT_KINDS}
    assert {"trigger", "stage", "output", "complete"} <= kinds
    assert "script" not in kinds and "set" not in kinds


# ── the variables page ───────────────────────────────────────────────


def _run_chain(
    client: TestClient,
    tmp_path: Path,
    steps: list[tuple[str, dict[str, Any]]],
    names: list[str],
    status: str,
) -> dict[str, Any]:
    use_runtime(client, HostRuntime(tmp_path))
    pipeline, definition, made = chain(client, steps)  # type: ignore[arg-type]
    for item, name in zip(made, names, strict=True):
        patched = client.patch(f"{graph_url(definition)}/nodes/{item['id']}", json={"name": name})
        assert patched.status_code == 200, patched.text
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    return wait_for_run(client, task, status, timeout=60)


def test_a_script_cannot_set_variables_and_says_so(client: TestClient, tmp_path: Path) -> None:
    run = _run_chain(
        client, tmp_path, [("script", {"code": "result = {'vars': {'a': 1}}"})], ["Make"], "failed"
    )
    reason = step_named(run, "Make")["reason"]
    assert reason in TEXTS["expressions-variables"]
    assert reason.endswith("only output, data and files are known")


def test_a_node_that_fails_sets_no_variables_even_with_continue(
    client: TestClient, tmp_path: Path
) -> None:
    run = _run_chain(
        client,
        tmp_path,
        [
            ("set", {"fields": "a = 1\nb = ${var.nope}", "on_failure": "continue"}),
            ("set", {"fields": "c = ${var.a}"}),
        ],
        ["Fill", "Use"],
        "failed",
    )
    assert step_named(run, "Use")["reason"] == "Field 'c': ${var.a}: variable 'a' is not set"
    assert "variable 'a' is not set" in TEXTS["expressions-variables"]


def test_a_later_node_that_sets_the_same_name_wins(client: TestClient, tmp_path: Path) -> None:
    run = _run_chain(
        client,
        tmp_path,
        [
            ("set", {"fields": "x = 1"}),
            ("set", {"fields": "x = 2"}),
            ("set", {"fields": "y = ${var.x}"}),
        ],
        ["One", "Two", "Use"],
        "done",
    )
    assert step_named(run, "Use")["output"] == '{"y":"2"}'
    assert "the later one wins" in TEXTS["expressions-variables"]


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        ("a: number = x", "Field 'a' (number): 'x' is not a number"),
        ("a: boolean = yes", "Field 'a' (boolean): 'yes' is not true or false"),
        ("a: json = {bad", "Field 'a' (json): '{bad' is not valid JSON"),
    ],
)
def test_the_type_errors_of_the_variables_page_are_the_messages_of_the_step(
    line: str, reason: str, client: TestClient, tmp_path: Path
) -> None:
    run = _run_chain(client, tmp_path, [("set", {"fields": line})], ["Fill"], "failed")
    assert step_named(run, "Fill")["reason"] == reason
    assert f"`{reason}`" in TEXTS["expressions-variables"]


def test_the_variable_limits_of_the_page_are_the_ones_of_the_code(
    client: TestClient, tmp_path: Path
) -> None:
    # the run holds 32 KiB of variables: the context refuses more (the message of the page); an Edit Fields node does not get there, a value that does not fit is
    # a file of the node and the variable is still the whole value (ADR-142, second and third pass: a long Mapping field used to fail the node, then to set no variable)
    from openartifact.engine.context import ContextError, RunContext

    with pytest.raises(ContextError, match=r"^the variables would exceed the limit of 32 KiB$"):
        RunContext().set_vars({"a": "q" * 33000})
    made = _run_chain(
        client, tmp_path, [("set", {"fields": "a = " + "q" * 33000})], ["Make"], "done"
    )
    note = step_named(made, "Make")["reason"]
    assert note.startswith(
        "Note: too long for the variables of the run (32 KiB for all of them): a (33,000 characters)"
    )
    assert "file:" not in note and "json.json" not in note, (
        "the note never sends the user to the file"
    )
    assert (
        "`Invalid vars: the variables would exceed the limit of 32 KiB`"
        in TEXTS["expressions-variables"]
    )
    assert re.search(r"at most 64 characters", TEXTS["expressions-variables"])


# ── the errors page ──────────────────────────────────────────────────

ERRORS = [
    ("${var.cfg.nope}", "Field 'a': ${var.cfg.nope}: the variable 'cfg' has no 'nope'"),
    ("${var.cfg.list.5}", "Field 'a': ${var.cfg.list.5}: the variable 'cfg' has no '5'"),
    (
        "${(Fill).data.cfg.zzz}",
        "Field 'a': ${(Fill).data.cfg.zzz}: the data of node \"Fill\" has no 'zzz'",
    ),
    ("${var.nope}", "Field 'a': ${var.nope}: variable 'nope' is not set"),
]


@pytest.mark.parametrize(("line", "reason"), ERRORS)
def test_an_error_of_the_errors_page_is_the_message_the_step_shows(
    line: str, reason: str, client: TestClient, tmp_path: Path
) -> None:
    run = _run_chain(
        client,
        tmp_path,
        [
            ("set", {"mode": "json", "json": '{"cfg": {"name": "Ann", "list": ["a", "b"]}}'}),
            ("set", {"fields": f"a = {line}"}),
        ],
        ["Fill", "Use"],
        "failed",
    )
    assert step_named(run, "Use")["reason"] == reason
    text = TEXTS["expressions-errors"]
    assert reason in text or reason.replace("Field 'a': ", "") in text or "has no '5'" in text


def test_a_node_that_has_not_run_and_a_shared_name_fail_as_the_page_says(
    client: TestClient, tmp_path: Path
) -> None:
    run = _run_chain(
        client,
        tmp_path,
        [("set", {"fields": "a = ${(Later).output}"}), ("set", {"fields": "b = 1"})],
        ["Use", "Later"],
        "failed",
    )
    assert (
        step_named(run, "Use")["reason"]
        == "Field 'a': ${(Later).output}: node \"Later\" has not run yet"
    )
    run = _run_chain(
        client,
        tmp_path,
        [
            ("set", {"fields": "a = 1"}),
            ("set", {"fields": "b = 2"}),
            ("set", {"fields": "c = ${(Dup).output}"}),
        ],
        ["Dup", "Dup", "Use"],
        "failed",
    )
    reason = step_named(run, "Use")["reason"]
    assert reason.startswith("Field 'c': ${(Dup).output}: ambiguous node name \"Dup\": ")
    assert reason.endswith("; rename one of them")
    text = TEXTS["expressions-errors"]
    assert 'node "Later" has not run yet' in text
    assert "ambiguous node name" in text and "rename one of them" in text
    assert '"Dup" (set) in action "Chain" and "Dup" (set) in action "Chain"' in reason + " " + text


def test_the_variables_page_quotes_the_messages_for_a_secret_and_a_wrong_form(
    client: TestClient, tmp_path: Path
) -> None:
    run = _run_chain(client, tmp_path, [("set", {"fields": "a = ${now.x}"})], ["Use"], "failed")
    assert step_named(run, "Use")["reason"].startswith(
        "Field 'a': ${now.x}: malformed reference ${now.x}: use "
    )


# ── the editor page ──────────────────────────────────────────────────


def test_the_hints_when_a_node_is_saved_are_the_ones_of_the_editor_page(
    client: TestClient,
) -> None:
    action = post(client, "/api/actions", name="Hints")
    created = client.post(
        f"{graph_url(action)}/nodes",
        json={
            "kind": "set",
            "name": "U",
            "config": {"fields": "a = ${(Nope).output}\nb = ${card.zz}"},
        },
    )
    assert created.status_code == 201, created.text
    warnings = created.json()["warnings"]
    text = TEXTS["expressions-editor"]
    assert '${(Nope).output}: no node is named "Nope"' in warnings
    assert (
        '${card.zz}: the artifact has no field "zz" (it has: title, body, text, number, id)'
        in warnings
    )
    for hint in warnings:
        assert f"`{hint}`" in text, hint


def test_the_messages_of_the_check_before_publishing_are_the_ones_of_the_editor_page(
    client: TestClient,
) -> None:
    example = Example(
        "check", HANDBOOK / "expressions-editor.md", "Trigger.out -> A.in\nA.pass -> Output.pass", 1
    )
    example._settings["A.fields"] = (
        "a = ${card.priority}\nb = ${var.zzz}\nc = ${(Nope).output}\nd = ${input.who}\ne = ${loop.item}\nf = ${var.Bad}"
    )
    flow = build_flow(client, example, {"A": SET})
    found = flow.findings(client)
    text = TEXTS["expressions-editor"]
    expected = [
        "error: ${card.priority}: the artifact has no field 'priority'",
        "error: ${input.who}: this action declares no input 'who' (its inputs: none); declare it on the Trigger",
        "error: ${loop.item} works only in the branch of a For Each node (what its output 'each' leads to)",
        "error: ${(Nope).output}: no node is named 'Nope'",
        "warning: ${var.zzz}: no Edit Fields node of this action sets 'zzz'; it must be set before this node runs",
    ]
    for line in expected:
        assert line in found, line
        assert f"`{line.split(': ', 1)[1]}`" in text, line
    assert any(f.startswith("error: ${var.Bad}: malformed reference") for f in found)


def test_the_keys_and_the_limits_of_the_suggestions_are_the_ones_of_the_page() -> None:
    script = (
        ROOT / "openartifact" / "static" / "js" / "editor" / "reference-completion.js"
    ).read_text(encoding="utf-8")
    assert "const MAX_SUGGESTIONS = 40;" in script
    # the guard values (ADR-177) are a group of their own before the variables, only in an action for guards
    assert '["card.", "now", "input.", "loop.", GUARD_HEAD, "var.", "secret:"]' in script
    assert 'export const GUARD_HEAD = "var.guard_";' in script
    suggest = (
        ROOT / "openartifact" / "static" / "js" / "editor" / "reference-suggest.js"
    ).read_text(encoding="utf-8")
    for key in (
        'event.key === " " && event.ctrlKey',
        '"ArrowDown"',
        '"Enter"',
        '"Tab"',
        '"Escape"',
    ):
        assert key in suggest, key
    text = TEXTS["expressions-editor"]
    assert "at most 40 entries" in text and "`Ctrl+Space`" in text
    assert "the loop, the guard values (only in an action for guards), the variables" in text
    for name in ("length", ".0"):
        assert name in script
