"""The Edit Fields node in its modes: Mapping (the line text), JSON (the top-level keys become variables) and Markdown (one variable with a chosen name).

Content that does not fit the variables of the run (``VARS_LIMIT_BYTES`` for all of them, ``MAX_VARS`` for one node) is never a failure for
its size, and every field keeps its own variable (ADR-140, ADR-142 third pass): the longest values are files of the node and the variable and ``data.NAME``
hold the marker of the file, which every reader resolves to the whole value (``tests/test_edit_fields_values_transparent.py``). Only content that does not
fit even as markers is the file ``json.json`` / ``text.md`` with no variable. Text is accepted up to ``BODY_MAX_LENGTH``.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.engine.context import (
    MAX_VARS,
    VARS_LIMIT_BYTES,
    NodeIndex,
    RunContext,
    RunView,
)
from openartifact.engine.fields import (
    DATA_COPY_LIMIT_BYTES,
    JSON_FILE,
    MARKDOWN_FILE,
    FieldsError,
    mode_of,
    parse_json_fields,
    run_set,
    variable_names,
)
from openartifact.engine.results import FileLimits, NodeResult
from openartifact.graph.node_types import SettingError, node_type
from openartifact.schemas_common import BODY_MAX_LENGTH
from tests.helpers import (
    connect,
    graph_url,
    kind_of,
    make_task,
    node,
    post,
    wait_for_run,
)
from tests.script_support import chain
from tests.test_assistant_tools_graph_edit import action, api, llm, ok, refused

__all__ = ["action", "api", "llm"]

# the compact JSON text of {"note": "<text>"} is 11 characters longer than the text: the most that fits is VARS_LIMIT_BYTES
FITS = VARS_LIMIT_BYTES - len('{"note":""}')


def _view(**variables: Any) -> RunView:
    context = RunContext({"vars": variables, "card": {"tier": "gold"}})
    context.record(
        {"name": "Fetch", "kind": "http"},
        NodeResult("pass", output='He said "hi"\nand left', data={"n": 3}),
        "pass",
    )
    graph = {"name": "A", "nodes": [{"id": "f", "kind": "http", "name": "Fetch"}]}
    return RunView(
        context, NodeIndex.of_graphs([graph]), keeps_files=True
    )  # the step of a run keeps the files of its node


def _json(document: Any) -> dict[str, Any]:
    return {"mode": "json", "json": json.dumps(document)}


def _markdown(text: str, name: str = "note") -> dict[str, Any]:
    return {"mode": "markdown", "markdown_name": name, "markdown": text}


# ── the mode of a node ───────────────────────────────────────────────


def test_a_node_without_a_mode_is_a_mapping_node() -> None:
    assert mode_of({}) == "mapping" and mode_of({"fields": "a = 1"}) == "mapping"
    assert mode_of({"mode": None}) == "mapping"
    assert mode_of({"mode": "json"}) == "json" and mode_of({"mode": "markdown"}) == "markdown"
    result = run_set({"fields": "a = 1"}, _view())
    assert result.variables == {"a": "1"} and result.data == {"a": "1"}


def test_an_unknown_mode_fails_the_node_and_names_the_modes() -> None:
    result = run_set({"mode": "yaml", "fields": "a = 1"}, _view())
    assert result.outcome == "fail" and result.error_kind == "invalid_input"
    assert result.reason == "Unknown mode 'yaml': use mapping, json or markdown"


# ── the one rule for what fits ───────────────────────────────────────


def test_what_fits_the_variables_is_decided_in_bytes_of_all_variables_at_the_boundary() -> None:
    from openartifact.engine.context import fits_variables

    assert fits_variables({}, {"note": "a" * FITS}) is True
    assert fits_variables({}, {"note": "a" * (FITS + 1)}) is False
    # the variables that are there count too, and a name that is set again replaces its old value
    assert fits_variables({"other": "b" * 100}, {"note": "a" * (FITS - 100 - len(',"other":""'))})
    assert not fits_variables({"other": "b" * 100}, {"note": "a" * (FITS - 100)})
    assert fits_variables({"note": "b" * 40000}, {"note": "a" * FITS}) is True
    # bytes, not characters
    assert fits_variables({}, {"note": "é" * ((FITS) // 2)}) is True
    assert fits_variables({}, {"note": "é" * ((FITS) // 2 + 1)}) is False
    # the number of variables of one node is part of the budget
    assert fits_variables({}, {f"v{n}": 1 for n in range(MAX_VARS)}) is True
    assert fits_variables({}, {f"v{n}": 1 for n in range(MAX_VARS + 1)}) is False


# ── Markdown mode ────────────────────────────────────────────────────


def test_markdown_is_one_variable_with_the_chosen_name_and_the_references_filled() -> None:
    text = "# Report\n\n${node.Fetch.output}\n\nTier: ${card.tier}, again: ${var.earlier}"
    result = run_set(_markdown(text, "report"), _view(earlier="x"))
    expected = '# Report\n\nHe said "hi"\nand left\n\nTier: gold, again: x'
    assert result.outcome == "pass"
    assert result.variables == {"report": expected}
    assert result.data == {"report": expected}, "data.NAME for what is a variable"
    assert result.output == expected
    assert result.files == [] and result.reason is None


def test_markdown_text_that_fits_to_the_last_byte_is_a_variable_and_one_byte_more_is_a_file_behind_the_variable() -> (
    None
):
    """Was ``..._and_one_byte_more_is_a_file``: no variable was set for the text one byte over. The variable is still the text's, it holds the marker of the file."""
    fits = run_set(_markdown("a" * FITS), _view())
    assert fits.variables == {"note": "a" * FITS} and fits.files == []
    over = run_set(_markdown("a" * (FITS + 1)), _view(), node_id="n-1")
    assert over.outcome == "pass"
    mark = {"spilled_to_file": MARKDOWN_FILE, "characters": FITS + 1}
    assert over.variables == {"note": {**mark, "node": "n-1"}}, (
        "the variable is the text, as a marker"
    )
    assert over.data == {"note": mark}, "data.NAME holds the standard marker"
    assert [(f.path, f.content) for f in over.files] == [(MARKDOWN_FILE, "a" * (FITS + 1))]
    listed = [
        {
            "path": MARKDOWN_FILE,
            "size": FITS + 1,
            "sha256": hashlib.sha256(b"a" * (FITS + 1)).hexdigest(),
        }
    ]
    assert (over.detail or {})["files"] == listed
    assert over.reason is not None and over.reason.startswith("Note: ")
    assert "note (" in over.reason and "${var.NAME}" in over.reason
    assert "file:" not in over.reason, "the note never tells the user to read the file"
    assert "a" * 50 not in over.reason and "a" * 50 not in str(over.detail), "never the text"
    assert over.output == "a" * (FITS + 1), "the output is the whole text, as for a short one"


def test_the_variables_already_set_count_when_markdown_is_asked_to_fit() -> None:
    result = run_set(_markdown("a" * 1000), _view(big="b" * (FITS - 500)), node_id="n-1")
    assert (
        result.variables is not None
        and result.variables["note"]["spilled_to_file"] == MARKDOWN_FILE
    )
    assert [f.path for f in result.files] == [MARKDOWN_FILE]


def test_the_note_of_a_file_names_the_value_and_how_it_is_read_and_not_the_file_reference() -> None:
    """Was ``test_the_note_of_a_file_names_the_node_and_the_reference_that_reads_it``: the note told the user to read ``${node:NAME.file:text.md}``."""
    result = run_set(_markdown("a" * (FITS + 1)), _view(), name="Report text")
    assert result.reason is not None
    assert "file:" not in result.reason and "Report text" not in result.reason
    assert f"{VARS_LIMIT_BYTES // 1024} KiB for all of them" in result.reason
    assert f"note ({FITS + 1:,} characters)" in result.reason and "${var.NAME}" in result.reason


def test_content_that_fits_not_even_as_markers_is_the_file_with_no_variable_and_the_note_names_it() -> (
    None
):
    """The one case left of ADR-140: the variables of the run are so full that not even the marker of the text fits."""
    full = run_set(_markdown("a" * 1000), _view(big="b" * (FITS - 20)), name="Report text")
    assert full.outcome == "pass" and full.variables is None
    assert [f.path for f in full.files] == [MARKDOWN_FILE]
    assert full.reason is not None and "no variable is set" in full.reason
    assert "${node:Report text.file:text.md}" in full.reason


def test_markdown_up_to_the_size_rule_is_accepted_when_the_node_is_saved() -> None:
    kind = node_type("set")
    stored = kind.merge_config(None, {"mode": "markdown", "markdown": "a" * BODY_MAX_LENGTH})
    assert len(stored["markdown"]) == BODY_MAX_LENGTH
    with pytest.raises(SettingError, match="'markdown' is too long"):
        kind.merge_config(None, {"markdown": "a" * (BODY_MAX_LENGTH + 1)})


@pytest.mark.parametrize(
    ("config", "reason"),
    [
        ({"mode": "markdown", "markdown": "x"}, "No variable name is set for the text"),
        (
            {"mode": "markdown", "markdown_name": "Bad", "markdown": "x"},
            "'Bad' is not a variable name",
        ),
        (
            {"mode": "markdown", "markdown_name": "note", "markdown": "${var.nope}"},
            "Text: ${var.nope}: variable 'nope' is not set",
        ),
        (
            {"mode": "markdown", "markdown_name": "note", "markdown": "k ${secret:KEY}"},
            "${secret:NAME} cannot be a field",
        ),
    ],
)
def test_markdown_that_cannot_be_set_fails_the_node_and_sets_nothing(
    config: dict[str, Any], reason: str
) -> None:
    result = run_set(config, _view())
    assert result.outcome == "fail" and str(result.reason).startswith(reason)
    assert result.variables is None and result.files == []


def test_a_markdown_text_the_reference_makes_longer_than_a_file_may_be_fails_and_says_so() -> None:
    limits = FileLimits(max_file_bytes=FITS + 50)
    result = run_set(_markdown("a" * (FITS + 40) + "${node.Fetch.output}"), _view(), files=limits)
    assert result.outcome == "fail" and result.error_kind == "invalid_input"
    assert result.reason is not None and result.reason.startswith("The text is")
    assert f"longer than the {FITS + 50} bytes a file may have" in result.reason


# ── JSON mode ────────────────────────────────────────────────────────


def test_top_level_keys_become_variables_and_nested_values_stay_objects_and_lists() -> None:
    document = {"my_key": "v", "n": 3, "config": {"key": [1, {"deep": True}], "none": None}}
    result = run_set(_json(document), _view())
    assert result.outcome == "pass" and result.variables == document
    assert result.data == document, "data.NAME for every key of the top level"
    assert result.output == json.dumps(document, separators=(",", ":"))
    assert result.files == [] and result.reason is None


def test_a_reference_in_a_text_value_is_filled_in_and_the_result_is_still_valid_json() -> None:
    # the output holds a quote and a line break: put into the text as it is, the JSON would be broken
    document = {"said": "He: ${node.Fetch.output}!", "list": ["${card.tier}", 1], "n": "${var.k}"}
    result = run_set(_json(document), _view(k="a\\b"))
    assert result.variables == {
        "said": 'He: He said "hi"\nand left!',
        "list": ["gold", 1],
        "n": "a\\b",
    }
    assert json.loads(result.output) == result.variables


def test_a_key_is_not_filled_in_and_not_renamed() -> None:
    result = run_set({"mode": "json", "json": '{"${var.k}": 1}'}, _view(k="x"))
    assert result.outcome == "fail"
    assert result.reason is not None and result.reason.startswith("The key '${var.k}' at $.")


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('{"MyField": 1}', "The key 'MyField' at $.MyField is not a variable name"),
        ('{"ok": 1, "a-b": 2}', "The key 'a-b' at $.a-b is not a variable name"),
        ('{"1st": 1}', "The key '1st' at $.1st is not a variable name"),
        ('{"a": 1, "a": 2}', "The key 'a' at $.a is set twice"),
        ('{"a": {"b": 1, "b": 2}}', "The key 'b' at $.a.b is set twice"),
        ("[1, 2]", "The JSON must be an object"),
        ('"text"', "The JSON must be an object"),
        ('{"a": NaN}', "The JSON is not valid: NaN is not allowed, write a number"),
        ('{\n  "a": 1,\n  "b": }', "The JSON is not valid (line 3, column 8): Expecting value"),
        ('{"a": "${secret:KEY}"}', "${secret:NAME} cannot be a field"),
    ],
)
def test_a_wrong_json_text_says_what_and_where_and_the_same_rule_holds_when_it_is_saved(
    text: str, message: str
) -> None:
    with pytest.raises(FieldsError, match=re.escape(message)):
        parse_json_fields(text)
    with pytest.raises(SettingError, match=re.escape(message)):
        node_type("set").merge_config(None, {"json": text})
    result = run_set({"mode": "json", "json": text}, _view())
    assert result.outcome == "fail" and str(result.reason).startswith(message)
    assert result.variables is None and result.error_kind == "invalid_input"


def test_an_empty_json_text_is_saved_and_fails_when_the_node_runs() -> None:
    assert node_type("set").merge_config(None, {"json": ""}) == {"json": ""}
    assert node_type("set").merge_config(None, {"json": "{}"}) == {"json": "{}"}
    with pytest.raises(FieldsError, match="The JSON is empty: write an object"):
        parse_json_fields("  ")
    assert parse_json_fields("{}") == {}
    empty = run_set({"mode": "json", "json": " "}, _view())
    assert empty.outcome == "fail" and empty.reason == "The JSON is empty: write an object"
    none = run_set({"mode": "json", "json": "{}"}, _view())
    assert none.outcome == "fail" and none.reason == "No field is set"


def test_a_reference_that_cannot_be_filled_names_the_path_of_the_value() -> None:
    result = run_set(_json({"a": {"b": ["x", "${var.nope}"]}}), _view())
    assert result.outcome == "fail"
    assert result.reason == "Value at $.a.b[1]: ${var.nope}: variable 'nope' is not set"


def test_json_nested_deeper_than_a_variable_may_be_fails_whatever_its_size() -> None:
    result = run_set(_json({"deep": [[[[1]]]]}), _view())
    assert result.outcome == "fail" and str(result.reason).startswith(
        "Invalid fields: variable 'deep':"
    )


def test_json_that_fits_to_the_last_byte_is_variables_and_one_byte_more_leaves_the_long_value_in_a_file() -> (
    None
):
    """Was ``..._and_one_byte_more_is_one_file``: the whole document became ``json.json`` and no variable was set."""
    fits = run_set(_json({"note": "a" * FITS}), _view())
    assert fits.variables == {"note": "a" * FITS} and fits.files == []
    over = run_set(_json({"note": "a" * (FITS + 1), "n": 1}), _view(), name="Config", node_id="n-1")
    assert over.outcome == "pass"
    assert over.variables == {
        "note": {"spilled_to_file": "field_note.md", "characters": FITS + 1, "node": "n-1"},
        "n": 1,
    }, "every key is a variable; only the long value is a marker"
    [file] = over.files
    assert (file.path, file.content) == ("field_note.md", "a" * (FITS + 1))
    assert over.data == {
        "note": {"spilled_to_file": "field_note.md", "characters": FITS + 1},
        "n": 1,
    }
    assert (over.detail or {})["files"] == [
        {
            "path": "field_note.md",
            "size": len(file.content.encode()),
            "sha256": hashlib.sha256(file.content.encode()).hexdigest(),
        }
    ]
    assert over.reason is not None and "file:" not in over.reason and "Config" not in over.reason
    assert over.output == json.dumps({"note": "a" * (FITS + 1), "n": 1}, separators=(",", ":"))


def test_more_keys_than_a_node_may_set_is_a_file_too_never_a_failure() -> None:
    """Still the whole document in ``json.json``: a variable for each of more than 100 keys is what a node may not set, a marker would not change it."""
    document = {f"v{n}": n for n in range(MAX_VARS + 1)}
    result = run_set(_json(document), _view())
    assert result.outcome == "pass" and result.variables is None
    assert [f.path for f in result.files] == [JSON_FILE]
    assert json.loads(result.files[0].content) == document
    assert run_set(_json({f"v{n}": n for n in range(MAX_VARS)}), _view()).files == []


def test_the_file_holds_the_text_after_the_references_are_filled_in() -> None:
    """The long value is the file ``field_big.md`` with its references filled in; the short one with a reference stays a variable (it was one file for both)."""
    result = run_set(_json({"big": "a" * FITS, "said": "${node.Fetch.output}"}), _view())
    assert result.variables is not None and result.variables["said"] == 'He said "hi"\nand left'
    assert result.variables["big"]["spilled_to_file"] == "field_big.md"
    [file] = result.files
    assert file.path == "field_big.md" and file.content == "a" * FITS
    filled = run_set(_json({"big": "a" * FITS + "${node.Fetch.output}"}), _view())
    assert filled.files[0].content == "a" * FITS + 'He said "hi"\nand left'


def test_data_holds_every_value_that_is_a_variable_up_to_the_size_of_the_variables() -> None:
    """ADR-142, second pass: the copy in ``data`` is as large as the variables of the run may be (the context sheds the data of an older node and a reference reads it whole)."""
    small = run_set(_json({"a": "x" * 100}), _view())
    assert small.data == {"a": "x" * 100} and small.reason is None
    assert DATA_COPY_LIMIT_BYTES == VARS_LIMIT_BYTES
    value = "x" * (DATA_COPY_LIMIT_BYTES - 64)
    middle = run_set(_json({"a": value}), _view())
    assert middle.variables == {"a": value} and middle.files == []
    assert middle.data == {"a": value}, "a value of 31 KiB is also the data of the node"
    assert middle.reason is None
    text = run_set(_markdown(value), _view())
    assert text.variables == {"note": value} and text.data == {"note": value}


def test_a_field_of_the_standard_length_in_the_mapping_mode_keeps_its_variable_and_the_short_ones_theirs() -> (
    None
):
    """Was ``..._is_a_file_never_a_failure`` and asserted the wrong thing (card: ``${var.short}`` broke because another field got long): no variable at
    all was set, all values were the file ``json.json`` and the reason told the user to read ``${node:Config.file:json.json}``."""
    body = "😀" * 100_000
    config = {"fields": "short = ok\nbody = ${card.body}"}
    view = RunView(RunContext({"card": {"body": body}}), keeps_files=True)
    result = run_set(config, view, name="Config", node_id="n-1")
    assert result.outcome == "pass", result.reason
    assert result.variables is not None
    assert result.variables["short"] == "ok", (
        "a short field stays a variable whatever another one is"
    )
    assert result.variables["body"] == {
        "spilled_to_file": "field_body.md",
        "characters": 100_000,
        "node": "n-1",
    }
    assert result.data == {
        "short": "ok",
        "body": {"spilled_to_file": "field_body.md", "characters": 100_000},
    }
    assert [(f.path, f.content) for f in result.files] == [("field_body.md", body)]
    assert (
        result.reason is not None
        and "file:" not in result.reason
        and "json.json" not in result.reason
    )


def test_a_value_that_is_not_a_text_is_a_json_file_and_every_other_field_is_untouched() -> None:
    items = [f"item {n}: " + "x" * 300 for n in range(120)]  # 38 KB as compact JSON
    config = {"fields": f"flag: boolean = true\nitems: json = {json.dumps(items)}\nn: number = 3"}
    result = run_set(config, _view(), node_id="n-1")
    assert result.outcome == "pass" and result.variables is not None
    assert result.variables["flag"] is True and result.variables["n"] == 3
    [file] = result.files
    assert file.path == "field_items.json" and json.loads(file.content) == items
    assert result.variables["items"]["spilled_to_file"] == "field_items.json"


def test_only_as_many_values_as_it_takes_leave_the_variables_longest_first() -> None:
    fields = "\n".join(f"v{n} = {'x' * (11_000 + n)}" for n in range(3))  # 33 KB: one has to go
    result = run_set({"fields": fields}, _view(), node_id="n-1")
    assert [f.path for f in result.files] == ["field_v2.md"], "the longest leaves, the others stay"
    assert result.variables is not None
    assert result.variables["v0"] == "x" * 11_000 and result.variables["v1"] == "x" * 11_001
    more = "\n".join(f"v{n} = {'x' * 20_000}" for n in range(3))
    both = run_set({"fields": more}, _view(), node_id="n-1")
    assert len(both.files) == 2 and both.variables is not None
    assert sum(isinstance(v, str) for v in both.variables.values()) == 1, (
        "two had to leave, one fits"
    )


def test_a_value_longer_than_a_file_may_be_fails_and_names_the_field() -> None:
    limits = FileLimits(max_file_bytes=20_000)
    result = run_set({"fields": "short = ok\nbody = " + "x" * 40_000}, _view(), files=limits)
    assert result.outcome == "fail" and result.error_kind == "invalid_input"
    assert (
        result.reason
        == "The field 'body' is 40000 bytes, longer than the 20000 bytes a file may have"
    )


def test_where_the_files_of_the_node_are_not_kept_a_long_value_fails_and_says_so() -> None:
    """The action of a guard keeps no files (``RunView.keeps_files``): a long value there fails instead of being lost, as the Artifact node does."""
    view = RunView(RunContext({"card": {"tier": "gold"}}))
    result = run_set({"fields": "body = " + "x" * 40_000}, view)
    assert result.outcome == "fail" and result.error_kind == "limit_reached"
    assert result.reason is not None and "are not kept here" in result.reason
    assert result.variables is None and result.files == []
    short = run_set({"fields": "body = ok"}, view)
    assert short.outcome == "pass" and short.variables == {"body": "ok"}


# ── the names a node sets (what the check and the editor suggest) ────


def test_the_names_a_node_sets_follow_its_mode() -> None:
    assert variable_names({"fields": "a = 1\nb = 2"}) == ["a", "b"]
    assert variable_names({"mode": "mapping", "fields": "a = 1", "json": '{"x": 1}'}) == ["a"]
    assert variable_names(_json({"x": 1, "y": {"z": 2}})) == ["x", "y"]
    assert variable_names({"mode": "json", "json": '{"x": 1, "Bad": 2}'}) == []
    assert variable_names({"mode": "json", "json": "{"}) == []
    assert variable_names(_markdown("t", "report")) == ["report"]
    assert variable_names({"mode": "markdown", "markdown_name": "Bad"}) == []
    assert variable_names({"mode": "markdown", "fields": "a = 1"}) == []


# ── the description of the kind ──────────────────────────────────────


def test_the_kind_describes_its_modes_and_the_size_rule(client: TestClient) -> None:
    described = {t["kind"]: t for t in client.get("/api/node-types").json()}["set"]
    settings = {s["key"]: s for s in described["settings"]}
    assert list(settings)[:5] == ["mode", "fields", "json", "markdown_name", "markdown"]
    assert settings["mode"]["options"] == ["mapping", "json", "markdown"]
    assert settings["mode"]["default"] == "mapping"
    for key, mode in (("fields", "mapping"), ("json", "json"), ("markdown_name", "markdown")):
        assert settings[key]["shown_when"] == {"setting": "mode", "values": [mode]}, key
    assert settings["json"]["type"] == "code" and settings["markdown"]["type"] == "lines"
    assert settings["json"]["max_length"] == settings["markdown"]["max_length"] == BODY_MAX_LENGTH
    assert settings["fields"]["max_length"] == 100000, (
        "the Mapping text has the standard length of a content text"
    )
    assert settings["json"]["references"] == settings["markdown"]["references"] == "context"
    assert described["result_files"] == [JSON_FILE, MARKDOWN_FILE]
    assert described["variables"] == {"setting": "fields", "format": "assignments"}


def test_a_setting_of_another_mode_is_kept_when_the_mode_changes(client: TestClient) -> None:
    action = post(client, "/api/actions", name="Modes")
    made = node(client, action, "set", config={"fields": "a = 1"})
    url = f"{graph_url(action)}/nodes/{made['id']}"
    patched = client.patch(url, json={"config": {"mode": "json", "json": '{"b": 2}'}})
    assert patched.status_code == 200, patched.text
    config = patched.json()["config"]
    assert (config["fields"], config["mode"], config["json"]) == ("a = 1", "json", '{"b": 2}')
    refused = client.patch(url, json={"config": {"mode": "yaml"}})
    assert refused.status_code == 422 and "mode" in refused.text
    broken = client.patch(url, json={"config": {"json": '{"Bad": 1}'}})
    assert (
        broken.status_code == 422 and "The key 'Bad' at $.Bad is not a variable name" in broken.text
    )
    named = client.patch(url, json={"config": {"markdown_name": "Bad"}})
    assert named.status_code == 422 and "'Bad' is not a variable name" in named.text


def test_references_of_the_json_and_markdown_texts_get_the_same_hints_as_the_fields(
    client: TestClient,
) -> None:
    action = post(client, "/api/actions", name="Hints")
    json_node = node(client, action, "set", config=_json({"a": "${node.Nobody.output}"}))
    assert json_node["warnings"] == ['${node.Nobody.output}: no node is named "Nobody"']
    text_node = node(client, action, "set", config=_markdown("see ${node.Nobody.output}"))
    assert text_node["warnings"] == ['${node.Nobody.output}: no node is named "Nobody"']


# ── in a run ─────────────────────────────────────────────────────────


def _run(client: TestClient, pipeline: dict[str, Any]) -> dict[str, Any]:
    task = make_task(client)
    post(client, f"/api/tasks/{task['id']}/run", pipeline_id=pipeline["id"])
    return wait_for_run(client, task, "done", timeout=30)


def _step(run: dict[str, Any], name: str) -> dict[str, Any]:
    return next(r for r in run["node_results"] if r["node_name"] == name)


def _context(client: TestClient, run: dict[str, Any]) -> dict[str, Any]:
    url = f"/api/tasks/{run['task_id']}/executions/{run['execution_id']}/context"
    return client.get(url).json()  # type: ignore[no-any-return]


def test_a_json_node_sets_variables_that_later_nodes_read(client: TestClient) -> None:
    pipeline, definition, made = chain(
        client,
        [
            ("set", _json({"priority": "high", "config": {"limit": 7, "tags": ["a", "b"]}})),
            (
                "set",
                {"fields": "line = ${var.priority}/${var.config.limit}/${node.Fill.data.priority}"},
            ),
        ],
    )
    client.patch(f"{graph_url(definition)}/nodes/{made[0]['id']}", json={"name": "Fill"})
    run = _run(client, pipeline)
    assert [(s["node_name"], s["outcome"]) for s in run["node_results"] if s["kind"] == "set"] == [
        ("Fill", "pass"),
        ("Edit Fields", "pass"),
    ]
    assert _context(client, run)["vars"] == {
        "priority": "high",
        "config": {"limit": 7, "tags": ["a", "b"]},
        "line": "high/7/high",
    }


def test_a_markdown_text_over_the_variables_is_a_file_that_a_later_node_reads(
    client: TestClient,
) -> None:
    """The later node reads the text by the file reference as before (it keeps working) and by the variable, which is what the note tells the user."""
    text = "line of the report\n" * 1900  # 36 100 bytes: more than all variables may hold
    assert len(text.encode()) > VARS_LIMIT_BYTES
    pipeline, definition, made = chain(
        client,
        [
            ("set", _markdown(text, "report")),
            (
                "set",
                lambda before: _json(
                    {"copy": f"${{node:{before[0]['id']}.file:{MARKDOWN_FILE}}}", "n": 1}
                ),
            ),
            ("set", {"fields": "same = ${var.report}\nsize: number = 1"}),
        ],
    )
    for item, label in zip(made, ("Report", "Copy", "Reader"), strict=True):
        client.patch(f"{graph_url(definition)}/nodes/{item['id']}", json={"name": label})
    run = _run(client, pipeline)
    first, second, third = _step(run, "Report"), _step(run, "Copy"), _step(run, "Reader")
    assert [s["outcome"] for s in (first, second, third)] == ["pass", "pass", "pass"]
    context = _context(client, run)
    assert context["vars"]["report"] == {
        "spilled_to_file": MARKDOWN_FILE,
        "characters": len(text),
        "node": made[0]["id"],
    }, "the variable of the text is there, as a marker of the file"
    assert first["reason"].startswith("Note: ") and "${var.NAME}" in first["reason"]
    assert "file:" not in first["reason"]
    # the second node filled the file into its JSON: its copy is as long, so it is a file in turn, and n is a variable of its own
    assert (
        context["vars"]["n"] == 1 and context["vars"]["copy"]["spilled_to_file"] == "field_copy.md"
    )
    assert second["reason"].startswith("Note: ") and "copy (" in second["reason"]
    detail = client.get(
        f"/api/tasks/{run['task_id']}/executions/{run['execution_id']}/steps/{second['id']}"
    ).json()["detail"]
    assert detail["files"][0]["path"] == "field_copy.md"
    assert detail["files"][0]["size"] == len(text.encode()), "the whole text, read from the file"
    # the third node reads the variable: the whole text, read back from the file of the first node and written into a file of its own
    third_detail = client.get(
        f"/api/tasks/{run['task_id']}/executions/{run['execution_id']}/steps/{third['id']}"
    ).json()["detail"]
    assert third_detail["files"][0]["size"] == len(text.encode())
    assert context["vars"]["same"]["characters"] == len(text) and context["vars"]["size"] == 1


# ── the check ────────────────────────────────────────────────────────


def _findings(client: TestClient, graph: dict[str, Any]) -> list[dict[str, Any]]:
    found = client.get(f"/api/actions/{graph['id']}/check").json()["findings"]
    assert isinstance(found, list)
    return found


def _two_nodes(
    client: TestClient, first: dict[str, Any], second: dict[str, Any] | Any
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    action = post(client, "/api/actions", name="Check")
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    one = node(client, action, "set", name="One", config=first)
    two = node(
        client, action, "http", name="Two", config=second(one) if callable(second) else second
    )
    connect(client, action, trigger, "out", one, "in")
    connect(client, action, one, "pass", two, "in")
    connect(client, action, two, "pass", output, "pass")
    return action, [one, two]


def test_a_variable_that_a_json_or_markdown_node_sets_is_known_to_the_check(
    client: TestClient,
) -> None:
    action, _ = _two_nodes(
        client, _json({"token": "t", "other": 1}), {"url": "http://x.test/${var.token}"}
    )
    assert _findings(client, action) == []
    action, _ = _two_nodes(client, _markdown("t", "report"), {"url": "http://x.test/${var.report}"})
    assert _findings(client, action) == []
    action, _ = _two_nodes(client, _json({"token": "t"}), {"url": "http://x.test/${var.report}"})
    assert [f["code"] for f in _findings(client, action)] == ["variable_unknown"]
    # a Mapping node that has an old JSON text in it sets what its mode says
    action, _ = _two_nodes(
        client, {"fields": "a = 1", "json": '{"report": 1}'}, {"url": "http://x.test/${var.report}"}
    )
    assert [f["code"] for f in _findings(client, action)] == ["variable_unknown"]


def test_the_files_of_the_node_can_be_named_and_other_names_are_an_error(
    client: TestClient,
) -> None:
    action, _ = _two_nodes(
        client,
        _markdown("t"),
        lambda one: {"url": f"http://x.test/${{node:{one['id']}.file:{MARKDOWN_FILE}}}"},
    )
    assert _findings(client, action) == []
    action, _ = _two_nodes(
        client,
        _markdown("t"),
        lambda one: {"url": f"http://x.test/${{node:{one['id']}.file:a.txt}}"},
    )
    [finding] = _findings(client, action)
    assert (
        finding["code"] == "node_no_files"
        and "returns only the file json.json, text.md" in finding["message"]
    )


def test_a_node_whose_mode_has_no_usable_content_is_an_error_of_the_check(
    client: TestClient,
) -> None:
    action, _ = _two_nodes(
        client, {"mode": "markdown", "markdown": "text"}, {"url": "http://x.test"}
    )
    [finding] = _findings(client, action)
    assert (finding["level"], finding["code"], finding["node_name"]) == (
        "error",
        "edit_fields_invalid",
        "One",
    )
    assert finding["message"] == "No variable name is set for the text"
    action, _ = _two_nodes(client, {"mode": "json"}, {"url": "http://x.test"})
    [finding] = _findings(client, action)
    assert finding["code"] == "edit_fields_invalid"
    assert finding["message"] == "The JSON is empty: write an object"
    action, _ = _two_nodes(client, {"fields": "a = 1"}, {"url": "http://x.test"})
    assert _findings(client, action) == [], "a Mapping node is checked as before"


# ── a variable that holds an object or a list ────────────────────────


def test_a_reference_reads_into_a_variable_that_is_an_object_or_a_list() -> None:
    from openartifact.engine.context import ContextError, Reference, parse

    assert parse("var.config.key") == Reference("var", "config", "", ("key",))
    assert parse("var.my_key") == Reference("var", "my_key")
    view = _view(config={"key": "v", "list": [{"n": 1}, 2], "n": 5})
    assert view.render("${var.config.key} ${var.config.list.0.n} ${var.config.list.1}") == "v 1 2"
    assert view.render("${var.config.list.length}") == "2"
    assert view.render("${var.config}") == '{"key":"v","list":[{"n":1},2],"n":5}'
    with pytest.raises(ContextError, match="the variable 'config' has no 'nope'"):
        view.render("${var.config.nope}")
    with pytest.raises(ContextError, match="the variable 'text' has no 'x'"):
        _view(text="plain").render("${var.text.x}")


# ── the assistant ────────────────────────────────────────────────────


def test_the_assistant_writes_the_modes_checked_like_the_editor_and_reads_them_back(
    api: TestClient, action: dict[str, Any]
) -> None:
    made = ok(
        api,
        "add_node",
        {
            "graph": "Triage",
            "kind": "set",
            "name": "Prepare",
            "config": {"mode": "json", "json": '{"priority": "high"}'},
        },
    )
    assert made["node"]["config"]["mode"] == "json"
    read = next(
        n for n in ok(api, "get_graph", {"graph": "Triage"})["nodes"] if n["name"] == "Prepare"
    )
    assert (read["config"]["mode"], read["config"]["json"]) == ("json", '{"priority": "high"}')
    refused(
        api,
        "update_node",
        {"graph": "Triage", "node": "Prepare", "config": {"json": '{"Priority": "high"}'}},
        "The key 'Priority' at $.Priority is not a variable name",
    )
    changed = ok(
        api,
        "update_node",
        {
            "graph": "Triage",
            "node": "Prepare",
            "config": {"mode": "markdown", "markdown_name": "report", "markdown": "# ${var.x}"},
        },
    )
    assert sorted(changed["changed"]) == ["markdown", "markdown_name", "mode"]
    assert changed["node"]["config"]["json"] == '{"priority": "high"}', (
        "the text of the other mode stays"
    )
    refused(
        api,
        "update_node",
        {"graph": "Triage", "node": "Prepare", "config": {"mode": "yaml"}},
        "'mode' must be one of: mapping, json, markdown",
    )
