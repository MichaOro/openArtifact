"""The changes of the Artifact node's *Update artifact* and *Create artifact* (ADR-111): what a card can be given in one go, as data.

A node holds a list of changes, ``[{"change": "state", "value": "Ready"}, {"change": "add_label", "value": "bug"}, ...]``. This module
is the one place that says which changes exist, which need a value (and a field name), and how a stored list is checked. The runner
(``engine/artifact_runner.py``) turns a list into one update of the card, the editor draws it (``Setting.describe`` carries ``changes``)
and the settings API validates with :func:`normalise`.

A value is text and may hold ``${node...}``, ``${var...}`` or ``${card...}``; what it names (a lane, a state, a label, a card, a pipeline,
a field) is checked when the node runs, against the board as it is then. What can be seen when the node is saved is checked now: an
unknown change, a missing value, a change that may be there only once, the same label added and removed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from openartifact.engine.limits import content_too_long
from openartifact.schemas_common import BODY_MAX_LENGTH

#: The most changes one node holds.
MAX_CHANGES = 40
#: The longest value of a change that names something on the board (a lane, a state, a label, a card, a pipeline: names and numbers).
MAX_VALUE_CHARS = 2000
#: The longest value of a change that writes content: the text of the card and the value of a text field hold a content string (ADR-142), the length
#: in effect (``limits.content_chars()``, ADR-178 addendum 3); this is its value at the default sizes.
MAX_BODY_CHARS = BODY_MAX_LENGTH
MAX_FIELD_NAME_CHARS = 64


@dataclass(frozen=True)
class ChangeSpec:
    """One kind of change: its key, the words the editor shows and what it takes."""

    key: str
    label: str
    help: str
    #: The change takes a value (``False``: the change is the whole thing, like *Archive*).
    value: bool = True
    #: The change names an artifact field (``field``) besides the value.
    field: bool = False
    #: The change may be in the list more than once (labels, fields); every other one only once.
    repeat: bool = False
    #: What the editor suggests for the value: ``states``, ``labels``, ``lanes``, ``pipelines``, ``stages``, ``actions`` or ``None``.
    suggest: str | None = None
    #: The change can be used when a card is created (archiving or taking off a label cannot).
    on_create: bool = True

    def describe(self) -> dict[str, Any]:
        data: dict[str, Any] = {"key": self.key, "label": self.label, "help": self.help}
        data.update(
            value=self.value, field=self.field, repeat=self.repeat, on_create=self.on_create
        )
        if self.suggest is not None:
            data["suggest"] = self.suggest
        return data


CHANGES: dict[str, ChangeSpec] = {
    spec.key: spec
    for spec in (
        ChangeSpec("title", "Set title", "The card's new title (one line)."),
        ChangeSpec("body", "Set text", "The card's new text (Markdown); empty clears it."),
        ChangeSpec(
            "lane", "Move to lane", "A lane by its name; the card goes to its top.", suggest="lanes"
        ),
        ChangeSpec("state", "Set state", "A state by its name.", suggest="states"),
        ChangeSpec(
            "add_label",
            "Add label",
            "A label by its name; the others stay.",
            repeat=True,
            suggest="labels",
        ),
        ChangeSpec(
            "remove_label",
            "Remove label",
            "A label by its name; one the card does not carry is no error.",
            repeat=True,
            suggest="labels",
            on_create=False,
        ),
        ChangeSpec(
            "parent",
            "Set parent",
            "The number of the parent card, for example 42 or ${node.NAME.data.number}.",
        ),
        ChangeSpec(
            "no_parent",
            "Remove parent",
            "Takes the card out of its parent.",
            value=False,
            on_create=False,
        ),
        ChangeSpec(
            "pipeline",
            "Set pipeline",
            "Where the card starts next time, by name; it starts at the first stage and action unless they are set too. "
            "A run never changes where it is.",
            suggest="pipelines",
        ),
        ChangeSpec("stage", "Set stage", "A stage of the pipeline, by name.", suggest="stages"),
        ChangeSpec("action", "Set action", "An action of the stage, by name.", suggest="actions"),
        ChangeSpec(
            "field",
            "Set field",
            "An artifact field by its name and the value; an empty value clears it.",
            field=True,
            repeat=True,
        ),
        ChangeSpec("pin", "Pin", "Pins the card at the top of its lane.", value=False),
        ChangeSpec("unpin", "Unpin", "Takes the pin off.", value=False, on_create=False),
        ChangeSpec(
            "archive",
            "Archive",
            "Archives the card after the other changes. The card of this run is archived when the run ends.",
            value=False,
            on_create=False,
        ),
    )
}
#: Changes that cannot be in one list together.
_EXCLUSIVE = (("parent", "no_parent"), ("pin", "unpin"))


def describe() -> dict[str, Any]:
    """What the editor needs to draw the setting: the changes, in the order of the menu, and the bound of the list."""
    return {"changes": [c.describe() for c in CHANGES.values()], "max_changes": MAX_CHANGES}


def normalise(value: Any) -> list[dict[str, str]]:
    """The list as it is stored, or :class:`ValueError` in plain words.

    The editor saves every row as soon as it is added, so a row without its value yet is stored; what makes a list complete (every value
    given, a title for a new card, a pipeline before its stage) is :func:`run_problem`'s, when the node runs."""
    if value in (None, ""):
        return []
    if not isinstance(value, list):
        raise ValueError("Changes must be a list")
    if len(value) > MAX_CHANGES:
        raise ValueError(f"At most {MAX_CHANGES} changes")
    stored: list[dict[str, str]] = []
    seen: set[str] = set()
    labels: dict[str, set[str]] = {"add_label": set(), "remove_label": set()}
    fields: set[str] = set()
    for number, row in enumerate(value, start=1):
        if not isinstance(row, dict):
            raise ValueError(f"Change {number} must be an object")
        key = row.get("change")
        spec = CHANGES.get(key) if isinstance(key, str) else None
        if spec is None:
            raise ValueError(f"Change {number}: '{str(key)[:40]}' is no change")
        if not spec.repeat and key in seen:
            raise ValueError(f"'{spec.label}' can be in the list only once")
        seen.add(spec.key)
        entry: dict[str, str] = {"change": spec.key}
        if spec.field:
            name = row.get("field", "")
            if not isinstance(name, str):
                raise ValueError(f"Change {number}: the field name must be text")
            if len(name) > MAX_FIELD_NAME_CHARS:
                raise ValueError(
                    f"Change {number}: a field name has at most {MAX_FIELD_NAME_CHARS} characters"
                )
            if name.strip() and name.strip() in fields:
                raise ValueError(f"The field '{name.strip()}' is set twice")
            if name.strip():
                fields.add(name.strip())
            entry["field"] = name.strip()
        if spec.value:
            text = row.get("value", "")
            if not isinstance(text, str):
                raise ValueError(f"Change {number}: the value must be text")
            if spec.key in ("body", "field"):
                if too_long := content_too_long(len(text)):
                    raise ValueError(f"Change {number}: the value has {too_long}")
            elif len(text) > MAX_VALUE_CHARS:
                raise ValueError(
                    f"Change {number}: the value has at most {MAX_VALUE_CHARS} characters"
                )
            if "\x00" in text:
                raise ValueError(f"Change {number}: the value must not contain NUL characters")
            if spec.key != "body" and ("\n" in text or "\r" in text):
                raise ValueError(f"Change {number}: the value of '{spec.label}' is a single line")
            entry["value"] = text
            if spec.key in labels and text.strip():
                labels[spec.key].add(text.strip().lower())
        stored.append(entry)
    both = labels["add_label"] & labels["remove_label"]
    if both:
        raise ValueError(f"Label '{sorted(both)[0]}' is both added and removed")
    for one, other in _EXCLUSIVE:
        if one in seen and other in seen:
            raise ValueError(
                f"'{CHANGES[one].label}' and '{CHANGES[other].label}' cannot both be in the list"
            )
    return stored


def run_problem(changes: list[dict[str, str]], *, creating: bool) -> str | None:
    """Why a stored list cannot be done as it is (plain words), or ``None``: the checks of a complete list, made when the node runs
    (values already rendered). ``creating``: the list of *Create artifact*, which a new card can take only part of."""
    seen = {row["change"] for row in changes}
    if not changes:
        return "There is no change in the list"
    for number, row in enumerate(changes, start=1):
        spec = CHANGES[row["change"]]
        if creating and not spec.on_create:
            return f"Change {number}: '{spec.label}' cannot be used when a card is created"
        if spec.field and not row.get("field", "").strip():
            return f"Change {number}: '{spec.label}' needs the name of a field"
        if spec.value and spec.key not in ("body", "field") and not row.get("value", "").strip():
            return f"Change {number}: '{spec.label}' needs a value"
    if ("stage" in seen or "action" in seen) and "pipeline" not in seen:
        return "'Set stage' and 'Set action' need 'Set pipeline' in the list too"
    if "action" in seen and "stage" not in seen:
        return "'Set action' needs 'Set stage' in the list too"
    if creating and "title" not in seen:
        return "A new card needs 'Set title' in the list"
    return None


def texts_of(changes: list[dict[str, str]]) -> list[str]:
    """Every text of a stored list (for the secret check and the references)."""
    return [row[k] for row in changes for k in ("value", "field") if k in row]
