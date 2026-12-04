"""The names of the keys a distribution stores in ``app_settings`` (ADR-131, addendum 11).

The table ``app_settings`` (key, JSON value) is shared. Distribution 0 keeps the keys it always had (``max_concurrent_runs``,
``personal.theme``, ...). Every other distribution puts ``<name>.`` in front of its keys, so two distributions never meet in one key and
a distribution can be taken away by its prefix. The personal settings follow the same rule and belong to a person (ADR-131, addendum 17):
``personal.<person>.<field>`` for distribution 0, ``<name>.personal.<person>.<field>`` for the others (their form is contributed through
the forms slot). The id of a person has no dot (``identity.PERSON_ID``), so the two shapes and the old one (``personal.<field>``, which
migration 0104 moved) never meet.
"""

from __future__ import annotations

from openartifact.distribution import NAME
from openartifact.identity import PERSON_ID

PERSONAL = "personal"
#: The width of the column ``app_settings.key``.
MAX_KEY_LENGTH = 64


class SettingsKeyError(ValueError):
    """A key does not follow the namespace rule of its distribution."""


def settings_key(distribution: str, key: str) -> str:
    """The key in ``app_settings`` for ``key`` of ``distribution``: unchanged for distribution 0, ``<distribution>.<key>`` for the others.

    A key that already starts with the distribution's prefix is taken as it is; an empty key is refused."""
    if not key:
        raise SettingsKeyError("a settings key cannot be empty")
    prefix = f"{distribution}."
    made = key if distribution == NAME or key.startswith(prefix) else prefix + key
    if len(made) > MAX_KEY_LENGTH:
        raise SettingsKeyError(f"the key {made!r} is longer than {MAX_KEY_LENGTH} characters")
    return made


def check_settings_key(distribution: str, key: str) -> str:
    """The ``key`` itself when it is allowed to ``distribution``, else :class:`SettingsKeyError`: another distribution has to start its
    keys with ``<name>.`` (distribution 0 keeps its own, which never carry another distribution's prefix)."""
    if distribution == NAME:
        return key
    if not key.startswith(f"{distribution}.") or key == f"{distribution}.":
        raise SettingsKeyError(
            f"the key {key!r} of {distribution!r} has to start with '{distribution}.'"
        )
    return key


def personal_key(distribution: str, field: str, person: str) -> str:
    """The key of a personal setting of ``person``: ``personal.<person>.<field>`` for distribution 0, ``<name>.personal.<person>.<field>``
    for another."""
    if not PERSON_ID.match(person):
        raise SettingsKeyError(f"{person!r} is no id of a person")
    return settings_key(distribution, f"{PERSONAL}.{person}.{field}")
