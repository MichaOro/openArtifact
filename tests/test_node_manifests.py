"""The node kinds as YAML manifests (ADR-054): they are valid, what they declare is what the application uses, a bad one is
refused with its file name, and the description the editor gets is kept in a fixture the JS tests read."""

from __future__ import annotations

import json
import os
import re
import typing
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from openartifact.engine import switch_rules
from openartifact.engine.conditions import operators_by_type, parse_tree
from openartifact.graph import manifest
from openartifact.graph.manifest import CLIENT_FUNCTIONS, ManifestError, NodeManifest
from openartifact.graph.node_types import (
    NODE_TYPES,
    SWITCH_RULES,
    TIMER_MAX_SECONDS,
    TIMER_MIN_SECONDS,
    node_type,
)
from openartifact.models import NodeKind

FIXTURE = Path(__file__).parent / "fixtures" / "node-types.json"
PLACEHOLDER_FIXTURE = Path(__file__).parent / "fixtures" / "menu-placeholders.json"


def _write(directory: Path, name: str, data: dict[str, Any]) -> Path:
    path = directory / f"{name}.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def _minimal(**more: Any) -> dict[str, Any]:
    return {"schema": 1, "kind": "timer", "label": "Timer", **more}


def test_every_shipped_manifest_is_valid_and_every_kind_has_one() -> None:
    manifests = manifest.read_all()
    assert {m.kind for m in manifests} == {k.value for k in NodeKind}
    assert [m.kind for m in manifests] == [str(k) for k in NODE_TYPES]  # the order _menu.yaml gives


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (_minimal(behaviour="teleport"), "behaviour"),
        (_minimal(schema=2), "schema 2 is not known"),
        (_minimal(colour="red"), "colour"),
        (
            _minimal(
                settings=[{"key": "x", "label": "X", "type": "text", "check": "no_such_rule"}]
            ),
            "unknown rule",
        ),
        (
            _minimal(settings=[{"key": "x", "label": "X", "type": "text", "section": "middle"}]),
            "section",
        ),
        (_minimal(settings=[{"label": "X"}]), "needs key, label and type"),
        (_minimal(ui={"caption": {"fn": "no_such_fn"}}), "unknown caption function"),
        (_minimal(ui={"caption": {"template": "{x|shout}"}}), "unknown filter"),
        (_minimal(ui={"caption": {"template": "a", "fn": "if_summary"}}), "either template or fn"),
        (
            _minimal(
                ports={"outputs": [{"name": "o", "label": "O", "visible_when": {"fn": "nope"}}]}
            ),
            "unknown function",
        ),
        (_minimal(ports={"outputs": [{"name": "o", "label": "O", "repeat": 3}]}), "{n}"),
    ],
)
def test_a_manifest_that_says_something_unknown_is_refused_with_its_file_name(
    tmp_path: Path, data: dict[str, Any], message: str
) -> None:
    path = _write(tmp_path, "broken", data)
    with pytest.raises(ManifestError, match=r"broken\.yaml") as error:
        manifest.read(path)
    assert message in str(error.value)


def test_a_file_that_is_not_yaml_is_refused_with_its_name(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text("kind: [unclosed", encoding="utf-8")
    with pytest.raises(ManifestError, match=r"bad\.yaml: not valid YAML"):
        manifest.read(path)


def test_a_repeated_block_is_written_out_with_the_number_and_what_only_the_first_has() -> None:
    spec = NodeManifest.model_validate(
        _minimal(
            settings=[
                {
                    "repeat": 3,
                    "settings": [
                        {
                            "key": "v_{n}",
                            "label": "Value",
                            "type": "text",
                            "group": "Row {n}",
                            "first": {"help": "Said once"},
                        },
                        {
                            "key": "o_{n}",
                            "label": "Op",
                            "type": "select",
                            "options": ["a"],
                            "group": "Row {n}",
                        },
                    ],
                }
            ]
        )
    )
    expanded = manifest.expand_settings(spec.settings, {})
    assert [s["key"] for s in expanded] == ["v_1", "o_1", "v_2", "o_2", "v_3", "o_3"]
    assert [s.get("group") for s in expanded[:3]] == ["Row 1", "Row 1", "Row 2"]
    assert [s.get("help") for s in expanded if s["key"].startswith("v_")] == [
        "Said once",
        None,
        None,
    ]


def test_a_shared_setting_is_filled_in_and_what_is_given_beside_it_wins() -> None:
    shared = {
        "op": {
            "key": "op",
            "label": "Operator",
            "type": "select",
            "options": ["a", "b"],
            "default": "a",
        }
    }
    spec = NodeManifest.model_validate(
        _minimal(settings=[{"use": "op", "key": "op_2", "label": "Second"}])
    )
    (only,) = manifest.expand_settings(spec.settings, shared)
    assert (only["key"], only["label"], only["options"], only["default"]) == (
        "op_2",
        "Second",
        ["a", "b"],
        "a",
    )
    unknown = NodeManifest.model_validate(_minimal(settings=[{"use": "missing"}]))
    with pytest.raises(ValueError, match="no shared setting named 'missing'"):
        manifest.expand_settings(unknown.settings, shared)


def test_a_repeated_port_is_written_out() -> None:
    ports = manifest.expand_ports([manifest.PortSpec(name="case_{n}", label="Case {n}", repeat=2)])
    assert [(p.name, p.label) for p in ports] == [("case_1", "Case 1"), ("case_2", "Case 2")]


def test_what_the_python_side_knows_equals_what_the_manifests_declare() -> None:
    timer = {s.key: s for s in node_type(NodeKind.TIMER).settings}["seconds"]
    assert (timer.minimum, timer.maximum) == (TIMER_MIN_SECONDS, TIMER_MAX_SECONDS)
    iff = {s.key: s for s in node_type(NodeKind.IF).settings}
    assert not any(
        k.startswith(("left_", "operator_", "right_")) for k in iff
    )  # the rows are gone (card #450)
    assert iff["conditions"].type == "conditions"
    parse_tree(iff["conditions"].default)  # the default is a tree the module reads
    assert iff["conditions"].describe()["value_types"] == {
        name: [{"name": o.name, "label": o.label, "unary": o.unary} for o in operators]
        for name, operators in operators_by_type().items()
    }
    switch = node_type(NodeKind.SWITCH)
    rules = {s.key: s for s in switch.settings}["rules"]
    assert rules.type == "rules"
    assert [r.id for r in switch_rules.read_rules(rules.default)] == [
        "r1"
    ]  # the default is a list the module reads
    assert len([p for p in switch.outputs if p.name.startswith("case_")]) == SWITCH_RULES
    assert SWITCH_RULES == switch_rules.MAX_RULES == 20
    assert rules.describe()["value_types"] == iff["conditions"].describe()["value_types"]


def test_every_function_a_manifest_names_exists_in_the_list_the_editor_is_checked_against() -> None:
    named: dict[str, set[str]] = {
        "caption": set(),
        "visible": set(),
        "label": set(),
        "size": set(),
        "group_used": set(),
    }
    for m in manifest.read_all():
        if m.ui.caption and m.ui.caption.fn:
            named["caption"].add(m.ui.caption.fn)
        if m.ui.size_fn:
            named["size"].add(m.ui.size_fn)
        if m.ui.group_used_fn:
            named["group_used"].add(m.ui.group_used_fn)
        for port in [*m.ports.inputs, *m.ports.outputs]:
            if port.visible_when and port.visible_when.fn:
                named["visible"].add(port.visible_when.fn)
            if port.label_from:
                named["label"].add(port.label_from)
    for group, names in named.items():
        assert names <= set(CLIENT_FUNCTIONS[group]), (group, names)
    assert any(named.values())  # the Switch and the summaries do use them


def test_the_json_schema_of_a_manifest_can_be_exported() -> None:
    schema = manifest.schema()
    assert schema["title"] == "NodeManifest"
    assert {"schema", "kind", "label"} <= set(schema["required"])
    assert "behaviour" in schema["properties"]


def test_the_menu_clusters_and_the_kind_order_come_from_the_menu_file() -> None:
    assert manifest.menu_groups()[:2] == ["Structure", "AI"]
    flow = [t for t in NODE_TYPES.values() if t.menu and t.menu["group"] == "Flow"]
    # If, Switch, Timer, For Each (card #238), Repeat (card #239) and Wait for children (card #653, ADR-182): each kind of the group has its own place
    assert sorted((t.menu or {})["order"] for t in flow) == [1, 2, 3, 4, 5, 6]
    assert all(
        t.menu is None for t in NODE_TYPES.values() if not t.addable
    )  # what cannot be added has no place in the menu


def test_the_prompts_of_an_agent_node_take_references_so_the_editor_suggests_them() -> None:
    """Card #209: the override of a prompt in the agent node had no ``references``, so typing ``${`` offered nothing."""
    settings = {s.key: s for s in node_type(NodeKind.AGENT).settings}
    assert settings["system_prompt"].references == "prompt"
    assert settings["user_prompt"].references == "prompt"
    assert (
        settings["inputs"].references == "context"
    )  # the mapping reads the run: nodes and variables too


def test_the_agent_node_asks_for_the_missing_branch_only_with_a_branch_and_for_bringing_in_only_with_a_target(
    client: TestClient,
) -> None:
    """ADR-153, update 2026-12-13: what the editor reads, from the answer of ``/api/node-types``; the settings they wait for carry no condition."""
    live = next(e for e in client.get("/api/node-types").json() if e["kind"] == "agent")
    settings = {s["key"]: s for s in live["settings"]}
    assert settings["branch_missing"]["shown_when"] == {"setting": "branch", "set": True}
    assert settings["bring_in"]["shown_when"] == {"setting": "target", "set": True}
    for key in ("repo", "base", "branch", "target", "push", "git_secret", "ext_provider"):
        assert "shown_when" not in settings[key], key


def test_a_value_of_a_setting_that_is_not_shown_is_stored_kept_and_read_like_that_of_every_hidden_setting(
    client: TestClient,
) -> None:
    """The server evaluates no condition (ADR-153): a value written for a hidden setting is accepted, kept when the setting it waits for is
    cleared and answered again, so a draft that was made before the condition reads as it did."""
    action = client.post("/api/actions", json={"name": "Answer"}).json()
    url = f"/api/actions/{action['id']}/nodes"
    made = client.post(
        url,
        json={
            "kind": "agent",
            "name": "Ask",
            "config": {"branch_missing": "fail", "bring_in": True},
        },
    )
    assert made.status_code == 201, made.text
    node = made.json()
    assert (node["config"]["branch_missing"], node["config"]["bring_in"]) == (
        "fail",
        True,
    )  # no Branch, no Target: not shown, stored
    named = client.patch(
        f"{url}/{node['id']}", json={"config": {"branch": "export-csv", "target": "main"}}
    )
    assert named.status_code == 200, named.text
    cleared = client.patch(f"{url}/{node['id']}", json={"config": {"branch": None, "target": None}})
    assert cleared.status_code == 200, cleared.text
    config = next(
        n
        for n in client.get(f"/api/actions/{action['id']}").json()["nodes"]
        if n["id"] == node["id"]
    )["config"]
    assert (config["branch_missing"], config["bring_in"]) == ("fail", True)
    assert config.get("branch") is None and config.get("target") is None


def test_the_description_fixture_of_the_editor_tests_is_the_live_answer(client: TestClient) -> None:
    live = client.get("/api/node-types").json()
    if os.environ.get("UPDATE_FIXTURES"):
        FIXTURE.write_text(json.dumps(live, indent=1, ensure_ascii=False), encoding="utf-8")
    assert json.loads(FIXTURE.read_text(encoding="utf-8")) == live, (
        "run with UPDATE_FIXTURES=1 to write it again"
    )


# ── placeholders of the "+" menu: entries that are no kinds (a place held for something coming) ──────────────


def _menu_dir(tmp_path: Path, placeholders: Any, kinds: tuple[str, ...] = ()) -> Path:
    (tmp_path / "_menu.yaml").write_text(
        yaml.safe_dump(
            {"groups": ["Structure", "Flow"], "kinds": [], "placeholders": placeholders}
        ),
        encoding="utf-8",
    )
    for kind in kinds:
        _write(tmp_path, kind, _minimal(kind=kind))
    return tmp_path


def _entry(**more: Any) -> dict[str, Any]:
    return {
        "key": "guard",
        "label": "Guard",
        "icon": "shield",
        "group": "Structure",
        "order": 3,
        "scopes": ["pipeline"],
        **more,
    }


def test_the_menu_file_holds_a_place_for_guards_and_no_kind_is_behind_it() -> None:
    # Guards exist (ADR-060): the entry is no longer "soon" and both editors offer it: in a pipeline it watches the
    # pipeline, in an action definition the whole action (the nodes have it in their own menu)
    [guard] = manifest.read_placeholders()
    assert (guard.key, guard.label, guard.icon, guard.group, guard.soon) == (
        "guard",
        "Guard",
        "shield",
        "Structure",
        False,
    )
    assert sorted(guard.scopes) == ["action", "pipeline"]
    assert guard.key not in {k.value for k in NodeKind}, "a guard is not a kind of node"
    orders = {
        t.menu["order"]: t.kind
        for t in NODE_TYPES.values()
        if t.menu and t.menu["group"] == "Structure"
    }
    assert orders[1] == "stage" and orders[2] == "pipeline" and guard.order == 3, (
        "right after Pipeline"
    )


def test_a_valid_placeholder_is_read(tmp_path: Path) -> None:
    [spec] = manifest.read_placeholders(_menu_dir(tmp_path, [_entry(soon=False)]))
    assert (spec.key, spec.soon, spec.scopes) == ("guard", False, ["pipeline"])
    (tmp_path / "none").mkdir()
    assert manifest.read_placeholders(_menu_dir(tmp_path / "none", None)) == []


@pytest.mark.parametrize(
    ("entries", "kinds", "message"),
    [
        ([_entry(group="Elsewhere")], (), "unknown cluster 'Elsewhere'"),
        ([_entry(key="timer")], ("timer",), "is a kind or is declared twice"),
        ([_entry(), _entry(label="Again")], (), "is a kind or is declared twice"),
        ([_entry(key="Bad Key")], (), "key"),
        ([_entry(scopes=[])], (), "scopes"),
        ([_entry(scopes=["stage"])], (), "scopes"),
        ([_entry(colour="red")], (), "colour"),
        ([_entry(icon="")], (), "icon"),
    ],
)
def test_a_bad_placeholder_is_refused_with_the_name_of_the_menu_file(
    tmp_path: Path, entries: list[dict[str, Any]], kinds: tuple[str, ...], message: str
) -> None:
    with pytest.raises(ManifestError, match=r"_menu\.yaml: placeholder") as error:
        manifest.read_placeholders(_menu_dir(tmp_path, entries, kinds))
    assert message in str(error.value)


def test_placeholders_are_named_in_the_users_language(monkeypatch: pytest.MonkeyPatch) -> None:
    from openartifact.graph import localize

    assert [p["label"] for p in localize.placeholders("en")] == ["Guard"]
    texts = {"nodes.placeholders.guard.label": "Wächter", "nodes.menu.Structure": "Aufbau"}
    monkeypatch.setattr(localize, "_own", lambda language, key: texts.get(key))
    [guard] = localize.placeholders("de")
    assert (guard["label"], guard["group"]) == ("Wächter", "Aufbau")
    assert guard["group_index"] == 0 and guard["icon"] == "shield" and guard["soon"] is False


def test_the_editor_page_carries_the_placeholders_and_the_fixture_of_the_js_tests_is_that_answer(
    client: TestClient,
) -> None:
    import html
    import re

    page = client.get("/pipelines/anything").text
    carried = re.search(r"data-menu-placeholders='([^']*)'", page)
    assert carried, "the page hands the placeholders to the editor"
    live = json.loads(html.unescape(carried[1]))
    assert [p["key"] for p in live] == ["guard"]
    action_page = client.get("/actions/anything").text
    assert "data-menu-placeholders=" in action_page
    if os.environ.get("UPDATE_FIXTURES"):
        PLACEHOLDER_FIXTURE.write_text(
            json.dumps(live, indent=1, ensure_ascii=False), encoding="utf-8"
        )
    assert json.loads(PLACEHOLDER_FIXTURE.read_text(encoding="utf-8")) == live, (
        "run with UPDATE_FIXTURES=1 to write it again"
    )


def _icon_names() -> set[str]:
    """The names the icon macro knows (``icon_names`` in templates/components/icons.html)."""
    source = (
        Path(manifest.__file__).resolve().parents[1] / "templates" / "components" / "icons.html"
    )
    line = next(
        row for row in source.read_text().splitlines() if "icon_names" in row and "[" in row
    )
    return set(re.findall(r'"([a-z0-9-]+)"', line.split("=", 1)[1]))


def test_every_kind_has_one_glyph_for_the_menus_and_the_glyph_exists() -> None:
    """The "+" menus show a glyph before every kind: the manifest's ``menu_icon`` or else its card icon."""
    known = _icon_names()
    for kind, node in NODE_TYPES.items():
        glyph = node.describe()["menu_icon"]
        assert glyph, f"{kind!s} has no glyph for the menus (menu_icon or ui.icon)"
        assert glyph in known, f"{kind!s}: {glyph!r} is not an icon of icons.html"


def test_a_menu_icon_must_be_a_plain_icon_name(tmp_path: Path) -> None:
    (tmp_path / "bad.yaml").write_text(
        "schema: 1\nkind: code\nlabel: Bad\nmenu_icon: 'Not An Icon'\n"
    )
    with pytest.raises(manifest.ManifestError, match=r"bad\.yaml"):
        manifest.read(tmp_path / "bad.yaml")


# ── one card for every kind: colour, result and timing are data (ADR-054 addendum) ──────────────────


TOKENS_CSS = Path(__file__).parent.parent / "openartifact" / "static" / "css" / "tokens.css"
RESULT_KINDS = {
    "code",
    "script",
    "http",
    "github",
    "postgres",
    "sqlite",
    "artifact",
    "context",
    "handover_tool",
    "set",
    "agent",
    "if",
    "switch",
    "timer",
    "split_list",
    "join_list",
    "for_each",
    "repeat",
    "workbench",  # card #241: it leaves a result (path, size, files)
    "wait_children",  # card #653: it leaves a result (waited, woken_by, wakes, done, total)
}


def test_every_kind_names_the_colour_of_its_card_and_the_token_exists() -> None:
    """The card's colour is the manifest's ``ui.color``, a token ``--node-<name>`` of tokens.css (no CSS per kind)."""
    css = TOKENS_CSS.read_text()
    root = (
        css[: css.index(':root[data-theme="dark"]')] if ':root[data-theme="dark"]' in css else css
    )
    for kind, node in NODE_TYPES.items():
        if str(kind) in {"note"}:
            continue
        color = node.describe()["ui"].get("color")
        assert color, f"{kind!s} names no ui.color"
        token = re.search(rf"--node-{re.escape(color)}:\s*([^;]+);", root)
        assert token, f"{kind!s}: tokens.css has no --node-{color}"
        # it is built from the lane hues, which both themes define, so it follows the theme (no literal colour)
        assert "var(--lane-hue-" in token.group(1), (
            f"--node-{color} is a literal, not a theme colour"
        )


def test_the_kinds_that_leave_a_result_for_later_nodes_say_so() -> None:
    """``produces_result`` replaces the list of kinds the editor kept for the ``${...}`` suggestions."""
    said = {str(k) for k, n in NODE_TYPES.items() if n.describe()["produces_result"]}
    assert said == RESULT_KINDS
    for kind, node in NODE_TYPES.items():
        if node.behaviour in ("flow", "switch"):
            assert node.describe()["produces_result"], f"{kind!s} is a step but leaves no result"


def test_the_list_kinds_say_which_keys_of_their_data_are_lists() -> None:
    """``result_lists`` (card #237) names the keys of ``data`` that are lists, each also one of the keys the kind leaves."""
    split = node_type(NodeKind("split_list")).describe()
    assert split["result_lists"] == ["items"] and "items" in split["result_data"]
    assert node_type(NodeKind("join_list")).describe()["result_lists"] == []
    for kind, node in NODE_TYPES.items():
        assert set(node.result_lists) <= set(node.result_data), str(kind)


def test_result_data_and_variables_are_declared_by_the_kind_not_by_the_editor() -> None:
    artifact = node_type(NodeKind("artifact")).describe()
    assert "comments" in artifact["result_data"]
    postgres = node_type(NodeKind("postgres")).describe()
    assert "rows" in postgres["result_data"]
    assert node_type(NodeKind("code")).describe()["variables"] == {
        "setting": "sets_variables",
        "format": "lines",
    }
    assert node_type(NodeKind("set")).describe()["variables"] == {
        "setting": "fields",
        "format": "assignments",
    }


def test_a_timed_kind_shows_its_duration_in_the_flow_panel() -> None:
    timed = {str(k) for k, n in NODE_TYPES.items() if n.describe()["timed"]}
    assert timed == {
        "code",
        "script",
        "http",
        "github",
        "postgres",
        "sqlite",
        "artifact",
        "context",
        "agent",
        "timer",
    }


def test_a_colour_must_be_a_plain_token_name(tmp_path: Path) -> None:
    (tmp_path / "bad.yaml").write_text(
        "schema: 1\nkind: code\nlabel: Bad\nui:\n  color: 'Not A Token'\n"
    )
    with pytest.raises(manifest.ManifestError, match=r"bad\.yaml"):
        manifest.read(tmp_path / "bad.yaml")


def test_the_hand_over_tool_says_which_setting_defines_its_data() -> None:
    """The editor offers ``${(Name).data.field}`` for each field the node defines; the kind says where they are, the editor names no kind."""
    assert node_type(NodeKind("handover_tool")).describe()["data_fields"] == {"setting": "fields"}
    declared = {str(k) for k, n in NODE_TYPES.items() if n.describe()["data_fields"]}
    # the Code node (ADR-185) names its declared output values and files the same way: the document of a Hand Over Tool is its whole data, a Code node's is a promise
    assert declared == {"handover_tool", "script"}
    assert node_type(NodeKind("script")).describe()["data_fields"] == {
        "setting": "output_values",
        "files": "output_files",
    }


@pytest.mark.parametrize(
    "setting", ["nothing_like_it", "label"], ids=["no setting of the kind", "a text setting"]
)
def test_a_data_fields_declaration_names_an_own_setting_of_the_type_fields(
    tmp_path: Path, setting: str
) -> None:
    _write(
        tmp_path,
        "bad",
        _minimal(
            settings=[
                {"key": "label", "label": "Label", "type": "text"},
                {"key": "fields", "label": "Fields", "type": "fields", "default": []},
            ],
            data_fields={"setting": setting},
        ),
    )
    with pytest.raises(
        manifest.ManifestError,
        match=rf"bad\.yaml: .*data_fields: '{setting}' is no setting of the type fields",
    ):
        manifest.read(tmp_path / "bad.yaml")
    # the same declaration naming the setting of the type fields is valid
    _write(
        tmp_path,
        "good",
        _minimal(
            settings=[{"key": "fields", "label": "Fields", "type": "fields", "default": []}],
            data_fields={"setting": "fields"},
        ),
    )
    assert manifest.read(tmp_path / "good.yaml").data_fields == manifest.DataFieldsSpec(
        setting="fields"
    )


def test_a_variables_declaration_needs_a_known_format(tmp_path: Path) -> None:
    (tmp_path / "bad.yaml").write_text(
        "schema: 1\nkind: code\nlabel: Bad\nvariables:\n  setting: sets_variables\n  format: csv\n"
    )
    with pytest.raises(manifest.ManifestError, match=r"bad\.yaml"):
        manifest.read(tmp_path / "bad.yaml")


def test_a_step_of_every_kind_carries_the_glyph_its_manifest_names() -> None:
    """The history showed the plain action glyph for the steps of GitHub, Postgres and Artifact nodes: the browser kept a list of kinds."""
    from openartifact.engine.schemas import NodeResultRead
    from openartifact.graph.node_types import step_icon

    known = _icon_names()
    for kind in NODE_TYPES:
        glyph = step_icon(str(kind))
        assert glyph in known, f"{kind!s}: {glyph!r} is not an icon of icons.html"
    # what the browser's list said before stays what it is
    old = {
        "code": "code",
        "http": "http",
        "timer": "clock",
        "trigger": "play",
        "output": "check",
        "if": "if",
    }
    old |= {"switch": "switch", "agent": "agent", "set": "pencil"}
    assert {k: step_icon(k) for k in old} == old
    assert (
        step_icon("github") == "github"
        and step_icon("postgres") == "database"
        and step_icon("artifact") == "message"
    )
    assert step_icon("a_kind_from_the_future") is None
    assert NodeResultRead.model_construct(kind="postgres").icon == "database"


def test_no_caption_template_writes_a_node_id_and_every_caption_of_a_card_is_made_from_the_shown_names() -> (
    None
):
    """The line under a card's name shows the node's name where a setting holds a reference by id (ADR-082 addendum 3): the templates
    themselves never contain an id form, and the canvas and the inspector hand the graph's nodes to the caption (the one conversion)."""
    for made in manifest.read_all():
        template = made.ui.caption.template if made.ui.caption else None
        assert template is None or "${node:" not in template, made.kind
    root = Path(__file__).resolve().parents[1] / "openartifact" / "static" / "js" / "editor"
    assert "type.caption(node, this.nodes)" in (root / "canvas.js").read_text()
    assert "type.subtitle(node, this.model.nodes)" in (root / "inspector.js").read_text()


# ── the language of a code text (the syntax check) ───────────────────


def _code_setting(**syntax: Any) -> dict[str, Any]:
    return {"key": "code", "label": "Code", "type": "code", "syntax": syntax}


def _language_setting() -> dict[str, Any]:
    return {"key": "language", "label": "Language", "type": "select", "options": ["sh", "python"]}


def test_the_kinds_that_hold_code_name_the_language_their_text_is_checked_as() -> None:
    def syntax_of(kind: str) -> dict[str, Any] | None:
        (setting,) = [s for s in node_type(kind).settings if s.key == "code"]
        return setting.syntax

    assert syntax_of("code") == {"by": "language"}
    assert syntax_of("code_tool") == {"by": "language"}
    assert syntax_of("script") == {"language": "python"}


def test_the_description_lists_the_languages_that_have_a_checker() -> None:
    (setting,) = [s for s in node_type("code").describe()["settings"] if s["key"] == "code"]
    assert setting["syntax"] == {"by": "language", "languages": ["python", "sh"]}
    others = [s for s in node_type("code").describe()["settings"] if s["key"] != "code"]
    assert all("syntax" not in s for s in others)


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ([_code_setting()], "name either language or by"),
        ([_code_setting(language="python", by="language")], "name either language or by"),
        ([_code_setting(language="cobol")], "no syntax checker for 'cobol'"),
        ([_code_setting(by="language")], "'language' is no setting of the kind"),
        (
            [
                _code_setting(by="language"),
                {"key": "language", "label": "Language", "type": "text"},
            ],
            "'language' is not a select",
        ),
        (
            [{"key": "x", "label": "X", "type": "text", "syntax": {"language": "python"}}],
            "only a code setting has a syntax",
        ),
    ],
)
def test_a_syntax_that_does_not_fit_is_refused_with_the_file_name(
    tmp_path: Path, settings: list[dict[str, Any]], message: str
) -> None:
    path = _write(tmp_path, "broken", _minimal(settings=settings))
    with pytest.raises(ManifestError, match=r"broken\.yaml") as error:
        manifest.read(path)
    assert message in str(error.value)


def test_a_syntax_that_fits_is_read(tmp_path: Path) -> None:
    path = _write(
        tmp_path, "fine", _minimal(settings=[_language_setting(), _code_setting(by="language")])
    )
    assert manifest.read(path).settings[1].syntax.by == "language"  # type: ignore[union-attr]


# ── what the mapping explorer says of the values a kind leaves ───────────────────────────────────────────────


def _descriptions() -> list[dict[str, Any]]:
    return [n.describe() for n in NODE_TYPES.values()]


def test_every_value_a_kind_declares_has_a_text_and_a_type_in_both_languages() -> None:
    """The paths of ``result_data``, the files, the run variables and the standard fields of every kind that leaves a result carry a text and a
    type, and the German text differs from the English one (it is its own entry of the dictionary)."""
    from openartifact.graph.localize import localize

    german = {d["kind"]: d for d in localize(_descriptions(), "de")}
    checked = 0
    for description in _descriptions():
        kind = description["kind"]
        values = {v["path"]: v for v in description["values"]}
        wanted = [f"data.{p}" for p in description["result_data"]]
        wanted += [f"file:{f}" for f in description["result_files"]]
        wanted += ["output", "data"] if description["produces_result"] else []
        wanted += ["var"] if description["variables"] else []
        for path in wanted:
            assert path in values, f"{kind}: no text for {path}"
            entry = values[path]
            assert entry["info"] and entry["type"], f"{kind}: {path} needs an info text and a type"
            assert entry["type"] in typing.get_args(manifest.ValueType), f"{kind}: {path}"
            there = {v["path"]: v for v in german[kind]["values"]}[path]["info"]
            assert there != entry["info"], f"{kind}: {path} has no German text"
            checked += 1
        assert set(description["result_lists"]) <= set(description["result_data"]), kind
    assert checked > 80


COMPLETION = (
    Path(__file__).parent.parent
    / "openartifact"
    / "static"
    / "js"
    / "editor"
    / "reference-completion.js"
)


def test_the_explorer_lists_the_loop_values_the_resolver_resolves() -> None:
    """The editor's list of what ``${loop.NAME}`` can be is a mirror of the resolver's: a name the resolver resolves is listed, and none it would refuse."""
    from openartifact.engine.context import LOOP_NAMES

    source = COMPLETION.read_text(encoding="utf-8")
    loop = re.search(r"const LOOP_DETAILS = \{(.*?)\n\};", source, re.DOTALL)
    assert loop is not None, "the texts of the loop values are not found"
    assert re.findall(r"^  (\w+): \(\) =>", loop[1], re.MULTILINE) == list(LOOP_NAMES)


def test_a_bare_path_in_a_manifest_stays_valid_and_says_nothing_more(tmp_path: Path) -> None:
    """The old form (a list of plain strings) loads as it did; a kind that gives no text has no entry for the explorer."""
    path = _write(
        tmp_path,
        "plain",
        _minimal(
            kind="plain",
            produces_result=True,
            result_data=["rows", "usage.total_tokens"],
            result_files=["output.md"],
        ),
    )
    read = manifest.read(path)
    assert [manifest.value_path(e) for e in read.result_data] == ["rows", "usage.total_tokens"]
    from openartifact.graph.node_types import build

    built = build(read, {}, [])
    assert built.result_data == ("rows", "usage.total_tokens")
    assert built.result_files == ("output.md",)
    assert built.describe()["values"] == []


def test_a_path_may_carry_a_text_and_a_type_next_to_bare_ones(tmp_path: Path) -> None:
    from openartifact.graph.node_types import build

    path = _write(
        tmp_path,
        "mixed",
        _minimal(
            kind="mixed",
            produces_result=True,
            result_data=["plain", {"path": "rows", "info": "The rows.", "type": "list"}],
            result_fields=[{"path": "output", "info": "What it wrote."}],
            result_files=[{"path": "out.md", "info": "The file.", "type": "text"}],
            variables={"setting": "names", "format": "lines", "info": "A variable."},
        ),
    )
    described = build(manifest.read(path), {}, []).describe()
    assert described["result_data"] == ["plain", "rows"]
    assert described["result_files"] == ["out.md"]
    assert described["variables"] == {"setting": "names", "format": "lines"}
    assert described["values"] == [
        {"path": "output", "info": "What it wrote.", "type": None},
        {"path": "data.rows", "info": "The rows.", "type": "list"},
        {"path": "file:out.md", "info": "The file.", "type": "text"},
        {"path": "var", "info": "A variable.", "type": "any"},
    ]


@pytest.mark.parametrize(
    ("more", "message"),
    [
        ({"result_data": [{"path": "rows", "type": "table"}]}, "type"),
        ({"result_data": [{"path": "rows", "colour": "red"}]}, "colour"),
        ({"result_data": ["rows", {"path": "rows", "info": "Twice."}]}, "names a path twice"),
        ({"result_fields": [{"path": "exit_code", "info": "x"}]}, "names no standard field"),
    ],
)
def test_a_bad_value_declaration_is_refused_with_its_file(
    tmp_path: Path, more: dict[str, Any], message: str
) -> None:
    path = _write(tmp_path, "bad", _minimal(kind="bad", **more))
    with pytest.raises(ManifestError, match=rf"bad\.yaml.*{message}"):
        manifest.read(path)
