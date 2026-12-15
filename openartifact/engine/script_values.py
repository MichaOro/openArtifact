"""The declared values and files of a Code node (ADR-185): what the node takes in and what it promises to hand back, beside the free ``context`` and ``result``.

* **Input values** (setting ``input_values``, a list of ``name``, ``type``, ``value``): each ``value`` is a text with references, worked out by the
  application before the script runs and read as the declared type (:func:`bind_values`). The script finds them as ``context["values"][name]``, typed:
  a number is a number, a list is a list. They go into the text of ``context.json`` that the job carries (:func:`with_values`), never into the run
  context, so the limit of the run context does not apply to them; each is at most a content text (100,000 characters), all together at most
  :data:`MAX_VALUES_JSON_BYTES` as JSON.
* **Output values** (``output_values``, a list of ``name``, ``type``, ``required``): read from ``result["data"][name]`` after the run (:func:`check_declared`). A
  required one that is missing or ``null``, and one that does not fit its type, fails the node and names the value; one that is not required and
  missing is empty (``null``) in ``data``. A key of ``data`` that is not declared is left as the script made it.
* **Output files** (``output_files``, one path a line, ``?`` at the end for an optional one): read from ``result["files"]``; a required file the script did not
  return fails the node and names the file.

Nothing is read from the code: a name is declared in the settings or it is not declared.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from openartifact.engine.context import ContextError, RunView
from openartifact.engine.results import NodeResult
from openartifact.engine.script_runner import ScriptResultError
from openartifact.graph import field_schema
from openartifact.runtime import file_paths

#: The most the values of one node may be together as JSON text: the request to the runner is bounded and the context takes the rest.
MAX_VALUES_JSON_BYTES = 3 * 1024 * 1024
#: How much of a value an error message shows.
SHOWN_CHARS = 60


def _shown(value: Any) -> str:
    text = json.dumps(
        value, ensure_ascii=False, default=str
    )  # as JSON, so that the text "3" and the number 3 are told apart
    return text if len(text) <= SHOWN_CHARS else f"{text[:SHOWN_CHARS]}..."


def declared(config: Mapping[str, Any], key: str) -> list[dict[str, Any]]:
    """The list of fields a node declares in the setting ``key`` (``input_values`` or ``output_values``; the stored list is checked when it is saved).
    A declared output is required unless it says it is not."""
    try:
        return field_schema.normalise(
            config.get(key) or [],
            "value" if key == "input_values" else None,
            (),
            key == "output_values",
        )
    except ValueError as error:
        raise ScriptResultError(f"The setting {key} is not valid: {error}") from None


def bind_values(config: Mapping[str, Any], view: RunView) -> dict[str, Any]:
    """The typed input values of a node: for each declared one its ``value`` worked out in the run and read as its type. An empty value is ``""`` for a text
    and ``None`` for another type. :class:`ScriptResultError` names the value and says what is wrong (it is the node's reason)."""
    values: dict[str, Any] = {}
    for spec in declared(config, "input_values"):
        name, kind = spec["name"], spec["type"]
        try:
            text = view.render(str(spec.get("value") or ""))
        except ContextError as error:
            raise ScriptResultError(f'Input value "{name}": {error}') from None
        if kind != "text" and not text.strip():
            values[name] = None
            continue
        try:
            values[name] = field_schema.coerce(spec, text)
        except ValueError as error:
            raise ScriptResultError(
                f'Input value "{name}" does not fit its type ({kind}): {error}'
            ) from None
    if len(json.dumps(values, ensure_ascii=False).encode("utf-8")) > MAX_VALUES_JSON_BYTES:
        raise ScriptResultError(
            f"The input values are together more than the {MAX_VALUES_JSON_BYTES // (1024 * 1024)} MiB one Code node may be given"
        )
    return values


def with_values(context_json: str, values: Mapping[str, Any]) -> str:
    """The text of ``context.json`` with the input values added as ``values`` (the text unchanged when the node declares none)."""
    if not values:
        return context_json
    context = json.loads(context_json)
    context["values"] = dict(values)
    return json.dumps(context, ensure_ascii=False, separators=(",", ":"))


def _fails(result: NodeResult, reason: str) -> NodeResult:
    """The result of a node whose script ran but did not hand back what the node declares: the printed text stays, the data and the files go."""
    return NodeResult(
        "fail",
        result.exit_code,
        result.output,
        reason,
        None,
        result.duration,
        error_kind="result_invalid",
    )


def check_declared(
    result: NodeResult,
    values: Sequence[Mapping[str, Any]],
    files: Sequence[file_paths.OutputFile],
) -> NodeResult:
    """``result`` of a passing node checked against the declared output values and files (see the module text); a failing result is returned as it is."""
    if result.outcome != "pass":
        return result
    data = dict(result.data or {})
    for spec in values:
        name = spec["name"]
        value = data.get(name)
        if value is None:
            if spec["required"]:
                return _fails(
                    result,
                    f'Output value "{name}" is declared but the code did not set it in result["data"]',
                )
            data[name] = None
            continue
        if field_schema.value_problem(spec, value) is not None:
            return _fails(
                result,
                f'Output value "{name}" does not fit its type ({spec["type"]}): the code set {_shown(value)}',
            )
    returned = {item.path for item in result.files}
    for item in files:
        if item.required and item.path not in returned:
            return _fails(
                result,
                f'Output file "{item.path}" is declared but the code did not return it in result["files"]',
            )
    if values:
        result.data = data
    return result
