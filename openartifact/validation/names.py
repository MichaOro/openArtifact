"""The one place that says what a name of a declared value may look like (ADR-186).

A user chooses the name of a value an action, a pipeline, an agent or a Code node declares (an input, an output, a field of an answer format,
the variable of a Code node's code). The rule of such a name lives here and nowhere else: the server checks with :func:`validate` /
:func:`check`, a reference grammar takes the shape with :func:`pattern`, and the editor gets the same profiles from :func:`profiles_json`
(``static/js/validation/names.js``). To change the rule, change a profile here; to name a new kind of name, add a profile here. Never write a
regular expression for such a name at the place of use (``tests/test_name_rules.py`` fails when one appears).

A name is **ASCII** only: a letter of either case or ``_`` first, then letters, digits and ``_``. ``itCount`` and ``itcount`` are two names
(nothing here or in the readers of a name changes its case). No other character is ever allowed: ``%``, ``$``, ``-``, a space and a dot
break a reference, a script or a file, so they are never accepted, whatever a profile adds.

What does **not** belong here, on purpose, because it names something that reaches a shell, a file system, SQL or a header, or is a key of
the application and not a name the user chose: secret and environment variable names (``credentials/refs.py``), file names and paths, slugs,
tag names, node-kind keys, setting keys, tool and parameter names a model sees, the names of the fields of a card (``artifact_fields``) and the
variables a node reports (``${var.NAME}``).
"""

from __future__ import annotations

import keyword
import re
from collections.abc import Mapping
from dataclasses import dataclass

#: The longest name of a declared value (an input, an output, a field of an answer format): the limit the editor shows as ``name_chars``.
DATA_NAME_MAX = 32
#: The longest variable of a Code node's code a declared output value is read from.
PYTHON_VARIABLE_MAX = 64
#: Names of the script's namespace that are never a declared variable: what the application hands the script and takes from it.
RESERVED_VARIABLES = ("context", "result")
#: A variable of the code starting with this is the application's (``__output_variables__``) and is never declared.
RESERVED_VARIABLE_PREFIX = "__"

_FIRST = "A-Za-z_"
_REST = "A-Za-z0-9_"


class InvalidNameError(ValueError):
    """A name does not follow the rule of its profile; the message names the value and states the rule."""


@dataclass(frozen=True)
class NameProfile:
    """One rule for one kind of name: its length and, for a name the code of a script reads, the words it may not be."""

    key: str
    max_length: int
    #: A name of a script's variable: not a keyword of the language, not one of :data:`RESERVED_VARIABLES`, not starting with ``__``.
    python: bool = False

    @property
    def pattern(self) -> str:
        """The shape as the source of a regular expression (to compose a reference grammar from, never to match a name with)."""
        return f"[{_FIRST}][{_REST}]{{0,{self.max_length - 1}}}"

    @property
    def rule(self) -> str:
        """The rule in words, for a message."""
        text = f"letters (a to z, either case), digits and _, starting with a letter or _, at most {self.max_length} characters"
        if self.python:
            text += f", not a keyword of the code, not {' or '.join(RESERVED_VARIABLES)}, not starting with {RESERVED_VARIABLE_PREFIX}"
        return text


DATA_NAME = NameProfile("data_name", DATA_NAME_MAX)
PYTHON_VARIABLE = NameProfile("python_variable", PYTHON_VARIABLE_MAX, python=True)

#: Every profile by its key: the registry. The editor is given exactly this (:func:`profiles_json`).
PROFILES: Mapping[str, NameProfile] = {p.key: p for p in (DATA_NAME, PYTHON_VARIABLE)}

_COMPILED = {key: re.compile(profile.pattern) for key, profile in PROFILES.items()}


def validate(profile: str | NameProfile, value: object) -> str | None:
    """Why ``value`` is no name of ``profile`` (a sentence that names the value and states the rule), or ``None`` when it is one."""
    chosen = PROFILES[profile] if isinstance(profile, str) else profile
    shown = repr(value[:40]) if isinstance(value, str) else repr(str(value)[:40])
    if not isinstance(value, str) or not _COMPILED[chosen.key].fullmatch(value):
        return f"The name {shown} is not valid: {chosen.rule}"
    if chosen.python and (
        keyword.iskeyword(value)
        or value in RESERVED_VARIABLES
        or value.startswith(RESERVED_VARIABLE_PREFIX)
    ):
        return f"The name {shown} is not valid: {chosen.rule}"
    return None


def check(profile: str | NameProfile, value: object) -> str:
    """``value`` when it is a name of ``profile``; :class:`InvalidNameError` (a :class:`ValueError`) with the reason when it is not."""
    problem = validate(profile, value)
    if problem:
        raise InvalidNameError(problem)
    assert isinstance(value, str)
    return value


def pattern(profile: str | NameProfile) -> str:
    """The shape of a name of ``profile`` as regular expression source, for a grammar of references (``${input.NAME}``)."""
    return (PROFILES[profile] if isinstance(profile, str) else profile).pattern


def profiles_json() -> dict[str, dict[str, object]]:
    """The profiles as the editor reads them (``static/js/validation/names.js``): the one source of the rule in the browser."""
    return {
        key: {
            "pattern": profile.pattern,
            "max_length": profile.max_length,
            "python": profile.python,
            "reserved": list(RESERVED_VARIABLES) if profile.python else [],
            "reserved_prefix": RESERVED_VARIABLE_PREFIX if profile.python else "",
            "keywords": sorted(keyword.kwlist) if profile.python else [],
        }
        for key, profile in PROFILES.items()
    }
