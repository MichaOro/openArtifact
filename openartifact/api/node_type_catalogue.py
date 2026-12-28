"""The kinds of nodes as a cached catalogue and a small overlay (ADR-188, ADR-190).

``GET /api/node-types`` answers 182 KB for every editor and list that opens, although almost all of it is the same for every person and
every instance of one build: the manifests, in the language of the page. That part is made once at start, per language, and served as
``/static/<build>/catalogue/node-types.<lang>.json`` like the dictionary, immutable. What depends on the instance or the person stays out of it
and is read from ``GET /api/node-types/overlay``:

* the arrangement of the window of a kind (``layout``, ``layout_customised`` and the place of each setting, :func:`overlay_entries`);
* the switches that make a kind ``unavailable`` on this instance;
* whatever the limits stored now change in the description of a kind or of a setting (the length of a content text, the size of a value kept
  whole, the limits of the fields of an input list, ...): the catalogue is made with the default limits, the overlay names every field
  that is another under the limits in effect (:func:`limit_changes`), so a limit that is added to a manifest later is in the overlay
  without anyone remembering it.

When in doubt a field belongs to the overlay. The browser merges the two (``static/js/editor/node-types.js``); the merged value is what
``GET /api/node-types`` answers, which stays as it is.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import TypeAdapter

from openartifact import i18n
from openartifact.api.schemas import NodeTypeRead
from openartifact.config import Settings
from openartifact.engine.executors import CODE_DISABLED_REASON
from openartifact.engine.limits import RunLimits, current, frozen
from openartifact.engine.script_runner import SCRIPT_REQUIRES_RUNNER, SCRIPTS_DISABLED_REASON
from openartifact.graph.localize import localize
from openartifact.graph.node_types import NODE_TYPES
from openartifact.ui import layout as ui_layout

_KINDS = TypeAdapter(list[NodeTypeRead])


def catalogue_path(language: str) -> str:
    """The path of a language's catalogue, relative to the static prefix (what ``static_url`` takes)."""
    return f"catalogue/node-types.{language}.json"


def shaped_entries(language: str) -> list[dict[str, Any]]:
    """The description of every kind as ``GET /api/node-types`` answers it before the instance and the person add theirs: the manifests in the
    language, read with the limits in effect where this runs, validated and left as the answer leaves them (the fields that are not set stay out)."""
    described = localize([t.describe() for t in NODE_TYPES.values()], language)
    shaped: list[dict[str, Any]] = _KINDS.dump_python(
        _KINDS.validate_python(described), mode="json", exclude_unset=True
    )
    return shaped


def public_entries(language: str) -> list[dict[str, Any]]:
    """What the catalogue holds: the answer of ``GET /api/node-types`` with nothing of the instance or the person: no arrangement, no
    ``unavailable``, the limits at their defaults."""
    with frozen(RunLimits()):
        return shaped_entries(language)


def catalogue_file(language: str) -> bytes:
    """The catalogue of one language as compact UTF-8 JSON: the same bytes for the same manifests and texts. The keys keep the order of the
    manifests, as in ``GET /api/node-types``: it is the order of a choice the page offers (the value types of a condition, the first of which a
    new condition takes), so they are not sorted."""
    return json.dumps(public_entries(language), ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )


def unavailable_kinds(settings: Settings) -> dict[str, str]:
    """Why a kind cannot run on this instance, by kind: Execute Command nodes are switched off (ADR-075), a Code node (ADR-118) has a switch of
    its own and needs the runner."""
    found: dict[str, str] = {}
    if not settings.code_nodes_enabled:
        found.update(
            {str(k): CODE_DISABLED_REASON for k, t in NODE_TYPES.items() if t.runs_shell_command}
        )
    if not settings.code_scripts_enabled:
        found["script"] = SCRIPTS_DISABLED_REASON
    elif settings.code_runtime != "sandbox":
        found["script"] = SCRIPT_REQUIRES_RUNNER
    return {kind: reason for kind, reason in found.items() if kind in NODE_TYPES}


def limit_changes(english: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """What the limits in effect change in the descriptions, by kind: ``fields`` (the fields of the kind that differ from the catalogue's) and
    ``settings`` (the fields of each setting, by its key, that differ). ``english`` is the catalogue of English, the one that is compared: a
    limit changes numbers, not texts. With the limits at their defaults nothing is read."""
    found: dict[str, dict[str, Any]] = {}
    if current() == RunLimits():
        return found
    for public, now in zip(english, shaped_entries(i18n.DEFAULT_LANGUAGE), strict=True):
        fields = {k: v for k, v in now.items() if k != "settings" and public.get(k) != v}
        settings = {
            s["key"]: changed
            for before, s in zip(public["settings"], now["settings"], strict=True)
            if (changed := {k: v for k, v in s.items() if before.get(k) != v})
        }
        if fields or settings:
            found[now["kind"]] = {"fields": fields, "settings": settings}
    return found


def overlay_entries(
    saved: dict[str, Any], settings: Settings, english: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """What the catalogue does not hold, per kind that has any: ``unavailable``; ``layout``, ``layout_customised`` and ``settings`` (the key and
    the ``section`` of each setting, in the saved order) of a window arranged by a person; ``fields`` and ``setting_fields`` as the limits
    stored now change them (:func:`limit_changes`)."""
    unavailable = unavailable_kinds(settings)
    limited = limit_changes(english)
    entries: list[dict[str, Any]] = []
    for kind, node_type in NODE_TYPES.items():
        entry: dict[str, Any] = {"kind": str(kind)}
        if reason := unavailable.get(str(kind)):
            entry["unavailable"] = reason
        window = f"nodes/{kind}"
        if saved.get(window) is not None:
            arranged = ui_layout.apply_layout(window, node_type.describe(), saved[window])
            entry["layout"] = arranged["layout"]
            entry["layout_customised"] = arranged["layout_customised"]
            entry["settings"] = [
                {"key": s["key"], "section": s["section"]} for s in arranged["settings"]
            ]
        if str(kind) in limited:
            entry["fields"] = limited[str(kind)]["fields"]
            entry["setting_fields"] = limited[str(kind)]["settings"]
        if len(entry) > 1:
            entries.append(entry)
    return entries
