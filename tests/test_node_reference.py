"""The node reference blocks of the handbook pages are written by ``tools/node_reference.py`` from the manifests the application reads;
a region between the markers cannot drift from the code: this test runs the same comparison on the real handbook, and on temporary pages
for the cases (a drifted region, an unknown kind, a broken marker)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from openartifact.graph.node_types import NodeType

_PATH = Path(__file__).resolve().parents[1] / "tools" / "node_reference.py"
_SPEC = importlib.util.spec_from_file_location("node_reference", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
tool = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(tool)

#: Kinds whose manifest text uses a word the pages do not use: the test is expected to fail for them (strict, so that it says when the
#: manifest changes and the entry can go). A page that holds such a block is named in ALLOWED_FORBIDDEN of tests/test_handbook_pages.py.
KNOWN_BROKEN = {
    "github": "its option labels say 'Review' / 'reviews' (the GitHub object), a word the pages do not use"
}


def _page(kind: str, body: str) -> str:
    return (
        f"---\nid: x\n---\nIntro.\n\n{tool.START.format(kind=kind)}\n{body}{tool.END}\n\nOutro.\n"
    )


def test_the_regions_of_the_real_handbook_match_the_manifests() -> None:
    assert tool.sync(tool.HANDBOOK, write=False) == []


def test_a_size_the_user_sets_is_named_not_its_default_number() -> None:
    """A manifest that writes a size word (``content``, ``whole_value``, ``context_default``) gets the name of the setting in the table, linked
    to the page of the limits; a number stays a number (ADR-178)."""
    block = tool.render("context")
    assert (
        "| Size limit | `size_limit` | size in bytes, 1024 to the [size of a value kept whole](references-limits.md) "
        "| the [default size of a Build Context package](references-limits.md) |" in block
    )
    assert "983040" not in block
    http = tool.render("http_tool")
    assert "whole number, 500 to the [content length](references-limits.md) | 12000 |" in http
    assert "100000" not in tool.render("script")


def test_the_kinds_are_the_ones_the_menu_offers() -> None:
    kinds = tool.kinds()
    assert {"script", "if", "http", "agent", "for_each", "switch"} <= set(kinds)
    assert not {"trigger", "output", "complete", "action"} & set(
        kinds
    )  # fixed or not added from the menu
    assert kinds == sorted(kinds)


def test_the_block_of_the_code_node_has_its_settings_ports_and_result() -> None:
    block = tool.render("script")
    assert "| Setting | Key | Type | Default | Level | What it does |" in block
    # the length of the code is the content length, a size the user sets: the table names it, not its default (ADR-178)
    assert (
        "| Code | `code` | code, up to the [content length](references-limits.md) (python) | empty | Core |"
        in block
    )
    assert (
        "| Timeout (seconds) | `timeout_seconds` | whole number, 1 to 600 | 30 | Optional |"
        in block
    )
    assert (
        "| Output | On Fail | `fail` | only when If the node fails is Error output (`error_output`) |"
        in block
    )
    assert "| Input | Input | `in` | always |" in block
    assert (
        "Keys of its data that the editor suggests when you write a reference to it: `files`."
        in block
    )
    assert "It can return text files that later nodes refer to." in block
    assert not any(line.startswith("#") for line in block.split("\n"))


def test_a_setting_that_is_shown_under_a_condition_says_so_in_words() -> None:
    block = tool.render("github")
    assert "| Repository | `repository` |" in block
    assert (
        "Shown unless Operation is `List organization repositories`, `List user repositories`."
        in block
    )
    assert "Shown only when Operation is `Get review`, `Update review`." in block


def _kind_with(*settings: dict[str, object]) -> NodeType:
    from openartifact.graph import manifest, node_types

    spec = manifest.NodeManifest.model_validate(
        {"schema": 1, "kind": "probe", "label": "Probe", "settings": list(settings)}
    )
    return node_types.build(spec, {}, [])


def _says(setting: dict[str, object]) -> str:
    controller: dict[str, object] = {
        "key": "operator",
        "label": "Operator",
        "type": "select",
        "options": ["Get", "Update", "Remove"],
        "stored_in": "config",
    }
    resource: dict[str, object] = {
        "key": "object",
        "label": "Resource",
        "type": "select",
        "options": ["Body", "Title"],
        "stored_in": "config",
    }
    mine = {"key": "mine", "label": "Mine", "type": "text", "stored_in": "config", **setting}
    node = _kind_with(controller, resource, mine)
    return str(tool._help(node, node.settings[-1]))


def test_a_setting_that_depends_on_two_settings_says_both_in_words() -> None:
    said = _says(
        {
            "shown_when": {
                "setting": "operator",
                "values": ["Update"],
                "and": [{"setting": "object", "values": ["Body", "Title"]}],
            }
        }
    )
    assert said == "Shown only when Operator is `Update` and Resource is `Body`, `Title`."
    said = _says(
        {
            "shown_when": {
                "setting": "operator",
                "values": ["Get", "Update"],
                "and": [{"setting": "object", "values": ["Body"]}],
            }
        }
    )
    assert said == "Shown only when Operator is `Get`, `Update` and Resource is `Body`."


def test_a_condition_with_null_says_the_setting_is_not_set() -> None:
    assert (
        _says({"shown_when": {"setting": "operator", "values": [None]}})
        == "Shown only when Operator is not set."
    )
    assert (
        _says({"shown_when": {"setting": "operator", "values": ["Get", None]}})
        == "Shown only when Operator is `Get` or not set."
    )
    said = _says(
        {
            "shown_when": {
                "setting": "operator",
                "values": ["Get"],
                "and": [{"setting": "object", "values": [None]}],
            }
        }
    )
    assert said == "Shown only when Operator is `Get` and Resource is not set."


def test_a_condition_that_the_other_setting_is_set_says_so_in_words() -> None:
    """ADR-153, update 2026-12-13: ``{setting, set: true}`` reads "Operator is set", alone and beside a condition with values."""
    assert (
        _says({"shown_when": {"setting": "operator", "set": True}})
        == "Shown only when Operator is set."
    )
    said = _says(
        {
            "shown_when": {
                "setting": "operator",
                "values": ["Get"],
                "and": [{"setting": "object", "set": True}],
            }
        }
    )
    assert said == "Shown only when Operator is `Get` and Resource is set."
    said = _says(
        {
            "shown_when": {
                "setting": "operator",
                "set": True,
                "and": [{"setting": "object", "values": ["Body", "Title"]}],
            }
        }
    )
    assert said == "Shown only when Operator is set and Resource is `Body`, `Title`."


def test_the_branch_settings_of_the_agent_node_say_in_the_block_that_they_need_a_branch_or_a_target() -> (
    None
):
    block = tool.render("agent")
    row = next(line for line in block.split("\n") if line.startswith("| Missing branch |"))
    assert row.endswith(
        "Shown only when Branch is set. If not set, the value comes from the agent. |"
    )
    row = next(line for line in block.split("\n") if line.startswith("| Bring in target |"))
    assert row.endswith(
        "Shown only when Target is set. If not set, the value comes from the agent. |"
    )
    # the settings they wait for carry no condition of their own
    assert "| Branch | `branch` |" in block and "| Target | `target` |" in block
    for line in block.split("\n"):
        if line.startswith(("| Branch |", "| Target |")):
            assert "Shown only" not in line


def test_a_long_list_inside_a_condition_with_more_is_told_by_what_it_leaves_out() -> None:
    controller: dict[str, object] = {
        "key": "operator",
        "label": "Operator",
        "type": "select",
        "options": list("abcdefgh"),
        "stored_in": "config",
    }
    resource: dict[str, object] = {
        "key": "object",
        "label": "Resource",
        "type": "select",
        "options": ["Body"],
        "stored_in": "config",
    }
    mine: dict[str, object] = {
        "key": "mine",
        "label": "Mine",
        "type": "text",
        "stored_in": "config",
        "shown_when": {
            "setting": "operator",
            "values": list("abcdef"),
            "and": [{"setting": "object", "values": ["Body"]}],
        },
    }
    node = _kind_with(controller, resource, mine)
    assert (
        tool._help(node, node.settings[-1])
        == "Shown only when Operator is not `g`, `h` and Resource is `Body`."
    )


def test_a_markup_character_in_a_text_is_escaped() -> None:
    assert tool._text("a | b <c>  `d`") == "a \\| b \\<c\\> \\`d\\`"
    assert tool._text("snake_case and _lead") == "snake_case and \\_lead"


def test_the_output_is_identical_on_two_runs() -> None:
    assert {k: tool.render(k) for k in tool.kinds()} == {k: tool.render(k) for k in tool.kinds()}


@pytest.mark.parametrize(
    "kind",
    [
        pytest.param(k, marks=pytest.mark.xfail(strict=True, reason=KNOWN_BROKEN[k]))
        if k in KNOWN_BROKEN
        else k
        for k in tool.kinds()
    ],
)
def test_the_block_of_every_kind_obeys_the_page_rules(kind: str) -> None:
    assert tool.problems_in(kind, tool.render(kind)) == []


def test_a_drifted_region_is_named_with_its_page_and_kind(tmp_path: Path) -> None:
    page = tmp_path / "chapter" / "node-if.md"
    page.parent.mkdir()
    page.write_text(_page("if", "old text\n"), encoding="utf-8")
    assert tool.sync(tmp_path, write=False) == [
        "chapter/node-if.md: node-reference 'if' differs from the manifest: run tools/node_reference.py"
    ]
    assert page.read_text(encoding="utf-8") == _page("if", "old text\n")  # check does not write
    assert tool.sync(tmp_path, write=True) == []
    assert page.read_text(encoding="utf-8") == _page("if", tool.render("if"))
    assert tool.sync(tmp_path, write=False) == []


def test_a_product_word_in_a_block_is_left_to_the_page_test(tmp_path: Path) -> None:
    """The GitHub node names its objects "review": the tool fills and checks the region, the page test decides whether the page may say it."""
    page = tmp_path / "node-github.md"
    page.write_text(_page("github", "old\n"), encoding="utf-8")
    assert tool.sync(tmp_path, write=True) == []
    assert tool.sync(tmp_path, write=False) == []
    assert "review" in page.read_text(encoding="utf-8").casefold()
    assert tool.problems_in("github", tool.render("github"))  # the word itself is still seen


def test_a_block_can_be_placed_in_parts(tmp_path: Path) -> None:
    """A long block (the GitHub node) goes under several headings: the two halves of the settings are all the settings, each part is
    filled and checked like a whole block, and the opening line keeps its part."""
    whole = tool.render("github", "settings")
    always, conditional = (
        tool.render("github", "settings-always"),
        tool.render("github", "settings-conditional"),
    )
    rows = [line for line in whole.splitlines() if line.startswith("| ") and "`" in line]
    halves = [
        line
        for text in (always, conditional)
        for line in text.splitlines()
        if line.startswith("| ") and "`" in line
    ]
    assert sorted(rows) == sorted(halves) and rows
    assert (
        "| Repository | `repository` |" in conditional and "| Operation | `operation` |" in always
    )
    assert tool.render("github", "ports").startswith("**Ports**")
    assert tool.render("github", "result").startswith("**Result**")
    page = tmp_path / "node-github.md"
    page.write_text(
        "---\nid: x\n---\n\n## A\n\n<!-- node-reference: github settings-always -->\nold\n<!-- /node-reference -->\n\n"
        "## B\n\n<!-- node-reference: github ports -->\nold\n<!-- /node-reference -->\n",
        encoding="utf-8",
    )
    assert tool.sync(tmp_path, write=False) == [
        "node-github.md: node-reference 'github' differs from the manifest: run tools/node_reference.py",
        "node-github.md: node-reference 'github' differs from the manifest: run tools/node_reference.py",
    ]
    assert tool.sync(tmp_path, write=True) == []
    text = page.read_text(encoding="utf-8")
    assert "<!-- node-reference: github settings-always -->\n" + always in text
    assert "<!-- node-reference: github ports -->\n" + tool.render("github", "ports") in text
    assert tool.sync(tmp_path, write=False) == []


def test_an_unknown_part_is_refused_and_left_alone(tmp_path: Path) -> None:
    page = tmp_path / "p.md"
    page.write_text(
        "<!-- node-reference: if nonsense -->\nx\n<!-- /node-reference -->\n", encoding="utf-8"
    )
    found = tool.sync(tmp_path, write=True)
    assert len(found) == 1 and "'nonsense' is not a part" in found[0]
    assert "x\n" in page.read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="'nonsense' is not a part"):
        tool.render("if", "nonsense")


def test_an_unknown_kind_is_refused_and_left_alone(tmp_path: Path) -> None:
    page = tmp_path / "p.md"
    page.write_text(_page("nope", "x\n"), encoding="utf-8")
    found = tool.sync(tmp_path, write=True)
    assert len(found) == 1 and found[0].startswith(
        "p.md: node-reference 'nope' is not a kind the product offers"
    )
    assert page.read_text(encoding="utf-8") == _page("nope", "x\n")


def test_a_marker_without_its_end_is_refused(tmp_path: Path) -> None:
    (tmp_path / "p.md").write_text(f"{tool.START.format(kind='if')}\nopen\n", encoding="utf-8")
    assert "has no matching end marker" in tool.sync(tmp_path, write=False)[0]


def test_the_command_line_checks_prints_and_lists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(tool, "HANDBOOK", tmp_path)
    (tmp_path / "a.md").write_text(_page("script", "old\n"), encoding="utf-8")
    assert tool.main(["--check"]) == 1
    assert "a.md: node-reference 'script' differs" in capsys.readouterr().out
    assert tool.main([]) == 0
    assert tool.main(["--check"]) == 0
    assert tool.main(["--print", "if"]) == 0
    assert capsys.readouterr().out.count("**Settings**") == 1
    assert tool.main(["--print", "nope"]) == 1
    assert tool.main(["--list"]) == 0
    assert "script" in capsys.readouterr().out.split()
