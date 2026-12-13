"""A value of an Edit Fields node is a value, however long it is (ADR-140, ADR-142 third pass).

The owner's principle: a user maps and reads a VALUE. Whether the system carries it inline or in a file of the node is a backend matter; the user never
chooses between mapping the field and "the file in the background". Before this change a Mapping node with one long field set **no variable at all**
(everything went into ``json.json``), so ``${var.short}`` broke because another field got long.

Now every field keeps its variable in every mode. A value too long for the variables of the run is a file of the node, the variable and ``data.NAME``
hold the standard marker of a value left in a file, and every reader resolves it to the whole value: ``${var.x}``, ``${node:ID.data.x}``, conditions,
the inputs of an agent, the inputs of an action, the ``context.json`` of a Code node. The matrix below reads the value of a long field in each mode the
way the engine reads the settings of a node (the files a setting names are loaded first, ``spilled_references``), then renders. Nothing calls a model
or the network except the last test, which runs a real pipeline with Code nodes.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.agents.render import cut_input_warnings, resolve_inputs
from openartifact.config import Settings
from openartifact.engine import resume
from openartifact.engine.branching import evaluate_if, evaluate_switch
from openartifact.engine.context import (
    CONTEXT_LIMIT_BYTES,
    VARS_LIMIT_BYTES,
    ContextError,
    NodeIndex,
    RunContext,
    RunView,
    bind_inputs,
    file_references,
    spilled_references,
)
from openartifact.engine.fields import run_set
from openartifact.engine.long_values import marker
from openartifact.engine.results import NodeResult
from openartifact.engine.run_files import RunFiles
from tests.helpers import condition, graph_url, post, tree, wait_for_run
from tests.script_support import chain
from tests.test_run_context import _code, ctx_client, make_client

__all__ = ["ctx_client", "make_client"]

NODE_ID = "11111111-1111-1111-1111-111111111111"
END = "<<the end of the text>>"


def _text(size: int) -> str:
    line = "A line of the report with an umlaut ä and a euro €.\n"
    return (line * (size // len(line) + 1))[: size - len(END)] + END


BODY = _text(100_000)  # the standard length of a content text
assert len(BODY) == 100_000

#: Mode -> (settings of the node, variables the run already had). Each sets ``short`` = ``ok`` and ``body`` = the card body, except the Markdown mode
#: that sets one variable: ``short`` was set by an earlier node.
MODES: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {
    "mapping": ({"fields": "short = ok\nbody = ${card.body}"}, {}),
    "json": ({"mode": "json", "json": '{"short": "ok", "body": "${card.body}"}'}, {}),
    "markdown": (
        {"mode": "markdown", "markdown_name": "body", "markdown": "${card.body}"},
        {"short": "ok"},
    ),
}
FILE_OF = {"mapping": "field_body.md", "json": "field_body.md", "markdown": "text.md"}


@dataclass
class Scene:
    """A run after an Edit Fields node named ``Config`` ran: its context, and the files of the execution as the file store holds them."""

    context: RunContext
    files: dict[tuple[str, str], str]
    result: NodeResult
    mode: str

    @property
    def graph(self) -> dict[str, Any]:
        return {"name": "Load", "nodes": [{"id": NODE_ID, "kind": "set", "name": "Config"}]}

    def view(self, config: Any = None, *, loaded: bool = True) -> RunView:
        """The view a node reads with: the files its settings name are loaded first, as ``Engine._view_with_files`` does."""
        index = NodeIndex.of_graphs([self.graph])
        wanted = (
            (file_references(config) | spilled_references(config, self.context, index))
            if loaded
            else set()
        )
        listing: dict[str, list[str]] = {}
        for owner, path in self.files:
            listing.setdefault(owner, []).append(path)
        files = RunFiles(
            {pair: self.files[pair] for pair in wanted if pair in self.files},
            {owner: sorted(listing.get(owner, [])) for owner, _ in wanted},
        )
        return RunView(self.context, index, files=files)

    def read(self, text: str) -> str:
        return self.view({"value": text}).render(text)


def _scene(mode: str, context: RunContext | None = None) -> Scene:
    config, earlier = MODES[mode]
    context = context or RunContext({"vars": dict(earlier), "card": {"body": BODY}})
    context.card = {"body": BODY}
    node = {"id": NODE_ID, "kind": "set", "name": "Config"}
    view = RunView(
        context, NodeIndex.of_graphs([{"name": "Load", "nodes": [node]}]), keeps_files=True
    )
    result = run_set(config, view, name="Config", node_id=NODE_ID)
    assert result.outcome == "pass", result.reason
    context.record(node, result, "pass")
    assert result.variables is not None
    context.set_vars(result.variables)  # what the engine does for a node that passed
    return Scene(context, {(NODE_ID, f.path): f.content for f in result.files}, result, mode)


def _held(context: RunContext) -> int:
    """What the limit of the run context counts: the variables and the results (the card is held whole beside them, ADR-142)."""
    data = context.to_data()
    compact = json.dumps(
        {"vars": data["vars"], "nodes": data["nodes"]}, ensure_ascii=False, separators=(",", ":")
    )
    return len(compact.encode())


# ── what the node sets ───────────────────────────────────────────────


@pytest.mark.parametrize("mode", MODES)
def test_every_field_keeps_its_own_variable_and_only_the_long_one_is_a_marker(mode: str) -> None:
    scene = _scene(mode)
    assert scene.context.vars["short"] == "ok", (
        "a short field stays a variable whatever another one is"
    )
    assert scene.context.vars["body"] == marker(FILE_OF[mode], 100_000, NODE_ID)
    assert scene.result.data is not None and scene.result.data["body"] == marker(
        FILE_OF[mode], 100_000
    )
    assert scene.files == {(NODE_ID, FILE_OF[mode]): BODY}
    assert _held(scene.context) < VARS_LIMIT_BYTES, "the context holds a marker, not the text"


# ── every reader gets the whole value ────────────────────────────────

READERS = {
    "var": ("${var.body}", BODY),
    "data by id": (f"${{node:{NODE_ID}.data.body}}", BODY),
    "data by name": ("${node.Config.data.body}", BODY),
    "data by label": ("${(Config).data.body}", BODY),
    "var in a sentence": ("short=${var.short}; body=${var.body}.", f"short=ok; body={BODY}."),
    "the short var": ("${var.short}", "ok"),
}


@pytest.mark.parametrize("reader", READERS)
@pytest.mark.parametrize("mode", MODES)
def test_a_reference_reads_the_whole_value_whichever_way_it_is_written(
    mode: str, reader: str
) -> None:
    text, expected = READERS[reader]
    assert _scene(mode).read(text) == expected


def _port_of_if(scene: Scene, left: str, operator: str, right: str) -> str | None:
    config = {"conditions": tree(condition(left, operator, right))}
    result = evaluate_if(config, scene.view(config))
    assert result.outcome == "pass", result.reason
    return result.port


@pytest.mark.parametrize("mode", MODES)
def test_a_condition_compares_the_whole_value(mode: str) -> None:
    """The text of a condition is at most 500 characters, a value that is filled in is not: both sides here are 100,000 characters."""
    scene = _scene(mode)
    assert _port_of_if(scene, "${var.body}", "equals", "${node.Config.data.body}") == "pass"
    assert _port_of_if(scene, "${var.body}", "ends with", END) == "pass", (
        "the end of the text is there"
    )
    assert _port_of_if(scene, "${var.body}", "starts with", BODY[:40]) == "pass"
    assert _port_of_if(scene, "${var.body}", "contains", "a euro") == "pass"
    assert _port_of_if(scene, "${var.body}", "equals", "${var.short}") == "not_pass", "not hollow"
    assert _port_of_if(scene, "${var.body}", "not contains", END) == "not_pass"
    assert _port_of_if(scene, "${var.body}", "is not empty", "") == "pass"


@pytest.mark.parametrize("mode", MODES)
def test_a_switch_matches_on_the_whole_value(mode: str) -> None:
    scene = _scene(mode)
    config = {
        "rules": [
            {"name": "", "conditions": tree(condition("${var.body}", "equals", "${var.short}"))},
            {"name": "", "conditions": tree(condition("${var.body}", "ends with", END))},
        ],
        "fallback": "else",
    }
    result = evaluate_switch(config, scene.view(config))
    assert result.outcome == "pass" and result.data is not None
    assert result.data["matched"] == "case_2", (
        "the first rule does not hold, the second reads the end of the text"
    )


@pytest.mark.parametrize("mode", MODES)
def test_the_input_of_an_agent_is_the_whole_value(mode: str) -> None:
    scene = _scene(mode)
    specs = [{"name": "ticket", "type": "string", "required": True}]
    mapping = {"ticket": "${var.body}"}
    states = resolve_inputs(specs, mapping, scene.view(mapping))
    assert [(s.name, s.state, s.value) for s in states] == [("ticket", "mapped", BODY)]
    assert cut_input_warnings(states) == [], "not cut and not the marker of a text"
    by_data = {"ticket": "${node.Config.data.body}"}
    assert resolve_inputs(specs, by_data, scene.view(by_data))[0].value == BODY


@pytest.mark.parametrize("mode", MODES)
def test_the_input_of_an_action_is_the_whole_value(mode: str) -> None:
    scene = _scene(mode)
    node = {"config": {"input_values": {"text": "${var.body}", "note": "${var.short}"}}}
    declared = [
        {"name": "text", "type": "text", "required": True},
        {"name": "note", "type": "text", "required": True},
    ]
    assert bind_inputs(node, "Action", declared, scene.view(node["config"])) == {
        "text": BODY,
        "note": "ok",
    }


@pytest.mark.parametrize("mode", MODES)
def test_a_code_node_reads_the_whole_value_in_its_context_file(mode: str) -> None:
    scene = _scene(mode)
    assert scene.context.spilled_files() == {(NODE_ID, FILE_OF[mode])}, (
        "the engine loads it for a Code node"
    )
    # the engine loads those files for a Code node whatever its settings say
    index = NodeIndex.of_graphs([scene.graph])
    view = RunView(scene.context, index, files=RunFiles(dict(scene.files), {}))
    made = json.loads(view.context_file())
    assert made["vars"]["body"] == BODY
    assert made["vars"]["short"] == "ok"
    assert made["nodes"]["Config"]["data"]["body"] == BODY
    assert "spilled_to_file" not in json.dumps(made)
    assert "spilled_to_file" in scene.context.dumps(), "the stored context still holds the markers"


def test_the_context_file_keeps_the_marker_of_a_value_whose_file_is_not_loaded() -> None:
    scene = _scene("mapping")
    view = RunView(scene.context, NodeIndex.of_graphs([scene.graph]), files=RunFiles({}, {}))
    assert view.context_file() == scene.context.dumps()


def test_the_context_file_of_a_run_without_a_long_value_is_the_stored_context() -> None:
    context = RunContext({"vars": {"a": "x" * 1000}})
    assert RunView(context, NodeIndex()).context_file() == context.dumps()


def test_what_the_context_file_gets_back_of_the_variables_is_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from openartifact.engine.limits import RunLimits

    scene = _scene("mapping")
    # the bound is the run's (four times its whole outputs, ADR-178): made small here
    monkeypatch.setattr(RunLimits, "restore_bytes", property(lambda self: 50_000))
    view = RunView(
        scene.context, NodeIndex.of_graphs([scene.graph]), files=RunFiles(dict(scene.files), {})
    )
    made = json.loads(view.context_file())
    assert made["vars"]["body"] == scene.context.vars["body"], "it does not fit: the marker stays"
    assert made["vars"]["short"] == "ok"


# ── which files the engine loads ─────────────────────────────────────


def test_the_engine_loads_the_file_of_a_variable_only_for_a_node_that_names_the_variable() -> None:
    scene = _scene("mapping")
    index = NodeIndex.of_graphs([scene.graph])
    ctx = scene.context
    assert spilled_references({"a": "${var.body}"}, ctx, index) == {(NODE_ID, "field_body.md")}
    assert spilled_references({"a": "x ${var.body.x}"}, ctx, index) == {(NODE_ID, "field_body.md")}
    assert spilled_references({"a": "${var.short}"}, ctx, index) == set(), "a short value has none"
    assert spilled_references({"a": "${var.nope}"}, ctx, index) == set(), "it fails when it is read"
    assert spilled_references({"a": "no reference"}, ctx, index) == set()
    nested = {"fields": [{"value": "${var.body}"}]}
    assert spilled_references(nested, ctx, index) == {(NODE_ID, "field_body.md")}


def test_a_variable_whose_file_was_not_loaded_fails_and_names_the_file() -> None:
    scene = _scene("mapping")
    view = scene.view({"value": "${var.body}"}, loaded=False)
    with pytest.raises(
        ContextError, match=r"the variable 'body' \(100000 characters.*field_body\.md of the run"
    ) as error:
        view.render("${var.body}")
    assert BODY[:30] not in str(error.value), "never the value"
    assert "spilled_to_file" not in str(error.value)


def test_a_marker_that_names_no_node_is_never_read_as_the_value() -> None:
    context = RunContext({"vars": {"body": marker("field_body.md", 10)}})
    view = RunView(
        context, NodeIndex(), files=RunFiles({("some-node", "field_body.md"): "x" * 10}, {})
    )
    with pytest.raises(ContextError, match=r"kept in the file field_body\.md of the run"):
        view.render("${var.body}")


def test_a_reference_to_the_file_of_the_node_keeps_working_for_a_text_of_the_markdown_mode() -> (
    None
):
    """Compatibility: ``${node:ID.file:text.md}`` read the text before the variable held it; it still does."""
    scene = _scene("markdown")
    assert scene.read(f"${{node:{NODE_ID}.file:text.md}}") == BODY


# ── values that are not texts, and the size of the run ───────────────


def test_a_long_list_is_read_as_the_list() -> None:
    items = [f"item {n}: " + "x" * 300 for n in range(120)]
    config = {"fields": f"items: json = {json.dumps(items)}\nn: number = 3"}
    context = RunContext()
    node = {"id": NODE_ID, "kind": "set", "name": "Config"}
    view = RunView(
        context, NodeIndex.of_graphs([{"name": "Load", "nodes": [node]}]), keeps_files=True
    )
    result = run_set(config, view, name="Config", node_id=NODE_ID)
    assert (
        result.variables is not None
        and result.variables["items"]["spilled_to_file"] == "field_items.json"
    )
    context.record(node, result, "pass")
    context.set_vars(result.variables)
    scene = Scene(context, {(NODE_ID, f.path): f.content for f in result.files}, result, "mapping")
    assert scene.read("${var.items.1}") == items[1]
    assert scene.read("${var.items.length}") == "120"
    assert scene.read("${var.items}") == json.dumps(
        items, ensure_ascii=False, separators=(",", ":")
    )
    assert scene.read("${var.n}") == "3"
    made = json.loads(
        RunView(context, NodeIndex(), files=RunFiles(dict(scene.files), {})).context_file()
    )
    assert made["vars"]["items"] == items


def _fill(context: RunContext, count: int = 30) -> None:
    for i in range(count):
        context.record(
            {"id": f"filler-{i}", "name": f"Filler {i}", "kind": "code"},
            NodeResult("pass", output="y" * 4000, data={"filler": "z" * 3000}),
            "pass",
        )


@pytest.mark.parametrize("mode", MODES)
def test_the_value_is_read_whole_in_a_context_over_the_limit_of_the_run(mode: str) -> None:
    """The run context is 64 KiB: it sheds the output and then the data of the older nodes, never a variable (ADR-174). The marker is small."""
    scene = _scene(mode)
    _fill(scene.context)
    entry = scene.context.nodes["Config"]
    assert entry["data"] is None, "the data of the node was shed: the situation did arise"
    assert _held(scene.context) <= CONTEXT_LIMIT_BYTES
    assert scene.context.vars["body"]["spilled_to_file"] == FILE_OF[mode], (
        "the variable is still there"
    )
    assert scene.read("${var.body}") == BODY
    assert scene.read("${node.Config.data.body}") == BODY, (
        "the shed data is read whole, then the file"
    )
    made = json.loads(
        RunView(scene.context, NodeIndex(), files=RunFiles(dict(scene.files), {})).context_file()
    )
    assert made["vars"]["body"] == BODY and made["nodes"]["Config"]["data"]["body"] == BODY


@pytest.mark.parametrize("mode", MODES)
def test_the_copy_a_guard_works_on_reads_the_value_whole(mode: str) -> None:
    scene = _scene(mode)
    copied = Scene(scene.context.copy(), scene.files, scene.result, mode)
    assert copied.read("${var.body}") == BODY and copied.read("${node.Config.data.body}") == BODY


def test_a_later_short_value_replaces_the_marker_and_no_file_is_wanted_any_more() -> None:
    scene = _scene("mapping")
    scene.context.set_vars({"body": "short now"})
    assert scene.read("${var.body}") == "short now"
    index = NodeIndex.of_graphs([scene.graph])
    assert spilled_references({"a": "${var.body}"}, scene.context, index) == set()
    assert spilled_references({"a": "${node.Config.data.body}"}, scene.context, index) == {
        (NODE_ID, "field_body.md")
    }, "the data of the first node still names its file; the variable does not"


def test_an_edit_fields_node_that_reads_a_long_variable_makes_its_own_long_value() -> None:
    first = _scene("mapping")
    other_id = "22222222-2222-2222-2222-222222222222"
    node = {"id": other_id, "kind": "set", "name": "Copy"}
    graph = {"name": "Load", "nodes": [*first.graph["nodes"], node]}
    index = NodeIndex.of_graphs([graph])
    config = {"fields": "copy = ${var.body}\nshort_again = ${var.short}"}
    loaded = first.view(config)  # the files the settings name
    view = RunView(first.context, index, files=loaded.files, keeps_files=True)
    result = run_set(config, view, name="Copy", node_id=other_id)
    assert result.outcome == "pass" and result.variables is not None
    assert result.variables["short_again"] == "ok"
    assert result.variables["copy"] == marker("field_copy.md", 100_000, other_id)
    assert [(f.path, f.content) for f in result.files] == [("field_copy.md", BODY)]


# ── a real run ───────────────────────────────────────────────────────

READER = (
    "import json\n"
    "context = json.load(open('context.json'))\n"
    "body = context['vars']['body']\n"
    "data = context['nodes']['Config']['data']['body']\n"
    "print(json.dumps({'ok': True, 'data': {'vars_body': len(body), 'data_body': len(data), 'same': body == data,\n"
    "                  'end': body.endswith('" + END + "'), 'short': context['vars']['short']}}))\n"
)


def test_a_pipeline_reads_the_long_field_and_the_short_one_in_every_way(
    ctx_client: TestClient,
) -> None:
    client = ctx_client
    pipeline, definition, made = chain(
        client,
        [
            ("set", {"fields": "short = ok\nbody = ${card.body}"}),
            (
                "set",
                {
                    "mode": "markdown",
                    "markdown_name": "viavar",
                    "markdown": "${var.short}:${var.body}",
                },
            ),
            (
                "set",
                {
                    "mode": "markdown",
                    "markdown_name": "viadata",
                    "markdown": "${node.Config.data.short}:${node.Config.data.body}",
                },
            ),
            (
                "if",
                {"conditions": tree(condition("${var.body}", "ends with", END))},
            ),
            ("code", _code(READER, "python")),
        ],
    )
    for item, label in zip(made, ("Config", "ViaVar", "ViaData", "Check", "Reader"), strict=True):
        client.patch(f"{graph_url(definition)}/nodes/{item['id']}", json={"name": label})
    task = post(client, "/api/tasks", title="Item", status="backlog", body=BODY)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    run = wait_for_run(client, task, "done", timeout=60)
    steps = {s["node_name"]: s for s in run["node_results"]}
    assert [steps[n]["outcome"] for n in ("Config", "ViaVar", "ViaData", "Check", "Reader")] == [
        "pass"
    ] * 5
    assert steps["Check"]["output"] == "pass", "the condition read the whole text"
    for name in ("ViaVar", "ViaData"):
        url = f"/api/tasks/{task['id']}/executions/{run['execution_id']}/steps/{steps[name]['id']}"
        assert client.get(url).json()["output"] == f"ok:{BODY}", name
    context = client.get(f"/api/tasks/{task['id']}/executions/{run['execution_id']}/context").json()
    assert context["nodes"]["Reader"]["data"] == {
        "vars_body": 100_000,
        "data_body": 100_000,
        "same": True,
        "end": True,
        "short": "ok",
    }
    assert context["vars"]["short"] == "ok"
    assert context["vars"]["body"]["spilled_to_file"] == "field_body.md", "stored as a marker"


# ── a question and a handover carry the long variable with its file ──


def _carry_chain(client: TestClient) -> tuple[dict[str, Any], dict[str, Any]]:
    """Trigger -> Config (a long ``body`` and a short ``short``) -> Ask (free text) -> Then (writes ``${var.short}/${var.body}`` as a comment) -> Output."""
    from tests.helpers import build_pipeline, connect, kind_of, link, node

    definition = post(client, "/api/actions", name="Carry")
    trigger, output = kind_of(client, definition, "trigger"), kind_of(client, definition, "output")
    for edge in client.get(graph_url(definition)).json()["edges"]:
        client.delete(f"{graph_url(definition)}/edges/{edge['id']}")
    config = node(
        client,
        definition,
        "set",
        name="Config",
        config={"fields": "short = ok\nbody = ${card.body}"},
    )
    ask = node(
        client,
        definition,
        "artifact",
        name="Ask",
        config={"operation": "Ask the user", "text": "Which way?"},
    )
    then = node(
        client,
        definition,
        "artifact",
        name="Then",
        config={"operation": "Add comment", "text": "Then ran: ${var.short}/${var.body}"},
    )
    connect(client, definition, trigger, "out", config, "in")
    connect(client, definition, config, "pass", ask, "in")
    connect(client, definition, ask, "pass", then, "in")
    connect(client, definition, then, "pass", output, "pass")
    pipeline = build_pipeline(client, stages=1, name="Carry pipeline")
    link(client, pipeline, pipeline["stages"][0][1], definition)
    return pipeline, definition


def test_a_question_carries_the_long_variable_and_the_new_run_reads_it_whole(
    ctx_client: TestClient, migrated_settings: Settings
) -> None:
    """The files of an execution end with it and a question ends the run: the block carries the file of the variable and the new run keeps it again."""
    client = ctx_client
    body = _text(99_000)  # the comment that reads it is at most 100,000 characters
    pipeline, _ = _carry_chain(client)
    task = post(client, "/api/tasks", title="Release", status="backlog", body=body)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    first = wait_for_run(client, task, "done", timeout=60)
    (question,) = [
        c for c in client.get(f"/api/tasks/{task['id']}/comments").json() if c["kind"] == "question"
    ]
    path = migrated_settings.data_dir / migrated_settings.database_filename
    with sqlite3.connect(path) as conn:
        (stored,) = conn.execute(
            "SELECT resume FROM task_comments WHERE id = ?", (question["id"],)
        ).fetchone()
    block = json.loads(stored)
    assert block["vars"]["short"] == "ok"
    assert block["vars"]["body"]["spilled_to_file"] == "field_body.md"
    assert block["files"] == [
        {"node_id": block["vars"]["body"]["node"], "path": "field_body.md", "content": body}
    ], "the block carries the file of the long variable"
    answered = client.post(
        f"/api/tasks/{task['id']}/questions/{question['id']}/answer",
        json={"text": "the second way"},
    )
    assert answered.status_code == 201, answered.text
    run = wait_for_run(client, task, "done", lambda r: r["execution_id"] != first["execution_id"])
    steps = {s["node_name"]: s for s in run["node_results"]}
    assert steps["Then"]["outcome"] == "pass", steps["Then"]["reason"]
    comments = [c["body"] for c in client.get(f"/api/tasks/{task['id']}/comments").json()]
    assert f"Then ran: ok/{body}" in comments, "the node after the question read the whole value"


def _carrying_context() -> tuple[RunContext, dict[tuple[str, str], str]]:
    """Variables of a run: ``keep`` and ``dropped`` are long values (markers of files of two nodes), ``mapped`` is short. The snapshot of
    ``tests/test_resume_block.py`` reads ``keep`` and ``mapped`` after the asking node and ``dropped`` only behind it, where nothing runs."""
    context = RunContext(
        {
            "vars": {
                "keep": marker("field_keep.md", 30, "n-keep"),
                "dropped": marker("field_dropped.md", 31, "n-dropped"),
                "mapped": "short",
            },
            "nodes": {"early": {"id": "early", "name": "Early", "output": "e"}},
        }
    )
    files = {("n-keep", "field_keep.md"): "k" * 30, ("n-dropped", "field_dropped.md"): "d" * 31}
    return context, files


def test_a_block_carries_the_file_of_every_carried_variable_that_is_a_marker_and_no_other() -> None:
    from tests.test_resume_block import ASK, _snapshot

    context, files = _carrying_context()
    block = resume.build(
        context,
        _snapshot(),
        pipeline_id="p1",
        stage_id="s1",
        action_id="a1",
        definition_id="d1",
        node=ASK,
        files=files,
    )
    assert sorted(block["vars"]) == ["keep", "mapped"], "the variables that later nodes read"
    assert block["files"] == [{"node_id": "n-keep", "path": "field_keep.md", "content": "k" * 30}]
    assert {
        k: [(f.path, f.content) for f in v] for k, v in resume.carried_files(block).items()
    } == {"n-keep": [("field_keep.md", "k" * 30)]}
    bare = resume.build(
        context,
        _snapshot(),
        pipeline_id="p1",
        stage_id="s1",
        action_id="a1",
        definition_id="d1",
        node=ASK,
    )
    assert "files" not in bare, (
        "no file known: the variable is carried as it is and a reference says where it was"
    )
    assert resume.carried_files(bare) == {}


def test_a_handover_carries_the_files_too_and_the_new_run_has_the_variables() -> None:
    from tests.test_resume_block import _snapshot

    context, files = _carrying_context()
    block = resume.build_after(
        context,
        _snapshot(),
        pipeline_id="p1",
        stage_id="s1",
        action_id="a1",
        definition_id="d1",
        node={"id": "early", "name": "Early"},
        port="pass",
        files=files,
    )
    assert [(f["node_id"], f["path"]) for f in block["files"]] == [("n-keep", "field_keep.md")]
    new = RunContext()
    resume.seed_after(new, block)
    assert (
        new.vars["keep"] == marker("field_keep.md", 30, "n-keep") and new.vars["mapped"] == "short"
    )
    assert new.spilled_variable_files() == {("n-keep", "field_keep.md")}
    # what the engine then keeps in the new execution makes the variable readable there
    held = {
        (owner, item.path): item.content
        for owner, items in resume.carried_files(block).items()
        for item in items
    }
    view = RunView(new, NodeIndex(), files=RunFiles(held, {}))
    assert view.render("${var.keep}") == "k" * 30


def test_what_a_block_carries_for_a_file_that_is_not_one_is_ignored() -> None:
    block = {
        "files": [
            {"node_id": "n", "path": "p.md"},
            "x",
            {"node_id": 1, "path": "p", "content": "c"},
        ]
    }
    assert resume.carried_files(block) == {}
    assert resume.carried_files({}) == {}
