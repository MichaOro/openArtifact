#!/usr/bin/env python3
"""Write the reference of the node kinds into the handbook pages, from the manifests the application itself reads.

The settings, ports and results of a node kind are not typed into a handbook page: a page marks a region and this tool fills it from
the registry of the node kinds (``openartifact.graph.node_types.NODE_TYPES``, built by the application's own manifest loader, which
resolves ``_shared.yaml``, defaults and repeated blocks exactly as the editor sees them). Only the kinds the "+" menu offers
(``addable``) have a reference. The text depends on nothing but the manifests (no version, no date, no path).

A page contains the region between two marker lines (a kind is the file name of its manifest, e.g. ``script``, ``if``, ``http_tool``):

    <!-- node-reference: script -->
    ... written by the tool, do not edit ...
    <!-- /node-reference -->

The block has no heading line; it has three parts in bold (Settings with a table, Ports with a table, Result). The page gives the
heading and the explanations around it. A long block can be placed in parts, each under its own heading, by naming a part after the
kind: ``<!-- node-reference: github settings-always -->``, ``settings-conditional`` (the settings shown only for some choices),
``settings`` (all settings), ``ports`` or ``result``.

    tools/node_reference.py                write or refresh every marked region below docs/handbook/
    tools/node_reference.py --check        exit 1 and name the page and kind of every region that differs, of an unknown kind,
                                           of a block with a heading line (the words a page does not use are checked by tests/test_handbook_pages.py)
    tools/node_reference.py --print KIND   print the block of one kind (for authors)
    tools/node_reference.py --list         list the kinds that have a reference

``tests/test_node_reference.py`` runs the same comparison. Standard library and the project's own modules only.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
HANDBOOK = ROOT / "docs" / "handbook"

START = "<!-- node-reference: {kind} -->"
END = "<!-- /node-reference -->"
#: The parts a marker may name after the kind (``<!-- node-reference: github settings-conditional -->``), so that a page can put the parts
#: of a long block under headings of their own: the section limit of the pages then holds for each part. Without a part the block is whole.
PARTS = ("settings", "settings-always", "settings-conditional", "ports", "result")
_REGION = re.compile(
    r"^<!-- node-reference: (?P<kind>\S+)(?: (?P<part>\S+))? -->\n(?P<body>.*?)^<!-- /node-reference -->$",
    re.DOTALL | re.MULTILINE,
)
_START_LINE = re.compile(r"^<!-- node-reference:.*$", re.MULTILINE)
#: What a page may not contain (the same rule as ``tests/test_handbook_pages.py``: a card number, or one of the words).
FORBIDDEN = re.compile(r"#\d+|\b(?:review|findings?|audit|workflow)s?\b", re.IGNORECASE)
#: Characters that Markdown would read as markup in a table cell; an underscore only at the edge of a word.
_MARKUP = re.compile(r"([\\`*\[\]<>|])|(?<![A-Za-z0-9])(_)|(_)(?![A-Za-z0-9])")

_TYPES = {
    "integer": "whole number",
    "number": "number",
    "size": "size in bytes",
    "switch": "on or off",
    "text": "text",
    "lines": "text, several lines",
    "code": "code",
    "select": "choice",
    "credential": "credential",
    "retry": "retry rule",
    "sources": "list of sources",
    "changes": "list of changes",
    "fields": "list of fields",
    "mapping": "mapping",
    "conditions": "conditions",
    "rules": "list of rules",
}
_LEVELS = {"core": "Core", "optional": "Optional", "advanced": "Advanced"}
#: How the editor's own functions that decide whether a port is there read in plain words.
_FUNCTIONS = {"switch_case_used": "only while the node has a rule at that place"}
_MAX_DEFAULT = 60
_MAX_VALUES = 5
#: The sizes a user sets (ADR-178) by the word a manifest writes for them. A table names the setting, linked to the page of the limits that
#: gives its default and where it is set, instead of the number it has by default (100000, 983040), which would read as a fixed limit.
_SIZES = {
    "content": "the [content length](references-limits.md)",
    "whole_value": "the [size of a value kept whole](references-limits.md)",
    "context_default": "the [default size of a Build Context package](references-limits.md)",
}


def _size_word(setting: Any, name: str) -> str | None:
    """The size word of ``maximum``, ``default`` or ``max_length`` as the manifest wrote it, or ``None`` for a number."""
    descriptor = type(setting).__dict__.get(name)
    reader = getattr(
        descriptor, "written", None
    )  # a size field has it; a plain number or a missing name does not
    written = reader(setting) if reader is not None else None
    return written if isinstance(written, str) and written in _SIZES else None


def _node_types() -> dict[str, Any]:
    """The kinds the product offers: what the application's manifest loader registers and the "+" menu lists."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from openartifact.graph.node_types import NODE_TYPES

    return {
        str(k): t for k, t in sorted(NODE_TYPES.items(), key=lambda item: str(item[0])) if t.addable
    }


def kinds() -> list[str]:
    """The kinds that have a reference."""
    return list(_node_types())


def _text(value: str) -> str:
    """One line of text safe in a table cell."""
    return _MARKUP.sub(
        lambda m: "\\" + (m.group(1) or m.group(2) or m.group(3)), " ".join(value.split())
    )


def _value(setting: Any, value: Any) -> str:
    """A stored value as a person reads it: an option by its label, a switch as on or off, a text as it is."""
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "on" if value else "off"
    if value == "":
        return "empty"
    if isinstance(value, (dict, list)):
        return "empty list" if not value else "preset (structured value)"
    labels = setting.option_labels or {}
    text = str(labels.get(value, value)) if isinstance(value, str) else str(value)
    return text if len(text) <= _MAX_DEFAULT else text[: _MAX_DEFAULT - 1] + "…"


def _label_of(node: Any, key: str) -> str:
    return next((s.label for s in node.settings if s.key == key), key)


def _option(setting: Any, option: str) -> str:
    label = (setting.option_labels or {}).get(option)
    return f"{_text(label)} (`{option}`)" if label and label != option else f"`{option}`"


def _type(setting: Any) -> str:
    text = str(_TYPES.get(setting.type, setting.type))
    most = _size_word(setting, "maximum")
    high_said = _SIZES[most] if most else None
    if setting.type in ("integer", "number") and (
        setting.minimum is not None or setting.maximum is not None
    ):
        low = "" if setting.minimum is None else str(setting.minimum)
        high = high_said or ("" if setting.maximum is None else str(setting.maximum))
        text += (
            f", {low} to {high}" if low and high else f", from {low}" if low else f", up to {high}"
        )
    elif setting.type == "size":
        text += f", {setting.minimum} to {high_said or setting.maximum}"
    elif setting.type in ("text", "lines", "code") and setting.max_length:
        length = _size_word(setting, "max_length")
        text += (
            f", up to {_SIZES[length]}" if length else f", up to {setting.max_length} characters"
        )
    if setting.type == "code" and setting.syntax and "language" in setting.syntax:
        text += f" ({setting.syntax['language']})"
    if setting.options:
        text += ": " + ", ".join(_option(setting, o) for o in setting.options)
    if setting.credential_types:
        text += " of the type " + ", ".join(f"`{t}`" for t in setting.credential_types)
    return text


def _clause(node: Any, condition: dict[str, Any], *, alone: bool) -> str:
    """One condition in words: "Operator is `Get`", "Operator is not `Delete`", or that it is some of the choices. A ``null`` among the
    values is a setting that has no value; ``set: true`` is "Branch is set" (ADR-153). ``alone`` is the single condition of a setting: its long
    forms are whole sentences."""
    other = next((s for s in node.settings if s.key == condition["setting"]), None)
    name = _text(_label_of(node, condition["setting"]))
    if condition.get("set"):
        return f"{name} is set"

    def names(values: list[str]) -> str:
        return ", ".join(_option(other, v) if other else f"`{v}`" for v in values)

    values = [v for v in condition["values"] if v is not None]
    unset = len(values) != len(condition["values"])
    if unset or len(values) <= _MAX_VALUES:
        if not values:
            return f"{name} is not set"
        return f"{name} is {names(values)}" + (" or not set" if unset else "")
    rest = [o for o in (other.options if other else ()) if o not in values]
    if 0 < len(rest) <= _MAX_VALUES:
        return f"{name} is not {names(rest)}" if not alone else f"unless {name} is {names(rest)}"
    return (
        f"{name} has one of some choices (the editor shows it when it applies)"
        if not alone
        else f"for some choices of {name} (the editor shows it when it applies)"
    )


def _shown_when(node: Any, when: dict[str, Any]) -> str:
    """The condition of a setting in words; a long list of values is told by what it leaves out, or not listed."""
    conditions = [when, *when.get("and", [])]
    if len(conditions) == 1:
        clause = _clause(node, when, alone=True)
        # the long forms are the sentences the pages already carry: "Shown unless ..." and "Shown only for some choices of ..."
        if clause.startswith("unless "):
            return f"Shown {clause}."
        if clause.startswith("for some "):
            return f"Shown only {clause}."
        return f"Shown only when {clause}."
    return (
        "Shown only when " + " and ".join(_clause(node, c, alone=False) for c in conditions) + "."
    )


def _help(node: Any, setting: Any) -> str:
    parts: list[str] = []
    if setting.help:
        parts.append(_text(setting.help))
    elif setting.help_doc:
        parts.append("The (i) next to it opens a help text.")
    if setting.disabled_options:
        parts.append(
            "Not selectable yet: " + ", ".join(f"`{o}`" for o in setting.disabled_options) + "."
        )
    if setting.options_by:
        by = setting.options_by
        parts.append(f"The choices depend on {_text(_label_of(node, by['setting']))}.")
    if setting.shown_when:
        parts.append(_shown_when(node, setting.shown_when))
    if setting.references:
        parts.append("May hold references.")
    if setting.inherits:
        parts.append(f"If not set, the value comes from the {setting.inherits}.")
    return " ".join(parts) or "—"


_SETTINGS_TITLE = {
    "settings": "**Settings**",
    "settings-always": "**Settings offered for every choice**",
    "settings-conditional": "**Settings offered only for some choices**",
}


def _settings(node: Any, part: str = "settings") -> list[str]:
    """The table of the settings; ``settings-always`` keeps the settings without a condition, ``settings-conditional`` the others."""
    chosen = [
        s
        for s in node.settings
        if part == "settings" or bool(s.shown_when) == (part == "settings-conditional")
    ]
    if not chosen:
        return [_SETTINGS_TITLE[part], "", "The node has no such settings.", ""]
    lines = [
        _SETTINGS_TITLE[part],
        "",
        "| Setting | Key | Type | Default | Level | What it does |",
        "|---|---|---|---|---|---|",
    ]
    for s in chosen:
        default = _size_word(s, "default")
        shown = _SIZES[default] if default else _text(_value(s, s.default))
        lines.append(
            f"| {_text(s.label)} | `{s.key}` | {_type(s)} | {shown} | {_LEVELS[s.level]} | {_help(node, s)} |"
        )
    lines += [
        "",
        "Level: a Core setting is always shown, an Optional one is shown once it is set or added, an Advanced one is folded under "
        "*Advanced*.",
        "",
    ]
    return lines


def _shown(node: Any, port: Any) -> str:
    when = port.visible_when
    if not when:
        return "always"
    if "setting" in when:
        other = next((s for s in node.settings if s.key == when["setting"]), None)
        value = _option(other, when["equals"]) if other else f"`{when['equals']}`"
        return f"only when {_text(_label_of(node, when['setting']))} is {value}"
    if "fn" in when:
        return _FUNCTIONS.get(when["fn"], "only under a condition of the editor")
    return "only under a condition of the editor"


def _ports(node: Any) -> list[str]:
    if not node.inputs and not node.outputs:
        return ["**Ports**", "", "The node has no ports of its own.", ""]
    lines = ["**Ports**", "", "| Direction | Port | Name | Shown |", "|---|---|---|---|"]
    for direction, ports in (("Input", node.inputs), ("Output", node.outputs)):
        for p in ports:
            label = _text(p.label) + (f" (drawn at the {p.side})" if p.side else "")
            lines.append(f"| {direction} | {label} | `{p.name}` | {_shown(node, p)} |")
    return [*lines, ""]


def _result(node: Any) -> list[str]:
    facts: list[str] = []
    if node.produces_result:
        facts.append("The node leaves an output and data that later nodes can refer to.")
    if node.result_data:
        lists = set(node.result_lists)
        keys = ", ".join(f"`{k}`" + (" (a list)" if k in lists else "") for k in node.result_data)
        # the manifest key feeds the reference suggestions of the editor (reference-completion.js); for a node with several operations the
        # real data depends on the operation, so the block does not promise that every key is always there
        facts.append(
            f"Keys of its data that the editor suggests when you write a reference to it: {keys}. Which of them a run really leaves can "
            "depend on the settings; the text of the page says it per setting."
        )
    if node.produces_files:
        facts.append("It can return text files that later nodes refer to.")
    if node.result_files:
        facts.append(
            "Files it leaves under a fixed name: "
            + ", ".join(f"`{f}`" for f in node.result_files)
            + "."
        )
    if node.variables:
        facts.append(
            f"It sets run variables from the setting {_text(_label_of(node, node.variables['setting']))}."
        )
    if any(s.key == "on_failure" for s in node.settings):
        facts.append(
            "If the node fails, its result carries a `reason` (text) and an `error_kind` (a short keyword from one list that all nodes "
            "share); the setting If the node fails decides whether the run stops or goes on."
        )
    return [
        "**Result**",
        "",
        *(f"- {f}" for f in facts or ["The node leaves no result for later nodes."]),
        "",
    ]


def render(kind: str, part: str | None = None) -> str:
    """The Markdown block of one kind (no heading line, no markers), or one of its :data:`PARTS`; ``KeyError`` for a kind the product does
    not offer, ``ValueError`` for an unknown part."""
    node = _node_types()[kind]
    if part is not None:
        if part not in PARTS:
            raise ValueError(f"'{part}' is not a part (known: {', '.join(PARTS)})")
        chosen = {"ports": _ports, "result": _result}.get(part)
        body = chosen(node) if chosen else _settings(node, part)
        return "\n".join(body).rstrip("\n") + "\n"
    lines: list[str] = []
    hint = (node.ui or {}).get("hint")
    if hint:
        lines += [_text(hint), ""]
    if node.menu:
        lines += [f"Found in the + menu under {_text(str(node.menu['group']))}.", ""]
    if "stage" in node.pipeline_places and "line" in node.pipeline_places:
        lines += [
            "In a pipeline it goes in a stage or between stages.",
            "",
        ]
    elif "stage" in node.pipeline_places:
        lines += [
            "In a pipeline it goes between the actions of a stage.",
            "",
        ]
    lines += [*_settings(node), *_ports(node), *_result(node)]
    return "\n".join(lines).rstrip("\n") + "\n"


def problems_in(kind: str, text: str, words: bool = True) -> list[str]:
    """What in the block of a kind breaks a rule of the handbook pages (empty when it is fine). ``words=False`` leaves out the words a page
    does not use: in a page that rule belongs to ``tests/test_handbook_pages.py``, which names the pages that may use a product's own word
    (GitHub calls an object "review")."""
    found = [
        f"kind `{kind}`: a line starts with # (a heading)"
        for line in text.split("\n")
        if line.startswith("#")
    ]
    if not words:
        return found
    words_found = sorted({m.group(0).casefold() for m in FORBIDDEN.finditer(text)})
    found += [
        f"kind `{kind}`: the text uses '{w}', which a page does not use (change the manifest)"
        for w in words_found
    ]
    return found


def sync(directory: Path, write: bool) -> list[str]:
    """Check (or, with ``write``, refresh) the regions of every page below ``directory``; the lines that name what is wrong."""
    offered = set(kinds())
    problems: list[str] = []
    for path in sorted(directory.rglob("*.md")):
        original = path.read_text(encoding="utf-8")
        shown = path.relative_to(directory).as_posix()
        if len(_START_LINE.findall(original)) != len(_REGION.findall(original)):
            problems.append(
                f"{shown}: a node-reference marker has no matching end marker (or the reverse)"
            )
            continue
        page_problems: list[str] = []

        def fill(
            match: re.Match[str], shown: str = shown, page_problems: list[str] = page_problems
        ) -> str:
            kind, part = match["kind"], match["part"]
            opening = match[0].split("\n", 1)[0]
            if part is not None and part not in PARTS:
                page_problems.append(
                    f"{shown}: node-reference '{kind} {part}': '{part}' is not a part (known: {', '.join(PARTS)})"
                )
                return match[0]
            if kind not in offered:
                page_problems.append(
                    f"{shown}: node-reference '{kind}' is not a kind the product offers (known: {', '.join(sorted(offered))})"
                )
                return match[0]
            block = render(kind, part)
            page_problems.extend(f"{shown}: {p}" for p in problems_in(kind, block, words=False))
            if match["body"] != block and not write:
                page_problems.append(
                    f"{shown}: node-reference '{kind}' differs from the manifest: run tools/node_reference.py"
                )
            return f"{opening}\n{block}{END}"

        updated = _REGION.sub(fill, original)
        problems += page_problems
        if (
            write
            and updated != original
            and not any("is not a kind" in p or "is not a part" in p for p in page_problems)
        ):
            path.write_text(updated, encoding="utf-8")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument(
        "--check", action="store_true", help="exit 1 and name the page and kind that differs"
    )
    parser.add_argument("--print", dest="show", metavar="KIND", help="print the block of one kind")
    parser.add_argument("--list", action="store_true", help="list the kinds that have a reference")
    args = parser.parse_args(argv)
    if args.list:
        print("\n".join(kinds()))
        return 0
    if args.show is not None:
        if args.show not in kinds():
            print(f"'{args.show}' is not a kind the product offers (known: {', '.join(kinds())})")
            return 1
        block = render(args.show)
        print(block, end="")
        return 1 if problems_in(args.show, block) else 0
    found = sync(HANDBOOK, write=not args.check)
    for line in found:
        print(line)
    if found:
        return 1
    print(
        "the node references match the manifests"
        if args.check
        else "node references are up to date"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
