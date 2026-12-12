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

The variables go through the same checks as a Code node's (``check_vars``: names, nesting, count, size). In every mode content that does not fit
the variables of the run is **not** a failure: it is the file ``json.json`` / ``text.md`` of the node and sets no variable (:func:`fits_variables` decides, ADR-140;
the Mapping mode joined the others in ADR-142, second pass: a field of the standard length, 100,000 characters, would otherwise fail the node).

A secret is never a source: a variable is plain data that every later node and the history can read.
"""

from __future__ import annotations

import hashlib
import json
import math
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
from openartifact.engine.results import FileLimits, NodeResult, ResultFile, failed

MAX_FIELDS = 100
MODES = ("mapping", "json", "markdown")
#: The types a row of the Mapping mode may name (``name: type = value``, ADR-140).
FIELD_TYPES = ("string", "number", "boolean", "json")
_NOT_JSON = object()
DEFAULT_MODE = "mapping"
#: The files of a node that does not fit its content into variables (ADR-140), for later nodes as ``${node:NAME.file:json.json}``.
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


def _too_large_for_a_file(what: str, text: str, limits: FileLimits) -> NodeResult | None:
    size = len(text.encode("utf-8"))
    if size <= limits.max_file_bytes:
        return None
    return failed(
        f"The {what} is {size} bytes, longer than the {limits.max_file_bytes} bytes a file may have",
        kind="invalid_input",
    )


def _as_file(path: str, text: str, name: str, output: str) -> NodeResult:
    """The content that does not fit the variables as the file ``path`` of the node (no variable, ADR-140); the step says so."""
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


def _as_variables(values: dict[str, Any], output: str) -> NodeResult:
    """The values as variables, and as the ``data`` of the node while that stays small (see :data:`DATA_COPY_LIMIT_BYTES`)."""
    if _bytes(values) <= DATA_COPY_LIMIT_BYTES:
        return NodeResult("pass", output=output, data=dict(values), variables=values)
    return NodeResult(
        "pass",
        output=output,
        data={},
        variables=values,
        reason=(
            f"Note: the values are over {DATA_COPY_LIMIT_BYTES // 1024} KiB, so they are variables only (${{var.NAME}}) "
            "and not also the data of this node"
        ),
    )


def _run_mapping(
    config: dict[str, Any], view: RunView, limits: FileLimits, name: str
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
    if fits_variables(view.context.vars, values):
        return _as_variables(values, output)
    text = json.dumps(values, ensure_ascii=False, indent=2)
    return _too_large_for_a_file("JSON", text, limits) or _as_file(JSON_FILE, text, name, output)


def _run_json(config: dict[str, Any], view: RunView, limits: FileLimits, name: str) -> NodeResult:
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
    if fits_variables(view.context.vars, values):
        return _as_variables(values, output)
    text = json.dumps(values, ensure_ascii=False, indent=2)
    return _too_large_for_a_file("JSON", text, limits) or _as_file(JSON_FILE, text, name, output)


def _run_markdown(
    config: dict[str, Any], view: RunView, limits: FileLimits, name: str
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
    if fits_variables(view.context.vars, {variable: text}):
        return _as_variables({variable: text}, text)
    return _too_large_for_a_file("text", text, limits) or _as_file(MARKDOWN_FILE, text, name, text)


def run_set(
    config: dict[str, Any],
    view: RunView,
    files: FileLimits | None = None,
    name: str = "NAME",
) -> NodeResult:
    """Fill every field and hand the engine the variables (it stores them only when the node passes); ``name`` is the node's, for the note
    that names its file."""
    limits = files or FileLimits()
    mode = mode_of(config)
    if mode == "mapping":
        return _run_mapping(config, view, limits, name)
    if mode == "json":
        return _run_json(config, view, limits, name)
    if mode == "markdown":
        return _run_markdown(config, view, limits, name)
    return failed(
        f"Unknown mode '{mode[:40]}': use mapping, json or markdown", kind="invalid_input"
    )
