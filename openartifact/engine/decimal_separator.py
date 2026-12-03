"""The personal setting *Decimal separator* as a run keeps it (card #454).

The user chooses the character that is the decimal mark of a number in a condition: ``.`` (the default) or ``,``. A run reads it once, when it
starts, and keeps it in its snapshot (``snapshot["decimal_separator"]``), like the limits: a change affects the runs that start afterwards, never
a running one. A node reads it as ``RunView.decimal_separator``; the comparison of the If node takes it as a parameter (card #450). A snapshot of
before the setting, or one with a value that is neither character, gets the default.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

DEFAULT = "."
ALLOWED = (".", ",")
SNAPSHOT_KEY = "decimal_separator"


def of_value(value: Any) -> str:
    """``value`` when it is one of the two characters, otherwise the default."""
    return value if isinstance(value, str) and value in ALLOWED else DEFAULT


def of_snapshot(snapshot: Mapping[str, Any]) -> str:
    """The character a run froze at its start; the default for an older snapshot."""
    return of_value(snapshot.get(SNAPSHOT_KEY))
