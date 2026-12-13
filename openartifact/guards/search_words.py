"""The words the guards page finds a guard by besides its name, description and tags (ADR-176 addendum 3): the line the page shows of it,
what fires it and its condition in words ("On entered · Rounds of the scope is at least 5"), in the language of the request.

The page searched this line in the browser before its list was filtered on the server (ADR-176 addendum 2); the server's search ``q`` must
find what the page found. The line is built as the browser builds it (``guards/model.js`` ``summaryLine``, ``components/rule-model.js``
``describe``) from the same texts of the dictionary (``guards.field.*``, ``guards.operator.*``, ``guards.summary.*``, ...), so a text a user
read on a card is a text the search finds. The labels of the fields are the dictionary's, not the catalog's English ones: the browser shows
those."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from openartifact import i18n
from openartifact.rules.catalog import GUARD

#: The units of a duration, largest first, and their size in seconds (``rule-model.js`` ``UNITS``).
_UNITS = (("days", 86400), ("hours", 3600), ("minutes", 60), ("seconds", 1))
#: The units a duration field offers when the catalog names none (``DEFAULT_UNITS``).
_DEFAULT_UNITS = ("days", "hours", "minutes")
#: Every unit: how the trigger's seconds are said (``guards/model.js`` ``seconds``).
_ALL_UNITS = ("days", "hours", "minutes", "seconds")


def _get(item: Any, key: str, default: Any = None) -> Any:
    return item.get(key, default) if isinstance(item, Mapping) else getattr(item, key, default)


def split_duration(seconds: float, units: tuple[str, ...] | list[str]) -> tuple[int, str]:
    """The largest unit that divides ``seconds`` evenly (``splitDuration``): 3600 is (1, "hours"); without one, seconds, else minutes."""
    whole = int(seconds)
    for unit, size in _UNITS:
        if unit in units and whole >= size and whole % size == 0 and whole == seconds:
            return whole // size, unit
    if "seconds" in units:
        return whole, "seconds"
    return max(1, round(seconds / 60)), "minutes"


def duration(seconds: float, units: tuple[str, ...] | list[str], language: str) -> str:
    amount, unit = split_duration(seconds, units)
    return i18n.plural(f"components.rule_model.duration.{unit}", amount, language)


def trigger_text(trigger: Mapping[str, Any] | None, language: str) -> str:
    """What fires the guard, short (``triggerText``): "On entered, an action erred" / "Every 1 minute, held 5 minutes"."""
    trigger = trigger or {}
    if trigger.get("type") != "interval":
        events = ", ".join(
            i18n.t(f"guards.event_short.{e}", language) for e in trigger.get("events") or []
        )
        return i18n.t(
            "guards.summary.on_events", language, events=events or "\u2013"
        )  # the en dash the page shows
    parts = [
        i18n.t(
            "guards.summary.every",
            language,
            every=duration(trigger.get("every_seconds") or 0, _ALL_UNITS, language),
        )
    ]
    if trigger.get("for_seconds"):
        parts.append(
            i18n.t(
                "guards.summary.held",
                language,
                held=duration(trigger["for_seconds"], _ALL_UNITS, language),
            )
        )
    return ", ".join(parts)


def _key_of(field_key: str) -> str:
    """The key of a field's label in the dictionary (``keyOf``): ``lane.`` is ``lane``, ``a.b`` is ``a_b``."""
    return field_key.removesuffix(".").replace(".", "_")


def _number(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _words(condition: Any, language: str, lanes: Mapping[str, str]) -> str:
    """One condition in words (``words``): the field's label, the operator, the value as the field's kind shows it."""
    key = str(_get(condition, "field", ""))
    op = str(_get(condition, "op", ""))
    value = _get(condition, "value")
    spec = GUARD.field_for(key)
    if spec is None:
        return f'{key} {op} "{value}"'
    label = i18n.t(f"guards.field.{_key_of(spec.key)}", language)
    if spec.prefix:
        name = key[len(spec.prefix) :]
        label = f"{label} {lanes.get(name, name) if spec.names == 'lanes' else name}"
    said = i18n.t(f"guards.operator.{op}", language) if op in spec.operators else op
    if spec.kind == "choice":
        glue = f" {i18n.t('components.rule_model.or', language)} "
        shown = glue.join(i18n.t(f"guards.last_status.{v}", language) for v in (value or []))
    elif spec.kind in ("count", "number"):
        shown = _number(value)
    elif spec.kind == "duration":
        shown = duration(float(value or 0), spec.units or _DEFAULT_UNITS, language)
    else:
        shown = f'"{value}"'
    return f"{label} {said} {shown}"


def describe(group: Any, language: str, lanes: Mapping[str, str], nested: bool = False) -> str:
    """A condition tree in words (``describe``): "Rounds of the scope is at least 5, and Errors (On Error) is at least 1"."""
    parts = []
    for item in _get(group, "items", None) or []:
        text = (
            describe(item, language, lanes, True)
            if _get(item, "type") == "group"
            else _words(item, language, lanes)
        )
        if text:
            parts.append(text)
    glue = i18n.t(
        "components.rule_model.and" if _get(group, "mode") == "all" else "components.rule_model.or",
        language,
    )
    text = (f" {glue} " if nested else f", {glue} ").join(parts)
    return f"({text})" if nested and len(parts) > 1 else text


def summary_line(guard: Any, language: str, lanes: Mapping[str, str]) -> str:
    """The one line a guard is described by (``summaryLine``): its trigger and its condition."""
    when = _get(guard, "when")
    condition = describe(when, language, lanes) if when else ""
    return f"{trigger_text(_get(guard, 'trigger'), language)} · {condition or i18n.t('guards.summary.no_condition', language)}"
