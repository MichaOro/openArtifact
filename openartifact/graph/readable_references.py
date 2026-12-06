"""The readable form of a reference to a node, ``${node:<name>.field}`` (ADR-082, update of 2026-12-06).

The editor shows and inserts a node by the name the card shows (``Test: Code und HTTP #4`` for a numbered placement) and stores its id; this module
is the one rule on the server for the same text, so a client that did not convert it (an API call, MCP, an older page) gets the same result:

- :func:`labels_of` is the name of every node of a graph as the editor writes it (``static/js/editor/reference-completion.js`` ``labelsFor``: the
  same rule, a node whose name another node shares carries ``#1``, ``#2``),
- :func:`resolve` and :func:`resolve_value` turn a readable form that names exactly one node into the id form, in a text or at any depth of a list or
  an object; anything else stays as written (an id, the older ``${(Name).field}``, a name that names no node or two),
- :func:`explain` says why a readable form that is left cannot be used: which name, and for a shared name the names that tell the nodes apart.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from openartifact.graph.placements import numbers_of

_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
#: ``${node:`` and what follows up to the closing brace (or the end of a text that is still being typed).
_HEAD = re.compile(r"\$\{node:([^}\r\n]*)")
_STARTS_WITH_ID = re.compile(rf"^{_UUID}\.")
_FIELD = re.compile(
    r"^(?P<name>.+?)\.(?:output|exit_code|outcome|reason|data|success|attempts|duration_ms|error_kind|file:)"
)
#: What would end or break a reference is not part of a name inside one (as in the editor).
_BREAKING = re.compile(r"\s*[}\r\n]+\s*")


def _clean(text: object) -> str:
    return _BREAKING.sub(" ", str(text or "")).strip()


def labels_of(nodes: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """The name of each node (by id) as the editor writes it inside a reference. ``nodes`` are the nodes of one graph in their order, each with
    ``id``, ``kind``, ``name``, optionally ``label`` (an action's definition name) and what ``placements.numbers_of`` reads. A node whose
    name is shared carries its number; a name that is still shared after that gets ``#n`` in the order of the nodes."""
    numbers = numbers_of(nodes)
    bases: dict[str, str] = {}
    for node in nodes:
        identifier = str(node["id"])
        base = _clean(node.get("label") or node.get("name"))
        shown = f"{base} #{numbers[identifier]}" if identifier in numbers else base
        bases[identifier] = _clean(shown) or _clean(node.get("name")) or "node"
    total = Counter(bases.values())
    seen: Counter[str] = Counter()
    labels: dict[str, str] = {}
    for identifier, base in bases.items():
        seen[base] += 1
        labels[identifier] = f"{base} #{seen[base]}" if total[base] > 1 else base
    return labels


def resolve(text: str, labels: Mapping[str, str]) -> str:
    """``text`` with every ``${node:<name>.…`` that names exactly one node written with the id of that node. The longest name that fits wins
    (``Fetch data`` before ``Fetch``); an id, a name that names no node and a name two nodes share are left as written."""
    if "${node:" not in text:
        return text
    by_label: dict[str, list[str]] = {}
    for identifier, label in labels.items():
        by_label.setdefault(label, []).append(identifier)
    known = sorted(by_label, key=len, reverse=True)

    def replace(match: re.Match[str]) -> str:
        rest = match[1]
        if _STARTS_WITH_ID.match(rest):
            return match[0]
        for label in known:
            if rest.startswith(f"{label}."):
                owners = by_label[label]
                return (
                    f"${{node:{owners[0]}.{rest[len(label) + 1 :]}"
                    if len(owners) == 1
                    else match[0]
                )
        return match[0]

    return _HEAD.sub(replace, text)


def resolve_value(value: Any, labels: Mapping[str, str]) -> Any:
    """:func:`resolve` for every text at any depth of ``value`` (a list or an object; its shape stays)."""
    if isinstance(value, str):
        return resolve(value, labels)
    if isinstance(value, list):
        return [resolve_value(item, labels) for item in value]
    if isinstance(value, dict):
        return {key: resolve_value(item, labels) for key, item in value.items()}
    return value


#: The settings of a node that hold text which is run or sent as written (a script, a query): it is never read as a reference by the editor
#: either, so a ``${node:…`` in it is left alone.
LITERAL_KEYS = frozenset({"code", "query"})


def resolve_config(config: Mapping[str, Any], labels: Mapping[str, str]) -> dict[str, Any]:
    """A node's config with the readable references of its texts resolved (``resolve_value`` for each setting, but the literal ones)."""
    return {
        key: value if key in LITERAL_KEYS else resolve_value(value, labels)
        for key, value in config.items()
    }


def explain(shown: str, labels: Mapping[str, str]) -> str | None:
    """Why the readable form ``${node:<name>.…}`` in ``shown`` cannot be used, or ``None`` when ``shown`` is no such form (an id, an older form,
    another kind of reference): the name it uses, and either that no node of the graph has it or the names that tell the nodes apart."""
    body = shown[2:-1] if shown.startswith("${") and shown.endswith("}") else shown
    if not body.startswith("node:") or _STARTS_WITH_ID.match(body[5:]):
        return None
    found = _FIELD.match(body[5:])
    name = found["name"] if found else body[5:]
    marked = [label for label in labels.values() if re.fullmatch(rf"{re.escape(name)} #\d+", label)]
    if marked:
        return (
            f"{shown}: '{name}' names more than one node; write the name with its number: "
            + ", ".join(f"${{node:{label}.{body[5 + len(name) + 1 :]}}}" for label in marked)
        )
    return (
        f"{shown}: no node of this graph is called '{name}' (a node is written by the name its card shows, "
        "with its number when the name is shared)"
    )
