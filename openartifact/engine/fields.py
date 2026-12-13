"""The Edit Fields node: variables of the run set from text and references, without code (ADR-039, ADR-140).

The node has one of three modes (``mode``; a node without one is a Mapping node):

* **mapping**: ``fields`` is one ``name = value`` per line, or ``name: type = value`` with a type (``string``, ``number``, ``boolean`` or
  ``json``). Each value is filled from the run context in one pass (:meth:`RunView.render`; a value is never evaluated and never scanned
  again) and stored as the variable ``name``, which later nodes read as ``${var.name}``. A row with a type is stored as that type or fails
  the step (the message names the field, the type and the value). A row without one follows ``value_types``: with ``detect`` a value that is
  valid JSON and a number, ``true``, ``false``, ``null``, an object or a list is stored as that; anything else stays text.
* **json**: ``json`` is one JSON object. Every key of the top level is a variable (its name follows the rules of a variable, else it is an
  error that names the key and its path); nested objects and lists stay as they are. A reference in a text value is filled in; the text is
  filled in after the JSON is read, so the result is valid JSON whatever the references hold.
* **markdown**: ``markdown`` is one text that is the variable called ``markdown_name``; its references are filled in.

The variables go through the same checks as a Code node's (``check_vars``: names, nesting, count, size). **Every field keeps its own variable in every
mode, however long its value is** (ADR-140, ADR-142 third pass). What fits the variables of the run (:func:`fits_variables`: 32 KiB for all of them,
100 per node) is the variables and the ``data`` of the node. A value that does not fit, the longest first and only as many as it takes, is left in a **file of the node**
(``field_NAME.md`` for a text, ``field_NAME.json`` for any other value, ``text.md`` in the Markdown mode) and the variable (and ``data.NAME``) holds the
standard marker of a value left in a file (``engine/long_values.py``); the marker in the variable names the node that owns the file. The user maps the value:
``${var.NAME}`` and ``${node.NAME.data.FIELD}`` are the whole value, read back from the file by the system, wherever a reference is valid (``engine/context.py``).
Only when not even the markers fit (more than 100 values in the JSON mode, or the variables of the run are full) is the whole content the file ``json.json`` /
``text.md`` and no variable is set (:func:`_as_file`).

A secret is never a source: a variable is plain data that every later node and the history can read.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable
from typing import Any

from openartifact.engine.context import (
    MAX_VARS,
    VAR_NAME,
    VARS_LIMIT_BYTES,
    ContextError,
    RunView,
    check_values,
    check_vars,
    fits_variables,
)
from openartifact.engine.long_values import FIELD_PREFIX, marker
from openartifact.engine.results import FileLimits, NodeResult, ResultFile, failed

MAX_FIELDS = 100
MODES = ("mapping", "json", "markdown")
#: The types a row of the Mapping mode may name (``name: type = value``, ADR-140).
FIELD_TYPES = ("string", "number", "boolean", "json")
_NOT_JSON = object()
DEFAULT_MODE = "mapping"
#: The file of a node whose content does not fit even as markers (ADR-140), and the file of the text of the Markdown mode that is too long for the
#: variables (its variable holds a marker that names it; ``${node:NAME.file:text.md}`` keeps working, ``${var.NAME}`` is the way to read it).
JSON_FILE = "json.json"
MARKDOWN_FILE = "text.md"
#: The values of a node are also its ``data`` (``${node.NAME.data.key}``) while they are at most this many bytes together: as many as the variables of the run may
#: hold, so every value that is a variable is also data. A copy in ``data`` is a second copy in the run context (64 KiB), but the context sheds the data of older
#: nodes when it is full and a reference reads it whole from the step (ADR-174, addendum 4), so the copy loses nothing (it was 8 KiB until ADR-142, second pass).
DATA_COPY_LIMIT_BYTES = VARS_LIMIT_BYTES
_NAME_RULE = (
    "lowercase letters, digits and underscores, starting with a letter, at most 64 characters"
)
_SECRET_MESSAGE = (
    "${secret:NAME} cannot be a field: a variable is plain data that later nodes and the "
    "history show"
)


class FieldsError(ValueError):
    """The fields text is not ``name = value`` per line (the message names the line)."""


def parse_typed_fields(text: str) -> dict[str, tuple[str | None, str]]:
    """``{name: (type or None, value template)}`` in the order of the lines; :class:`FieldsError` for a wrong line. A row is ``name = value`` or
    ``name: type = value``; the colon sits left of the first ``=``, so a value may hold any colon."""
    fields: dict[str, tuple[str | None, str]] = {}
    lines = [(n, line) for n, line in enumerate(text.splitlines(), start=1) if line.strip()]
    if len(lines) > MAX_FIELDS:
        raise FieldsError(f"At most {MAX_FIELDS} fields")
    for number, line in lines:
        head, equals, value = line.partition("=")
        name, colon, kind = head.partition(":")
        name = name.strip().removeprefix("var.")
        if not equals:
            raise FieldsError(f"Line {number} is not 'name = value'")
        if not VAR_NAME.fullmatch(name):
            raise FieldsError(
                f"Line {number}: '{name[:40]}' is not a variable name (lowercase letters, digits and "
                "underscores, starting with a letter)"
            )
        typed = kind.strip().lower() if colon else None
        if typed is not None and typed not in FIELD_TYPES:
            raise FieldsError(
                f"Line {number}: '{kind.strip()[:40]}' is not a type (string, number, boolean or json)"
            )
        if name in fields:
            raise FieldsError(f"Field '{name}' is set twice")
        if "${secret" in value:
            raise FieldsError(_SECRET_MESSAGE)
        fields[name] = (typed, value.strip())
    return fields


def parse_fields(text: str) -> dict[str, str]:
    """``{name: value template}`` in the order of the lines (the types are left out, see :func:`parse_typed_fields`)."""
    return {name: value for name, (_, value) in parse_typed_fields(text).items()}


def _typed(text: str) -> Any:
    """A JSON number, boolean, null, object or list as that value; any other text as it is."""
    stripped = text.strip()
    if not stripped or stripped[0] not in '-0123456789tfn[{"':
        return text
    try:
        value = json.loads(stripped)
    except ValueError:
        return text
    return text if isinstance(value, str) else value  # a quoted JSON string stays as written


def _shown(text: str) -> str:
    """A value in a message: its first 40 characters."""
    return text if len(text) <= 40 else f"{text[:40]}..."


def _finite(text: str) -> float:
    number = float(text)
    if not math.isfinite(number):
        raise ValueError(text)
    return number


def _typed_as(kind: str, text: str) -> Any:
    """``text`` as the ``kind`` of a row; :class:`FieldsError` (without the name of the field) when it is not one."""
    stripped = text.strip()
    if kind == "string":
        return text
    if kind == "boolean":
        if stripped.lower() not in ("true", "false"):
            raise FieldsError(f"'{_shown(text)}' is not true or false")
        return stripped.lower() == "true"
    try:
        value = json.loads(stripped, parse_float=_finite, parse_constant=_refuse_constant)
    except (ValueError, _NotAllowedError):
        value = _NOT_JSON
    if kind == "json":
        if value is _NOT_JSON:
            raise FieldsError(f"'{_shown(text)}' is not valid JSON")
        return value
    if value is _NOT_JSON or isinstance(value, bool) or not isinstance(value, int | float):
        raise FieldsError(f"'{_shown(text)}' is not a number")
    return value


def mode_of(config: dict[str, Any]) -> str:
    """The mode of the node; a node stored without one is a Mapping node."""
    return str(config.get("mode") or DEFAULT_MODE)


# ── the JSON mode ────────────────────────────────────────────────────


class _Object(dict[str, Any]):
    """A JSON object as read, with the keys that were written twice in it."""

    duplicates: list[str]


class _NotAllowedError(Exception):
    """``NaN`` or ``Infinity`` in a JSON text (the format has no such number)."""


def _read_object(pairs: list[tuple[str, Any]]) -> _Object:
    found = _Object()
    found.duplicates = []
    for key, value in pairs:
        if key in found:
            found.duplicates.append(key)
        found[key] = value
    return found


def _refuse_constant(name: str) -> Any:
    raise _NotAllowedError(name)


def _path(path: str, key: str) -> str:
    return f"{path}.{key[:40]}"


def _check_keys(value: Any, path: str) -> None:
    """The first key that is written twice, in the order of the document."""
    if isinstance(value, _Object):
        if value.duplicates:
            raise FieldsError(
                f"The key '{value.duplicates[0][:40]}' at {_path(path, value.duplicates[0])} is set twice"
            )
        for key, item in value.items():
            _check_keys(item, _path(path, key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _check_keys(item, f"{path}[{index}]")


def parse_json_fields(text: str) -> dict[str, Any]:
    """The object of a JSON text; its top-level keys are the variables. :class:`FieldsError` for text that is not valid JSON (with the line and
    the column), for one that is not an object, for a key that is written twice or is not a variable name (it names the key and its path), and
    for a secret. The values are not filled in yet."""
    if not text.strip():
        raise FieldsError("The JSON is empty: write an object")
    if "${secret" in text:
        raise FieldsError(_SECRET_MESSAGE)
    try:
        document = json.loads(text, object_pairs_hook=_read_object, parse_constant=_refuse_constant)
    except json.JSONDecodeError as error:
        raise FieldsError(
            f"The JSON is not valid (line {error.lineno}, column {error.colno}): {error.msg}"
        ) from None
    except _NotAllowedError as error:
        raise FieldsError(
            f"The JSON is not valid: {error} is not allowed, write a number"
        ) from None
    if not isinstance(document, dict):
        raise FieldsError("The JSON must be an object: its keys become the variables")
    _check_keys(document, "$")
    for key in document:
        if not VAR_NAME.fullmatch(key):
            raise FieldsError(
                f"The key '{key[:40]}' at {_path('$', key)} is not a variable name ({_NAME_RULE})"
            )
    return dict(document)


def _filled(value: Any, view: RunView, path: str) -> Any:
    """``value`` with the references of every text filled in (the keys are not): built from the parsed JSON, so the result is valid JSON
    whatever the references hold."""
    if isinstance(value, str):
        try:
            return view.render(value)
        except ContextError as error:
            raise FieldsError(f"Value at {path}: {error}") from None
    if isinstance(value, dict):
        return {key: _filled(item, view, _path(path, key)) for key, item in value.items()}
    if isinstance(value, list):
        return [_filled(item, view, f"{path}[{index}]") for index, item in enumerate(value)]
    return value


# ── the Markdown mode ────────────────────────────────────────────────


def markdown_name(config: dict[str, Any]) -> str:
    """The name of the variable the text becomes; :class:`FieldsError` when none is set or it is not a variable name."""
    name = str(config.get("markdown_name") or "").strip()
    if not name:
        raise FieldsError("No variable name is set for the text")
    if not VAR_NAME.fullmatch(name):
        raise FieldsError(f"'{name[:40]}' is not a variable name ({_NAME_RULE})")
    return name


def check_markdown_name(value: str) -> None:
    """The rule of the setting: empty is allowed (not chosen yet), anything else is a variable name."""
    if value.strip():
        markdown_name({"markdown_name": value})


def check_markdown_text(value: str) -> None:
    if "${secret" in value:
        raise FieldsError(_SECRET_MESSAGE)


def check_json_text(value: str) -> None:
    """The rule of the setting: empty is allowed (nothing written yet), anything else must be an acceptable JSON object."""
    if value.strip():
        parse_json_fields(value)


# ── what a node sets, for the check and the editor ───────────────────


def variable_names(config: dict[str, Any]) -> list[str]:
    """The variables the node sets by its mode (the editor mirrors this in ``reference-completion.js``); none when the text of its mode is not valid."""
    mode = mode_of(config)
    try:
        if mode == "mapping":
            return list(parse_fields(str(config.get("fields") or "")))
        if mode == "json":
            return list(parse_json_fields(str(config.get("json") or "")))
        if mode == "markdown":
            return [markdown_name(config)]
    except FieldsError:
        return []
    return []


def problem_of(config: dict[str, Any]) -> str | None:
    """What is wrong with the node's settings in the JSON and Markdown modes, as the run would say it (the check before publishing); ``None`` for a
    node that is fine and for a Mapping node (it is checked as before: its settings are checked when they are saved)."""
    try:
        match mode_of(config):
            case "json":
                if not parse_json_fields(str(config.get("json") or "")):
                    return "No field is set"
            case "markdown":
                markdown_name(config)
                check_markdown_text(str(config.get("markdown") or ""))
    except FieldsError as error:
        return str(error)
    return None


# ── running ──────────────────────────────────────────────────────────


def _bytes(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _text_of(value: Any) -> str:
    """The text a value has in its file: a text as it is, any other value as indented JSON."""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)


def _field_file(field: str, value: Any) -> str:
    return f"{FIELD_PREFIX}{field}.{'md' if isinstance(value, str) else 'json'}"


def _markdown_file(field: str, value: Any) -> str:
    return MARKDOWN_FILE


def _as_file(path: str, text: str, name: str, output: str) -> NodeResult:
    """The whole content as the file ``path`` of the node and no variable (ADR-140): only when not even the markers of the long values fit the variables of
    the run; the step says so."""
    raw = text.encode("utf-8")
    listed = [{"path": path, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}]
    result = NodeResult(
        "pass",
        output=output,
        data={"files": listed},
        detail={"files": listed},
        reason=(
            f"Note: the content does not fit the variables of the run ({VARS_LIMIT_BYTES // 1024} KiB for all of them, "
            f"{MAX_VARS} per node), so no variable is set: it is the file {path} of this node, "
            f"for later nodes as ${{node:{name}.file:{path}}}"
        ),
    )
    result.files = [ResultFile(path, text)]
    return result


def _as_variables(
    values: dict[str, Any],
    output: str,
    data: dict[str, Any] | None = None,
    left: list[tuple[str, ResultFile]] | None = None,
) -> NodeResult:
    """The values as variables, and as the ``data`` of the node while that stays small (see :data:`DATA_COPY_LIMIT_BYTES`). ``data`` is what the node's
    ``data`` holds when it is not the values themselves, and ``left`` the values that were left in files, as ``(field, file)``, with the note that says so."""
    shown = values if data is None else data
    if _bytes(shown) <= DATA_COPY_LIMIT_BYTES:
        result = NodeResult("pass", output=output, data=dict(shown), variables=values)
    else:
        result = NodeResult(
            "pass",
            output=output,
            data={},
            variables=values,
            reason=(
                f"Note: the values are over {DATA_COPY_LIMIT_BYTES // 1024} KiB, so they are variables only (${{var.NAME}}) "
                "and not also the data of this node"
            ),
        )
    if left:
        listed = [
            {
                "path": item.path,
                "size": len(item.content.encode("utf-8")),
                "sha256": hashlib.sha256(item.content.encode("utf-8")).hexdigest(),
            }
            for _, item in left
        ]
        result.detail = {"files": listed}
        result.files = [item for _, item in left]
        if result.reason is None:
            result.reason = _note(left)
    return result


def _leave_in_files(
    values: dict[str, Any],
    current: dict[str, Any],
    node_id: str,
    path_of: Callable[[str, Any], str],
) -> tuple[dict[str, Any], dict[str, Any], list[tuple[str, ResultFile]]] | None:
    """``(the variables, the data, the files as (field, file))`` of ``values`` when the longest of them are left in files until the rest fits the variables of the run on top of
    ``current`` (:func:`fits_variables`); ``None`` when not even all the markers fit (the caller leaves the whole content in one file). A value whose marker
    would not be shorter than the value is never taken out (nothing short is). The variable holds the marker with the id of the node, the data the plain one."""
    if len(values) > MAX_VARS:
        return None
    held, shown = dict(values), dict(values)
    files: list[tuple[str, ResultFile]] = []
    for field in sorted(values, key=lambda f: -_bytes(values[f])):
        if fits_variables(current, held):
            break
        text = _text_of(values[field])
        path = path_of(field, values[field])
        if _bytes(marker(path, len(text), node_id)) >= _bytes(values[field]):
            break  # what is left is small: a marker would not make it smaller
        held[field] = marker(path, len(text), node_id)
        shown[field] = marker(path, len(text))
        files.append((field, ResultFile(path, text)))
    return (held, shown, files) if fits_variables(current, held) else None


def _note(left: list[tuple[str, ResultFile]]) -> str:
    """The note of the step for the values that were left in files: which, how long, and how they are read (never as a file)."""
    parts = [f"{field} ({len(item.content):,} characters)" for field, item in left]
    return (
        f"Note: too long for the variables of the run ({VARS_LIMIT_BYTES // 1024} KiB for all of them): {', '.join(parts)}. "
        "Each is kept in a file of this node and read back whole by the system, so ${var.NAME} and the data of this node are the whole value"
    )


def _settle(
    values: dict[str, Any],
    output: str,
    view: RunView,
    limits: FileLimits,
    name: str,
    node_id: str,
    *,
    path_of: Callable[[str, Any], str],
    whole_file: tuple[str, Callable[[], str], str],
    what: Callable[[str], str],
) -> NodeResult:
    """The result of a node whose ``values`` are all variables (ADR-140): as they are when they fit, else the longest left in files with their markers
    in the variables and the data. ``whole_file`` is ``(path, text, what)`` of the one file that holds everything when not even the markers fit (the text
    is made only then); ``what`` names a value in the message of one that is longer than a file may be."""
    current = view.context.vars
    if fits_variables(current, values):
        return _as_variables(values, output)
    left = _leave_in_files(values, current, node_id, path_of)
    if left is None:
        path, make_text, label = whole_file
        text = make_text()
        sizes = [(label, len(text.encode("utf-8")))]
    else:
        sizes = [(what(field), len(item.content.encode("utf-8"))) for field, item in left[2]]
    for label, size in sizes:
        if size > limits.max_file_bytes:
            return failed(
                f"The {label} is {size} bytes, longer than the {limits.max_file_bytes} bytes a file may have",
                kind="invalid_input",
            )
    if not view.keeps_files:
        return failed(
            "The content is too long to keep in the variables of the run, and the files of this node are not kept here "
            "(not in the action of a guard): use the node in an action of a pipeline",
            kind="limit_reached",
        )
    if left is None:
        return _as_file(path, text, name, output)
    held, shown, files = left
    return _as_variables(held, output, shown, files)


def _run_mapping(
    config: dict[str, Any], view: RunView, limits: FileLimits, name: str, node_id: str
) -> NodeResult:
    try:
        templates = parse_typed_fields(str(config.get("fields") or ""))
    except FieldsError as error:
        return failed(str(error), kind="invalid_input")
    if not templates:
        return failed("No field is set", kind="invalid_input")
    detect = config.get("value_types") == "detect"
    values: dict[str, Any] = {}
    for field_name, (kind, template) in templates.items():
        try:
            text = view.render(template)
        except ContextError as error:
            return failed(f"Field '{field_name}': {error}", kind="invalid_input")
        if kind is None:
            values[field_name] = _typed(text) if detect else text
            continue
        try:
            values[field_name] = _typed_as(kind, text)
        except FieldsError as error:
            return failed(f"Field '{field_name}' ({kind}): {error}", kind="invalid_input")
    try:
        check_vars(values)
    except ContextError as error:
        return failed(f"Invalid fields: {error}", kind="invalid_input")
    output = json.dumps(values, ensure_ascii=False, separators=(",", ":"))
    return _settle(
        values,
        output,
        view,
        limits,
        name,
        node_id,
        path_of=_field_file,
        whole_file=(JSON_FILE, lambda: json.dumps(values, ensure_ascii=False, indent=2), "JSON"),
        what=lambda field: f"field '{field}'",
    )


def _run_json(
    config: dict[str, Any], view: RunView, limits: FileLimits, name: str, node_id: str
) -> NodeResult:
    try:
        document = parse_json_fields(str(config.get("json") or ""))
        if not document:
            return failed("No field is set", kind="invalid_input")
        values = {key: _filled(item, view, _path("$", key)) for key, item in document.items()}
        check_values(values)
    except FieldsError as error:
        return failed(str(error), kind="invalid_input")
    except ContextError as error:
        return failed(f"Invalid fields: {error}", kind="invalid_input")
    output = json.dumps(values, ensure_ascii=False, separators=(",", ":"))
    return _settle(
        values,
        output,
        view,
        limits,
        name,
        node_id,
        path_of=_field_file,
        whole_file=(JSON_FILE, lambda: json.dumps(values, ensure_ascii=False, indent=2), "JSON"),
        what=lambda field: f"field '{field}'",
    )


def _run_markdown(
    config: dict[str, Any], view: RunView, limits: FileLimits, name: str, node_id: str
) -> NodeResult:
    try:
        variable = markdown_name(config)
        template = str(config.get("markdown") or "")
        check_markdown_text(template)
        try:
            text = view.render(template)
        except ContextError as error:
            raise FieldsError(f"Text: {error}") from None
    except FieldsError as error:
        return failed(str(error), kind="invalid_input")
    return _settle(
        {variable: text},
        text,
        view,
        limits,
        name,
        node_id,
        path_of=_markdown_file,
        whole_file=(MARKDOWN_FILE, lambda: text, "text"),
        what=lambda field: "text",
    )


def run_set(
    config: dict[str, Any],
    view: RunView,
    files: FileLimits | None = None,
    name: str = "NAME",
    node_id: str = "",
) -> NodeResult:
    """Fill every field and hand the engine the variables (it stores them only when the node passes); ``name`` is the node's, for the note that names its
    file, ``node_id`` its id, which a variable that holds the marker of a long value names as the owner of the file."""
    limits = files or FileLimits()
    mode = mode_of(config)
    if mode == "mapping":
        return _run_mapping(config, view, limits, name, node_id)
    if mode == "json":
        return _run_json(config, view, limits, name, node_id)
    if mode == "markdown":
        return _run_markdown(config, view, limits, name, node_id)
    return failed(
        f"Unknown mode '{mode[:40]}': use mapping, json or markdown", kind="invalid_input"
    )
