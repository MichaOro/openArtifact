"""The chapter ``docs/handbook/graph-editor*.md`` (the graph editor): its front matter follows the contract, the labels, keys, menu groups and messages it
quotes are the ones of the templates, the static scripts, the manifests and the application, and the examples of the text notation build and run.

The editor itself is a script of the browser. A fact about it that a page states (a key, a step of a movement, a limit of the zoom) is read from the source
of that script, so that the page fails when the editor changes; a fact about the server (a refused connection, a message of the check, a limit) is asked
of the application. No browser is started."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from openartifact.graph import node_types
from tests.handbook_examples import check_page, examples
from tests.handbook_pipeline_example import (
    build_action,
    check_observed,
    run_action,
    wiring,
)
from tests.helpers import (
    build_definition,
    build_pipeline,
    condition,
    connect,
    graph_url,
    kind_of,
    link,
    node,
    post,
    tree,
)

ROOT = Path(__file__).parent.parent
HANDBOOK = ROOT / "docs" / "handbook"
APP = ROOT / "openartifact"
EDITOR_JS = APP / "static" / "js" / "editor"
STEMS = {
    "graph-editor": 600,
    "graph-editor-screen": 610,
    "graph-editor-nodes": 620,
    "graph-editor-connections": 630,
    "graph-editor-keys": 640,
    "graph-editor-saving": 650,
    "graph-editor-notation": 660,
}
TEXTS = {name: (HANDBOOK / f"{name}.md").read_text(encoding="utf-8") for name in STEMS}
EN = json.loads((APP / "i18n" / "locales" / "en.json").read_text(encoding="utf-8"))
EDITOR = (EDITOR_JS / "editor.js").read_text(encoding="utf-8")
CANVAS = (EDITOR_JS / "canvas.js").read_text(encoding="utf-8")
EXAMPLES = examples(HANDBOOK / "graph-editor-notation.md")


def en(key: str, **values: Any) -> str:
    """A text of the English language file with its ``{name}`` parts filled in (a plural has the keys ``.one`` and ``.other``)."""
    return re.sub(r"\{(\w+)\}", lambda found: str(values.get(found[1], found[0])), str(EN[key]))


def page_has(page: str, *texts: str) -> None:
    for text in texts:
        assert text in TEXTS[page], f"{page}: the page does not say {text!r}"


def row_of(page: str, first_cell: str) -> str:
    """The line of a table of the page whose first cell is ``first_cell``."""
    for line in TEXTS[page].splitlines():
        if line.startswith(f"| {first_cell} |"):
            return line
    raise AssertionError(f"{page}: no table row starts with {first_cell!r}")


def source_has(source: str, pattern: str) -> None:
    assert re.search(pattern, source), f"the source of the editor has nothing like {pattern!r}"


# ── the pages ────────────────────────────────────────────────────────


@pytest.mark.parametrize(("name", "order"), sorted(STEMS.items()))
def test_the_front_matter_follows_the_contract_of_the_handbook(name: str, order: int) -> None:
    meta = check_page(HANDBOOK / f"{name}.md")
    assert (meta["id"], meta["order"], meta["since"]) == (name, order, "0.1.0")


def test_the_chapter_page_names_every_page_and_the_cover_and_the_task_index_list_the_chapter() -> (
    None
):
    for name in STEMS:
        if name != "graph-editor":
            page_has("graph-editor", f"]({name}.md)")
    cover = (HANDBOOK / "index.md").read_text(encoding="utf-8")
    section = cover.split("## 6 Graph editor")[1].split("\n## ")[0]
    for name in STEMS:
        assert f"]({name}.md)" in section, name
    assert "(graph-editor.md)" in (HANDBOOK / "task-index.md").read_text(encoding="utf-8")


def test_the_editor_has_no_undo_no_mini_map_and_no_touch_gesture() -> None:
    # The one undo and redo there is covers the changes of the Mapping tab (ADR-159): only the files that deal with the Mapping tab may name it.
    texts = {p.name: p.read_text(encoding="utf-8") for p in EDITOR_JS.glob("*.js")}
    others = "\n".join(t for n, t in texts.items() if "mapping" not in (n + t).lower())
    assert not re.search(r"""key\s*===?\s*["']z["']""", others.lower()), "a key for undo"
    assert not re.search(r"\bredo\b", others, re.IGNORECASE)
    assert not re.search(
        r"minimap|mini-map|touchstart|touchmove|gesturestart",
        "\n".join(texts.values()),
        re.IGNORECASE,
    )
    page_has("graph-editor", "no undo and no redo", "no mini map")
    page_has("graph-editor-keys", "no undo and no redo", "no gestures of their own")


# ── the screen: toolbar, canvas, status bar, the + menu ──────────────


def test_the_toolbar_and_the_canvas_have_the_labels_of_the_page() -> None:
    toolbar = APP / "templates" / "regions" / "editor" / "toolbar"
    assert ">\u2212<" in (toolbar / "zoom_out.html").read_text(encoding="utf-8")
    assert ">+<" in (toolbar / "zoom_in.html").read_text(encoding="utf-8")
    assert ">100%<" in (toolbar / "zoom_label.html").read_text(encoding="utf-8")
    assert "data-publication" in (toolbar / "publication.html").read_text(encoding="utf-8")
    assert "data-back" in (toolbar / "back.html").read_text(encoding="utf-8")
    page_has(
        "graph-editor-screen", "**\u2212**, a percentage, **+**", f"**{en('execution_flow.fit')}**"
    )
    for key in (
        "graph.pipeline.all",
        "graph.action.all",
        "graph.pipeline.canvas",
        "graph.action.canvas",
    ):
        page_has("graph-editor-screen", f"**{EN[key]}**")
    assert en("graph_versions.chip_published", number=3) == "v3 published"
    assert en("editor.navigation.back_name", name="...") == "Back to ..."
    page_has(
        "graph-editor-screen",
        f"**{en('editor.editor.pipeline_name')}**",
        f"**{en('editor.editor.action_name')}**",
        "**v3 published**",
        "**Back to ...**",
        f"**{en('common.draft')}**",
        f"**{en('graph_versions.publish')}**",
        f"**{en('graph_versions.discard_draft')}**",
        en("graph_editor.add_to_the_canvas"),
        f"**{en('editor.add_menu.no_node_matches')}**",
        f"**{en('editor.add_menu.switched_off')}**",
        en("guards.shield_tooltip.one", count=1),
        en("editor.node_types.add_to_stage"),
    )


def test_the_zoom_limits_and_steps_are_the_ones_of_the_page() -> None:
    source_has(CANVAS, r"const MIN_ZOOM = 0\.25;")
    source_has(CANVAS, r"const MAX_ZOOM = 2;")
    source_has(CANVAS, r"event\.deltaY < 0 \? 1\.1 : 1 / 1\.1")
    source_has(
        EDITOR,
        r"data-zoom-in\]\"\)\?\.addEventListener\(\"click\", \(\) => this\.canvas\.zoomBy\(1\.2\)",
    )
    source_has(
        EDITOR,
        r"data-zoom-out\]\"\)\?\.addEventListener\(\"click\", \(\) => this\.canvas\.zoomBy\(1 / 1\.2\)",
    )
    source_has(CANVAS, r"Math\.min\(1, MAX_ZOOM,")  # Fit never zooms in beyond 100%
    page_has(
        "graph-editor-screen",
        "25% to 200%",
        "factor of 1.2",
        "factor of 1.1",
        "never zooms in beyond 100%",
    )
    page_has("graph-editor-keys", "25% and 200%", "factor of 1.2")


def test_the_status_bar_has_its_entries_in_the_order_of_the_page() -> None:
    bar = (APP / "static" / "js" / "components" / "status-bar.js").read_text(encoding="utf-8")
    source_has(bar, r"order: \{ ended: 5, observe: 10, guard: 20, add: LAST \}")
    page_has(
        "graph-editor-screen",
        "The eye of the observe mode",
        "The shield of the guards",
        "The **+** button",
    )


def _menu() -> dict[str, Any]:
    return yaml.safe_load((APP / "graph" / "nodes" / "_menu.yaml").read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_the_groups_of_the_plus_menu_are_those_of_the_manifest_in_its_order() -> None:
    groups = _menu()["groups"]
    assert groups == [
        "Structure",
        "AI",
        "Agent tools",
        "Agent MCP",
        "Apps and data",
        "Core",
        "Data",
        "Flow",
    ]
    page_has("graph-editor-screen", ", ".join(f"**{group}**" for group in groups))


def _offered(scope: str) -> dict[str, list[str]]:
    found: dict[tuple[int, str], list[tuple[int, str]]] = {}
    for kind in node_types.load():
        # the "+" menu of the canvas offers what sits on the line; a kind of a stage (If, Switch, ADR-168) is offered by the "+" of the stage
        on_canvas = (
            scope != "pipeline" or not kind.pipeline_places or "line" in kind.pipeline_places
        )
        if kind.addable and scope in {s.value for s in kind.scopes} and on_canvas:
            menu = kind.menu or {}
            found.setdefault((menu["group_index"], menu["group"]), []).append(
                (menu["order"], kind.label)
            )
    return {
        group: [label for _, label in sorted(items)] for (_, group), items in sorted(found.items())
    }


def test_the_action_editor_offers_the_kinds_of_the_table_of_the_page() -> None:
    offered = _offered("action")
    assert list(offered) == [
        "AI",
        "Agent tools",
        "Agent MCP",
        "Apps and data",
        "Core",
        "Data",
        "Flow",
    ]
    for group, labels in offered.items():
        assert row_of("graph-editor-screen", group) == f"| {group} | {', '.join(labels)} |"


def test_the_pipeline_editor_offers_a_stage_and_a_pipeline_node_and_the_guard_entry() -> None:
    assert _offered("pipeline") == {
        "Structure": ["Stage", "Pipeline"],
        "Flow": ["If", "Switch", "Timer"],
    }
    guard = next(p for p in _menu()["placeholders"] if p["key"] == "guard")
    assert (guard["group"], guard["scopes"]) == ("Structure", ["pipeline", "action"])
    page_has(
        "graph-editor-screen",
        "**Stage** and **Pipeline** (group **Structure**) and the entry **Guard**",
        "which offers **Action** and **Guard**",
    )
    assert not node_types.node_type(
        "action"
    ).addable  # an action is made inside a stage, not by the menu
    for kind in ("trigger", "complete", "output"):
        assert node_types.node_type(kind).fixed
        assert not node_types.node_type(kind).addable


def test_a_kind_for_guards_only_is_refused_in_an_action_for_pipelines(client: TestClient) -> None:
    assert sorted(node_types.node_type("sqlite").purposes) == ["guard"]
    assert sorted(node_types.node_type("sqlite_tool").purposes) == ["guard"]
    action = post(client, "/api/actions", name="For pipelines")
    refused = client.post(f"{graph_url(action)}/nodes", json={"kind": "sqlite"})
    assert (refused.status_code, refused.json()["detail"]) == (
        422,
        "A SQLite can only be used in a guard action",
    )
    page_has("graph-editor-screen", "A SQLite can only be used in a guard action")
    page_has("graph-editor-saving", "A SQLite can only be used in a guard action")


def test_a_new_node_goes_right_of_the_main_line_and_a_tool_attaches_to_its_agent() -> None:
    geometry = (EDITOR_JS / "geometry.js").read_text(encoding="utf-8")
    source_has(
        geometry, r"const line = \[\.\.\.nodes\.values\(\)\]\.filter\(\(n\) => typeOf\(n\)\.chain\)"
    )
    source_has(
        EDITOR, r"typeOf\(kind\)\.tool \? this\.#addTool\(kind\) : this\.#addBeforeEnd\(kind\)"
    )
    page_has(
        "graph-editor-screen", "to the right of the last step of the main line", "**not connected**"
    )


# ── nodes ────────────────────────────────────────────────────────────


def test_the_shortcuts_of_the_page_are_the_ones_the_editor_binds() -> None:
    for fragment in (
        r'shortcut: "Enter"',
        r'shortcut: "F2"',
        r'shortcut: "Ctrl\+C"',
        r'shortcut: "Ctrl\+X"',
        r'shortcut: "Ctrl\+D"',
        r'shortcut: "Del"',
        r'mod && key === "v"',
        r'\(key === "c" \|\| key === "x" \|\| key === "d"\)',
        r'event\.key === "F2"',
        r"event\.ctrlKey \|\| event\.metaKey",
        r'closest\("input, select, textarea, button, \[contenteditable\], \[data-mapping-explorer\]"\) \|\| this\.menu\.isOpen \|\| document\.querySelector\("dialog\[open\]"\)',
    ):
        source_has(EDITOR, fragment)
    source_has(CANVAS, r'event\.key === "Delete" \|\| event\.key === "Backspace"')
    source_has(CANVAS, r'event\.key === "Enter"')
    source_has(
        CANVAS,
        r'if \(event\.key === "Escape" && \["connect", "map"\]\.includes\(this\.gesture\?\.type\)\)',
    )
    for key in (
        "Ctrl+C",
        "Ctrl+X",
        "Ctrl+V",
        "Ctrl+D",
        "F2",
        "Enter",
        "Delete",
        "Backspace",
        "Escape",
    ):
        page_has("graph-editor-keys", key)
    entries = (
        (EN["common.edit"], "Enter"),
        (EN["graph_list.rename"], "F2"),
        (EN["credentials.copy"], "Ctrl+C"),
        (EN["editor.editor.cut"], "Ctrl+X"),
        (EN["editor.editor.duplicate"], "Ctrl+D"),
        (EN["common.delete"], "Del"),
    )
    for entry, shortcut in entries:
        assert row_of("graph-editor-nodes", f"**{entry}**").startswith(
            f"| **{entry}** | {shortcut} |"
        ), entry


def test_the_steps_of_a_movement_and_a_resize_are_the_ones_of_the_page() -> None:
    source_has(CANVAS, r"const NUDGE = 8;")
    source_has(CANVAS, r"const RESIZE_STEP = 10;")
    source_has(CANVAS, r"NUDGE \* 4")
    source_has(CANVAS, r"RESIZE_STEP \* 4")
    source_has(CANVAS, r"snap\(g, event\.altKey\)")
    source_has(CANVAS, r'event\.key === "Enter" \|\| event\.key === "Home"')
    source_has(CANVAS, r"event\.button === 2")  # the right button moves the view
    source_has(
        CANVAS,
        r'viewport\.addEventListener\("contextmenu", \(event\) => event\.preventDefault\(\)\)',
    )
    source_has(CANVAS, r"if \(event\.shiftKey\) \{\s*const multi = new Set\(this\.multi\);")
    page_has(
        "graph-editor-nodes",
        "8 units",
        "**Shift** with an arrow by 32",
        "10 units",
        "by 40",
        "Hold **Alt**",
    )
    page_has("graph-editor-keys", "by 8 units", "by 32", "by 10 units", "**Shift**: 40")


def test_the_limits_of_a_name_and_a_position_are_the_ones_of_the_page(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Limits")
    made = node(client, action, "set", name="x" * 255)
    assert len(made["name"]) == 255
    for body in (
        {"kind": "set", "name": "x" * 256},
        {"kind": "set", "x": 1_000_001},
        {"kind": "set", "y": -1_000_001},
    ):
        assert client.post(f"{graph_url(action)}/nodes", json=body).status_code == 422
    assert (
        client.post(f"{graph_url(action)}/nodes", json={"kind": "set", "x": 1_000_000}).status_code
        == 201
    )
    assert (
        client.patch(f"{graph_url(action)}/nodes/{made['id']}", json={"name": ""}).status_code
        == 422
    )
    page_has("graph-editor-nodes", "between -1,000,000 and 1,000,000", "1 to 255 characters")
    page_has("graph-editor-saving", "1 to 255 characters", "1,000,000")


def test_the_fixed_nodes_cannot_be_deleted_or_added_with_the_messages_of_the_page(
    client: TestClient,
) -> None:
    pipeline = build_pipeline(client, stages=1)
    action = post(client, "/api/actions", name="Fixed")
    refused = client.delete(
        f"{graph_url(pipeline)}/nodes/{kind_of(client, pipeline, 'trigger')['id']}"
    )
    assert (refused.status_code, refused.json()["detail"]) == (
        422,
        "The trigger of a pipeline stays",
    )
    assert (
        client.delete(
            f"{graph_url(action)}/nodes/{kind_of(client, action, 'output')['id']}"
        ).status_code
        == 422
    )
    added = client.post(f"{graph_url(action)}/nodes", json={"kind": "trigger"})
    assert added.json()["detail"] == "A action comes with its trigger; it cannot be added"
    assert (
        client.post(f"{graph_url(action)}/nodes", json={"kind": "stage"}).json()["detail"]
        == "A action cannot contain a stage"
    )
    assert (
        client.post(f"{graph_url(pipeline)}/nodes", json={"kind": "script"}).json()["detail"]
        == "A pipeline cannot contain a script"
    )
    page_has(
        "graph-editor-nodes",
        en("editor.editor.trigger_output_end_cannot_be"),
        "The trigger of a pipeline stays",
    )
    page_has(
        "graph-editor-nodes",
        en("editor.editor.trigger_output_end_cannot_be_2"),
        en("editor.editor.trigger_output_end_part_graph"),
    )
    page_has(
        "graph-editor-saving",
        "A pipeline cannot contain a script",
        "A action cannot contain a stage",
    )


def test_the_messages_of_delete_copy_and_paste_are_the_ones_of_the_page() -> None:
    page_has(
        "graph-editor-nodes",
        en("editor.editor.delete_kind_confirm", kind="if", name="Check", extra=""),
    )
    page_has("graph-editor-nodes", en("editor.editor.and_its_actions.other", count=2).strip())
    page_has(
        "graph-editor-nodes", en("editor.editor.delete_length_nodes_their_connections", length=3)
    )
    page_has(
        "graph-editor-nodes",
        en("editor.editor.copied.one", count=1),
        en("editor.editor.nothing_copied_yet_select_node"),
    )
    page_has(
        "graph-editor-nodes",
        en("editor.clipboard.select_stage_paste_actions_into"),
        en("editor.editor.node_named_by_what_links"),
    )
    page_has(
        "graph-editor-nodes",
        en("editor.editor.select_one_node_rename"),
        en("editor.editor.select_one_node_edit"),
    )
    page_has(
        "graph-editor-nodes",
        en("editor.editor.cannot_add_left_out", kinds="Execute Command"),
        en("editor.editor.cannot_add_here", kinds="").strip(),
    )
    page_has(
        "graph-editor-nodes",
        en("editor.node_types.empty_action"),
        en("editor.node_types.no_pipeline_chosen"),
    )
    page_has(
        "graph-editor-nodes",
        f"**{en('editor.node_window.discard_title')}**",
        f"**{en('common.done')}**",
        f"**{en('common.cancel')}**",
    )
    page_has(
        "graph-editor-nodes",
        f"**{en('editor.settings_layout.advanced')}**",
        f"**{en('editor.settings_layout.add_setting')}**",
    )
    page_has(
        "graph-editor-nodes",
        f"**{en('editor.settings_layout.behaviour')}**",
        f"**{en('editor.node_types.definition')}**",
    )
    page_has(
        "graph-editor-nodes",
        f"**{en('graph_list.rename')}**",
        f"**{en('editor.canvas.more_actions')}**",
    )
    source_has(EDITOR, r"title: `Rename \$\{typeOf\(node\)\.label\.toLowerCase\(\)\}`")
    page_has("graph-editor-nodes", "**Rename if**")
    source_has(EDITOR, r"offset: 40 \* times")  # a repeated paste is placed further along
    source_has(
        (EDITOR_JS / "clipboard.js").read_text(encoding="utf-8"), r"candidate = `\$\{base\} copy`"
    )
    page_has("graph-editor-nodes", "40 units", '"Fetch copy", "Fetch copy 2"')


def test_the_caption_of_a_card_is_made_of_the_templates_of_the_manifests() -> None:
    nodes = APP / "graph" / "nodes"
    captions = {
        kind: yaml.safe_load((nodes / f"{kind}.yaml").read_text(encoding="utf-8"))["ui"]["caption"][
            "template"
        ]
        for kind in ("http", "script", "timer")
    }
    assert captions == {
        "http": "{method|default:GET} {url|host_path|default:no URL yet}",
        "script": "Python · {code|first_line|default:no code yet}",
        "timer": "{@seconds} s",
    }
    source_has((EDITOR_JS / "caption.js").read_text(encoding="utf-8"), r"const SHORT = 40;")
    page_has(
        "graph-editor-nodes",
        "`GET example.org/hook`",
        "`Python · `",
        "`30 s`",
        "cut after 40 characters",
    )


def test_the_setting_levels_and_the_two_node_windows_are_the_ones_of_the_page() -> None:
    plan = (EDITOR_JS / "settings-plan.js").read_text(encoding="utf-8")
    source_has(plan, r"core: always shown\. optional: shown once the node stores a value for it")
    source_has(plan, r"advanced: folded, and open while one of them has a value")
    registering = [
        path.name
        for path in sorted(EDITOR_JS.glob("*.js"))
        if "registerNodeWindow({" in path.read_text(encoding="utf-8")
    ]
    assert registering == ["conditions-panel.js", "edit-fields-panel.js", "switch-panel.js"], (
        "the If node, the Edit Fields node and the Switch node"
    )
    page_has(
        "graph-editor-nodes",
        "**If**, **Switch** and **Edit Fields** (**If** and **Edit Fields** since 0.3.0)",
    )
    persist = (EDITOR_JS / "persist-policy.js").read_text(encoding="utf-8")
    source_has(persist, r'return kind === "multiline" \? ctrlKey \|\| metaKey : !shiftKey;')
    source_has(persist, r'if \(kind === "choice"\) return type === "change";')
    page_has("graph-editor-nodes", "**Ctrl+Enter**", "**Enter**")
    shared = yaml.safe_load((APP / "graph" / "nodes" / "_shared.yaml").read_text(encoding="utf-8"))[
        "settings"
    ]["on_failure"]
    assert shared["label"] == "If the node fails"
    assert [shared["option_labels"][v] for v in shared["options"]] == [
        "Stop the run",
        "Continue",
        "Error output",
    ]
    page_has(
        "graph-editor-nodes",
        "**If the node fails**",
        "**Stop the run**, **Continue**, **Error output**",
    )


# ── connections ──────────────────────────────────────────────────────

PORTS: dict[str, tuple[str, list[tuple[str, str]], list[tuple[str, str]]]] = {
    "Trigger": ("trigger", [], [("Next", "out")]),
    "Stage": ("stage", [("Start", "start"), ("End", "end")], [("First action", "start"), ("Next", "end")]),
    "Action (in a stage)": ("action", [("Input", "in")], [("On Pass", "pass"), ("On Error", "error")]),
    "Pipeline node": ("pipeline", [("Input", "in")], [("Next", "out")]),
    "Complete": ("complete", [("Input", "in")], []),
    "Output (action editor)": ("output", [("On Pass", "pass"), ("On Fail", "fail")], []),
    "Most execution nodes": ("script", [("Input", "in")], [("On Pass", "pass"), ("On Fail", "fail")]),
    "If": ("if", [("Input", "in")], [("Pass", "pass"), ("Not pass", "not_pass"), ("On Fail", "fail")]),
    "For Each": ("for_each", [("Start", "in"), ("Next item", "next")], [("Each item", "each"), ("Done", "done"), ("On Fail", "fail")]),
    "Repeat": ("repeat", [("Start", "in"), ("Next round", "next")], [("Run round", "round"), ("Limit reached", "limit"), ("On Fail", "fail")]),
    "Agent": ("agent", [("Input", "in"), ("Tools", "tools")], [("On Pass", "pass"), ("On Fail", "fail")]),
    "A tool": ("http_tool", [], [("Tool", "tool")]),
}  # fmt: skip


@pytest.mark.parametrize("row", sorted(PORTS))
def test_the_ports_table_of_the_page_is_the_one_of_the_manifests(row: str) -> None:
    kind, inputs, outputs = PORTS[row]
    made = node_types.node_type(kind)
    assert [(p.label, p.name) for p in made.inputs] == inputs
    assert [(p.label, p.name) for p in made.outputs] == outputs
    cells = [c.strip() for c in row_of("graph-editor-connections", row).strip("|").split("|")]
    assert cells[1] == (", ".join(f"{label} `{name}`" for label, name in inputs) or "none")
    assert cells[2] == (", ".join(f"{label} `{name}`" for label, name in outputs) or "none")


def test_the_switch_the_kinds_of_line_and_the_styles_are_the_ones_of_the_page() -> None:
    switch = node_types.node_type("switch")
    assert [p.name for p in switch.outputs] == [f"case_{n}" for n in range(1, 21)] + [
        "else",
        "fail",
    ]
    assert [p.label for p in switch.outputs] == [f"Case {n}" for n in range(1, 21)] + [
        "Else",
        "On Fail",
    ]
    assert "`case_1` to `case_20` (named after the rule), Else `else`, On Fail `fail`" in row_of(
        "graph-editor-connections", "Switch"
    )
    kinds = (EDITOR_JS / "edge-kinds.js").read_text(encoding="utf-8")
    source_has(kinds, r'ATTACHMENT_SOURCE_PORT = "tool"')
    source_has(kinds, r'ATTACHMENT_TARGET_PORT = "tools"')
    source_has(kinds, r'LOOP_TARGET_PORT = "next"')
    source_has(kinds, r'LINE_STYLES = \["curved", "straight", "elbow"\]')
    source_has(
        (EDITOR_JS / "node-types.js").read_text(encoding="utf-8"),
        r'FAILING_PORTS = \["error", "fail"\]',
    )
    page_has(
        "graph-editor-connections",
        f"**{EN['editor.edge_kinds.repeats']}**",
        "**error** or **fail** port",
    )
    page_has(
        "graph-editor-connections",
        *(
            f"**{EN[key]}**"
            for key in (
                "editor.geometry.curved",
                "editor.geometry.straight",
                "editor.geometry.elbow",
            )
        ),
    )
    page_has(
        "graph-editor-connections",
        f"**{EN['editor.canvas.change_line_style']}**",
        f"**{EN['editor.canvas.delete_connection']}**",
    )


def test_a_connection_is_drawn_replaced_and_released_as_the_page_says() -> None:
    source_has(CANVAS, r"const RELEASE_MIN = 12;")
    source_has(EDITOR, r"style: previous\?\.style")
    page_has(
        "graph-editor-connections", "at least 12 pixels", "**Escape** during the drag cancels it"
    )
    page_has(
        "graph-editor-connections",
        en("editor.connect_menu.connects_from", node="Check", port="Pass"),
        en("editor.connect_menu.nothing_fits"),
        en("editor.connect_menu.disconnected", names="'Note'"),
    )


def _refusal(
    client: TestClient,
    graph: dict[str, Any],
    a: dict[str, Any],
    ap: str,
    b: dict[str, Any],
    bp: str,
) -> str:
    response = client.post(
        f"{graph_url(graph)}/edges",
        json={"source_id": a["id"], "source_port": ap, "target_id": b["id"], "target_port": bp},
    )
    assert response.status_code == 422, response.text
    return str(response.json()["detail"])


def test_every_refusal_of_the_table_is_the_message_of_the_application(client: TestClient) -> None:
    pipeline = build_pipeline(client, stages=1)
    trigger, complete = kind_of(client, pipeline, "trigger"), kind_of(client, pipeline, "complete")
    stage, inside = pipeline["stages"][0]
    other = node(client, pipeline, "stage", name="Other")
    elsewhere = node(client, pipeline, "action", stage_id=other["id"], x=24, y=48)
    branch = node(client, pipeline, "if", stage_id=stage["id"], x=60, y=80)
    seen = {
        "main line to an action": _refusal(client, pipeline, trigger, "out", inside, "in"),
        "into the end of a stage": _refusal(client, pipeline, trigger, "out", stage, "end"),
        "a stage to itself": _refusal(client, pipeline, stage, "end", stage, "start"),
        "start of a stage to a foreign action": _refusal(
            client, pipeline, stage, "start", elsewhere, "in"
        ),
        "action to a foreign end": _refusal(client, pipeline, inside, "pass", other, "end"),
        "action to a foreign action": _refusal(client, pipeline, inside, "pass", elsewhere, "in"),
        "action to anything else": _refusal(client, pipeline, inside, "pass", complete, "in"),
        "a node of a stage out of its frame": _refusal(
            client, pipeline, branch, "pass", complete, "in"
        ),
        "a node outside a stage into one": _refusal(client, pipeline, trigger, "out", branch, "in"),
    }
    action = post(client, "/api/actions", name="Refusals")
    out = kind_of(client, action, "output")
    code = node(client, action, "script", name="Code")
    agent = node(client, action, "agent", name="Helper")
    tool = node(client, action, "http_tool", name="Search")
    check = node(client, action, "http", name="Check")
    switch = node(client, action, "switch", name="Pick")  # a new Switch has one rule
    seen |= {
        "a node to itself": _refusal(client, action, code, "pass", code, "in"),
        "a tool elsewhere": _refusal(client, action, tool, "tool", code, "in"),
        "another node to Tools": _refusal(client, action, code, "pass", agent, "tools"),
        "an error output that is off": _refusal(client, action, check, "fail", out, "pass"),
        "an Output without On Fail": _refusal(client, action, code, "pass", out, "fail"),
        "an unused case": _refusal(client, action, switch, "case_3", out, "pass"),
        "a port that is not there": _refusal(
            client,
            action,
            kind_of(client, action, "trigger"),
            "out",
            kind_of(client, action, "trigger"),
            "out",
        ),
    }
    assert seen == {
        "main line to an action": "Stages connect to stages; actions are reached from inside a stage",
        "into the end of a stage": "The end of a stage is fed by its own actions",
        "a stage to itself": "A stage cannot be connected to itself",
        "start of a stage to a foreign action": "The start of a stage connects to an action inside that stage",
        "action to a foreign end": "An action connects only to the end of its own stage",
        "action to a foreign action": "Actions connect only to actions of their own stage",
        "action to anything else": "An action connects to actions or branch nodes of its stage or to the stage end",
        "a node of a stage out of its frame": "A node of a stage connects only to nodes of that stage or to its end",
        "a node outside a stage into one": "A node outside a stage cannot connect into a stage: a stage is entered through its start",
        "a node to itself": "A script cannot feed itself",
        "a tool elsewhere": "A tool attaches to the Tools port of an Agent node",
        "another node to Tools": "Only a tool node attaches to Tools",
        "an error output that is off": "The error output of 'Check' is off: set 'If the node fails' to 'Error output' first",
        "an Output without On Fail": "That action definition has no On Fail",
        "an unused case": "Case 3 is unused: add a rule first",
        "a port that is not there": "A trigger has no input 'out'",
    }
    table = TEXTS["graph-editor-connections"].split("## What the editor refuses")[1]
    for message in seen.values():
        assert f"| {message}" in table, message


def test_an_output_has_one_connection_and_an_input_may_have_several(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Wiring")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    trigger, out = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    first, second = node(client, action, "set", name="A"), node(client, action, "set", name="B")
    connect(client, action, trigger, "out", first, "in")
    connect(client, action, trigger, "out", second, "in")
    edges = client.get(graph_url(action)).json()["edges"]
    assert [(e["source_id"], e["target_id"]) for e in edges] == [(trigger["id"], second["id"])], (
        "the second line replaced the first"
    )
    connect(client, action, first, "pass", out, "pass")
    connect(client, action, second, "pass", out, "pass")
    assert (
        len(
            [
                e
                for e in client.get(graph_url(action)).json()["edges"]
                if e["target_id"] == out["id"]
            ]
        )
        == 2
    )
    page_has(
        "graph-editor-connections",
        "An **output has at most one connection**",
        "An **input may be fed by several**",
    )


# ── saving and the check ─────────────────────────────────────────────


def test_the_editor_saves_at_once_and_the_messages_are_those_of_the_page() -> None:
    publication = (EDITOR_JS / "publication-control.js").read_text(encoding="utf-8")
    source_has(
        publication, r"The editor saves every\s+\* change at once, so there is no unsaved graph"
    )
    source_has(
        EDITOR,
        r'error\.status === 422 \? t\("editor\.editor\.change_not_allowed"\) : t\("editor\.editor\.change_could_not_be_saved"\)',
    )
    source_has(EDITOR, r"await this\.load\(\);\s*this\.#showError\(error\.detail")
    page_has(
        "graph-editor-saving",
        en("editor.editor.change_not_allowed"),
        en("editor.editor.change_could_not_be_saved"),
        en("editor.editor_main.editor_could_not_be_loaded"),
        en("editor.editor.pipeline_action_does_not_exist"),
        en("graph_versions.discard_confirm", number=3),
        f"**{en('editor.draft.refresh')}**",
        en("graph_versions.findings_message", errors=3, warnings=1),
        f"**{en('graph_versions.publish_anyway')}**",
        f"**{en('graph_versions.blocked_title')}**",
        en("graph_versions.blocked_message", count=1),
        EN["editor.draft.changed"].split("{actor}")[0].strip(),
        "no Save button",
    )


def _check(client: TestClient, graph: dict[str, Any]) -> list[tuple[str, str, str]]:
    found = client.get(f"{graph_url(graph)}/check").json()["findings"]
    return [(f["level"], f["node_name"], f["message"]) for f in found]


def test_the_messages_of_the_check_table_are_the_ones_of_the_application(
    client: TestClient,
) -> None:
    action = post(client, "/api/actions", name="Checked")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    trigger, out = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    each = node(client, action, "for_each", name="Each")
    work = node(client, action, "set", name="Work", config={"fields": "a = 1"})
    node(client, action, "artifact", name="Note", config={"operation": "Add comment", "text": "x"})
    node(client, action, "artifact", name="Note", config={"operation": "Add comment", "text": "y"})
    node(
        client,
        action,
        "artifact",
        name="Use",
        config={"operation": "Add comment", "text": "${(Note).output} ${(Missing).output}"},
    )
    connect(client, action, trigger, "out", each, "in")
    connect(client, action, each, "done", out, "pass")
    found = _check(client, action)
    expected = [
        (
            "error",
            "Use",
            "${(Note).output}: 2 nodes are called 'Note'; refer to the one you mean by its id (pick it in the list)",
        ),
        ("error", "Use", "${(Missing).output}: no node is named 'Missing'"),
        (
            "error",
            "Each",
            "'Each' has nothing connected to its output 'each': there is no branch to run for each item",
        ),
        ("error", "Each", "the list to go through is not set: fill the field 'list'"),
    ]
    assert all(item in found for item in expected), found
    connect(client, action, each, "each", work, "in")
    patched = client.patch(
        f"{graph_url(action)}/nodes/{each['id']}", json={"config": {"list": "${card.title}"}}
    )
    assert patched.status_code == 200, patched.text
    back = (
        "warning",
        "Each",
        "nothing leads back to the input 'next' of 'Each', so the branch runs only for the first item",
    )
    assert back in _check(client, action)
    table = TEXTS["graph-editor-saving"].split("## The check")[1]
    for _level, _name, message in [*expected, back]:
        assert f"`{message}`" in table, message
    found_text = (APP / "graph" / "preflight.py").read_text(encoding="utf-8")
    assert (
        "level, code, node_id, _label(node), self.readable(self._prefix + message), reference"
        in found_text
    )  # each result names its node (and, since ADR-164, the reference it is about; since ADR-177 a guard's place its guard first)


def test_the_check_does_not_look_at_the_shape_of_the_drawing_and_publishing_over_results_needs_a_yes(
    client: TestClient,
) -> None:
    lonely = post(client, "/api/actions", name="Lonely")
    for edge in client.get(graph_url(lonely)).json()["edges"]:
        client.delete(f"{graph_url(lonely)}/edges/{edge['id']}")
    node(client, lonely, "artifact", name="Alone", config={"operation": "Add comment", "text": "x"})
    assert _check(client, lonely) == [], "nothing is connected and the check says nothing"
    assert client.post(f"{graph_url(lonely)}/publish").status_code == 200
    bad = post(client, "/api/actions", name="Bad")
    node(client, bad, "for_each", name="Each")
    refused = client.post(f"{graph_url(bad)}/publish")
    assert (refused.status_code, refused.json()["code"]) == (409, "findings")
    assert refused.json()["detail"].startswith("The check found ")
    page_has(
        "graph-editor-saving",
        "A node that no line reaches, or an Output that nothing feeds, is not a result",
        "status 409",
    )


def test_a_known_token_is_refused_when_a_setting_is_saved(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Token")
    refused = client.post(
        f"{graph_url(action)}/nodes",
        json={"kind": "http", "config": {"url": "https://x.example/?t=ghp_" + "a" * 36}},
    )
    assert refused.status_code == 422
    assert refused.json()["detail"] == (
        "'URL' looks like a GitHub token written in plain text: keep it in the credential store (Settings, Credentials) "
        "and refer to it with ${secret:NAME} or a credential field"
    )
    page_has("graph-editor-saving", refused.json()["detail"])


# ── the text notation ────────────────────────────────────────────────

NOTATION_SPECS: dict[str, dict[str, tuple[str, dict[str, Any]]]] = {
    "canvas-chain": {"Say": ("set", {})},
    "canvas-branch": {
        "Check": ("if", {"conditions": tree(condition("${card.title}", "equals", "Urgent"))}),
        "Yes": ("set", {}),
        "No": ("set", {}),
    },
}


def test_every_example_of_the_notation_page_is_built_by_this_test() -> None:
    assert set(EXAMPLES) == set(NOTATION_SPECS) | {"canvas-pipeline"}


@pytest.mark.parametrize("name", sorted(NOTATION_SPECS))
def test_an_action_example_of_the_notation_gives_the_output_the_page_states(
    name: str, client: TestClient
) -> None:
    action = build_action(client, EXAMPLES[name], NOTATION_SPECS[name], name)
    run = run_action(client, action, title="Item")
    assert check_observed(EXAMPLES[name], run) == 1
    if name == "canvas-branch":
        assert [step["node_name"] for step in run["node_results"]] == [
            "Trigger",
            "Check",
            "No",
            "Output",
        ], "Yes has no step"
        page_has("graph-editor-notation", "the title `Item`", "has no step")


def test_the_pipeline_example_of_the_notation_is_the_wiring_of_a_pipeline_with_one_stage(
    client: TestClient,
) -> None:
    lines = wiring(EXAMPLES["canvas-pipeline"].code)
    pipeline = post(client, "/api/pipelines", name="Notation")
    stage = node(client, pipeline, "stage", name="Build")
    action = node(client, pipeline, "action", stage_id=stage["id"], x=24, y=48)
    link(client, pipeline, action, build_definition(client, "Compile"))
    shown = {
        "Trigger": kind_of(client, pipeline, "trigger"),
        "Complete": kind_of(client, pipeline, "complete"),
        "Build": stage,
        "Compile": action,
    }
    for source, source_port, target, target_port in lines:
        connect(client, pipeline, shown[source], source_port, shown[target], target_port)
    graph = client.get(graph_url(pipeline)).json()
    names = {n["id"]: (n["definition_name"] or n["name"]) for n in graph["nodes"]}
    stored = [
        (names[e["source_id"]], e["source_port"], names[e["target_id"]], e["target_port"])
        for e in graph["edges"]
    ]
    assert sorted(stored) == sorted(lines)
    assert len(lines) == 4


def test_every_line_of_the_table_of_the_notation_page_is_accepted_by_the_application(
    client: TestClient,
) -> None:
    table = (
        TEXTS["graph-editor-notation"]
        .split("## From a line to the canvas")[1]
        .split("## An example: one node")[0]
    )
    lines = list(dict.fromkeys(re.findall(r"`([^`]+?)\.([a-z_]+) -> ([^`]+?)\.([a-z_]+)`", table)))
    kinds = {
        "Say": "set", "Check": "if", "Yes": "set", "No": "set", "Fetch": "http", "Handle": "set", "Search": "http_tool",
        "Helper": "agent", "Each": "for_each", "Work": "set",
    }  # fmt: skip
    action = post(client, "/api/actions", name="Table")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    shown = {
        "Trigger": kind_of(client, action, "trigger"),
        "Output": kind_of(client, action, "output"),
    }
    for name, kind in kinds.items():
        shown[name] = node(client, action, kind, name=name)
    accepted = [line for line in lines if line[0] in shown and line[2] in shown]
    for source, source_port, target, target_port in accepted:
        connect(client, action, shown[source], source_port, shown[target], target_port)
    assert len(accepted) == 10, (
        "the stage row names nodes of a pipeline and is built by the test of the example"
    )
    stored = client.get(graph_url(action)).json()["edges"]
    assert len(stored) == 10
    # a port written by its label names no port
    assert (
        _refusal(client, action, shown["Check"], "Pass", shown["Yes"], "Input")
        == "A if has no output 'Pass'"
    )
    page_has("graph-editor-notation", "`Check.Pass -> Yes.Input` names no port")
    # the same output twice: the second line replaces the first
    connect(client, action, shown["Say"], "pass", shown["Yes"], "in")
    from_say = [
        e
        for e in client.get(graph_url(action)).json()["edges"]
        if e["source_id"] == shown["Say"]["id"]
    ]
    assert [e["target_id"] for e in from_say] == [shown["Yes"]["id"]], (
        "Say.pass left Output.pass for Yes.in"
    )
    page_has("graph-editor-notation", "replaces the first")
    # an error exit is there only with the setting
    plain = node(client, action, "http", name="Plain")
    assert _refusal(client, action, plain, "fail", shown["Handle"], "in") == (
        "The error output of 'Plain' is off: set 'If the node fails' to 'Error output' first"
    )
    page_has(
        "graph-editor-notation",
        "The error output of 'Fetch' is off: set 'If the node fails' to 'Error output' first",
    )


def test_the_notation_splits_at_the_last_dot() -> None:
    assert wiring("My.node.pass -> Out.put.in") == [("My.node", "pass", "Out.put", "in")]
    page_has("graph-editor-notation", "The port is what stands after the last dot")
