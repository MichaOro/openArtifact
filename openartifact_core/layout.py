"""The layout: an optional list per slot of the keys that come first, supplied by whoever composes the installation.

A YAML or JSON file (JSON is read as YAML) with one key per slot id and a list of contribution keys::

    app.nav: [home, reports, settings]
    app.nav/home: [overview]

Keys that are listed come first, in this order; every other contribution follows by ``(number, distribution, key)``. A key or
a slot that does not exist is ignored (the registry logs it at INFO). The layout is not part of any distribution.

The one reserved name is ``hide``: an optional section of slot ids and keys the installation does not want to see::

    hide:
      app.nav: [reports]

Only a contribution its maker marked ``hidable`` or ``replaceable`` is hidden; for any other key, an unknown key or a slot that
cannot be hidden from, the entry is not applied and the start reports it (a warning finding). Hiding changes what the user
interface shows and nothing else: APIs, permissions and data stay as they are, so it is never a security control.
"""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

import yaml

#: The name in the layout file that holds the keys to hide instead of the order of a slot.
HIDE_SECTION = "hide"


class LayoutFile(NamedTuple):
    """What a layout file says: the order (slot id -> keys that come first) and what to hide (slot id -> keys)."""

    order: dict[str, list[str]]
    hide: dict[str, list[str]]


def _keys_of(path: Path, slot: object, keys: object) -> list[str]:
    if not isinstance(slot, str) or not isinstance(keys, list):
        raise ValueError(f"the layout file {path}: {slot!r} has to be a list of keys")
    if not all(isinstance(key, str) for key in keys):
        raise ValueError(f"the layout file {path}: the keys of {slot!r} have to be text")
    return list(keys)


def read_layout(path: Path) -> dict[str, list[str]]:
    """The order of the layout in ``path`` (the ``hide`` section is :func:`read_layout_file`'s). Raises :class:`ValueError` with a
    sentence when the file cannot be read or has another shape."""
    return read_layout_file(path).order


def read_layout_file(path: Path) -> LayoutFile:
    """The whole layout in ``path``: the order and the ``hide`` section. Raises :class:`ValueError` with a sentence when the file
    cannot be read or has another shape."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeDecodeError) as error:
        raise ValueError(f"the layout file {path} cannot be read: {error}") from error
    if data is None:
        return LayoutFile({}, {})
    if not isinstance(data, dict):
        raise ValueError(f"the layout file {path} has to be a mapping of slot ids to lists of keys")
    order: dict[str, list[str]] = {}
    hide: dict[str, list[str]] = {}
    for slot, keys in data.items():
        if slot == HIDE_SECTION:
            if not isinstance(keys, dict):
                raise ValueError(
                    f"the layout file {path}: {HIDE_SECTION!r} has to be a mapping of slot ids to lists of keys"
                )
            for hidden_slot, hidden_keys in keys.items():
                hide[hidden_slot] = _keys_of(path, hidden_slot, hidden_keys)
            continue
        order[slot] = _keys_of(path, slot, keys)
    return LayoutFile(order, hide)
