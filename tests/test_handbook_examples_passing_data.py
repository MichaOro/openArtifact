"""The chapter 15 of the handbook, ``docs/handbook/passing-data*.md``: the front matter of its pages follows the contract, every pipeline example in them gives
the output the page states, and the limits, labels and messages the pages quote are the ones the code has."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from openartifact.engine import context as ctx
from openartifact.engine import limits as run_limits
from openartifact.engine import lists, long_values
from openartifact.engine.limits import resolve_size
from openartifact.engine.results import FileLimits
from openartifact.graph import field_schema
from tests.handbook_examples import Example, check_page, examples
from tests.handbook_flow_example import (
    Flow,
    build_flow,
    check_flows,
    run_flows,
    step_named,
)
from tests.handbook_pipeline_example import Spec
from tests.helpers import post, wait_for_run
from tests.script_support import HostRuntime, use_runtime

ROOT = Path(__file__).parent.parent
HANDBOOK = ROOT / "docs" / "handbook"
NODES = ROOT / "openartifact" / "graph" / "nodes"
PAGES: dict[str, tuple[int, str]] = {
    "passing-data": (1500, "0.1.0"),
    "passing-data-text": (1510, "0.1.0"),
    "passing-data-files": (1520, "0.1.0"),
    "passing-data-card": (1530, "0.1.0"),
    "passing-data-boundaries": (1540, "0.1.0"),
    "passing-data-limits": (1550, "0.1.0"),
}
TEXTS = {name: (HANDBOOK / f"{name}.md").read_text(encoding="utf-8") for name in PAGES}
EXAMPLES = {name: examples(HANDBOOK / f"{name}.md") for name in PAGES}

SET: tuple[str, dict[str, Any]] = ("set", {})
CODE: tuple[str, dict[str, Any]] = ("script", {})
ADD_COMMENT: tuple[str, dict[str, Any]] = ("artifact", {"operation": "Add comment"})
GET_COMMENTS: tuple[str, dict[str, Any]] = ("artifact", {"operation": "Get comments"})
SET_SCORE: tuple[str, dict[str, Any]] = (
    "artifact",
    {
        "operation": "Update artifact",
        "changes": [{"change": "field", "field": "score", "value": "7"}],
    },
)

#: ``page -> example -> (nodes, scripts of Code nodes: node -> example of the page)``.
SPECS: dict[str, dict[str, tuple[Spec, dict[str, str]]]] = {
    "passing-data-text": {
        "data-run": ({"Make": CODE, "Use": SET, "Peek": CODE}, {"Make": "make", "Peek": "look"}),
    },
    "passing-data-files": {
        "bench": (
            {
                "Keep": ("workbench", {"operation": "Add", "overwrite": True}),
                "Read": ("workbench", {"operation": "Read", "hand_over_as": "current"}),
                "Use": SET,
                "Shout": CODE,
                "Note": ADD_COMMENT,
            },
            {"Shout": "shout"},
        ),
    },
    "passing-data-card": {
        "comments": ({"Say": ADD_COMMENT, "Get": GET_COMMENTS, "Use": SET}, {}),
        "field": ({"Before": SET, "Set": SET_SCORE, "After": SET}, {}),
    },
    "passing-data-boundaries": {},
    "passing-data-limits": {
        "big-data-run": ({"Make": CODE}, {"Make": "big-data"}),
        "big-output-run": (
            {"Make": CODE, "Look": CODE},
            {"Make": "big-output", "Look": "big-look"},
        ),
    },
}
FAILS = {"big-data-run"}
CASES = [(page, name) for page, found in SPECS.items() for name in found]
GREET = [{"name": "greeting", "type": "text", "value": "${node:Say.data.g}"}]
TAKE = [{"name": "msg", "type": "text", "required": True}]


def _build(client: TestClient, page: str, name: str) -> Flow:
    spec, scripts = SPECS[page][name]
    code = {node: EXAMPLES[page][other].code for node, other in scripts.items()}
    return build_flow(client, EXAMPLES[page][name], spec, scripts=code)


def _define_score(client: TestClient) -> None:
    response = client.put(
        "/api/artifact-fields",
        json={"fields": [{"name": "score", "label": "Score", "kind": "number"}]},
    )
    assert response.status_code == 200, response.text


def test_the_front_matter_of_every_page_follows_the_contract() -> None:
    for name, (order, since) in PAGES.items():
        meta = check_page(HANDBOOK / f"{name}.md")
        assert (meta["id"], meta["order"], meta["since"]) == (name, order, since)


def test_every_pipeline_example_of_the_pages_is_built_by_this_test() -> None:
    for page, found in EXAMPLES.items():
        flows = {n for n, e in found.items() if e.code.lstrip().startswith("Trigger")}
        scripts = {n for n, e in found.items() if not e.code.lstrip().startswith("Trigger")}
        built = set(SPECS.get(page, {}))
        used = {s for _, sc in SPECS.get(page, {}).values() for s in sc.values()}
        extra = {"greet", "take"} if page == "passing-data-boundaries" else set()
        assert flows == built | extra, page
        assert scripts == used, page


@pytest.mark.parametrize(("page", "name"), CASES)
def test_a_pipeline_example_gives_what_the_page_states(
    page: str, name: str, client: TestClient, tmp_path: Path
) -> None:
    if name == "field":
        _define_score(client)
    flow = _build(client, page, name)
    made = run_flows(client, tmp_path, [flow], status="failed" if name in FAILS else "done")
    assert check_flows(client, [flow], made) > 0, name
    if name == "field":  # the card has the value now, and the next run starts with it
        assert client.get(f"/api/tasks/{made.task['id']}").json()["fields"] == {"score": 7}
        post(client, f"/api/tasks/{made.task['id']}/run", pipeline_id=made.pipeline["id"])
        again = _wait_second(client, made)
        assert step_named(again, "Before")["output"] == '{"before":"7"}'
        assert '`{"before":"7"}`' in TEXTS["passing-data-card"]


def _wait_second(client: TestClient, made: Any) -> dict[str, Any]:
    return wait_for_run(
        client,
        made.task,
        "done",
        where=lambda run: (
            run["execution_id"] != made.run["execution_id"] and bool(run.get("node_results"))
        ),
        timeout=30,
    )


def test_two_actions_hand_data_over_by_outputs_and_inputs_and_by_variables(
    client: TestClient, tmp_path: Path
) -> None:
    page = EXAMPLES["passing-data-boundaries"]
    greet = build_flow(client, page["greet"], {"Say": SET}, outputs=GREET, name="Greet")
    take = build_flow(client, page["take"], {"Take": SET}, inputs=TAKE, name="Use")
    made = run_flows(
        client, tmp_path, [greet, take], mapping={1: {"msg": "${node:Greet.data.greeting}"}}
    )
    assert check_flows(client, [greet, take], made) == 1
    text = TEXTS["passing-data-boundaries"]
    assert "${node:Greet.data.greeting}" in text
    # the inputs do not cross: a third action that asks for one is told so
    third = Example("third", HANDBOOK / "x.md", "Trigger.out -> Ask.in\nAsk.pass -> Output.pass", 1)
    third._settings["Ask.fields"] = "a = ${input.msg}"
    ask = build_flow(client, third, {"Ask": SET}, name="Ask")
    failed = run_flows(
        client, tmp_path, [greet, take, ask], mapping={1: {"msg": "x"}}, status="failed"
    )
    reason = step_named(failed.run, "Ask")["reason"]
    assert reason == "Field 'a': ${input.msg}: there is no input 'msg' here (the inputs are: none)"
    assert "there is no input 'msg' here (the inputs are: none)" in text


def test_the_variables_and_results_cross_actions_and_the_loop_does_not() -> None:
    text = TEXTS["passing-data-boundaries"]
    context = ctx.RunContext(
        {"vars": {"a": 1}, "nodes": {"N": {"id": "i"}}, "loop": [{"kind": "each"}]}
    )
    context.end_loops()
    assert context.vars == {"a": 1} and "N" in context.nodes and context.loop == []
    for row in (
        "| Variables (`${var.NAME}`) | Yes.",
        "| The inputs of an action (`${input.NAME}`) | **No.**",
        "| The item and the round of a loop (`${loop.*}`) | **No.**",
    ):
        assert row in text, row


def _sizes_resolved(manifest: dict[str, Any]) -> dict[str, Any]:
    """The manifest with the sizes it names (``maximum: whole_value``, ``default: context_default``, ``max_length: content``, ADR-178) as their
    values at the default sizes, which are the numbers the pages state."""
    for item in manifest.get("settings", []):
        _item_resolved(item)
    return manifest


def _item_resolved(item: dict[str, Any]) -> dict[str, Any]:
    for field in ("maximum", "default"):
        if field in item and item.get("type") in ("integer", "number", "size"):
            item[field] = resolve_size(item[field])
    if "max_length" in item:  # the length of a content text (ADR-178 addendum 3)
        item["max_length"] = resolve_size(item["max_length"])
    return item


def test_the_labels_of_the_settings_the_pages_name_are_the_ones_of_the_manifests() -> None:
    def setting(kind: str, key: str) -> dict[str, Any]:
        data = _sizes_resolved(yaml.safe_load((NODES / f"{kind}.yaml").read_text(encoding="utf-8")))
        return next(s for s in data["settings"] if s.get("key") == key)

    files = TEXTS["passing-data-files"]
    for key in ("operation", "file_name", "source", "overwrite", "hand_over_as"):
        assert f"**{setting('workbench', key)['label']}**" in files, key
    assert [o for o in setting("workbench", "operation")["options"]] == [
        "Add",
        "Remove",
        "List",
        "Read",
    ]
    assert f"**{setting('script', 'input_files')['label']}**" in files
    comments = TEXTS["passing-data-card"]
    get = {k: setting("artifact", k) for k in ("limit", "max_chars", "max_total")}
    for key, (low, high, default) in {
        "limit": (1, 100, 20),
        "max_chars": (20, 100000, 100000),
        "max_total": (100, 983040, 983040),
    }.items():
        s = get[key]
        assert (s["minimum"], s["maximum"], s["default"]) == (low, high, default)
        assert f"**{s['label']}** ({low} to {high}, default {default})" in comments
    assert setting("artifact", "text")["max_length"] == 100000
    assert "**Set field**" in comments and "Set field" in Path(
        ROOT / "openartifact" / "graph" / "artifact_changes.py"
    ).read_text(encoding="utf-8")
    assert "Get comments" in comments and "Add comment" in comments


def test_the_limits_of_the_limits_page_are_the_ones_of_the_code() -> None:
    text = TEXTS["passing-data-limits"]
    assert (ctx.NODE_OUTPUT_LIMIT_BYTES, ctx.INPUTS_LIMIT_BYTES) == (4096, 8 * 1024 * 1024)
    assert (ctx.VARS_LIMIT_BYTES, ctx.CONTEXT_LIMIT_BYTES) == (32 * 1024, 64 * 1024)
    from openartifact.engine import code_runner, fields

    assert (
        code_runner.MAX_DATA_JSON_CHARS == 1024 * 1024 and fields.DATA_COPY_LIMIT_BYTES == 32 * 1024
    )
    assert field_schema.MAX_TEXT_CHARS == 100_000
    defaults = FileLimits()
    assert (defaults.max_files, defaults.max_file_bytes, defaults.max_node_bytes) == (
        50,
        1024 * 1024,
        5 * 1024 * 1024,
    )
    assert (defaults.max_execution_bytes, defaults.max_input_bytes) == (
        50 * 1024 * 1024,
        2 * 1024 * 1024,
    )
    assert (lists.ITEM_MAX_BYTES, lists.LIST_MAX_BYTES) == (960 * 1024, 960 * 1024)
    assert run_limits.LIST_MAX_ITEMS_DEFAULT == 200
    assert (
        run_limits.WORKBENCH_MAX_FILES_DEFAULT,
        run_limits.WORKBENCH_MAX_FILE_KIB_DEFAULT,
        run_limits.WORKBENCH_MAX_TOTAL_KIB_DEFAULT,
    ) == (50, 1024, 5120)
    assert field_schema.DEFAULT_DOCUMENT_BYTES == 16384
    assert ctx.CARD_LIMIT_BYTES == 2 * 1024 * 1024
    for row in (
        "| Output of a node in the run | 4 KiB |",
        "| `data` of a Code node | 1048576 characters (1 Mi) as JSON |",
        "| Values of an Edit Fields node as `data` | 32 KiB (every set of variables the run holds) |",
        "| All variables | 32 KiB |",
        "| A content text (a setting, a text input, a comment, the text of a card, a text field of a card, a message of the assistant) | the content length, 100,000 characters by default, nowhere lower |",
        "| The card a run starts with | 2 MiB |",
        "| The inputs of one action together | 8 MiB (the operator sets it: `OPENARTIFACT_RUN_INPUTS_MAX_BYTES`) |",
        "| The run context | 64 KiB |",
        "| Files of a node | 50 files, 1 MiB each, 5 MiB together |",
        "| Files of an execution | 50 MiB |",
        "| Input files of a Code node | 50 files, 2 MiB together |",
        "| A list | 200 items, 960 KiB an entry and together |",
    ):
        assert row in text, row


def test_a_spilled_text_is_read_with_the_message_of_the_page() -> None:
    marker = long_values.marker("answer_notes.md", 30000)
    entry = {
        "id": "i",
        "name": "Report",
        "kind": "agent",
        "outcome": "pass",
        "data": {"notes": marker},
    }
    context = ctx.RunContext({"nodes": {"Report": entry}})
    index = ctx.NodeIndex.of_graphs(
        [{"name": "A", "nodes": [{"id": "i", "name": "Report", "kind": "agent"}]}]
    )
    with pytest.raises(ctx.ContextError) as error:
        ctx.resolve(ctx.Reference("node", "", "data", ("notes",), "i"), context, index)
    message = str(error.value)
    assert message.replace("${node:i.", "${node:ID.") in TEXTS["passing-data-limits"]


def test_an_edit_fields_text_that_is_too_long_is_still_the_variable_and_the_page_names_the_note(
    client: TestClient, tmp_path: Path
) -> None:
    """Was ``..._that_does_not_fit_leaves_the_file_the_page_names``: the text became a file and no variable, so ``${node:Make.data.doc}`` failed with
    ``has no 'doc'`` and the page said to read the file. The text is the variable and the data field now; the page names only the note."""
    use_runtime(client, HostRuntime(tmp_path))
    example = Example(
        "spill",
        HANDBOOK / "x.md",
        "Trigger.out -> Make.in\nMake.pass -> Use.in\nUse.pass -> Output.pass",
        1,
    )
    example._settings["Use.fields"] = "n = ${node:Make.data.doc}\nsame = ${var.doc}"
    flow = build_flow(
        client,
        example,
        {
            "Make": ("set", {"mode": "markdown", "markdown_name": "doc", "markdown": "x" * 40000}),
            "Use": SET,
        },
    )
    made = run_flows(client, tmp_path, [flow], status="done")
    note = step_named(made.run, "Make")["reason"]
    text = TEXTS["passing-data-limits"]
    assert note in text
    use = step_named(made.run, "Use")
    assert use["outcome"] == "pass", use["reason"]
    assert [use["data"][name]["characters"] for name in ("n", "same")] == [40000, 40000], (
        "both read the whole text (each is a value too long for the variables in turn)"
    )


def test_the_messages_about_files_are_the_ones_of_the_files_page(
    client: TestClient, tmp_path: Path
) -> None:
    text = TEXTS["passing-data-files"]
    example = Example(
        "nofile",
        HANDBOOK / "x.md",
        "Trigger.out -> Writer.in\nWriter.pass -> Use.in\nUse.pass -> Output.pass",
        1,
    )
    example._settings["Use.fields"] = "a = ${node:Writer.file:hello.txt}"
    flow = build_flow(client, example, {"Writer": ("script", {"code": "print(1)"}), "Use": SET})
    made = run_flows(client, tmp_path, [flow], status="failed")
    reason = step_named(made.run, "Use")["reason"]
    assert 'node "Writer" returned no file "hello.txt": it has none in this execution' in reason
    assert 'node "Writer" returned no file "hello.txt": it has none in this execution' in text
    # a reference to a file of an Add node is refused by the check before publishing
    check = Example(
        "addfile",
        HANDBOOK / "x.md",
        "Trigger.out -> Keep.in\nKeep.pass -> Use.in\nUse.pass -> Output.pass",
        1,
    )
    check._settings["Use.fields"] = "a = ${node:Keep.file:x.md}"
    keep = ("workbench", {"operation": "Add", "file_name": "x.md", "source": "x"})
    flow = build_flow(client, check, {"Keep": keep, "Use": SET})
    found = flow.findings(client)
    wanted = (
        'node "Keep" hands over a file only with the operation Read, so there is no file to read'
    )
    assert any(wanted in f or wanted.replace('node "Keep"', "'Keep'") in f for f in found), found
    assert "hands over a file only with the operation Read, so there is no file to read" in text
    assert "Hand over under a fixed name with 'Hand over as' (Workbench Read)" in text
    assert _single_file_hint() in text


def _single_file_hint() -> str:
    source = (ROOT / "openartifact" / "engine" / "context.py").read_text(encoding="utf-8")
    assert "Hand over under a fixed name with 'Hand over as' (Workbench Read)" in source
    return "Hand over under a fixed name with 'Hand over as' (Workbench Read)"


def test_the_way_table_names_the_ways_the_application_has() -> None:
    text = TEXTS["passing-data"]
    for way in ("Output text", "Data", "Variable", "File", "Comment", "Card field"):
        assert f"| {way} |" in text, way
    for page in PAGES:
        if page != "passing-data":
            assert f"({page}.md)" in text, page
