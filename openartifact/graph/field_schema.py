"""A flat list of fields as a schema, and the check of a document against it (ADR-080).

One small module that says what a schema of fields is, how a stored list is checked, what a model is told (a JSON schema of an object) and
how a document it hands over is validated. It does not know the node that uses it: the Hand Over Tool (``agents/local_tools.py``) is the
first user, and whatever needs "the model answers in this shape" later uses the same list, the same editor (``components/schema-fields.js``)
and the same :func:`validate`.

A **field** is ``{"name", "type", "required", "description", "choices"?}``:

- ``text``: a text of at most :data:`MAX_TEXT_CHARS` characters (the length of every content text of the application);
- ``number``: a number (whole or decimal, not a boolean, not a text);
- ``boolean``: ``true`` or ``false``;
- ``choice``: one of the ``choices`` (2 to :data:`MAX_CHOICES` texts), as a text;
- ``list``: a list of at most :data:`MAX_LIST_ITEMS` texts, each of at most :data:`MAX_ITEM_CHARS` characters;
- ``data`` (only where a setting offers it, :data:`DATA_TYPE`: the input and output values of a Code node): a list whose entries are texts, numbers, ``true``,
  ``false``, objects or lists, never ``null`` (the list of ``engine/lists.py``), or an object. ``list`` stays a list of texts because a model is told that shape.

The schema is **flat**: no field holds an object or a list of objects. A document may hold the fields of the schema and nothing else.
Validation is plain data checking; nothing in a document is read as a reference or executed, and it comes back to the writer as the
exact list of what is wrong (all of it at once, so one more try can fix it).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from openartifact.engine.limits import content_chars, content_most, content_named
from openartifact.schemas_common import BODY_MAX_LENGTH
from openartifact.validation import names

MAX_FIELDS = 30
MAX_DESCRIPTION_CHARS = 300
MAX_CHOICES = 20
MAX_CHOICE_CHARS = 60
#: A text (and an entry of a list of texts) is a content string: the one length of a card text, a comment and an input of the assistant.
#: What does not fit what a run keeps in its context is left in a file (``agents/answer_format.py``, ADR-142), never refused for its size.
#: The checks read the length in effect (``limits.content_chars()``: a run the length it froze, a request the length stored now, ADR-178
#: addendum 3); the constants are its value at the default sizes.
MAX_TEXT_CHARS = BODY_MAX_LENGTH
MAX_LIST_ITEMS = 50
MAX_ITEM_CHARS = BODY_MAX_LENGTH
#: The size of a whole document (UTF-8 bytes of its JSON): the bounds of the setting and its default.
MIN_DOCUMENT_BYTES, MAX_DOCUMENT_BYTES, DEFAULT_DOCUMENT_BYTES = 1024, 65536, 16384

#: The names of the fields and the variable of a Code node's code are checked by ``validation/names.py`` (ADR-186), the one place of that rule.
TYPES = ("text", "number", "boolean", "choice", "list")
#: The type of a value that is a list of any entries or an object (ADR-185 update 3): not in :data:`TYPES`, a setting offers it (``field_data``).
DATA_TYPE = "data"
TYPE_LABELS = {
    "text": "Text",
    "number": "Number",
    "boolean": "True or false",
    "choice": "Choice",
    "list": "List of texts",
    "data": "List or object",
}


def coerce(field: Mapping[str, Any], text: str) -> Any:
    """The value a text stands for in the type of ``field`` (an input given as text, an output built from references);
    :class:`ValueError` says in plain words why it does not fit. A text field keeps the text; a number is read as a whole or decimal
    number; a boolean is ``true`` or ``false``; a choice is one of its values; a list is a JSON list of texts or one text per line."""
    name, kind = field["name"], field["type"]
    if kind == "text":
        if len(text) > content_chars():
            raise ValueError(
                f"'{name}' is longer than {content_chars()} characters ({content_named()})"
            )
        return text
    if kind == "number":
        try:
            number = float(text.strip())
        except ValueError:
            raise ValueError(f"'{name}' must be a number, not '{text[:40]}'") from None
        if number != number or number in (float("inf"), float("-inf")):
            raise ValueError(f"'{name}' must be a finite number")
        return int(number) if number.is_integer() else number
    if kind == "boolean":
        lowered = text.strip().lower()
        if lowered not in ("true", "false"):
            raise ValueError(f"'{name}' must be true or false, not '{text[:40]}'")
        return lowered == "true"
    if kind == "choice":
        if text not in field["choices"]:
            raise ValueError(f"'{name}' must be one of: {', '.join(field['choices'])}")
        return text
    items: Any
    stripped = text.strip()
    if kind == DATA_TYPE:
        if stripped.startswith(("[", "{")):
            try:
                items = json.loads(stripped, parse_constant=_not_finite)
            except ValueError as error:
                raise ValueError(
                    f"'{name}' is not valid JSON ({str(error)[:80]}): give a JSON array or object, or one text per line"
                ) from None
        else:
            items = [line for line in text.splitlines() if line.strip()]
        problem = _problem(field, items)
        if problem:
            raise ValueError(problem)
        return items
    if stripped.startswith("["):
        try:
            items = json.loads(stripped)
        except ValueError:
            raise ValueError(f"'{name}' must be a list of texts") from None
    else:
        items = [line for line in text.splitlines() if line.strip()]
    problem = _problem(field, items)
    if problem:
        raise ValueError(problem)
    return items


def _not_finite(constant: str) -> Any:
    raise ValueError(f"{constant} is not a JSON value")


def _json_lists(text: str) -> list[str] | None:
    """The entries of ``text`` when it is several JSON lists of texts one after the other (``["a"]\n\n["b"]``), which a model writes when it
    gives one list per gap; ``None`` when it is anything else. Only lists of texts and whitespace between them count."""
    decoder, position, entries = json.JSONDecoder(), 0, []
    text = text.strip()
    while position < len(text):
        try:
            value, position = decoder.raw_decode(text, position)
        except ValueError:
            return None
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            return None
        entries += value
        while position < len(text) and text[position].isspace():
            position += 1
    return entries or None


def _loose_list(text: str) -> list[str] | None:
    """The entries of a text that is a list of texts in JSON but for quotes inside an entry that were not escaped (``["say "hi" | x", "b"]``), which
    a model writes when an entry quotes something; ``None`` when it is not of that shape. Only the quote that closes an entry (``", "`` between two
    entries, ``"]`` at the end) ends it, a quote anywhere else belongs to the entry. An entry that itself holds ``", "`` is split there."""
    text = text.strip()
    if not (text.startswith('["') and text.endswith('"]')):
        return None
    try:
        json.JSONDecoder().raw_decode(text)
    except ValueError:
        pass
    else:
        return None  # it starts with a complete list and goes on: that is no list with quotes in an entry
    entries = []
    for piece in re.split(r'"\s*,\s*"', text[2:-2]):
        for candidate in (piece, re.sub(r'(?<!\\)"', '\\\\"', piece)):
            try:
                entries.append(json.loads(f'"{candidate}"', strict=False))
                break
            except ValueError:
                continue
        else:
            entries.append(piece)
    return entries or None


def read_lists(fields: list[dict[str, Any]], arguments: Any) -> Any:
    """``arguments`` with each list field that came as one text read as a list (ADR-085): a model often puts a list into a text, either
    as JSON (``["a", "b"]``, also several lists after each other) or as one entry per line. It is read the way a list input is
    (:func:`coerce`); also the text of a JSON list with quotes in an entry that were not escaped; a text that is none of these stays as it is and is refused with the other problems, so nothing is guessed beyond that."""
    if not isinstance(arguments, dict):
        return arguments
    read = dict(arguments)
    for field in fields:
        value = read.get(field["name"])
        if field["type"] == "list" and isinstance(value, str):
            try:
                read[field["name"]] = coerce(field, value)
            except ValueError:
                entries = _json_lists(value) if value.lstrip().startswith("[") else None
                if entries is None:
                    entries = _loose_list(value)
                if entries is not None and _problem(field, entries) is None:
                    read[field["name"]] = entries
    return read


def types_for(extra: str | None = None, data: bool = False) -> list[str]:
    """The types a list of fields offers: those of :data:`TYPES` (no choice for a value) and, where the setting says so, ``data``."""
    return [t for t in TYPES if not (extra == "value" and t == "choice")] + (
        [DATA_TYPE] if data else []
    )


def describe(
    extra: str | None = None, variable: bool = False, data: bool = False
) -> dict[str, Any]:
    """What an editor needs to draw the list: the types, the bounds (and which extra text a field carries, and whether a field names a variable)."""
    return {
        **({"field_extra": extra} if extra else {}),
        **({"field_variable": True} if variable else {}),
        "field_types": types_for(extra, data),
        # an output is not "required": it is worked out when the action ends
        "field_required": extra != "value",
        "max_fields": MAX_FIELDS,
        "field_limits": {
            "name_chars": names.DATA_NAME_MAX,
            "description_chars": MAX_DESCRIPTION_CHARS,
            "choices": [2, MAX_CHOICES],
            "choice_chars": MAX_CHOICE_CHARS,
            "extra_chars": content_chars(),
        },
    }


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _number(value: Any) -> bool:
    return (
        isinstance(value, int | float) and not isinstance(value, bool) and value == value
    )  # not NaN


#: A list of fields may carry one more text per field: the default of an input (``default``) or the value of an output (``value``), ADR-083.
EXTRAS = ("default", "value")
MAX_EXTRA_CHARS = BODY_MAX_LENGTH


#: Field names a list may not use because the result it becomes the data of already has them (``reserved`` of :func:`normalise`, the
#: ``field_reserved`` of a setting): the answer format of an agent (ADR-085) puts its fields next to the data of the agent's own run.
RESERVED_NAMES: dict[str, tuple[str, ...]] = {
    "agent_data": (
        "agent_id",
        "agent_version",
        "provider",
        "model",
        "usage",
        "finish_reason",
        "attempts",
        "status",
        "iterations",
        "max_iterations",
        "limit_reached",
        "fallback",
        "fallback_used",
        "tools",
        "repaired",
        "answer_calls",
    )
}


def normalise(
    value: Any,
    extra: str | None = None,
    reserved: tuple[str, ...] = (),
    required_default: bool = False,
    variable: bool = False,
    data: bool = False,
) -> list[dict[str, Any]]:
    """The list as it is stored; :class:`ValueError` with a plain message when it is no list of fields.

    With ``extra`` (``"default"`` or ``"value"``) every field may carry that one more text, kept as written (it may hold references).
    A name in ``reserved`` is refused (see :data:`RESERVED_NAMES`). A field that does not say whether it is required is ``required_default``
    (the declared output values of a Code node are required unless they say otherwise, ADR-185). With ``variable`` a field may name the
    ``variable`` of the code it is read from (a Code node's output value, ADR-185 update): a plain name of the script; a field that gives only
    the variable is named like it (which must then be a valid name), one that gives only the name is read from the variable of that name.
    With ``data`` the type ``data`` is allowed too (a list of any entries or an object, :data:`DATA_TYPE`).
    """
    if not isinstance(value, list):
        raise ValueError("The fields must be a list")
    if len(value) > MAX_FIELDS:
        raise ValueError(f"At most {MAX_FIELDS} fields")
    seen: set[str] = set()
    stored: list[dict[str, Any]] = []
    for position, item in enumerate(value, start=1):
        if not isinstance(item, Mapping):
            raise ValueError(f"Field {position} must be an object")
        allowed = {
            "name",
            "type",
            "required",
            "description",
            "choices",
            *([extra] if extra else []),
            *(["variable"] if variable else []),
        }
        unknown = sorted(set(item) - allowed)
        if unknown:
            raise ValueError(f"Field {position} has no option '{unknown[0][:40]}'")
        name = item.get("name")
        code_variable = item.get("variable") if variable else None
        if code_variable is not None and not isinstance(code_variable, str):
            raise ValueError(f"Field {position}: the variable is a text")
        code_variable = (code_variable or "").strip()
        if code_variable and (problem := names.validate(names.PYTHON_VARIABLE, code_variable)):
            raise ValueError(f"Field {position}: {problem}")
        if code_variable and (name is None or name == ""):
            name = code_variable
        if problem := names.validate(names.DATA_NAME, name):
            raise ValueError(f"Field {position}: {problem}")
        assert isinstance(name, str)
        if name in reserved:
            raise ValueError(
                f"The field name '{name}' is used by the agent's own data: choose another name"
            )
        if name in seen:
            raise ValueError(f"The field '{name}' is there twice")
        seen.add(name)
        kind = item.get("type", "text")
        if kind not in types_for(extra, data):
            allowed_types = types_for(extra, data)
            raise ValueError(f"Field '{name}': the type is one of {', '.join(allowed_types)}")
        required = item.get("required", required_default)
        if not isinstance(required, bool):
            raise ValueError(f"Field '{name}': required is true or false")
        description = item.get("description", "")
        if not isinstance(description, str) or len(description) > MAX_DESCRIPTION_CHARS:
            raise ValueError(
                f"Field '{name}': the description is a text of at most {MAX_DESCRIPTION_CHARS} characters"
            )
        entry: dict[str, Any] = {
            "name": name,
            "type": kind,
            "required": required,
            "description": description.strip(),
        }
        if code_variable:
            entry["variable"] = code_variable
        choices = item.get("choices")
        if kind == "choice":
            if (
                not isinstance(choices, list)
                or not all(isinstance(c, str) for c in choices)
                or not 2 <= len(cleaned := [c.strip() for c in choices if c.strip()]) <= MAX_CHOICES
            ):
                raise ValueError(f"Field '{name}': a choice needs 2 to {MAX_CHOICES} values")
            if any(len(c) > MAX_CHOICE_CHARS for c in cleaned):
                raise ValueError(
                    f"Field '{name}': a value is at most {MAX_CHOICE_CHARS} characters"
                )
            if len(set(cleaned)) != len(cleaned):
                raise ValueError(f"Field '{name}': a value is there twice")
            entry["choices"] = cleaned
        elif choices not in (None, []):
            raise ValueError(f"Field '{name}': only a choice has values")
        if extra and item.get(extra) not in (None, ""):
            text = item[extra]
            if not isinstance(text, str) or len(text) > content_chars():
                raise ValueError(f"Field '{name}': the {extra} is a text of {content_most()}")
            entry[extra] = text
        stored.append(entry)
    return stored


def fields_error(value: Any, extra: str | None = None) -> str | None:
    """Why ``value`` is no list of fields (plain words), or ``None``."""
    try:
        normalise(value, extra)
    except ValueError as error:
        return str(error)
    return None


def json_schema(fields: list[dict[str, Any]]) -> dict[str, Any]:
    """What the model is told: a JSON schema of an object with exactly these fields (``additionalProperties`` false)."""
    properties: dict[str, Any] = {}
    for field in fields:
        kind = field["type"]
        found: dict[str, Any]
        if kind == "number":
            found = {"type": "number"}
        elif kind == "boolean":
            found = {"type": "boolean"}
        elif kind == "choice":
            found = {"type": "string", "enum": list(field["choices"])}
        elif kind == "list":
            found = {
                "type": "array",
                "items": {"type": "string", "maxLength": content_chars()},
                "maxItems": MAX_LIST_ITEMS,
            }
        else:
            found = {"type": "string", "maxLength": content_chars()}
        if field.get("description"):
            found["description"] = field["description"]
        properties[field["name"]] = found
    return {
        "type": "object",
        "properties": properties,
        "required": [f["name"] for f in fields if f["required"]],
        "additionalProperties": False,
    }


def _json_reason(text: str) -> str:
    """Where and why ``text`` is no JSON (plain words, short): what a model needs to repair a list it wrote as text."""
    try:
        json.loads(text.strip())
    except ValueError as error:
        return str(error)[:80]
    return "it is not a list of texts"


def _data_problem(name: str, value: Any) -> str | None:
    """Why ``value`` is no list of entries or object (:data:`DATA_TYPE`): the entry and what is wrong with it; ``None`` when it fits."""
    if isinstance(value, str):
        return f"'{name}' must be a list or an object, not one text"
    if isinstance(value, dict):
        return None
    if not isinstance(value, list):
        return f"'{name}' must be a list or an object"
    for number, entry in enumerate(value, start=1):
        if entry is None:
            return f"'{name}': entry {number} is null; an entry is a text, a number, true, false, an object or a list"
        if isinstance(entry, float) and entry != entry:
            return f"'{name}': entry {number} is not a number"
        if isinstance(entry, float) and entry in (float("inf"), float("-inf")):
            return f"'{name}': entry {number} is not a finite number"
        if isinstance(entry, str) and len(entry) > content_chars():
            return f"'{name}': entry {number} is longer than {content_chars()} characters"
    return None


def value_problem(field: Mapping[str, Any], value: Any) -> str | None:
    """Why ``value`` (a real value, not a text to read) does not fit the type of ``field``, in plain words; ``None`` when it fits."""
    return _problem(field, value)


def _problem(field: Mapping[str, Any], value: Any) -> str | None:
    name, kind = field["name"], field["type"]
    if kind == "text":
        if not isinstance(value, str):
            return f"'{name}' must be a text"
        if len(value) > content_chars():
            return f"'{name}' is longer than {content_chars()} characters"
    elif kind == "number":
        if not _number(value):
            return f"'{name}' must be a number"
    elif kind == "boolean":
        if not isinstance(value, bool):
            return f"'{name}' must be true or false"
    elif kind == "choice":
        if value not in field["choices"]:
            return f"'{name}' must be one of: {', '.join(field['choices'])}"
    elif kind == DATA_TYPE:
        return _data_problem(name, value)
    elif kind == "list":
        if isinstance(value, str):
            if value.lstrip().startswith("["):
                return f"'{name}' looks like a JSON list but is not valid JSON ({_json_reason(value)}): give a real array of texts, one entry per item, and escape every quote inside an entry as \\\""
            return f"'{name}' must be a list of texts, not one text: give a real array of texts, one entry per item"
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            return f"'{name}' must be a list of texts"
        if len(value) > MAX_LIST_ITEMS:
            return f"'{name}' has more than {MAX_LIST_ITEMS} entries"
        if any(len(v) > content_chars() for v in value):
            return f"'{name}' has an entry longer than {content_chars()} characters"
    return None


def document_problem(document: Mapping[str, Any], max_bytes: int) -> str | None:
    """Why ``document`` is too large for ``max_bytes`` (UTF-8 bytes of its JSON) or cannot be stored, in plain words; ``None`` when it fits."""
    try:
        size = len(json.dumps(document, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError):
        return "the document cannot be stored as JSON"
    if size > max_bytes:
        return f"the document is {size} bytes, more than the limit of {max_bytes} bytes"
    return None


def validate(
    fields: list[dict[str, Any]], document: Any, max_bytes: int | None = DEFAULT_DOCUMENT_BYTES
) -> list[str]:
    """What is wrong with ``document`` against ``fields``: the problems in plain words, empty when it fits.

    A field that is not required may be left out or be ``null``; a required one may be neither. A key the schema does not have is a
    problem (the message names the fields there are). The whole document is at most ``max_bytes`` of JSON; with ``None`` its size is not
    checked (a caller that leaves a long text in a file checks the size of what is left, see :func:`document_problem`).
    """
    if not isinstance(document, Mapping):
        return ["the document must be an object with the fields below"]
    problems: list[str] = []
    known = {f["name"]: f for f in fields}
    for key in document:
        if key not in known:
            listed = ", ".join(known) or "none"
            problems.append(f"unknown field '{str(key)[:40]}' (the fields are: {listed})")
    for field in fields:
        name = field["name"]
        if name not in document or document[name] is None:
            if field["required"]:
                problems.append(f"'{name}' is required")
            continue
        problem = _problem(field, document[name])
        if problem:
            problems.append(problem)
    if not problems and max_bytes is not None:
        problem = document_problem(document, max_bytes)
        if problem:
            problems.append(problem)
    return problems


def clean(fields: list[dict[str, Any]], document: Mapping[str, Any]) -> dict[str, Any]:
    """The document as stored: the schema's fields in the schema's order, left-out and ``null`` fields dropped."""
    return {f["name"]: document[f["name"]] for f in fields if document.get(f["name"]) is not None}
