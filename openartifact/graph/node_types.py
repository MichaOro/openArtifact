"""The kinds of nodes: one place that says what a node is and what it may do.

A kind is *declared* in a YAML manifest (``graph/nodes/<kind>.yaml``, ADR-054; format and rules in
``graph/manifest.py``) and loaded here into a :class:`NodeType`. Settings are values the user sets on a node in
its dialog; the older ones (``seconds``, ``fail_enabled``) are columns of the node, every newer one lives in the node's
``config`` JSON object (see :class:`Setting.stored_in`), so a new kind needs no new column.

A :class:`NodeType` describes a kind of node: where it may be used (a pipeline or an action definition), whether it comes
with the graph and stays (``fixed``) or is added through the "+" menu (``addable``), its ports, its settings and what it
links to. ``connect_error`` holds its connection rules; the few kinds whose rules differ are classes (``behaviour`` in the
manifest picks one), everything else is the base class. The editor loads these descriptions (``GET /api/node-types``) and
draws from them.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from openartifact.engine import conditions, switch_rules
from openartifact.engine.limits import content_chars, content_most, resolve_size
from openartifact.graph import (
    artifact_changes,
    context_sources,
    field_schema,
    help_docs,
    syntax_checks,
)
from openartifact.graph.manifest import (
    NODES_DIR,
    NodeManifest,
    PortSpec,
    ValueSpec,
    expand_ports,
    expand_settings,
    load_shared,
    menu_groups,
    read_all,
    value_path,
)
from openartifact.graph.manifest import validators as manifest_validators
from openartifact.graph.secret_scan import shapes as token_shapes
from openartifact.graph.validators import (
    SettingError,
    parse_status_spec,
)
from openartifact.models import GraphKind, NodeKind
from openartifact.runtime import file_paths
from openartifact.validation import names

#: The inputs one action or pipeline node can map.
MAX_MAPPING = field_schema.MAX_FIELDS

if TYPE_CHECKING:
    from openartifact.graph.rules import Endpoint

__all__ = [
    "NODE_TYPES",
    "RETRY_DEFAULT_TRIES",
    "RETRY_DEFAULT_WAIT_MS",
    "RETRY_MAX_TOTAL_WAIT_MS",
    "RETRY_MAX_TRIES",
    "RETRY_MAX_WAIT_MS",
    "RETRY_MIN_TRIES",
    "SWITCH_RULES",
    "TIMER_MAX_SECONDS",
    "TIMER_MIN_SECONDS",
    "NodeType",
    "Port",
    "Ports",
    "Setting",
    "SettingError",
    "fixed_in",
    "kind_of",
    "kinds_in",
    "node_type",
    "parse_status_spec",
    "register",
    "retry_error",
    "switch_case_used",
]

PIPELINE = GraphKind.PIPELINE
ACTION_DEFINITION = GraphKind.ACTION
#: A timer pauses for one second to one day (its manifest says the same; a test keeps them equal).
TIMER_MIN_SECONDS = 1
TIMER_MAX_SECONDS = 86400
#: Rules of a Switch node (``engine/switch_rules.py``); the manifest repeats its output this often.
SWITCH_RULES = switch_rules.MAX_RULES
#: The ``max_length`` of a text setting that names none: a line 2,000 characters (a label, not content); several lines and code are content texts,
#: the length in effect (``content``, :data:`~openartifact.engine.limits.SIZE_TOKENS`, ADR-178 addendum 3).
_DEFAULT_MAX_LENGTH: dict[str, int | str] = {"text": 2000, "lines": "content", "code": "content"}
#: *Retry on fail* (ADR-073): how many tries in all (the first one included), how long to wait between two, and how long all the waits of
#: one node may add up to. A node tries again only itself, never the run; the bounds keep a node from holding a run for hours.
RETRY_MIN_TRIES = 2
RETRY_MAX_TRIES = 10
RETRY_DEFAULT_TRIES = 3
RETRY_MAX_WAIT_MS = 10 * 60 * 1000
RETRY_DEFAULT_WAIT_MS = 1000
RETRY_MAX_TOTAL_WAIT_MS = 30 * 60 * 1000
#: The parts of a node's dialog and the ways a setting may be disclosed (``Setting.section`` / ``Setting.level``).
SECTIONS = ("definition", "behaviour")
LEVELS = ("core", "optional", "advanced")


class Ports:
    """The names of the connectors that the rules and the engine refer to."""

    IN = "in"
    OUT = "out"
    START = "start"
    END = "end"
    PASS = "pass"
    ERROR = "error"
    FAIL = "fail"
    #: The second way out of an If node (card #450): the condition does not hold. A normal result, not an error (``fail`` is the error).
    NOT_PASS = "not_pass"
    #: The way out of a Switch node when no rule holds (its fallback *Else output*).
    ELSE = "else"
    #: The port of a Switch node that left by nothing (its fallback *None*): the action ends there, no connection can start at it.
    NONE = switch_rules.NONE_PORT
    #: The ports of a For Each (card #238): the branch it repeats for every item, its way out, and the input the branch comes back to.
    EACH = "each"
    DONE = "done"
    NEXT = "next"
    #: The ports of a Repeat (card #239): the branch it repeats every round and its way out when a limit is reached (``next`` is shared).
    ROUND = "round"
    LIMIT = "limit"

    @staticmethod
    def case(number: int) -> str:
        return f"case_{number}"

    #: The attachment of tools (ADR-040): the Agent node's input and a tool node's output.
    TOOLS = "tools"
    TOOL = "tool"


class FailureMode:
    """The values of the setting *If the node fails* / *If the action fails* (``on_failure``, ADR-061)."""

    FAIL = "fail"  # stop: the failure ends the action (and, for an action, the run)
    CONTINUE = "continue"  # go on through On Pass, the error stays as data
    ERROR_OUTPUT = (
        "error_output"  # go on through the error output, which exists only with this value
    )


@dataclass(frozen=True)
class Port:
    """A connector of a node. ``side``: where the editor draws it when not on the usual side (inputs left,
    outputs right): ``bottom`` for the Tools port of an Agent node, ``top`` for the port of a tool node."""

    name: str
    label: str
    side: str | None = None
    #: When the port is there: ``{"fn": ...}``, ``{"node": field}`` or ``{"setting": key, "equals": value}``
    #: (see ``graph/manifest.py``).
    visible_when: dict[str, str] | None = None
    #: A function of the editor that labels the port from the node's settings (a Switch case by its condition).
    label_from: str | None = None

    def describe(self) -> dict[str, Any]:
        data: dict[str, Any] = {"name": self.name, "label": self.label}
        if self.side is not None:
            data["side"] = self.side
        if self.visible_when is not None:
            data["visible_when"] = self.visible_when
        if self.label_from is not None:
            data["label_from"] = self.label_from
        return data


#: The types whose ``maximum`` and ``default`` may be a size the user sets (:class:`_Size`).
_SIZED_TYPES = frozenset({"integer", "number", "size"})


class _Size:
    """The ``maximum`` or ``default`` of a number setting that the manifest may write as one of the sizes the user sets (``whole_value``,
    ``context_default``, ``content``; ``engine/limits.py`` :data:`SIZE_TOKENS`, ADR-178 addenda 1 and 3). It is kept as written and read as the size
    in effect, so checking a value, the default of a node that holds none and the editor's description follow the setting without the manifest
    being written again: a request reads the sizes stored now, a run the sizes it froze. A word of another type of setting (a text default) stays
    as it is. ``types`` ``None``: a word is read for every type (``max_length``, which is always a number)."""

    def __init__(self, types: frozenset[str] | None = None) -> None:
        self._types = types

    def __set_name__(self, owner: type, name: str) -> None:
        self._slot = f"_{name}_as_written"

    def __get__(self, obj: Any, owner: type | None = None) -> Any:
        if obj is None:
            return None  # the default of the field
        written = obj.__dict__.get(self._slot)
        return resolve_size(written) if self._types is None or obj.type in self._types else written

    def written(self, obj: Any) -> Any:
        """The value as the manifest wrote it (a word stays a word)."""
        return obj.__dict__.get(self._slot)

    def __set__(self, obj: Any, value: Any) -> None:
        obj.__dict__[self._slot] = value


@dataclass(frozen=True)
class Setting:
    """A value the user sets on a node in the inspector.

    ``type``: ``integer`` and ``switch`` as before; ``text`` (one line), ``lines`` (several lines),
    ``code`` (several lines, source code), ``select`` (one of ``options``) and ``number`` (a whole or
    decimal number) are new. Numbers are bound by ``minimum``/``maximum``, texts by ``max_length``. ``stored_in`` says where the
    value lives: the node's column of the same name (``"column"``, the older settings) or its
    ``config`` object (``"config"``). ``check`` is an extra rule for a text (not sent to the editor).
    """

    key: str
    label: str
    type: str
    minimum: int | None = None
    #: A number, or a size the user sets (``whole_value``): read as the size in effect (:class:`_Size`).
    maximum: _Size = _Size(_SIZED_TYPES)
    #: A number setting's default may be a size the user sets (``whole_value``, ``context_default``): read as the size in effect.
    default: _Size = _Size(_SIZED_TYPES)
    options: tuple[str, ...] | None = None
    #: The shown text of an option (the stored value stays the option); not part of equality or the hash.
    option_labels: dict[str, str] | None = field(default=None, hash=False, compare=False)
    #: Options shown greyed that cannot be chosen yet; the options of this select by the value of another setting
    #: (``{"setting": key, "map": {value: [options]}}``); the setting is only drawn while another has one of
    #: these values (``{"setting": key, "values": [...]}``); the name of the line it shares with its neighbours.
    disabled_options: tuple[str, ...] | None = None
    options_by: dict[str, Any] | None = field(default=None, hash=False, compare=False)
    shown_when: dict[str, Any] | None = field(default=None, hash=False, compare=False)
    line: str | None = None
    #: The credential types a ``credential`` setting accepts; the stored value is the name of a credential.
    credential_types: tuple[str, ...] | None = None
    #: The longest text, or ``content``: the length of a content text in effect (:class:`_Size`, ADR-178 addendum 3).
    max_length: _Size = _Size()
    placeholder: str | None = None
    help: str | None = None
    #: The id of a help document the (i) opens as an overlay (``graph/help_docs.py``); ``None``: the help is a tooltip.
    help_doc: str | None = None
    stored_in: str = "column"
    check: Callable[[str], None] | None = None
    #: A ``code`` setting: the language its text is checked as, ``{"language": name}`` (fixed) or ``{"by": key}`` (the select setting that holds it);
    #: ``None``: no syntax check. The editor offers the button *Check syntax* for it (``graph/syntax_checks.py``).
    syntax: dict[str, str] | None = field(default=None, hash=False, compare=False)
    #: Settings of one group (a condition row) are shown together under this title.
    group: str | None = None
    #: What the editor may suggest while the user types ``${``: ``"context"`` (node results and
    #: variables), ``"all"`` (and secret names) or ``"prompt"`` (an agent's prompt: the artifact and the inputs only, card #209).
    #: ``None``: the text takes no references.
    references: str | None = None
    #: What a ``text`` names (``"card"``: the number of a card, the editor shows what it points at under the field; ``"card_field"``: it may
    #: point at a field of the run's card, the editor offers it as a choice). ``None``: plain text.
    names: str | None = None
    #: Where the setting goes in the node's dialog (ADR-053): ``"definition"`` (what the node is, the left
    #: column) or ``"behaviour"`` (how it runs: timeouts, limits, failure handling; the right column).
    section: str = "definition"
    #: How prominent it is: ``"core"`` (always shown), ``"optional"`` (shown once it is set or added) or
    #: ``"advanced"`` (folded under *Advanced*, open while one of them is set). Not a third column.
    level: str = "core"
    #: The parent a value that is not set comes from (``"agent"``), when there really is one; ``None``: not
    #: set means the setting's own default.
    inherits: str | None = None
    #: A ``fields`` setting: the one more text each field carries (``"default"`` of an input, ``"value"`` of an output; ADR-083).
    field_extra: str | None = None
    field_reserved: str | None = None
    field_start_required: bool | None = None
    field_variable: bool | None = None
    field_data: bool | None = None
    field_shape: str | None = None
    #: A ``lines`` setting shown as rows by the editor (``pairs``: ``name = value`` as ``Name | Value``); the stored text is the same.
    presentation: str | None = None

    def __post_init__(self) -> None:
        if self.section not in SECTIONS:
            raise ValueError(f"section of '{self.key}' must be one of: {', '.join(SECTIONS)}")
        if self.level not in LEVELS:
            raise ValueError(f"level of '{self.key}' must be one of: {', '.join(LEVELS)}")
        if self.inherits is not None and not self.inherits:
            raise ValueError(f"inherits of '{self.key}' names the parent, or is None")

    @classmethod
    def of(cls, data: dict[str, Any]) -> Setting:
        """A setting from the plain dict of a manifest (its ``check`` is the name of a rule of ``validators.py``)."""
        fields = dict(data)
        if (name := fields.pop("check", None)) is not None:
            fields["check"] = manifest_validators()[name]
        for name in ("options", "disabled_options", "credential_types"):
            if name in fields:
                fields[name] = tuple(fields[name])
        return cls(**fields)

    def describe(self) -> dict[str, Any]:
        """The editor's description; the old keys keep their meaning, new ones are only added."""
        data: dict[str, Any] = {
            "key": self.key,
            "label": self.label,
            "type": self.type,
            "minimum": self.minimum,
            "maximum": self.maximum,
            "default": self.default,
            "stored_in": self.stored_in,
        }
        if self.options is not None:
            data["options"] = list(self.options)
        if (
            self.syntax is not None
        ):  # the languages that have a checker now: a language added later is offered without a change here
            data["syntax"] = {**self.syntax, "languages": list(syntax_checks.languages())}
        if self.option_labels is not None:
            data["option_labels"] = dict(self.option_labels)
        if self.presentation is not None:
            data["presentation"] = self.presentation
        for name in ("disabled_options", "options_by", "shown_when", "line", "credential_types"):
            if (value := getattr(self, name)) is not None:
                data[name] = list(value) if isinstance(value, tuple) else value
        if self.type == "retry":
            data["limits"] = {
                "max_tries": [RETRY_MIN_TRIES, RETRY_MAX_TRIES, RETRY_DEFAULT_TRIES],
                "wait_ms": [0, RETRY_MAX_WAIT_MS, RETRY_DEFAULT_WAIT_MS],
                "total_wait_ms": RETRY_MAX_TOTAL_WAIT_MS,
            }
        if self.type == "sources":
            data.update(context_sources.describe())
        if self.type == "changes":
            data.update(artifact_changes.describe())
        if self.type == "fields":
            if self.field_shape == "files":
                data["field_shape"] = "files"
                data["max_fields"] = file_paths.MAX_INPUT_FILES
            else:
                data.update(
                    field_schema.describe(
                        self.field_extra, bool(self.field_variable), bool(self.field_data)
                    )
                )
            if self.field_start_required:
                data["field_start_required"] = True
        if self.type == "mapping":
            data["max_mapping"] = MAX_MAPPING
        if self.type in ("conditions", "rules"):
            data["value_types"] = {
                name: [{"name": o.name, "label": o.label, "unary": o.unary} for o in operators]
                for name, operators in conditions.operators_by_type().items()
            }
            data["limits"] = {
                "max_depth": conditions.MAX_DEPTH,
                "max_conditions": conditions.MAX_CONDITIONS,
                "max_value_length": conditions.MAX_VALUE_LENGTH,
            }
        if self.type == "rules":
            data["max_rules"] = switch_rules.MAX_RULES
            data["max_name_length"] = switch_rules.MAX_NAME_LENGTH
        if self.type in _DEFAULT_MAX_LENGTH:
            data["max_length"] = self._max_text()
        if self.placeholder is not None:
            data["placeholder"] = self.placeholder
        if self.help is not None:
            data["help"] = self.help
        if self.help_doc is not None:
            data["help_doc"] = help_docs.describe(self.help_doc)
        if self.group is not None:
            data["group"] = self.group
        if self.references is not None:
            data["references"] = self.references
        if self.names is not None:
            data["names"] = self.names
        data["section"] = self.section
        data["level"] = self.level
        data["inherits"] = self.inherits
        return data

    def _mapping(self, value: Any) -> dict[str, str]:
        """A ``mapping``: what an action or pipeline node gives to the inputs of what it runs (ADR-083), input name to a text that may
        hold references; an empty text is the same as none."""
        if not isinstance(value, dict):
            raise SettingError(f"'{self.key}' must be an object of input name: value")
        if len(value) > MAX_MAPPING:
            raise SettingError(f"'{self.key}' maps at most {MAX_MAPPING} inputs")
        stored: dict[str, str] = {}
        for name, text in value.items():
            if problem := names.validate(names.DATA_NAME, name):
                raise SettingError(f"'{self.key}': {problem}")
            if not isinstance(text, str) or len(text) > content_chars():
                raise SettingError(
                    f"'{self.key}': the value of '{name}' is a text of {content_most()}"
                )
            if text != "":
                stored[name] = text
        return stored

    def _conditions(self, value: Any) -> dict[str, Any]:
        """A ``conditions`` setting: the tree of an If node (``engine/conditions.py``), stored as the JSON object it is written as. The texts
        read the run context only: no secret (a branch could reveal it), no token written in plain text."""
        if not isinstance(value, dict):
            raise SettingError(f"'{self.key}' must be an object (a group of conditions)")
        try:
            conditions.parse_tree(value)
        except conditions.ConditionTreeError as error:
            raise SettingError(f"'{self.label}': {error}") from error
        self._condition_texts(value, f"'{self.label}': ")
        return value

    def _condition_texts(self, tree: Any, where: str) -> None:
        for path, text in conditions.texts_of(tree):
            if "\x00" in text:
                raise SettingError(f"{where}{path}: a text must not contain NUL characters")
            refuse_token(self.label, text)
            if self.check is not None:
                try:
                    self.check(text)
                except SettingError as error:
                    raise SettingError(f"{where}{path}: {error}") from error

    def _rules(self, value: Any) -> list[dict[str, Any]]:
        """A ``rules`` setting: the list of rules of a Switch node (``engine/switch_rules.py``), each with the tree of an If node. The texts are held
        to the same rules as those of a ``conditions`` setting (the run context only; no secret, no token). A rule without an id has none yet: the
        node gives it one when the setting is merged into the config."""
        try:
            switch_rules.read_rules(value)
        except switch_rules.RulesError as error:
            raise SettingError(
                f"'{self.label}' {error}" if str(error)[0].islower() else f"'{self.label}': {error}"
            ) from error
        for number, item in enumerate(value, start=1):
            refuse_token(self.label, str(item.get("name") or ""))
            self._condition_texts(item["conditions"], f"'{self.label}': Rule {number}: ")
        return list(value)

    def _retry(self, value: Any) -> dict[str, Any]:
        problem = retry_error(value)
        if problem:
            raise SettingError(problem)
        return {
            "enabled": value.get("enabled", True),
            "max_tries": value.get("max_tries", RETRY_DEFAULT_TRIES),
            "wait_ms": value.get("wait_ms", RETRY_DEFAULT_WAIT_MS),
        }

    def _max_text_written(self) -> int | str:
        written = type(self).__dict__["max_length"].written(self)
        return written if written is not None else _DEFAULT_MAX_LENGTH.get(self.type, 2000)

    def _max_text(self) -> int:
        """The longest text the setting takes now (a content text: the length in effect)."""
        most: int = resolve_size(self._max_text_written())
        return most

    def _max_text_is_content(self) -> bool:
        return self._max_text_written() == "content"

    def _bounds(self) -> str:
        """The bounds of a number as the error says them: ``1 to 9``, ``at least 1``, ``at most 9``."""
        if self.minimum is not None and self.maximum is not None:
            return f"{self.minimum} to {self.maximum}"
        if self.minimum is not None:
            return f"at least {self.minimum}"
        return f"at most {self.maximum}"

    def validate(self, value: Any) -> Any:
        """The value as it is stored, or :class:`SettingError`."""
        if self.type == "integer":
            if isinstance(value, bool) or not isinstance(value, int):
                raise SettingError(f"'{self.key}' must be a whole number")
            if (self.minimum is not None and value < self.minimum) or (
                self.maximum is not None and value > self.maximum
            ):
                raise SettingError(f"'{self.key}' must be {self._bounds()}")
            return value
        if self.type == "number":
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise SettingError(f"'{self.key}' must be a number")
            if (self.minimum is not None and value < self.minimum) or (
                self.maximum is not None and value > self.maximum
            ):
                raise SettingError(f"'{self.key}' must be {self._bounds()}")
            return value
        if self.type == "switch":
            if not isinstance(value, bool):
                raise SettingError(f"'{self.key}' must be true or false")
            return value
        if self.type == "retry":
            return self._retry(value)
        if self.type == "conditions":
            return self._conditions(value)
        if self.type == "rules":
            return self._rules(value)
        if self.type == "sources":
            try:
                return context_sources.normalise(value)
            except ValueError as error:
                raise SettingError(str(error)) from error
        if self.type == "changes":
            try:
                changes = artifact_changes.normalise(value)
            except ValueError as error:
                raise SettingError(str(error)) from error
            refuse_token(self.label, *artifact_changes.texts_of(changes))
            return changes
        if self.type == "fields":
            try:
                if (
                    self.field_shape == "files"
                ):  # the rows of the output files; the older text of lines is read too (ADR-185 update)
                    return file_paths.normalise_output_rows(value)
                fields = field_schema.normalise(
                    value,
                    self.field_extra,
                    field_schema.RESERVED_NAMES.get(self.field_reserved or "", ()),
                    bool(self.field_start_required),
                    bool(self.field_variable),
                    bool(self.field_data),
                )
            except (ValueError, file_paths.FilePathError) as error:
                raise SettingError(str(error)) from error
            refuse_token(self.label, *_texts_of(fields))
            return fields
        if self.type == "mapping":
            mapped = self._mapping(value)
            refuse_token(self.label, *mapped.values())
            return mapped
        if self.type == "size":
            low, high = self.minimum or 0, self.maximum
            if not _whole(value) or value < low or (high is not None and value > high):
                span = (
                    f"{_bytes_text(low)} to {_bytes_text(high)}"
                    if high
                    else f"at least {_bytes_text(low)}"
                )
                raise SettingError(f"{self.label} must be a whole number of bytes, {span}")
            return value
        if not isinstance(value, str):
            raise SettingError(f"'{self.key}' must be text")
        if self.type == "select":
            if value not in (self.options or ()):
                raise SettingError(f"'{self.key}' must be one of: {', '.join(self.options or ())}")
            if value in (self.disabled_options or ()):
                raise SettingError(f"'{self.key}': '{value}' is not available yet")
            return value
        if "\x00" in value:
            raise SettingError(f"'{self.key}' must not contain NUL characters")
        if len(value) > self._max_text():
            # a content text names its length and the setting that holds it (ADR-178 addendum 3); a label keeps its short sentence
            if self._max_text_is_content():
                raise SettingError(f"'{self.key}' is too long: {content_most()}")
            raise SettingError(f"'{self.key}' is too long")
        if self.type == "text" and ("\n" in value or "\r" in value):
            raise SettingError(f"'{self.key}' is a single line")
        refuse_token(self.label, value)
        if self.check is not None:
            self.check(value)
        return value


def refuse_token(label: str, *texts: str) -> None:
    """A setting never holds a secret written in plain text (ADR-102): a text with the shape of a known token (GitHub, sk-…, AWS, Slack,
    Google, a private key) is refused when it is saved, so it cannot even be in a draft. The message names the setting and the kind,
    never the text; the way out is the credential store (``${secret:NAME}`` or a credential field)."""
    for text in texts:
        for kind in token_shapes(text):
            raise SettingError(
                f"'{label}' looks like {kind} written in plain text: keep it in the credential store (Settings, Credentials) "
                "and refer to it with ${secret:NAME} or a credential field"
            )


def _texts_of(value: Any) -> list[str]:
    """Every text in a setting value, however deep (the default of an input, the value of an output)."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [t for item in value.values() for t in _texts_of(item)]
    if isinstance(value, list | tuple):
        return [t for item in value for t in _texts_of(item)]
    return []


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _bytes_text(value: int) -> str:
    """A size in words for a message: ``1 KiB``, ``64 MiB``, ``1500 bytes``."""
    for unit, factor in (("MiB", 1024**2), ("KiB", 1024)):
        if value >= factor and value % factor == 0:
            return f"{value // factor} {unit}"
    return f"{value} bytes"


def retry_error(value: Any) -> str | None:
    """Why ``value`` is no *Retry on fail* setting (``None``: it is one): ``{"enabled", "max_tries", "wait_ms"}``, in plain words."""
    if not isinstance(value, dict):
        return "Retry on fail must be an object with enabled, max_tries and wait_ms"
    unknown = sorted(set(value) - {"enabled", "max_tries", "wait_ms"})
    if unknown:
        return f"Retry on fail has no '{unknown[0][:40]}': use enabled, max_tries and wait_ms"
    if not isinstance(value.get("enabled", True), bool):
        return "Retry on fail: enabled must be true or false"
    tries, wait = (
        value.get("max_tries", RETRY_DEFAULT_TRIES),
        value.get("wait_ms", RETRY_DEFAULT_WAIT_MS),
    )
    if not _whole(tries) or not RETRY_MIN_TRIES <= tries <= RETRY_MAX_TRIES:
        return f"Max. tries must be a whole number from {RETRY_MIN_TRIES} to {RETRY_MAX_TRIES} (the first try counts)"
    if not _whole(wait) or not 0 <= wait <= RETRY_MAX_WAIT_MS:
        return f"The wait between tries must be from 0 to {RETRY_MAX_WAIT_MS // 60000} minutes"
    if (tries - 1) * wait > RETRY_MAX_TOTAL_WAIT_MS:
        return (
            f"{tries} tries with {wait} ms between them wait {(tries - 1) * wait // 60000} minutes in all, "
            f"more than the {RETRY_MAX_TOTAL_WAIT_MS // 60000} minutes allowed: use fewer tries or a shorter wait"
        )
    return None


#: The frame of a stage (ADR-168): what leaves a node of a stage reaches only the nodes of that stage and its end, and nothing outside a stage leads
#: into the nodes of a stage (a stage is entered through its ``start``, which feeds an action of its own).
INSIDE_FRAME = "A node of a stage connects only to nodes of that stage or to its end"
OUTSIDE_FRAME = (
    "A node outside a stage cannot connect into a stage: a stage is entered through its start"
)


def inside_error(source: Endpoint, target: Endpoint, target_port: str) -> str | None:
    """Why a node of a stage (its ``stage_id`` is set) may not feed ``target``, whichever kind it is (``None``: it may): a node of the same stage,
    an action or a branch node, or the ``end`` of that stage. The ``start`` of a stage is fed from outside, never from inside."""
    if target.kind == NodeKind.STAGE:
        return None if target.id == source.stage_id and target_port == Ports.END else INSIDE_FRAME
    return None if target.stage_id == source.stage_id else INSIDE_FRAME


class NodeType:
    """What every kind of node has. Built from a manifest; the subclasses below only differ in ``connect_error``."""

    def __init__(
        self,
        *,
        kind: NodeKind | str,
        label: str,
        behaviour: str = "plain",
        scopes: frozenset[GraphKind] = frozenset({PIPELINE}),
        pipeline_places: frozenset[str] = frozenset(),
        purposes: frozenset[str] = frozenset({"pipeline", "guard"}),
        requires: str | None = None,
        fixed: bool = False,
        addable: bool = False,
        chain: bool = False,
        ending: bool = False,
        inputs: tuple[Port, ...] = (),
        outputs: tuple[Port, ...] = (),
        settings: tuple[Setting, ...] = (),
        links_to: GraphKind | None = None,
        size: tuple[float, float] | None = None,
        tool: bool = False,
        guardable: bool = False,
        produces_result: bool = False,
        produces_files: bool = False,
        result_files: tuple[str, ...] = (),
        config_texts: bool = False,
        runs_shell_command: bool = False,
        former_settings: tuple[str, ...] = (),
        former_replaced_by: str | None = None,
        timed: bool = False,
        result_data: tuple[str, ...] = (),
        result_lists: tuple[str, ...] = (),
        values: tuple[dict[str, str | None], ...] = (),
        variables: dict[str, str] | None = None,
        data_fields: dict[str, str] | None = None,
        reference_keys: tuple[str, ...] = (),
        menu: dict[str, Any] | None = None,
        menu_icon: str | None = None,
        ui: dict[str, Any] | None = None,
        effect: dict[str, Any] | None = None,
    ) -> None:
        self.kind = kind
        self.label = label
        self.behaviour = behaviour
        self.guardable = guardable  # a guard may watch a node of this kind in an action (ADR-060)
        #: What it does outside the run (``graph/effects.py``, ADR-086); ``None``: not declared, counts as writing.
        self.effect = effect
        self.produces_result = (
            produces_result  # leaves output/data for later nodes (the reference suggestions)
        )
        #: It can return text files that later nodes refer to as ``${node:ID.file:PATH}`` (ADR-119).
        self.produces_files = produces_files
        #: Files it leaves under a fixed name (an agent's ``output.md``, card #434): offered by the reference suggestions, the only names the check accepts.
        self.result_files = result_files
        #: Its texts configure a call or a script: the publication check looks for assigned secrets in them too (ADR-101).
        self.config_texts = config_texts
        #: The switch of Execute Command covers it (ADR-075).
        self.runs_shell_command = runs_shell_command
        #: Settings of an earlier version the kind no longer has (ADR-117): kept when stored, refused when written, cleared by ``null``.
        self.former_settings = former_settings
        #: The setting whose writing clears the former ones (the If node's ``conditions``, card #450).
        self.former_replaced_by = former_replaced_by
        self.timed = timed  # the flow panel shows how long a step took
        self.result_data = result_data  # keys of `data` it always leaves
        self.result_lists = result_lists  # those of them that are lists (card #237)
        #: What the mapping explorer says of the values the kind leaves: ``{path, info, type}`` by the path as a reference writes it
        #: (``output``, ``data.usage.total_tokens``, ``file:output.md``; ``var`` for the run variables the kind sets).
        self.values = values
        self.variables = variables  # the setting it sets run variables from
        #: The setting of the type ``fields`` whose fields are the keys of its ``data`` (the Hand Over Tool's document, ADR-080).
        self.data_fields = data_fields
        self.scopes = scopes
        #: Where in a pipeline the kind may sit when it is not one of the pipeline's own: ``stage`` (between the actions of a stage) and/or
        #: ``line`` (on the line between the stages, ADR-168). Empty: no such rule (stage, action and pipeline node, whose place the connections settle).
        self.pipeline_places = pipeline_places
        #: The kinds of action definition it may be used in (``pipeline`` and/or ``guard``, ADR-067) and the right it needs
        #: (a hook for planned per-person rights, not evaluated yet).
        self.purposes = purposes
        self.requires = requires
        self.fixed = fixed  # comes with the graph, cannot be added or deleted
        self.addable = addable  # offered in the "+" menu
        self.chain = chain  # a step of the main line (new ones are placed after these)
        self.ending = ending  # the end of the main line (moves on to make room)
        self.inputs = inputs
        self.outputs = outputs
        self.settings = settings
        self.links_to = links_to  # the kind of graphs row ``definition_id`` points at
        self.size = size  # only stages store a size of their own
        #: A tool node: no flow ports, attached to the Tools port of an Agent node, run only when the agent calls it.
        self.tool = tool
        #: Config settings whose text may hold ``${node...}`` / ``${var...}`` (checked for hints on save).
        self.reference_keys = reference_keys
        self.menu = menu
        self.menu_icon = menu_icon  # the glyph of the kind in the menus that list it
        self.ui = ui or {}

    @property
    def default_name(self) -> str:
        return self.label

    def input_names(self) -> tuple[str, ...]:
        return tuple(p.name for p in self.inputs)

    def output_names(self) -> tuple[str, ...]:
        return tuple(p.name for p in self.outputs)

    def port_hidden(self, config: dict[str, Any] | None, name: str) -> bool:
        """Whether the port is not there for a node with this config: its ``visible_when`` names a setting that does not
        have the value (an unset one counts as its default). Other kinds of ``visible_when`` are the editor's business."""
        port = next((p for p in (*self.inputs, *self.outputs) if p.name == name), None)
        when = port.visible_when if port else None
        if not when or "setting" not in when:
            return False
        setting = next((s for s in self.settings if s.key == when["setting"]), None)
        if setting is None:
            return False
        value = (config or {}).get(setting.key, setting.default)
        return bool(value != when["equals"])

    def leaving_outputs(self, config: dict[str, Any] | None) -> tuple[str, ...]:
        """The outputs a run may leave a node of this kind by, for this config: those that are there (not hidden by a setting or beyond the rules of a
        Switch), without the error output, which is left only by a failure. The check of a pipeline asks which of them have a connection (ADR-168)."""

        def there(port: Port) -> bool:
            if (port.visible_when or {}).get("fn") == "switch_case_used":
                return switch_case_used(config, port.name)
            return not self.port_hidden(config, port.name)

        return tuple(p.name for p in self.outputs if p.name != Ports.FAIL and there(p))

    @property
    def config_settings(self) -> tuple[Setting, ...]:
        """The settings kept in the node's ``config`` object."""
        return tuple(s for s in self.settings if s.stored_in == "config")

    def effective_config(self, stored: dict[str, Any] | None) -> dict[str, Any]:
        """The kind's config settings: what is stored, the defaults for the rest."""
        stored = stored or {}
        found = {s.key: stored.get(s.key, s.default) for s in self.config_settings}
        found.update({k: stored[k] for k in self.former_settings if stored.get(k) is not None})
        return found

    def value_of(self, config: Mapping[str, Any] | None, key: str) -> Any:
        """What a node of the kind has for a setting: its value in ``config`` (stored or effective), else the setting's default. For a config that
        was stored before the kind had the setting, or that holds only what was sent."""
        value = (config or {}).get(key)
        if value is not None:
            return value
        return next((s.default for s in self.settings if s.key == key), None)

    def merge_config(
        self, stored: dict[str, Any] | None, changes: dict[str, Any]
    ) -> dict[str, Any]:
        """``stored`` with ``changes`` validated and merged per key (``None`` resets a key).

        Raises :class:`SettingError` for an unknown key or a value that does not fit.
        """
        known = {s.key: s for s in self.config_settings}
        merged = dict(stored or {})
        for key, value in changes.items():
            if key in self.former_settings and key in (stored or {}) and value is None:
                merged.pop(
                    key, None
                )  # the only thing a setting of an earlier version still takes: to be cleared
                continue
            if key not in known:
                raise SettingError(f"A {self.kind} has no setting '{key}'")
            if value is None:
                merged.pop(key, None)
            else:
                merged[key] = known[key].validate(value)
                if (
                    known[key].type == "rules"
                ):  # a rule that has no id gets one: the connections follow a rule by it
                    merged[key] = switch_rules.assign_ids((stored or {}).get(key), merged[key])
        if self.former_replaced_by and changes.get(self.former_replaced_by) is not None:
            for gone in self.former_settings:
                merged.pop(gone, None)
        return merged

    def reference_texts(self, config: dict[str, Any]) -> list[str]:
        """The texts of ``config`` that take ``${...}`` references: the ``reference_keys`` settings; of a ``conditions`` setting the ``left`` and
        ``right`` of every condition of the tree."""
        found: list[str] = []
        for key in self.reference_keys:
            value = config.get(key)
            if isinstance(value, dict):
                found.extend(text for _, text in conditions.texts_of(value))
            elif isinstance(value, list):  # the rules of a Switch: the texts of the tree of each
                found.extend(
                    text
                    for rule in value
                    if isinstance(rule, dict)
                    for _, text in conditions.texts_of(rule.get("conditions"))
                )
            else:
                found.append(str(value or ""))
        return found

    def connect_error(
        self, source: Endpoint, source_port: str, target: Endpoint, target_port: str
    ) -> str | None:
        """Why ``source.source_port`` may not feed ``target.target_port`` (``None``: it may).

        The common rule for steps of the main line: on to a stage's start, a pipeline node or an
        ending; never into an action (actions are reached from inside their stage), never to itself.
        """
        if target.id == source.id:
            return f"A {self.kind} cannot feed itself"
        if (
            source.stage_id is not None
        ):  # a node inside a stage (an If or a Switch between its actions): the rules of its frame
            return inside_error(source, target, target_port)
        if target.kind == NodeKind.ACTION:
            return "Stages connect to stages; actions are reached from inside a stage"
        if target.kind == NodeKind.STAGE and target_port != Ports.START:
            return "The end of a stage is fed by its own actions"
        if target.stage_id is not None:  # a branch node of a stage is reached only from inside it
            return OUTSIDE_FRAME
        return None

    def describe(self) -> dict[str, Any]:
        """The description the editor draws from."""
        return {
            "kind": str(self.kind),
            "label": self.label,
            "scopes": sorted(s.value for s in self.scopes),
            "pipeline_places": sorted(self.pipeline_places),
            "purposes": sorted(self.purposes),
            "requires": self.requires,
            "fixed": self.fixed,
            "addable": self.addable,
            "chain": self.chain,
            "ending": self.ending,
            "inputs": [p.describe() for p in self.inputs],
            "outputs": [p.describe() for p in self.outputs],
            "tool": self.tool,
            "guardable": self.guardable,
            "produces_result": self.produces_result,
            "produces_files": self.produces_files,
            "result_files": list(self.result_files),
            "timed": self.timed,
            "result_data": list(self.result_data),
            "result_lists": list(self.result_lists),
            "values": [dict(v) for v in self.values],
            "variables": self.variables,
            "data_fields": self.data_fields,
            "settings": [s.describe() for s in self.settings],
            "links_to": self.links_to.value if self.links_to else None,
            "behaviour": self.behaviour,
            "menu": self.menu,
            "menu_icon": self.menu_icon,
            "ui": self.ui,
            # the size a new node of this kind gets (stages only): the editor needs it to place the node before it exists
            "default_size": {"width": self.size[0], "height": self.size[1]} if self.size else None,
        }


class StageType(NodeType):
    """A container of actions. ``start`` and ``end`` each serve both sides: ``start`` receives from
    before and feeds the first action, ``end`` receives from the actions and leads on."""

    def connect_error(
        self, source: Endpoint, source_port: str, target: Endpoint, target_port: str
    ) -> str | None:
        if source_port == Ports.START:
            if target.kind != NodeKind.ACTION or target.stage_id != source.id:
                return "The start of a stage connects to an action inside that stage"
            return None
        if target.id == source.id:
            return "A stage cannot be connected to itself"
        return super().connect_error(source, source_port, target, target_port)


class ActionType(NodeType):
    """A step inside a stage; an empty shell until it is linked to an action definition."""

    def connect_error(
        self, source: Endpoint, source_port: str, target: Endpoint, target_port: str
    ) -> str | None:
        if target.kind == NodeKind.ACTION:
            if target.stage_id != source.stage_id:
                return "Actions connect only to actions of their own stage"
            return None
        if target.kind == NodeKind.STAGE and target_port == Ports.END:
            return (
                None
                if target.id == source.stage_id
                else "An action connects only to the end of its own stage"
            )
        if target.stage_id is not None:  # an If or a Switch of a stage (ADR-168)
            return None if target.stage_id == source.stage_id else INSIDE_FRAME
        return "An action connects to actions or branch nodes of its stage or to the stage end"


def switch_case_used(config: dict[str, Any] | None, port: str) -> bool:
    """Whether an output of a Switch is there: the place of its rule is within the rules of the node. An output beyond them has no rule: the editor
    hides it and the rules refuse a connection from it."""
    place = switch_rules.position_of(port)
    return place is not None and place <= switch_rules.rule_count(config)


class SwitchType(NodeType):
    """Routes by a list of rules and leaves by the output of the first that holds, or by its fallback (ADR-167); an output without a rule is not there."""

    def connect_error(
        self, source: Endpoint, source_port: str, target: Endpoint, target_port: str
    ) -> str | None:
        if source_port.startswith(switch_rules.CASE_PREFIX) and not switch_case_used(
            source.config, source_port
        ):
            return f"{source_port.replace('_', ' ').capitalize()} is unused: add a rule first"
        return super().connect_error(source, source_port, target, target_port)


class ToolType(NodeType):
    """A tool of an agent (ADR-040): attached from below to the Tools port of an Agent node and run only when
    the model calls it. It has no flow ports, so the engine never walks it."""

    def connect_error(
        self, source: Endpoint, source_port: str, target: Endpoint, target_port: str
    ) -> str | None:
        if target.kind != NodeKind.AGENT or target_port != Ports.TOOLS:
            return "A tool attaches to the Tools port of an Agent node"
        return None


#: What a manifest's ``behaviour`` means on the server: how the kind connects. The rest is the base class.
BEHAVIOURS: dict[str, type[NodeType]] = {
    "plain": NodeType,
    "flow": NodeType,
    "pipeline": NodeType,
    "output": NodeType,
    "stage": StageType,
    "action": ActionType,
    "switch": SwitchType,
    "tool": ToolType,
}

NODE_TYPES: dict[str, NodeType] = {}


def register(node_type: NodeType) -> NodeType:
    """Make a kind of node known (the built-in kinds are loaded from their manifests the same way)."""
    NODE_TYPES[node_type.kind] = node_type
    return node_type


def kind_of(value: str) -> NodeKind | str:
    """The kind a stored or sent name stands for: the one place that turns a name into a kind. A built-in kind comes back as its
    ``NodeKind`` member, a kind a distribution registered as the plain string; a name nobody knows is a ``ValueError``."""
    try:
        return NodeKind(value)
    except ValueError:
        if value in NODE_TYPES:
            return value
        raise


def unknown_type(kind: str) -> NodeType:
    """What a stored node of a kind nobody registers (its distribution was removed later) is read as: a plain node with no ports, no
    settings and no place in any scope, so nothing can be connected to it or run through it. It is kept as it is and shown with this label."""
    return NodeType(
        kind=kind,
        label=f"Unknown kind '{kind}'",
        scopes=frozenset(),
        purposes=frozenset(),
    )


def node_type(kind: NodeKind | str) -> NodeType:
    """The node type of a kind; for a kind that is not registered the :func:`unknown_type` (a stored node is never refused a read)."""
    try:
        return NODE_TYPES[kind_of(kind)]
    except ValueError:
        return unknown_type(str(kind))


def step_icon(kind: str) -> str | None:
    """The glyph of a step of this kind in the history: the manifest's ``ui.step_icon``, else the card's icon, else its menu glyph.

    A kind the application does not know (a step of an older version) has none, and the history shows its plain glyph."""
    try:
        view = node_type(kind)
    except ValueError:
        return None
    ui = view.ui or {}
    return ui.get("step_icon") or ui.get("icon") or view.menu_icon


def kinds_in(scope: GraphKind, purpose: str | None = None) -> set[NodeKind | str]:
    """The kinds a pipeline (``pipeline``) or an action definition (``action``) may contain; for an action definition of a
    ``purpose`` (``pipeline`` or ``guard``, ADR-067) only the kinds that may be used there."""
    return {
        t.kind
        for t in NODE_TYPES.values()
        if scope in t.scopes
        and (purpose is None or scope != GraphKind.ACTION or purpose in t.purposes)
    }


def fixed_in(scope: GraphKind) -> list[NodeType]:
    """The kinds that come with a new graph of that scope, in order (start first)."""
    return [t for t in NODE_TYPES.values() if scope in t.scopes and t.fixed]


def _port(spec: PortSpec) -> Port:
    return Port(
        spec.name,
        spec.label,
        spec.side,
        spec.visible_when.model_dump(exclude_none=True) if spec.visible_when else None,
        spec.label_from,
    )


def _values_of(manifest: NodeManifest) -> tuple[dict[str, str | None], ...]:
    """The texts and types a manifest gives to the values the kind leaves, by the path a reference writes (``data.`` before a key of ``data``,
    ``file:`` before a file, ``var`` for the run variables it sets); an entry that says nothing is left out."""
    found: list[tuple[str, ValueSpec]] = [(f.path, f) for f in manifest.result_fields]
    found += [(f"data.{e.path}", e) for e in manifest.result_data if isinstance(e, ValueSpec)]
    found += [(f"file:{e.path}", e) for e in manifest.result_files if isinstance(e, ValueSpec)]
    if manifest.variables is not None and manifest.variables.info:
        found.append(("var", ValueSpec(path="var", info=manifest.variables.info, type="any")))
    return tuple(
        {"path": path, "info": spec.info, "type": spec.type}
        for path, spec in found
        if spec.info or spec.type
    )


def _declared_kind(name: str) -> NodeKind | str:
    """The kind a manifest declares, before it is registered: a built-in one as its member, any other as the plain name."""
    try:
        return NodeKind(name)
    except ValueError:
        return name


def build(manifest: NodeManifest, shared: dict[str, dict[str, Any]], groups: list[str]) -> NodeType:
    """The node type a manifest declares, not registered. ``groups`` is the list of the "+" menu's clusters; a cluster the manifest
    names that is not in it is appended."""
    settings = tuple(Setting.of(data) for data in expand_settings(manifest.settings, shared))
    menu = None
    if manifest.menu is not None:
        name = manifest.menu.group
        if name not in groups:
            groups.append(name)
        menu = {"group": name, "group_index": groups.index(name), "order": manifest.menu.order}
    ui = manifest.ui.model_dump(exclude_none=True)
    return BEHAVIOURS[manifest.behaviour](
        kind=_declared_kind(manifest.kind),
        label=manifest.label,
        behaviour=manifest.behaviour,
        scopes=frozenset(GraphKind(s) for s in manifest.scopes),
        pipeline_places=frozenset(manifest.pipeline_places),
        purposes=frozenset(manifest.purposes),
        requires=manifest.requires,
        fixed=manifest.fixed,
        addable=manifest.addable,
        chain=manifest.chain,
        ending=manifest.ending,
        inputs=tuple(_port(p) for p in expand_ports(manifest.ports.inputs)),
        outputs=tuple(_port(p) for p in expand_ports(manifest.ports.outputs)),
        settings=settings,
        links_to=GraphKind(manifest.links_to) if manifest.links_to else None,
        size=(float(manifest.default_size.width), float(manifest.default_size.height))
        if manifest.default_size
        else None,
        tool=manifest.tool,
        guardable=manifest.guardable,
        produces_result=manifest.produces_result,
        produces_files=manifest.produces_files,
        result_files=tuple(value_path(e) for e in manifest.result_files),
        config_texts=manifest.config_texts,
        runs_shell_command=manifest.runs_shell_command,
        former_settings=tuple(manifest.former_settings),
        former_replaced_by=manifest.former_replaced_by,
        timed=manifest.timed,
        result_data=tuple(value_path(e) for e in manifest.result_data),
        result_lists=tuple(manifest.result_lists),
        values=_values_of(manifest),
        variables=manifest.variables.model_dump(exclude={"info"}) if manifest.variables else None,
        data_fields=manifest.data_fields.model_dump(exclude_none=True)
        if manifest.data_fields
        else None,
        reference_keys=tuple(manifest.reference_keys),
        menu=menu,
        menu_icon=manifest.menu_icon or manifest.ui.icon,
        ui=ui,
        effect=manifest.effect.model_dump(exclude_none=True) if manifest.effect else None,
    )


def load(directory: Any = NODES_DIR) -> list[NodeType]:
    """Read the manifests of a directory and register what they declare (the built-in kinds at import)."""
    shared = load_shared(directory)
    groups = menu_groups(directory)
    return [register(build(manifest, shared, groups)) for manifest in read_all(directory)]


load()
