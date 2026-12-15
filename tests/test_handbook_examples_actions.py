"""The chapter 7 of the handbook, ``docs/handbook/actions*.md``: the front matter of its pages follows the contract, every pipeline example in them gives the
output the page states, and the labels, messages, limits and rules the pages quote are the ones the application has."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from openartifact.engine import limits
from openartifact.graph import field_schema
from openartifact.graph.node_types import (
    RETRY_DEFAULT_TRIES,
    RETRY_DEFAULT_WAIT_MS,
    RETRY_MAX_TOTAL_WAIT_MS,
    RETRY_MAX_TRIES,
    RETRY_MAX_WAIT_MS,
    RETRY_MIN_TRIES,
)
from tests.handbook_examples import Example, check_page, examples
from tests.handbook_pipeline_example import (
    Spec,
    build_action,
    check_observed,
    run_action,
    step_of,
)
from tests.helpers import (
    build_pipeline,
    connect,
    graph_url,
    kind_of,
    link,
    make_task,
    node,
    page_tags,
    post,
    wait_for_run,
)

ROOT = Path(__file__).parent.parent
HANDBOOK = ROOT / "docs" / "handbook"
NODES = ROOT / "openartifact" / "graph" / "nodes"

#: The pages of the chapter: ``id -> (order, since)``.
PAGES: dict[str, tuple[int, str]] = {
    "actions": (700, "0.1.0"),
    "actions-list": (710, "0.1.0"),
    "actions-editor": (720, "0.1.0"),
    "actions-failures": (730, "0.1.0"),
    "actions-inputs-outputs": (740, "0.1.0"),
    "actions-versions": (750, "0.1.0"),
    "actions-guard-actions": (760, "0.1.0"),
    "actions-mistakes": (770, "0.1.0"),
}
TEXTS = {name: (HANDBOOK / f"{name}.md").read_text(encoding="utf-8") for name in PAGES}
SET: tuple[str, dict[str, Any]] = ("set", {})

_EN: dict[str, str] = {}


def _flat(tree: dict[str, Any], prefix: str = "") -> None:
    for key, value in tree.items():
        if isinstance(value, dict):
            _flat(value, f"{prefix}{key}.")
        else:
            _EN[f"{prefix}{key}"] = value


_flat(json.loads((ROOT / "openartifact" / "i18n" / "locales" / "en.json").read_text("utf-8")))


def _label(key: str) -> str:
    """The English text the editor shows for ``key``."""
    return _EN[key]


def _manifest(kind: str) -> dict[str, Any]:
    loaded = yaml.safe_load((NODES / f"{kind}.yaml").read_text("utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _setting(kind: str, key: str) -> dict[str, Any]:
    for item in _manifest(kind)["settings"]:
        if item.get("key") == key:
            found: dict[str, Any] = item
            return found
    raise AssertionError(f"{kind} has no setting {key}")


def _says(page: str, *quoted: str) -> None:
    """Every text in ``quoted`` is on the page as it is."""
    for text in quoted:
        assert text in TEXTS[page], f"{page} does not say: {text}"


def _blank(client: TestClient, name: str, purpose: str = "pipeline") -> dict[str, Any]:
    """An action definition without its default connection (a Trigger and an Output)."""
    action = post(client, "/api/actions", name=name, purpose=purpose)
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    return action


def _patch(client: TestClient, graph: dict[str, Any], item: dict[str, Any], **body: Any) -> Any:
    response = client.patch(f"{graph_url(graph)}/nodes/{item['id']}", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def _flow(
    client: TestClient, name: str, nodes: Spec, wiring: str, settings: dict[str, str]
) -> dict[str, Any]:
    """The action definition ``name`` with the nodes of ``nodes`` wired as ``wiring`` says, the texts of ``settings`` (``Node.key``) set."""
    shown = Example("flow", ROOT, wiring, 1)
    shown._settings.update(settings)
    return build_action(client, shown, nodes, name)


def _declare(
    client: TestClient,
    action: dict[str, Any],
    inputs: list[dict[str, Any]] | None = None,
    outputs: list[dict[str, Any]] | None = None,
) -> None:
    if inputs is not None:
        _patch(client, action, kind_of(client, action, "trigger"), config={"inputs": inputs})
    if outputs is not None:
        _patch(client, action, kind_of(client, action, "output"), config={"outputs": outputs})


def _start(client: TestClient, pipeline: dict[str, Any], title: str = "Item") -> dict[str, Any]:
    task = make_task(client, title)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    return task


def _run_of(
    client: TestClient, action: dict[str, Any], status: str, **values: str
) -> dict[str, Any]:
    return run_action(client, action, status=status, input_values=values or None)


def _definition_error(client: TestClient, action: dict[str, Any], body: dict[str, Any]) -> str:
    response = client.post(f"{graph_url(action)}/nodes", json=body)
    assert response.status_code == 422, response.text
    return str(response.json()["detail"])


# ── the pages ────────────────────────────────────────────────────────


@pytest.mark.parametrize("page", sorted(PAGES))
def test_the_front_matter_of_every_page_follows_the_contract(page: str) -> None:
    meta = check_page(HANDBOOK / f"{page}.md")
    assert (meta["id"], meta["order"], meta["since"]) == (page, *PAGES[page])


def test_the_chapter_page_lists_every_page_of_the_chapter() -> None:
    for page in PAGES:
        if page != "actions":
            assert f"]({page}.md)" in TEXTS["actions"], page


def test_the_labels_the_pages_quote_are_the_ones_of_the_editor() -> None:
    for key, page in (
        ("graph.action.new", "actions-list"),
        ("editor.list.new_guard_action", "actions-list"),
        ("graph.action.tab_pipeline", "actions-list"),
        ("graph.action.tab_guard", "actions-list"),
        ("graph.action.delete", "actions-list"),
        ("graph_list.tab_overview", "actions-list"),
        ("graph_list.tab_graph", "actions-list"),
        ("graph_list.tab_versions", "actions-list"),
        ("graph_list.tab_usage", "actions-list"),
        ("changes.tab", "actions-list"),
        ("graph_list.properties", "actions-list"),
        ("graph_list.open", "actions-list"),
        ("graph_list.used_by", "actions-list"),
        ("graph_list.use_stage", "actions-list"),
        ("graph_list.use_guard", "actions-list"),
        # the list bar of the page (ADR-176 addendum 2)
        ("components.list_filter.sort_changed", "actions-list"),
        ("components.list_filter.sort_name", "actions-list"),
        ("graph_list.sort_nodes", "actions-list"),
        ("components.list_filter.status_published", "actions-list"),
        ("components.list_filter.status_unpublished", "actions-list"),
        ("components.list_filter.reset", "actions-list"),
        ("components.management.manage_tags", "actions-list"),
        ("components.management.cards", "actions-list"),
        ("components.management.list", "actions-list"),
        ("graph_versions.publish", "actions-versions"),
        ("graph_versions.discard_draft", "actions-versions"),
        ("graph_versions.publish_anyway", "actions-versions"),
        ("graph_versions.back_to_draft", "actions-versions"),
        ("agent_editor.publish_again", "actions-versions"),
        ("agents.editor_page.show", "actions-versions"),
        ("agents.editor_page.use", "actions-versions"),
        ("graph_versions.finding_error", "actions-versions"),
        ("graph_versions.finding_warning", "actions-versions"),
        ("editor.dry_run.tab_inputs", "actions-editor"),
        ("editor.dry_run.tab_dry_run", "actions-editor"),
        ("graph.action.all", "actions-editor"),
        ("components.schema_fields.head.name", "actions-inputs-outputs"),
        ("components.schema_fields.type.boolean", "actions-inputs-outputs"),
        ("components.schema_fields.type.list", "actions-inputs-outputs"),
        ("editor.retry.max_tries", "actions-failures"),
        ("editor.retry.wait", "actions-failures"),
    ):
        value = _label(key)
        shown = value.rstrip(". *")
        assert shown in TEXTS[page], f"{page} does not name {key}: {value}"


def test_the_marks_and_confirmations_of_the_versions_are_quoted_as_they_are() -> None:
    assert _label("graph_versions.chip_changed") == "Draft has changes"
    assert _label("graph_versions.chip_published").format(number=3) == "v3 published"
    assert _label("graph_versions.publish_confirm") in TEXTS["actions-versions"]
    assert _label("graph_versions.discard_confirm").format(number=3) in TEXTS["actions-versions"]
    assert _label("graph_versions.showing").format(number=2) in TEXTS["actions-versions"].replace(
        "**", ""
    )
    assert (
        _label("editor.list.delete_name_cannot_be_undone").format(name="Greet")
        in TEXTS["actions-list"]
    )
    assert _label("graph_list.unused") in TEXTS["actions-list"]
    assert (
        _label("editor.dry_run.lead_action").split(". ")[1].rstrip(".") in TEXTS["actions-editor"]
    )


# ── the list ─────────────────────────────────────────────────────────


def test_a_new_definition_has_a_trigger_and_an_output_connected(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Fresh")
    detail = client.get(graph_url(action)).json()
    assert sorted(n["kind"] for n in detail["nodes"]) == ["output", "trigger"]
    assert [(e["source_port"], e["target_port"]) for e in detail["edges"]] == [("out", "pass")]
    listed = [a for a in client.get("/api/actions").json() if a["name"] == "Fresh"]
    assert listed[0]["node_count"] == 2
    _says("actions-list", "A new definition has two nodes")


def test_the_list_finds_by_name_description_and_tag_and_sorts_out_the_purpose(
    client: TestClient,
) -> None:
    page_tags(client, "actions", "Ops")  # a tag is chosen from the pool of the page (ADR-176)
    post(client, "/api/actions", name="Alpha", description="reads the Weather", tags=["Ops"])
    post(client, "/api/actions", name="Judge", purpose="guard")

    def names(url: str) -> list[str]:
        return sorted(a["name"] for a in client.get(url).json())

    assert names("/api/actions?q=weather") == ["Alpha"]
    assert names("/api/actions?tag=ops") == ["Alpha"]
    assert names("/api/actions?purpose=guard") == ["Judge"]
    assert names("/api/actions?purpose=pipeline") == ["Alpha"]
    _says(
        "actions-list",
        "looks in the name, the description and the tags, ignoring upper and lower case",
    )


def test_names_descriptions_and_tags_have_the_limits_the_page_states(client: TestClient) -> None:
    assert client.post("/api/actions", json={"name": "x" * 256}).status_code == 422
    assert client.post("/api/actions", json={"name": "x" * 255}).status_code == 201
    assert (
        client.post("/api/actions", json={"name": "d", "description": "y" * 1001}).status_code
        == 422
    )
    assert (
        client.post("/api/actions", json={"name": "d", "description": "y" * 1000}).status_code
        == 201
    )
    too_long = client.post("/api/actions", json={"name": "t", "tags": ["z" * 33]})
    assert too_long.status_code == 422
    many = client.post("/api/actions", json={"name": "t", "tags": [f"t{n}" for n in range(21)]})
    assert many.status_code == 422
    page_tags(client, "actions", "a", "b")
    kept = post(client, "/api/actions", name="t2", tags=[" a ", "A", "b"])
    assert kept["tags"] == ["a", "b"]
    first = post(client, "/api/actions", name="Same")
    second = post(client, "/api/actions", name="Same")
    assert (first["slug"], second["slug"]) == ("same", "same-2")
    _says(
        "actions-list",
        "1 to 255 characters",
        "at most 1000 characters",
        "at most 32 characters and a definition at most 20 tags",
        "ends in `-2`",
    )


def test_the_usage_tab_names_stages_guards_and_published_users(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Greet")
    assert client.get(f"{graph_url(action)}/uses").json()["uses"] == []
    pipeline = build_pipeline(client, stages=1, name="Flow")
    link(client, pipeline, pipeline["stages"][0][1], action)
    uses = client.get(f"{graph_url(action)}/uses").json()["uses"]
    assert [(u["kind"], u["name"], u["detail"]) for u in uses] == [("stage", "Flow", "Stage 1")]
    # the pipeline is published with the action in it, then the draft takes the action away: the published version still runs it
    assert (
        client.post(f"{graph_url(pipeline)}/publish", json={"acknowledge": True}).status_code == 200
    )
    _patch(client, pipeline, pipeline["stages"][0][1], definition_id=None)
    uses = client.get(f"{graph_url(action)}/uses").json()["uses"]
    assert [(u["kind"], u["name"], u["detail"]) for u in uses] == [
        ("stage", "Flow", "v1 published")
    ]
    _says("actions-list", "`v2 published`")


def test_deleting_a_used_definition_leaves_an_empty_shell_that_passes(client: TestClient) -> None:
    action = _flow(
        client,
        "Greet",
        {"Say": SET},
        "Trigger.out -> Say.in\nSay.pass -> Output.pass",
        {"Say.fields": "a = 1"},
    )
    pipeline = build_pipeline(client, stages=1)
    stage_action = pipeline["stages"][0][1]
    link(client, pipeline, stage_action, action)
    assert client.delete(graph_url(action)).status_code == 204
    nodes = client.get(graph_url(pipeline)).json()["nodes"]
    assert [n["definition_id"] for n in nodes if n["kind"] == "action"] == [None]
    task = _start(client, pipeline)
    run = wait_for_run(client, task, "done", timeout=30)
    assert run["node_results"] == []
    _says("actions", "it passes at once and does nothing")
    _says("actions-list", "passes without doing anything")


# ── the editor ───────────────────────────────────────────────────────


def test_the_fixed_nodes_and_the_nodes_of_a_pipeline_are_refused_with_the_messages_of_the_page(
    client: TestClient,
) -> None:
    action = post(client, "/api/actions", name="Fixed")
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    assert _definition_error(client, action, {"kind": "trigger"}) == (
        "A action comes with its trigger; it cannot be added"
    )
    assert client.delete(f"{graph_url(action)}/nodes/{trigger['id']}").json()["detail"] == (
        "The trigger of a action stays"
    )
    assert client.delete(f"{graph_url(action)}/nodes/{output['id']}").json()["detail"] == (
        "The output of a action stays"
    )
    assert _definition_error(client, action, {"kind": "stage"}) == "A action cannot contain a stage"
    assert _definition_error(client, action, {"kind": "sqlite"}) == (
        "A SQLite can only be used in a guard action"
    )
    for text in (
        "`The trigger of a action stays`",
        "`The output of a action stays`",
        "`A action comes with its trigger; it cannot be added`",
        "`A action cannot contain a stage`",
    ):
        _says("actions-editor", text)
    _says("actions-mistakes", "`A SQLite can only be used in a guard action`")


def test_the_ports_of_the_fixed_nodes_are_the_ones_the_page_names() -> None:
    trigger, output = _manifest("trigger"), _manifest("output")
    assert [p["label"] for p in trigger["ports"]["outputs"]] == ["Next"]
    assert [p["label"] for p in output["ports"]["inputs"]] == ["On Pass", "On Fail"]
    assert output["ports"]["inputs"][1]["visible_when"] == {"node": "fail_enabled"}
    assert _setting("output", "fail_enabled")["default"] is False
    assert _setting("output", "fail_enabled")["label"] == "On Fail"
    assert (_setting("trigger", "inputs")["label"], _setting("output", "outputs")["label"]) == (
        "Inputs",
        "Outputs",
    )
    action = _manifest("action")
    assert [p["label"] for p in action["ports"]["outputs"]] == ["On Pass", "On Error"]
    _says("actions-editor", "**Next**", "**On Pass**", "**On Fail**", "**Inputs**", "**Outputs**")


def test_a_node_cannot_feed_itself_and_a_port_has_one_connection(client: TestClient) -> None:
    action = _blank(client, "Ring")
    trigger, again = kind_of(client, action, "trigger"), node(client, action, "set", name="Again")
    other = node(client, action, "set", name="Other")
    response = client.post(
        f"{graph_url(action)}/edges",
        json={
            "source_id": again["id"],
            "source_port": "pass",
            "target_id": again["id"],
            "target_port": "in",
        },
    )
    assert (response.status_code, response.json()["detail"]) == (422, "A set cannot feed itself")
    connect(client, action, trigger, "out", again, "in")
    connect(client, action, trigger, "out", other, "in")
    edges = client.get(graph_url(action)).json()["edges"]
    assert [(e["source_id"], e["target_id"]) for e in edges] == [(trigger["id"], other["id"])]
    _says("actions-editor", "`A set cannot feed itself`", "replaces the first")


def test_the_step_limit_ends_a_circle(client: TestClient) -> None:
    assert client.put("/api/settings/run-limits", json={"max_steps": 10}).status_code == 200
    action = _flow(
        client,
        "Ring",
        {"One": SET, "Two": SET},
        "Trigger.out -> One.in\nOne.pass -> Two.in\nTwo.pass -> One.in",
        {"One.fields": "a = 1", "Two.fields": "b = 2"},
    )
    run = _run_of(client, action, "failed")
    assert run["note"] == (
        "The pipeline does not come to an end: more than 10 steps (Settings > Personal > Execution)"
    )
    shown = "The pipeline does not come to an end: more than 1000 steps (Settings > Personal > Execution)"
    _says("actions-editor", f"`{shown}`", "from 10 to 100000", "at most 1000 steps")
    assert (limits.MAX_STEPS_DEFAULT, limits.MAX_STEPS_MIN, limits.MAX_STEPS_MAX) == (
        1000,
        10,
        100000,
    )


def test_the_example_of_a_recovery_gives_the_output_of_the_page(client: TestClient) -> None:
    page = examples(HANDBOOK / "actions-editor.md")
    assert set(page) == {"recover"}
    action = build_action(client, page["recover"], {"Fill": SET, "Recover": SET}, "Recover")
    run = run_action(client, action)
    assert check_observed(page["recover"], run) == 2
    assert step_of(run, "Fill")["outcome"] == "fail"
    assert step_of(run, "Fill")["data"]["error"]["mode"] == "error_output"
    assert step_of(run, "Output")["outcome"] == "pass"


def test_ending_at_on_fail_fails_the_action_with_what_the_last_node_said(
    client: TestClient,
) -> None:
    action = _flow(
        client, "Refuse", {"Say": SET}, "Trigger.out -> Say.in", {"Say.fields": "msg = no"}
    )
    output = kind_of(client, action, "output")
    _patch(client, action, output, fail_enabled=True)
    connect(client, action, node_of(client, action, "Say"), "pass", output, "fail")
    run = _run_of(client, action, "failed")
    assert step_of(run, "Output")["outcome"] == "fail"
    assert run["note"] == '"Refuse" failed: {"msg":"no"}'
    _says("actions-editor", "what **Recover** said as its reason")


def test_a_dead_end_fails_the_action_with_the_last_words_of_the_last_node(
    client: TestClient,
) -> None:
    action = _flow(
        client, "Greet", {"Say": SET}, "Trigger.out -> Say.in", {"Say.fields": "msg = x"}
    )
    run = _run_of(client, action, "failed")
    assert run["note"] == '"Greet" failed: {"msg":"x"}'
    assert [s["node_name"] for s in run["node_results"]] == ["Trigger", "Say"]
    _says("actions-editor", '`"Greet" failed:`', "**dead end**", "last 200 characters")


def test_an_output_that_cannot_be_worked_out_fails_the_step_of_the_output(
    client: TestClient,
) -> None:
    action = _flow(
        client,
        "Count",
        {"Say": SET},
        "Trigger.out -> Say.in\nSay.pass -> Output.pass",
        {"Say.fields": "n = abc"},
    )
    _declare(client, action, outputs=[{"name": "count", "type": "number", "value": "${var.n}"}])
    run = _run_of(client, action, "failed")
    reason = "output 'count': 'count' must be a number, not 'abc'"
    assert step_of(run, "Output")["reason"] == reason
    _says("actions-editor", f"`{reason}`")


# ── failures ─────────────────────────────────────────────────────────


def test_the_example_of_continue_gives_the_output_of_the_page(client: TestClient) -> None:
    page = examples(HANDBOOK / "actions-failures.md")
    assert set(page) == {"continue"}
    action = build_action(
        client, page["continue"], {"Fill": ("set", {"on_failure": "continue"}), "Next": SET}, "Go"
    )
    run = run_action(client, action)
    assert check_observed(page["continue"], run) == 2
    assert step_of(run, "Fill")["data"]["error"] == {
        "message": "Field 'msg': ${var.who}: variable 'who' is not set",
        "mode": "continue",
        "node": "Fill",
    }


def test_if_the_node_fails_has_the_three_choices_of_the_page() -> None:
    setting = yaml.safe_load((NODES / "_shared.yaml").read_text("utf-8"))["settings"]["on_failure"]
    assert setting["label"] == "If the node fails"
    assert setting["default"] == "fail"
    assert setting["option_labels"] == {
        "fail": "Stop the run",
        "continue": "Continue",
        "error_output": "Error output",
    }
    action = _manifest("action")["settings"][0]
    assert action["label"] == "If the action fails"
    assert _manifest("action")["settings"][1]["label"] == "Retry on fail"
    assert _manifest("action")["settings"][2]["label"] == "Inputs"
    _says(
        "actions-failures",
        "**If the node fails**",
        "**Stop the run**",
        "**Continue**",
        "**Error output**",
        "**If the action fails**",
        "**Retry on fail**",
        "`on_failure`",
    )


def test_retry_tries_the_node_again_and_the_limits_are_the_ones_of_the_page(
    client: TestClient,
) -> None:
    retry = {"enabled": True, "max_tries": 3, "wait_ms": 0}
    action = _flow(
        client,
        "Again",
        {"Count": ("split_list", {"source": "${var.nope}", "retry": retry})},
        "Trigger.out -> Count.in\nCount.pass -> Output.pass",
        {},
    )
    run = _run_of(client, action, "failed")
    step = step_of(run, "Count")
    assert step["attempts"] == 3
    assert step["reason"] == "Field 'source': ${var.nope}: variable 'nope' is not set"
    assert run["note"] == f'"Again" failed: {step["reason"]}'
    assert (RETRY_MIN_TRIES, RETRY_MAX_TRIES, RETRY_DEFAULT_TRIES) == (2, 10, 3)
    assert (RETRY_DEFAULT_WAIT_MS, RETRY_MAX_WAIT_MS, RETRY_MAX_TOTAL_WAIT_MS) == (
        1000,
        10 * 60_000,
        30 * 60_000,
    )
    _says(
        "actions-failures",
        "A whole number from 2 to 10; 3 when you switch retry on",
        "From 0 to 10 minutes; one second by default",
        "at most 30 minutes",
    )
    retried = {
        k
        for path in NODES.glob("[a-z]*.yaml")
        for k in [yaml.safe_load(path.read_text("utf-8"))["kind"]]
        if any(
            s.get("use") == "retry"
            for s in yaml.safe_load(path.read_text("utf-8")).get("settings", [])
        )
    }
    assert retried == {
        "action", "artifact", "code", "script", "agent", "join_list", "http", "github",
        "postgres", "sqlite", "split_list", "workbench",
    }  # fmt: skip


def test_on_fail_of_the_output_and_error_output_of_the_actions_are_one_state(
    client: TestClient,
) -> None:
    definition = post(client, "/api/actions", name="Gate")
    pipeline = build_pipeline(client, stages=2)
    first, second = pipeline["stages"][0][1], pipeline["stages"][1][1]
    link(client, pipeline, first, definition)
    link(client, pipeline, second, definition)

    def mode(item: dict[str, Any]) -> str:
        found = [
            n for n in client.get(graph_url(pipeline)).json()["nodes"] if n["id"] == item["id"]
        ]
        return str(found[0]["config"]["on_failure"])

    output = kind_of(client, definition, "output")
    assert (mode(first), mode(second)) == ("fail", "fail")
    _patch(client, definition, output, fail_enabled=True)
    assert (mode(first), mode(second)) == ("error_output", "error_output")
    # connecting the error output of an action leaves the state as it is; switching On Fail off takes it away again
    connect(client, pipeline, first, "error", pipeline["stages"][0][0], "end")
    _patch(client, definition, output, fail_enabled=False)
    assert (mode(first), mode(second)) == ("fail", "fail")
    edges = client.get(graph_url(pipeline)).json()["edges"]
    assert not [e for e in edges if e["source_port"] == "error"]
    # and the other way round: Error output on one action switches On Fail on in the definition and on the other action
    _patch(client, pipeline, first, config={"on_failure": "error_output"})
    assert mode(second) == "error_output"
    assert kind_of(client, definition, "output")["fail_enabled"] is True


def test_a_failed_action_stops_the_run_or_goes_on_by_the_setting_of_the_action(
    client: TestClient,
) -> None:
    action = _flow(
        client,
        "Greet",
        {"Say": SET},
        "Trigger.out -> Say.in\nSay.pass -> Output.pass",
        {"Say.fields": "a = ${var.nope}"},
    )
    stopped = _run_of(client, action, "failed")
    assert stopped["note"] == "\"Greet\" failed: Field 'a': ${var.nope}: variable 'nope' is not set"
    pipeline = build_pipeline(client, stages=2)
    first = pipeline["stages"][0][1]
    link(client, pipeline, first, action)
    _patch(client, pipeline, first, config={"on_failure": "continue"})
    task = _start(client, pipeline)
    run = wait_for_run(client, task, "done", timeout=30)
    assert run["status"] == "done" and run["stages"][0]["status"] == "passed"
    _says("actions-failures", '`"Greet" failed: `', '`"Greet" has no On Pass connection`')


def test_an_action_without_on_pass_connection_fails_the_run(client: TestClient) -> None:
    action = _flow(
        client,
        "Greet",
        {"Say": SET},
        "Trigger.out -> Say.in\nSay.pass -> Output.pass",
        {"Say.fields": "a = 1"},
    )
    pipeline = build_pipeline(client, stages=1)
    stage_action = pipeline["stages"][0][1]
    link(client, pipeline, stage_action, action)
    edges = client.get(graph_url(pipeline)).json()["edges"]
    for edge in edges:
        if edge["source_id"] == stage_action["id"]:
            client.delete(f"{graph_url(pipeline)}/edges/{edge['id']}")
    run = wait_for_run(client, _start(client, pipeline), "failed", timeout=30)
    assert run["note"] == '"Greet" has no On Pass connection'


# ── inputs and outputs ───────────────────────────────────────────────

GREET_IN = [
    {"name": "who", "type": "text", "required": True},
    {"name": "n", "type": "number", "required": False, "default": "3"},
]
GREET_OUT = [
    {"name": "greeting", "type": "text", "value": "${(Say).data.msg}"},
    {"name": "count", "type": "number", "value": "${input.n}"},
]


def _greet(client: TestClient) -> dict[str, Any]:
    page = examples(HANDBOOK / "actions-inputs-outputs.md")
    action = build_action(client, page["greet"], {"Say": SET}, "Greet")
    _declare(client, action, GREET_IN, GREET_OUT)
    return action


def test_two_actions_in_a_row_give_the_output_of_the_page(client: TestClient) -> None:
    page = examples(HANDBOOK / "actions-inputs-outputs.md")
    assert set(page) == {"greet", "show"}
    greet = _greet(client)
    show = build_action(client, page["show"], {"Use": SET}, "Show")
    _declare(client, show, [{"name": "text", "type": "text"}, {"name": "count", "type": "number"}])
    pipeline = build_pipeline(client, stages=2)
    one, two = pipeline["stages"][0][1], pipeline["stages"][1][1]
    link(client, pipeline, one, greet)
    link(client, pipeline, two, show)
    _patch(client, pipeline, one, config={"input_values": {"who": "${card.title}"}})
    _patch(
        client,
        pipeline,
        two,
        config={
            "input_values": {
                "text": "${node:Greet.data.greeting}",
                "count": "${node:Greet.data.count}",
            }
        },
    )
    run = wait_for_run(client, _start(client, pipeline), "done", timeout=30)
    assert check_observed(page["show"], run) == 1
    _says(
        "actions-inputs-outputs",
        "`who` (Text, required)",
        "`n` (Number, default `3`)",
        "`greeting` (Text, `${(Say).data.msg}`)",
        "`count` (Number, `${input.n}`)",
        "`${node:Greet.data.greeting}`",
        "`${node:Greet.data.count}`",
        "`${card.title}`",
    )
    # the published contract is what the pipeline sees; the draft's one waits
    contract = client.get(f"{graph_url(greet)}/contract").json()
    assert [i["name"] for i in contract["inputs"]] == ["who", "n"]
    assert [o["name"] for o in contract["outputs"]] == ["greeting", "count"]


@pytest.mark.parametrize(
    ("values", "reason"),
    [
        ({}, "Greet: input 'who' is required and has no value"),
        ({"who": "x", "n": "abc"}, "Greet: input 'n': 'n' must be a number, not 'abc'"),
    ],
)
def test_a_required_input_and_a_value_of_the_wrong_type_fail_the_action(
    client: TestClient, values: dict[str, str], reason: str
) -> None:
    run = _run_of(client, _greet(client), "failed", **values)
    assert run["note"] == f'"Greet" failed: {reason}'
    _says("actions-mistakes", f"`{reason}`")


def test_every_type_is_read_as_the_page_says() -> None:
    def read(kind: str, text: str, **extra: Any) -> Any:
        return field_schema.coerce({"name": "x", "type": kind, **extra}, text)

    assert read("number", " 3 ") == 3 and read("number", "2.5") == 2.5
    assert read("boolean", "TRUE") is True
    assert read("choice", "a", choices=["a", "b"]) == "a"
    assert read("list", '["a","b"]') == ["a", "b"]
    assert read("list", "a\nb\n\nc") == ["a", "b", "c"]
    with pytest.raises(ValueError, match="'x' must be one of: a, b"):
        read("choice", "c", choices=["a", "b"])
    with pytest.raises(ValueError, match="'x' must be true or false, not 'yes'"):
        read("boolean", "yes")
    with pytest.raises(ValueError, match=f"'x' is longer than {100_000} characters"):
        read("text", "y" * 100_001)
    assert field_schema.MAX_TEXT_CHARS == 100_000 and field_schema.MAX_LIST_ITEMS == 50
    assert read("text", "y" * 100_000)
    assert field_schema.MAX_FIELDS == 30 and field_schema.MAX_DESCRIPTION_CHARS == 300
    assert (field_schema.MAX_CHOICES, field_schema.MAX_CHOICE_CHARS) == (20, 60)
    assert field_schema.TYPE_LABELS["boolean"] == "True or false"
    assert field_schema.TYPE_LABELS["list"] == "List of texts"
    _says(
        "actions-inputs-outputs",
        "at most 30 inputs",
        "up to 100,000 characters",
        "at most 50 entries",
        "2 to 20 values of at most 60 characters",
        "at most 300 characters",
        "at most 32 characters",
    )


def test_the_declaration_of_inputs_refuses_what_the_page_says(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Declare")
    trigger = kind_of(client, action, "trigger")

    def refused(inputs: list[dict[str, Any]]) -> str:
        response = client.patch(
            f"{graph_url(action)}/nodes/{trigger['id']}", json={"config": {"inputs": inputs}}
        )
        assert response.status_code == 422, response.text
        return str(response.json()["detail"])

    twice = refused([{"name": "a", "type": "text"}, {"name": "a", "type": "text"}])
    assert twice == "The field 'a' is there twice"
    name = refused([{"name": "Bad name", "type": "text"}])
    assert name == (
        "Field 1: The name 'Bad name' is not valid: letters (a to z, either case), digits and _, starting with a letter or _, at most 32 characters"
    )
    assert refused([{"name": "c", "type": "choice", "choices": ["one"]}]) == (
        "Field 'c': a choice needs 2 to 20 values"
    )
    many = [{"name": f"f{n}", "type": "text"} for n in range(31)]
    assert refused(many) == "At most 30 fields"
    outputs = kind_of(client, action, "output")
    bad = client.patch(
        f"{graph_url(action)}/nodes/{outputs['id']}",
        json={"config": {"outputs": [{"name": "c", "type": "choice", "choices": ["a", "b"]}]}},
    )
    assert bad.status_code == 422
    assert bad.json()["detail"] == "Field 'c': the type is one of text, number, boolean, list"
    _says("actions-mistakes", f"`{twice}`", f"`{name}`", "`At most 30 fields`")


def test_an_optional_input_without_value_is_empty_text(client: TestClient) -> None:
    action = _flow(
        client,
        "Maybe",
        {"Say": SET},
        "Trigger.out -> Say.in\nSay.pass -> Output.pass",
        {"Say.fields": "a = [${input.opt}]"},
    )
    _declare(client, action, [{"name": "opt", "type": "text"}])
    run = _run_of(client, action, "done")
    assert step_of(run, "Say")["output"] == '{"a":"[]"}'
    _says(
        "actions-inputs-outputs",
        "An optional input that has neither a value nor a default is empty",
    )


def test_a_long_output_is_left_in_a_file_of_the_action(client: TestClient) -> None:
    action = _flow(
        client,
        "Big",
        {"Make": ("set", {"mode": "markdown", "markdown_name": "text", "markdown": "x" * 20000})},
        "Trigger.out -> Make.in\nMake.pass -> Output.pass",
        {},
    )
    _declare(
        client,
        action,
        outputs=[
            {"name": "report", "type": "text", "value": "${var.text}"},
            {"name": "n", "type": "number", "value": "7"},
        ],
    )
    run = _run_of(client, action, "done")
    context = client.get(
        f"/api/tasks/{run['task_id']}/executions/{run['execution_id']}/context"
    ).json()
    placed = next(e for e in context["nodes"].values() if e["kind"] == "action")
    assert placed["data"]["report"] == {"spilled_to_file": "output_report.md", "characters": 20000}
    assert placed["data"]["n"] == 7
    assert [f["path"] for f in placed["data"]["files"]] == ["output_report.md"]
    assert field_schema.DEFAULT_DOCUMENT_BYTES == 16384
    _says(
        "actions-inputs-outputs",
        "16 KiB",
        '`{"spilled_to_file": "output_NAME.md", "characters": 20000}`'.replace("NAME", "NAME"),
        "`output_NAME.md`",
        "`output_NAME.json`",
        "since 0.6.0",
    )


def test_the_inputs_of_one_call_have_a_limit_of_512_kib() -> None:
    from openartifact.engine.context import INPUTS_LIMIT_BYTES

    assert INPUTS_LIMIT_BYTES == 8 * 1024 * 1024
    _says("actions-inputs-outputs", "at most 8 MiB")


def test_the_check_warns_about_a_contract_that_changes_under_a_pipeline(client: TestClient) -> None:
    action = _greet(client)
    pipeline = build_pipeline(client, stages=1)
    link(client, pipeline, pipeline["stages"][0][1], action)
    assert (
        client.post(f"{graph_url(action)}/publish", json={"acknowledge": True}).status_code == 200
    )
    mood = {"name": "mood", "type": "text", "required": True}
    _declare(client, action, [*GREET_IN, mood])
    found = client.get(f"{graph_url(action)}/check").json()["findings"]
    assert [(f["level"], f["code"], f["message"]) for f in found] == [
        (
            "warning",
            "contract_input_new",
            "Flow: Action has no value for the new required input 'mood'",
        )
    ]
    # the stage sees the published contract until the new version is published
    contract = client.get(f"{graph_url(action)}/contract").json()
    assert [i["name"] for i in contract["inputs"]] == ["who", "n"]
    assert contract["draft_changed"] is True
    _declare(client, action, [GREET_IN[1]])
    gone = {f["code"] for f in client.get(f"{graph_url(action)}/check").json()["findings"]}
    assert "contract_input_removed" not in gone  # nothing was mapped yet
    _says("actions-versions", "`Flow: Action has no value for the new required input 'who'`")


# ── versions ─────────────────────────────────────────────────────────


def test_publish_discard_and_publish_again_follow_the_page(client: TestClient) -> None:
    action = _flow(
        client,
        "Greet",
        {"Say": SET},
        "Trigger.out -> Say.in\nSay.pass -> Output.pass",
        {"Say.fields": "msg = Hi ${input.who}"},
    )
    _declare(client, action, [{"name": "who", "type": "text"}])
    url = graph_url(action)
    said = node_of(client, action, "Say")
    # never published: the draft runs
    assert client.get(f"{url}/contract").json()["running"] == "draft"
    assert step_of(_run_of(client, action, "done", who="x"), "Say")["output"] == '{"msg":"Hi x"}'
    assert client.post(f"{url}/draft/discard").json()["detail"] == (
        "Nothing is published yet: there is no version to go back to"
    )
    assert client.post(f"{url}/publish").status_code == 200
    again = client.post(f"{url}/publish")
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "Nothing changed since version 1: there is nothing new to publish",
    )
    assert client.post(f"{url}/draft/discard").json()["detail"] == (
        "The draft equals version 1: there is nothing to discard"
    )
    # the draft changes, runs keep the version in use
    _patch(client, action, said, config={"fields": "msg = Hello ${input.who}"})
    assert client.get(url).json()["graph"]["draft_changed"] is True
    assert step_of(_run_of(client, action, "done", who="x"), "Say")["output"] == '{"msg":"Hi x"}'
    assert client.post(f"{url}/publish").json()["version"]["number"] == 2
    assert step_of(_run_of(client, action, "done", who="x"), "Say")["output"] == '{"msg":"Hello x"}'
    # publish again makes version 3 out of 1; the draft is not touched
    made = client.post(f"{url}/versions/1/republish").json()
    assert (made["version"]["number"], made["version"]["source_number"]) == (3, 1)
    assert client.get(url).json()["graph"]["draft_changed"] is True
    assert step_of(_run_of(client, action, "done", who="x"), "Say")["output"] == '{"msg":"Hi x"}'
    assert client.post(f"{url}/versions/3/republish").json()["detail"] == (
        "Version 3 is the published one already"
    )
    assert client.post(f"{url}/versions/9/republish").json()["detail"] == "Version 9 does not exist"
    # discard: the draft becomes the published version again
    discarded = client.post(f"{url}/draft/discard").json()
    assert discarded["graph"]["draft_changed"] is False
    listed = client.get(f"{url}/versions").json()
    assert [(v["number"], v["current"]) for v in listed] == [(3, True), (2, False), (1, False)]
    for text in (
        "`Nothing changed since version 2: there is nothing new to publish`",
        "`Nothing is published yet: there is no version to go back to`",
        "`The draft equals version 3: there is nothing to discard`",
        "`Version 4 is the published one already`",
        "`Version 9 does not exist`",
    ):
        _says("actions-versions", text)
    _says("actions-versions", "`msg = Hi ${input.who}`", "`msg = Hello ${input.who}`")


def node_of(client: TestClient, graph: dict[str, Any], name: str) -> dict[str, Any]:
    found: dict[str, Any] = next(
        n for n in client.get(graph_url(graph)).json()["nodes"] if n["name"] == name
    )
    return found


def test_a_definition_is_published_for_every_pipeline_that_uses_it(client: TestClient) -> None:
    action = _flow(
        client,
        "Greet",
        {"Say": SET},
        "Trigger.out -> Say.in\nSay.pass -> Output.pass",
        {"Say.fields": "msg = one"},
    )
    assert client.post(f"{graph_url(action)}/publish").status_code == 200
    pipeline = build_pipeline(client, stages=1)
    link(client, pipeline, pipeline["stages"][0][1], action)
    assert (
        client.post(f"{graph_url(pipeline)}/publish", json={"acknowledge": True}).status_code == 200
    )
    _patch(client, action, node_of(client, action, "Say"), config={"fields": "msg = two"})
    assert client.post(f"{graph_url(action)}/publish").status_code == 200
    run = wait_for_run(client, _start(client, pipeline), "done", timeout=30)
    assert step_of(run, "Say")["output"] == '{"msg":"two"}'
    assert client.get(graph_url(pipeline)).json()["graph"]["published_version"] == 1


def test_the_check_before_publishing_and_a_secret_in_plain_text(client: TestClient) -> None:
    action = _flow(
        client,
        "Greet",
        {"Say": SET},
        "Trigger.out -> Say.in\nSay.pass -> Output.pass",
        {"Say.fields": "msg = Hi ${input.who}"},
    )
    url = graph_url(action)
    found = client.get(f"{url}/check").json()
    message = "${input.who}: this action declares no input 'who' (its inputs: none); declare it on the Trigger"
    assert [(f["level"], f["message"]) for f in found["findings"]] == [("error", message)]
    refused = client.post(f"{url}/publish")
    assert (refused.status_code, refused.json()["code"]) == (409, "findings")
    assert client.post(f"{url}/publish", json={"acknowledge": True}).status_code == 200
    _says("actions-versions", f"`{message}`")
    assert _label("graph_versions.blocked_message").startswith(
        "{count} secret(s) are written in plain text"
    )
    from openartifact.graph import preflight

    assert "secret_in_plaintext" in preflight.BLOCKING_CODES
    leaky = post(client, "/api/actions", name="Leaky")
    refused_save = client.post(
        f"{graph_url(leaky)}/nodes",
        json={
            "kind": "http",
            "config": {
                "url": "https://example.org/x",
                "headers": "X-Key: ghp_abcdefghijklmnopqrstuvwxyz0123456789",
            },
        },
    )
    saved = (
        "'Headers' looks like a GitHub token written in plain text: keep it in the credential store "
        "(Settings, Credentials) and refer to it with ${secret:NAME} or a credential field"
    )
    assert (refused_save.status_code, refused_save.json()["detail"]) == (422, saved)
    _says("actions-versions", f"`{saved}`")
    _says("actions-mistakes", f"`{saved}`")


def test_moving_a_node_is_no_change_and_a_setting_is(client: TestClient) -> None:
    action = _flow(
        client,
        "Greet",
        {"Say": SET},
        "Trigger.out -> Say.in\nSay.pass -> Output.pass",
        {"Say.fields": "a = 1"},
    )
    url = graph_url(action)
    assert client.post(f"{url}/publish").status_code == 200
    _patch(client, action, node_of(client, action, "Say"), x=500, y=300)
    assert client.get(url).json()["graph"]["draft_changed"] is False
    _patch(client, action, node_of(client, action, "Say"), name="Renamed")
    assert client.get(url).json()["graph"]["draft_changed"] is True
    _says("actions-versions", "Moving a node does not count as a change")


# ── guard actions ────────────────────────────────────────────────────


def test_the_purpose_of_a_definition_follows_the_rules_of_the_page(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Greet")
    pipeline = build_pipeline(client, stages=1, name="Flow")
    link(client, pipeline, pipeline["stages"][0][1], action)
    refused = client.patch(graph_url(action), json={"purpose": "guard"})
    assert refused.status_code == 409
    used = "'Greet' is used by the stages of 'Flow': take it out there before it becomes a guard action"
    assert refused.json()["detail"] == used
    judge = post(client, "/api/actions", name="Judge", purpose="guard")
    node(client, judge, "sqlite")
    holds = client.patch(graph_url(judge), json={"purpose": "pipeline"})
    holds_text = (
        "'Judge' holds 'SQLite', which can only be used in a guard action: take it out first"
    )
    assert (holds.status_code, holds.json()["detail"]) == (409, holds_text)
    # a stage takes no guard action
    other = build_pipeline(client, stages=1, name="Other")
    response = client.patch(
        f"{graph_url(other)}/nodes/{other['stages'][0][1]['id']}",
        json={"definition_id": judge["id"]},
    )
    stage_text = (
        "'Judge' is a guard action: only a guard can run it, a stage takes a pipeline action"
    )
    assert (response.status_code, response.json()["detail"]) == (422, stage_text)
    # a guard that runs the action holds it as a guard action
    plain = post(client, "/api/actions", name="Plain", purpose="guard")
    guard = post(
        client,
        "/api/guards",
        name="Health",
        trigger={"type": "event", "events": ["enter"]},
        when={"type": "group", "mode": "all", "items": []},
        consequence="run_action",
        action_id=plain["id"],
    )
    assert guard["name"] == "Health"
    run_by = client.patch(graph_url(plain), json={"purpose": "pipeline"})
    guards_text = "'Plain' is run by the guard 'Health': choose another action there before it becomes a pipeline action"
    assert (run_by.status_code, run_by.json()["detail"]) == (409, guards_text)
    for text in (used, holds_text, stage_text, guards_text):
        _says("actions-guard-actions", f"`{text}`")
    guard_uses = client.get(f"{graph_url(plain)}/uses").json()["uses"]
    assert [(u["kind"], u["name"]) for u in guard_uses] == [("guard", "Health")]


def test_only_a_guard_action_may_hold_the_sqlite_nodes() -> None:
    for kind, label in (("sqlite", "SQLite"), ("sqlite_tool", "SQLite Tool")):
        manifest = _manifest(kind)
        assert manifest["purposes"] == ["guard"] and manifest["label"] == label
    for path in NODES.glob("[a-z]*.yaml"):
        manifest = yaml.safe_load(path.read_text("utf-8"))
        if manifest["kind"] not in ("sqlite", "sqlite_tool"):
            assert "purposes" not in manifest, manifest["kind"]
    _says("actions-guard-actions", "**SQLite**", "**SQLite Tool**")
    assert (
        _label("graph.action.chip_guard") == "Guard"
        and _label("graph.action.chip_pipeline") == "Pipeline"
    )
    _says(
        "actions-guard-actions", "**For guards**", "**For pipelines**", "**Pipeline**", "**Guard**"
    )


# ── the mistakes page ────────────────────────────────────────────────


def test_the_check_of_a_pipeline_says_which_input_has_no_value(client: TestClient) -> None:
    action = _greet(client)
    pipeline = build_pipeline(client, stages=1)
    link(client, pipeline, pipeline["stages"][0][1], action)
    found = client.get(f"{graph_url(pipeline)}/check").json()["findings"]
    message = "'Greet' needs the input 'who' (required) and it has no value here; give it one on this node"
    assert [f["message"] for f in found] == [message]
    _says("actions-mistakes", f"`{message}`")
    _patch(
        client,
        pipeline,
        pipeline["stages"][0][1],
        config={"input_values": {"who": "x", "mood": "y"}},
    )
    found = client.get(f"{graph_url(pipeline)}/check").json()["findings"]
    unknown = "'Greet' gives a value to 'mood', which the action does not declare"
    assert [f["message"] for f in found] == [unknown]
    _says("actions-mistakes", f"`{unknown}`")


def test_a_reference_to_an_output_that_is_not_declared_is_found_by_the_check(
    client: TestClient,
) -> None:
    action = _greet(client)
    pipeline = build_pipeline(client, stages=2)
    one, two = pipeline["stages"][0][1], pipeline["stages"][1][1]
    link(client, pipeline, one, action)
    show = _flow(
        client,
        "Show",
        {"Use": SET},
        "Trigger.out -> Use.in\nUse.pass -> Output.pass",
        {"Use.fields": "a = ${input.text}"},
    )
    _declare(client, show, [{"name": "text", "type": "text"}])
    link(client, pipeline, two, show)
    _patch(client, pipeline, one, config={"input_values": {"who": "x"}})
    _patch(client, pipeline, two, config={"input_values": {"text": "${node:Greet.data.nothing}"}})
    found = [f["message"] for f in client.get(f"{graph_url(pipeline)}/check").json()["findings"]]
    message = (
        "${node:Greet.data.nothing}: 'Greet' has no output 'nothing' (its outputs: count, greeting)"
    )
    _says("actions-mistakes", f"`{message}`")
    assert found == [message], found
    _says("actions-mistakes", "has no output 'nothing' (its outputs: count, greeting)")


def test_the_limits_table_of_the_mistakes_page_is_the_one_of_the_code() -> None:
    for text in (
        "255 characters",
        "1000 characters",
        "20 tags",
        "30 inputs",
        "8 MiB",
        "16 KiB",
        "100,000 characters",
        "1000 steps",
        "10 tries",
    ):
        _says("actions-mistakes", text)
