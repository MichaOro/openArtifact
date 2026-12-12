"""Long values that do not fit what a run keeps in its context are left in a file of their node (ADR-142).

A text (and a list of texts) may be as long as every content text of the application (``field_schema.MAX_TEXT_CHARS``, 100,000
characters). The run context holds 64 KiB for everything, so what an agent reports through its answer format and what an action hands
back as outputs is held to one bound for the whole document (:data:`field_schema.DEFAULT_DOCUMENT_BYTES`). A document within the bound
is kept as it is. A document over it is not refused for its size: its longest texts and lists are taken out, one by one, until the rest
fits. Each of them becomes a text file of the node (``answer_NAME.md`` for a text, ``answer_NAME.json`` for a list, ``output_NAME.md`` /
``output_NAME.json`` for the outputs of an action), readable by later nodes as ``${node:ID.file:PATH}`` (ADR-119); in the document it
is replaced by a short marker (:func:`marker`) that says where it went. Nothing is cut: the file holds the whole text.

A reference to the marker (``${node.NAME.data.field}``) does not put the marker into a text as if it were the content: it reads the whole
value back from the file (ADR-146), and fails with the name of the file only when the run cannot read it (:func:`spilled_path`, ``engine/context.py``).

The Edit Fields node (ADR-140, ADR-142 third pass) leaves a value that is too long for the variables of the run in a file in the same way: its ``data``
holds the marker and its **variable** holds the marker with the id of the node that owns the file (:func:`marker` with ``node``), so ``${var.NAME}`` finds
the file without searching: the user maps a value, never "the file in the background".
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from openartifact.engine.results import ResultFile
from openartifact.graph import field_schema

#: The one key by which a marker is told from a value (no flat answer or output holds an object).
SPILLED = "spilled_to_file"
ANSWER_PREFIX = "answer_"
OUTPUT_PREFIX = "output_"
#: The files of the values an Edit Fields node leaves out of its variables (``field_NAME.md`` for a text, ``field_NAME.json`` for any other value).
FIELD_PREFIX = "field_"
#: The key a marker in a variable has besides the two of every marker: the id of the node whose file it is (a variable belongs to the run, not to a node).
OWNER = "node"
_MARKER_KEYS = frozenset({SPILLED, "characters"})


def marker(path: str, characters: int, node: str = "") -> dict[str, Any]:
    """What stands in a document for a text that was left in the file ``path`` (``characters`` long). A marker in a variable names the ``node`` that
    owns the file too (the variable is read by nodes that are not that node)."""
    return {SPILLED: path, "characters": characters, **({OWNER: node} if node else {})}


def spilled_path(value: Any) -> str | None:
    """The path of the file a marker names, ``None`` for any other value."""
    if isinstance(value, dict) and set(value) in (_MARKER_KEYS, _MARKER_KEYS | {OWNER}):
        path = value[SPILLED]
        return path if isinstance(path, str) else None
    return None


def spilled_owner(value: Any) -> str | None:
    """The id of the node that owns the file of a marker that carries one (a variable's), ``None`` for any other value."""
    if spilled_path(value) is None:
        return None
    owner = value.get(OWNER)
    return owner if isinstance(owner, str) and owner else None


def read(path: str, text: str) -> Any:
    """What the file ``path`` holds as the value it stands for: the list (or any value) of a ``.json`` file, the text of any other (a ``.json`` file that
    is no JSON stays a text)."""
    if path.endswith(".json"):
        try:
            return json.loads(text)
        except ValueError:
            pass
    return text


def whole(document: Mapping[str, Any], files: Sequence[ResultFile]) -> dict[str, Any]:
    """``document`` with every marker whose file is in ``files`` replaced by what the file holds: the text of a ``.md`` file, the list of a
    ``.json`` file (a file that is no JSON stays a text). The document itself is not changed; a marker without a file stays (ADR-175)."""
    held = {item.path: item.content for item in files}
    made: dict[str, Any] = dict(document)
    for name, value in document.items():
        path = spilled_path(value)
        if path is None or path not in held:
            continue
        made[name] = read(path, held[path])
    return made


def whole_text(output: str, files: Sequence[ResultFile]) -> str:
    """``output`` (the JSON text of an answer document) with the markers whose file is in ``files`` written as their text, as
    :func:`whole` does for a document; any other text comes back unchanged. For a stored mock that was made before ``output`` held the text."""
    if not files or not output.lstrip().startswith("{"):
        return output
    try:
        document = json.loads(output)
    except ValueError:
        return output
    if not isinstance(document, dict) or not any(
        spilled_path(v) is not None for v in document.values()
    ):
        return output
    return json.dumps(whole(document, files), ensure_ascii=False, indent=2)


def _size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))


def spill(
    fields: list[dict[str, Any]],
    document: Mapping[str, Any],
    max_bytes: int = field_schema.DEFAULT_DOCUMENT_BYTES,
    prefix: str = ANSWER_PREFIX,
) -> tuple[dict[str, Any], list[ResultFile]]:
    """``document`` as it is kept and the files that hold what was taken out of it (see the module text). A document that fits comes back
    as it is without files; the text fields and list fields are the only ones that can leave, longest first, and only while the rest is
    over ``max_bytes`` (a short text is never taken out: its marker would be longer than it)."""
    kept = dict(document)
    if field_schema.document_problem(kept, max_bytes) is None:
        return kept, []
    kinds = {f["name"]: f["type"] for f in fields}
    longest = sorted(
        (
            name
            for name, value in kept.items()
            if (kinds.get(name) == "text" and isinstance(value, str))
            or (kinds.get(name) == "list" and isinstance(value, list))
        ),
        key=lambda name: -_size(kept[name]),
    )
    files: list[ResultFile] = []
    for name in longest:
        if field_schema.document_problem(kept, max_bytes) is None:
            break
        value = kept[name]
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)
        path = f"{prefix}{name}.{'md' if isinstance(value, str) else 'json'}"
        left = marker(path, len(text))
        if _size(left) >= _size(value):
            break  # what is left is small: a marker would not make it smaller
        kept[name] = left
        files.append(ResultFile(path, text))
    return kept, files
