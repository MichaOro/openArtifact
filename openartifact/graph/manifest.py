"""Node kinds as YAML manifests (ADR-054): one file per kind in ``graph/nodes/``, validated against the models below
(``schema: 1``) and turned into the :class:`~openartifact.graph.node_types.NodeType` the rest of the application uses.

A manifest *declares*: the kind's label, where it may be used, its ports, its settings (with their help, section, level,
group, parent and the *name* of the rule that checks them), how its card looks and where it sits in the "+" menu. It holds
no code. What needs code is chosen by name from a short list: a ``behaviour`` (how the kind connects: ``plain``, ``flow``,
``stage``, ``action``, ``pipeline``, ``output``, ``tool``, ``switch``), a ``check`` rule (``graph/validators.py``) and, for the
card, a few named functions the editor knows (:data:`CLIENT_FUNCTIONS`). A kind that only needs a title, a caption template
and some settings is a manifest and nothing else.

Two conveniences keep the files short: a setting may be ``use: name`` (a snippet of ``_shared.yaml``, with fields overridden
beside it), and a block ``{repeat: N, settings: [...]}`` (or a port with ``repeat``) is written N times, ``{n}`` standing for
the number and ``first:`` giving what only the first copy has. ``_menu.yaml`` orders the clusters of the "+" menu.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Literal, cast

import yaml
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError, model_validator

from openartifact.engine.limits import SIZE_TOKENS
from openartifact.graph import help_docs, syntax_checks
from openartifact.graph.validators import VALIDATORS

SCHEMA_VERSION = 1
NODES_DIR = Path(__file__).parent / "nodes"
BEHAVIOURS = ("plain", "flow", "stage", "action", "pipeline", "output", "tool", "switch")
#: The functions of the editor a manifest may name (``tests/js/node-types.test.mjs`` checks that every one exists there).
CLIENT_FUNCTIONS: dict[str, tuple[str, ...]] = {
    "caption": (
        "if_summary",
        "switch_summary",
        "agent_summary",
        "context_summary",
        "set_summary",
        "artifact_summary",
    ),
    "visible": ("switch_case_used",),
    "label": ("switch_case_label",),
    "size": ("switch_size",),
    "group_used": ("switch_group_used",),
}

#: What a distribution adds while its manifests are read: the rules and the editor functions a manifest may name besides the shipped
#: ones. Set only by :func:`extra_names` around the reading of one distribution's manifests, so nothing is shared between two
#: applications (ADR-131, addendum 7); the shipped tables above are never changed.
_EXTRA: ContextVar[tuple[Mapping[str, Callable[[str], None]], Mapping[str, tuple[str, ...]]]] = (
    ContextVar("node_manifest_extra", default=({}, {}))
)


@contextmanager
def extra_names(
    validators: Mapping[str, Callable[[str], None]],
    client_functions: Mapping[str, tuple[str, ...]],
) -> Iterator[None]:
    """Let manifests read inside the block name these rules and editor functions too."""
    token = _EXTRA.set((dict(validators), dict(client_functions)))
    try:
        yield
    finally:
        _EXTRA.reset(token)


def validators() -> dict[str, Callable[[str], None]]:
    """The rules a manifest may name now: the shipped ones, then what the distribution being read adds."""
    return {**VALIDATORS, **_EXTRA.get()[0]}


def client_functions(category: str) -> tuple[str, ...]:
    """The editor functions of one category a manifest may name now: the shipped ones, then what the distribution being read adds."""
    return (*CLIENT_FUNCTIONS.get(category, ()), *_EXTRA.get()[1].get(category, ()))


#: The filters of a caption template (``static/js/editor/caption.js``).
CAPTION_FILTERS = ("default", "trim", "first_line", "short", "host_path", "field_names")


class ManifestError(ValueError):
    """A manifest is not valid; the message names the file and what is wrong."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VisibleWhen(_Strict):
    """When a port is there: a function of the editor, a field of the node that must be truthy, or a setting of the node
    that must have a value (``setting`` with ``equals``; a setting that is not set counts as its default, and the
    server refuses a connection at a port that is not there, ADR-061)."""

    fn: str | None = None
    node: str | None = None
    setting: str | None = None
    equals: str | None = None

    @model_validator(mode="after")
    def _one(self) -> VisibleWhen:
        if sum(x is not None for x in (self.fn, self.node, self.setting)) != 1:
            raise ValueError("name one of fn, node or setting")
        if (self.setting is None) != (self.equals is None):
            raise ValueError("setting and equals belong together")
        if self.fn is not None and self.fn not in client_functions("visible"):
            raise ValueError(
                f"unknown function {self.fn!r}: use {', '.join(client_functions('visible'))}"
            )
        return self


class PortSpec(_Strict):
    name: str
    label: str
    side: Literal["top", "bottom"] | None = None
    visible_when: VisibleWhen | None = None
    #: A function of the editor that labels the port from the node's settings (a Switch case by its condition).
    label_from: str | None = None
    repeat: int | None = Field(default=None, ge=1, le=50)

    @model_validator(mode="after")
    def _known(self) -> PortSpec:
        if self.label_from is not None and self.label_from not in client_functions("label"):
            raise ValueError(f"unknown label function {self.label_from!r}")
        if self.repeat is not None and "{n}" not in self.name:
            raise ValueError("a repeated port has {n} in its name")
        return self


class PortsSpec(_Strict):
    inputs: list[PortSpec] = Field(default_factory=list)
    outputs: list[PortSpec] = Field(default_factory=list)


class ShownCondition(_Strict):
    """One condition on one setting: the setting has one of ``values`` (``null`` among them: it has no value and no default), or, with
    ``set: true``, it has a value at all (not empty; ADR-153, update 2026-12-13). One of the two, never both."""

    setting: str
    values: list[str | None] | None = Field(default=None, min_length=1)
    set: StrictBool | None = None

    @model_validator(mode="after")
    def _values_or_set(self) -> ShownCondition:
        if self.values is not None and self.set is not None:
            raise ValueError("a condition names values or set, not both")
        if self.values is None and self.set is None:
            raise ValueError("a condition names values or set: true")
        if self.set is False:
            raise ValueError("set is true or left out; a setting that is not set is values: [null]")
        return self


class ShownWhen(ShownCondition):
    """A setting that is only drawn while another setting of the node has one of these values, or has a value (the rest are no use then).

    ``values`` may hold ``null``: the other setting has no value and no default. ``and`` lists more conditions that must hold as well, so a
    setting can depend on two settings at once (ADR-153)."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    also: list[ShownCondition] = Field(default_factory=list, alias="and")

    @model_validator(mode="after")
    def _listed(self) -> ShownWhen:
        if "also" in self.model_fields_set and not self.also:
            raise ValueError("and names at least one more condition, or is left out")
        return self

    def named(self) -> list[str]:
        """The settings this condition looks at: its own and those of the list."""
        return [self.setting, *(c.setting for c in self.also)]


class OptionsBy(_Strict):
    """The options of a select depend on another select of the node: ``map`` names the options for each of its values."""

    setting: str
    map: dict[str, list[str]]


class SyntaxSpec(_Strict):
    """The language the text of a ``code`` setting is checked as (``graph/syntax_checks.py``): a fixed ``language``, or ``by``, the key of the select
    setting of the same kind that holds it (the check follows what is chosen there)."""

    language: str | None = None
    by: str | None = None

    @model_validator(mode="after")
    def _one(self) -> SyntaxSpec:
        if (self.language is None) == (self.by is None):
            raise ValueError("name either language or by")
        if self.language is not None and self.language not in syntax_checks.CHECKERS:
            raise ValueError(
                f"no syntax checker for '{self.language}' (languages: {', '.join(syntax_checks.languages())})"
            )
        return self


#: The types of setting whose ``maximum`` and ``default`` may name a size the user sets (``engine/limits.py`` ``SIZE_TOKENS``, ADR-178).
_SIZED_TYPES = ("integer", "number", "size")


class SettingSpec(_Strict):
    """One setting; ``use`` takes the rest from a snippet of ``_shared.yaml`` and the fields given here win."""

    use: str | None = None
    key: str | None = None
    label: str | None = None
    type: (
        Literal[
            "integer",
            "number",
            "size",
            "switch",
            "text",
            "lines",
            "code",
            "select",
            "credential",
            "retry",
            "sources",
            "changes",
            "fields",
            "mapping",
            "conditions",
            "rules",
        ]
        | None
    ) = None
    minimum: int | float | None = None
    #: A number, or for a number setting a size the user sets (``whole_value``, ADR-178): the setting reads the size in effect.
    maximum: int | float | str | None = None
    #: For a number setting also a size the user sets (``whole_value``, ``context_default``).
    default: Any = None
    options: list[str] | None = None
    #: The shown text of an option (the stored value stays what ``options`` says); an option without one is shown as it is.
    option_labels: dict[str, str] | None = None
    #: Options that are shown greyed and cannot be chosen (a reminder of what the kind will offer later).
    disabled_options: list[str] | None = None
    options_by: OptionsBy | None = None
    shown_when: ShownWhen | None = None
    #: The credential types a ``credential`` setting accepts (ids of ``credentials/types.py``).
    credential_types: list[str] | None = None
    #: Settings with the same line name are drawn side by side.
    line: str | None = None
    #: The longest text, or ``content``: the length of a content text the user sets (ADR-178 addendum 3), read in effect by the setting.
    max_length: int | Literal["content"] | None = None
    placeholder: str | None = None
    help: str | None = None
    #: The id of a help document (``graph/help_docs.py``): the setting's (i) is then a button that opens it, not a tooltip.
    help_doc: str | None = None
    stored_in: Literal["column", "config"] | None = None
    check: str | None = None
    #: A ``code`` setting: the language its text is checked as by the button *Check syntax* and by the check before publishing.
    syntax: SyntaxSpec | None = None
    group: str | None = None
    references: Literal["context", "all", "prompt"] | None = None
    #: What a ``text`` setting names: ``card`` is the number of a card (the editor shows the card's title under the field, ADR-111 add. 1);
    #: ``card_field`` is a text that may point at a field of the card the run belongs to, so the editor offers none / a fixed text / a card
    #: field (``${card.NAME}``) instead of a bare text (ADR-116, addendum 3).
    names: Literal["card", "card_field"] | None = None
    section: Literal["definition", "behaviour"] | None = None
    level: Literal["core", "optional", "advanced"] | None = None
    inherits: str | None = None
    #: A ``fields`` setting: the one more text each field carries (``default`` of an input, ``value`` of an output; ADR-083).
    field_extra: Literal["default", "value"] | None = None
    #: A ``fields`` setting: the names its fields may not use (a key of ``field_schema.RESERVED_NAMES``; ADR-085).
    field_reserved: Literal["agent_data"] | None = None
    #: A ``fields`` setting: a field that does not say otherwise is required, and the editor starts a new row required (the declared outputs of a Code node).
    field_start_required: bool | None = None
    #: A ``fields`` setting: a field may name the variable of the code it is read from (the declared output values of a Code node, ADR-185 update).
    field_variable: bool | None = None
    #: A ``fields`` setting: a field may be of the type ``data``, a list of any entries or an object (the values of a Code node, ADR-185 update 3).
    field_data: bool | None = None
    #: A ``lines`` setting the editor shows as rows: ``pairs`` are lines ``name = value`` as the rows ``Name | Value`` (the input files of a Code node). The stored text is
    #: the same lines; only the editor differs.
    presentation: Literal["pairs"] | None = None
    #: A ``fields`` setting whose rows are not a schema of values but another shape: ``files`` are the rows (file, name, required) of a Code node's output files.
    field_shape: Literal["files"] | None = None
    #: Fields only the first copy of a repeated block has (a help text is said once, not five times).
    first: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _complete(self) -> SettingSpec:
        if self.use is None and not (self.key and self.label and self.type):
            raise ValueError("a setting needs key, label and type (or use a shared one)")
        if self.help_doc is not None and self.help_doc not in help_docs.ids():
            raise ValueError(
                f"unknown help_doc {self.help_doc!r}: use {', '.join(help_docs.ids())}"
            )
        if self.check is not None and self.check not in validators():
            raise ValueError(f"unknown rule {self.check!r}: use {', '.join(sorted(validators()))}")
        if self.syntax is not None and self.type != "code":
            raise ValueError("only a code setting has a syntax")
        if self.presentation is not None and self.type != "lines":
            raise ValueError("only a lines setting has a presentation")
        sizes = ", ".join(SIZE_TOKENS)
        if isinstance(self.maximum, str) and (
            self.maximum not in SIZE_TOKENS or self.type not in (None, *_SIZED_TYPES)
        ):
            raise ValueError(
                f"maximum {self.maximum!r} is no number: a number setting may name a size ({sizes})"
            )
        if (
            self.type in _SIZED_TYPES
            and isinstance(self.default, str)
            and self.default not in SIZE_TOKENS
        ):
            raise ValueError(
                f"default {self.default!r} is no number: a number setting may name a size ({sizes})"
            )
        if self.option_labels is not None and self.options is not None:
            unknown = sorted(set(self.option_labels) - set(self.options))
            if unknown:
                raise ValueError(
                    f"option_labels names options that do not exist: {', '.join(unknown)}"
                )
        if self.disabled_options is not None and self.options is not None:
            unknown = sorted(set(self.disabled_options) - set(self.options))
            if unknown:
                raise ValueError(
                    f"disabled_options names options that do not exist: {', '.join(unknown)}"
                )
        if self.options_by is not None and self.options is not None:
            named = {o for names in self.options_by.map.values() for o in names}
            unknown = sorted(named - set(self.options))
            if unknown:
                raise ValueError(
                    f"options_by names options that do not exist: {', '.join(unknown)}"
                )
        return self


class RepeatSpec(_Strict):
    repeat: int = Field(ge=1, le=50)
    settings: list[SettingSpec]


class SizeSpec(_Strict):
    width: int = Field(gt=0)
    height: int = Field(gt=0)


class CaptionSpec(_Strict):
    """The line under a card's name: a template (``{key|filter}``, ``{@seconds}``, ``{?flag:text}``) or a named function."""

    template: str | None = None
    fn: str | None = None

    @model_validator(mode="after")
    def _one(self) -> CaptionSpec:
        if (self.template is None) == (self.fn is None):
            raise ValueError("name either template or fn")
        if self.fn is not None and self.fn not in client_functions("caption"):
            raise ValueError(f"unknown caption function {self.fn!r}")
        if self.template is not None:
            for name in re.findall(r"\|([a-z_]+)", self.template):
                if name not in CAPTION_FILTERS:
                    raise ValueError(f"unknown filter {name!r}: use {', '.join(CAPTION_FILTERS)}")
        return self


#: The types a value of a node may have, as the mapping explorer names them: ``flag`` is true or false, ``object`` a record with fields, ``any`` what
#: depends on the node's settings or its code.
ValueType = Literal["text", "number", "flag", "list", "object", "any"]
#: The standard fields of a node's result (ADR-072) a kind may say more about than the general text does (``result_fields``).
RESULT_FIELDS = ("output", "data")


class ValueSpec(_Strict):
    """A value a kind leaves, with what the mapping explorer says about it: its ``path`` (as in the list it stands in), a short ``info`` text (English;
    the other languages are the dictionary's ``nodes.<kind>.values.<reference path>``) and its ``type``. A bare string in the same list is a path
    alone and stays valid."""

    path: str = Field(min_length=1)
    info: str | None = None
    type: ValueType | None = None


def value_path(entry: str | ValueSpec) -> str:
    """The path of an entry of ``result_data`` or ``result_files`` (a bare string or a :class:`ValueSpec`)."""
    return entry if isinstance(entry, str) else entry.path


class VariablesSpec(_Strict):
    """Where a kind declares the run variables it sets: a setting holding one name per line, or ``name = value`` lines. ``info`` says what such a
    variable is (the mapping explorer shows it with each variable of a node of the kind)."""

    setting: str = Field(min_length=1)
    format: Literal["lines", "assignments"]
    info: str | None = None


class DataFieldsSpec(_Strict):
    """Where a kind declares that its ``data`` holds one key for each field of one of its own settings of the type ``fields`` (the document a
    Hand Over Tool accepts, ADR-080): the editor offers ``${(Name).data.<field>}`` with the field's type and description, read from the node."""

    setting: str = Field(min_length=1)
    #: The setting of the type ``lines`` that names the files the kind returns (one path a line, a trailing ``?`` for an optional one): offered after ``${node:Name.file:``.
    files: str | None = None


class UiSpec(_Strict):
    icon: str | None = None
    #: The colour of the card: the name of a token ``--node-<color>`` in tokens.css (no CSS per kind, ADR-054).
    color: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]*$")
    #: The glyph of a step of this kind in the history when it differs from the card's (else ``icon``, else the menu glyph).
    step_icon: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]*$")
    size: SizeSpec | None = None
    port_labels: bool | None = None
    caption: CaptionSpec | None = None
    #: A line of help shown when the pointer rests on the kind's icon in its dialog (nothing marks that it is there).
    hint: str | None = None
    #: The inspector block that stands in for the plain settings (``agent``).
    block: Literal["agent"] | None = None
    size_fn: str | None = None
    group_used_fn: str | None = None

    @model_validator(mode="after")
    def _known(self) -> UiSpec:
        if self.size_fn is not None and self.size_fn not in client_functions("size"):
            raise ValueError(f"unknown size function {self.size_fn!r}")
        if self.group_used_fn is not None and self.group_used_fn not in client_functions(
            "group_used"
        ):
            raise ValueError(f"unknown function {self.group_used_fn!r}")
        return self


class MenuSpec(_Strict):
    group: str
    order: int = 0


class PlaceholderSpec(_Strict):
    """An entry of the "+" menu that is no kind of node: a place held for a feature that is coming (``_menu.yaml``)."""

    key: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    label: str = Field(min_length=1, max_length=40)
    icon: str = Field(min_length=1)
    group: str
    order: int = 0
    scopes: list[Literal["pipeline", "action"]] = Field(min_length=1)
    soon: bool = True


class EffectFallback(_Strict):
    """What decides the effect while the first setting of an :class:`EffectSpec` has no value (a kind with two shapes of settings)."""

    setting: str
    reading: list[str] = Field(min_length=1)


class EffectSpec(_Strict):
    """What a node of the kind does to the world outside its run (ADR-086), which a dry run needs to know: it skips what writes.

    ``default`` is the effect: ``none`` (the node only works on the run's own context), ``read``, ``write`` or ``mixed`` (decided by the
    tools it offers: an Agent, an MCP server). A kind whose effect depends on a setting names it: ``setting`` with ``reading``, the
    values that only read (any other value, or none, counts as writing: unknown is writing); or ``flag``, a switch of the node, with
    ``flag_true``, the effect while it is on. A kind with no ``effect`` at all counts as writing."""

    default: Literal["none", "read", "write", "mixed"]
    setting: str | None = None
    reading: list[str] = Field(default_factory=list)
    flag: str | None = None
    flag_true: Literal["none", "read", "write", "mixed"] | None = None
    #: A second setting that decides in the same way while ``setting`` has no value and no default: a kind that has an older and a newer
    #: way to say what it does (ADR-153). Only with ``setting``.
    when_unset: EffectFallback | None = None

    @model_validator(mode="after")
    def _shape(self) -> EffectSpec:
        if self.when_unset is not None:
            if self.setting is None:
                raise ValueError("when_unset needs setting (it decides where setting has no value)")
            if self.when_unset.setting == self.setting:
                raise ValueError("when_unset must name another setting than setting")
        if self.setting is not None and self.flag is not None:
            raise ValueError("name either setting or flag, not both")
        if (self.setting is None) != (not self.reading):
            raise ValueError("setting and reading belong together")
        if (self.flag is None) != (self.flag_true is None):
            raise ValueError("flag and flag_true belong together")
        return self


class NodeManifest(_Strict):
    """What a file in ``graph/nodes/`` says about one kind of node."""

    schema_version: int = Field(alias="schema")
    kind: str
    label: str
    behaviour: Literal[
        "plain", "flow", "stage", "action", "pipeline", "output", "tool", "switch"
    ] = "plain"
    scopes: list[Literal["pipeline", "action"]] = ["pipeline"]
    #: Where in a pipeline the kind may sit, for a kind that is not one of the pipeline's own (``stage``: between the actions of a stage; ``line``:
    #: on the line between the stages). Empty: the kind's place in a pipeline is settled by its connection rules (stage, action, pipeline node).
    #: A kind that lists a place needs the scope ``pipeline``; the server refuses to create it in a place it does not list.
    pipeline_places: list[Literal["stage", "line"]] = Field(default_factory=list)
    #: In which kind of action definition the kind may be used (ADR-067): ``pipeline`` (an action of a stage) and/or ``guard``
    #: (an action of a guard). Every kind is in both by default; a kind for guards only says ``[guard]``. Pipelines have no purpose.
    purposes: list[Literal["pipeline", "guard"]] = Field(
        default_factory=lambda: cast(list[Literal["pipeline", "guard"]], ["pipeline", "guard"]),
        min_length=1,
    )
    #: What the kind does outside its run (a dry run skips what writes, ADR-086); none declared counts as writing.
    effect: EffectSpec | None = None
    #: The right a person needs to use the kind (a hook for planned per-person rights; nothing evaluates it yet).
    requires: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_.:-]*$")
    fixed: bool = False
    addable: bool = False
    chain: bool = False
    ending: bool = False
    tool: bool = False
    #: A guard may be attached to a node of this kind inside an action definition (the kind runs as a step).
    guardable: bool = False
    #: The node leaves ``output`` and ``data`` in the run context for later nodes (the ``${(Name).output}`` suggestions).
    produces_result: bool = False
    #: The node can return text files (``result["files"]``) that later nodes of the execution refer to as ``${node:ID.file:PATH}`` (ADR-119):
    #: the reference suggestions offer a file reference for it and the publication check refuses one to a node that cannot.
    produces_files: bool = False
    #: Files the kind leaves under a fixed name, not through a script of the user (an agent's ``output.md``, card #434): the reference
    #: suggestions offer the name and the publication check refuses another name for the kind.
    #: A file may carry a text for the mapping explorer: ``{path: output.md, info: ..., type: text}``.
    result_files: list[str | ValueSpec] = Field(default_factory=list)
    #: The texts of the node are the configuration of a call or a script (a header, a URL, a body, a command): the publication check also looks for a
    #: bearer line or a ``password=`` assignment in them (ADR-101). Read by ``graph/preflight.py``; not part of the description the API gives.
    config_texts: bool = False
    #: The kind runs a shell command as a child process of the application, so the switch of Execute Command (ADR-075) covers it: it is unavailable
    #: while the switch is off. Read by ``api/node_type_catalogue.py``; not part of the description the API gives.
    runs_shell_command: bool = False
    #: Settings an earlier version of the kind had and the kind no longer has (ADR-117). A node stored with a value keeps it, visible to the check and
    #: the run (which refuse it), and it cannot be written again; sending ``null`` clears it. They are not settings: the editor does not draw them.
    former_settings: list[str] = Field(default_factory=list)
    #: The setting that replaces the former ones (card #450): writing it clears every former setting of the node, so that "set the conditions again"
    #: is something the user can do.
    former_replaced_by: str | None = None
    #: The flow panel shows how long a step of this kind took (it is a step that takes time worth showing).
    timed: bool = False
    #: Keys of ``data`` the kind always leaves (dotted paths), offered after ``${(Name).data.``. A key may carry a text and a type for the mapping
    #: explorer: ``{path: usage.total_tokens, info: ..., type: number}``; a bare string is a path alone.
    result_data: list[str | ValueSpec] = Field(default_factory=list)
    #: What the kind says about the standard fields of its result (``output``, ``data``) where the general text does not tell it (the mapping
    #: explorer): each ``{path: output, info: ..., type: ...}``.
    result_fields: list[ValueSpec] = Field(default_factory=list)
    #: The keys of ``data`` (dotted paths) that are lists (card #237): the editor offers the list, its length and its first item for them.
    result_lists: list[str] = Field(default_factory=list)
    #: The run variables the node sets, read from one of its settings (offered as ``${var.name}``).
    variables: VariablesSpec | None = None
    #: The keys of ``data`` are the fields the node defines in one of its settings of the type ``fields`` (offered as ``${(Name).data.field}``).
    data_fields: DataFieldsSpec | None = None
    links_to: Literal["pipeline", "action"] | None = None
    default_size: SizeSpec | None = None
    reference_keys: list[str] = Field(default_factory=list)
    menu: MenuSpec | None = None
    #: The glyph before the name in every menu that lists the kind (the "+" menus); else ``ui.icon``. The card keeps its own look.
    menu_icon: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]*$")
    ports: PortsSpec = Field(default_factory=PortsSpec)
    ui: UiSpec = Field(default_factory=UiSpec)
    settings: list[RepeatSpec | SettingSpec] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @model_validator(mode="after")
    def _version(self) -> NodeManifest:
        if self.schema_version != SCHEMA_VERSION:
            raise ValueError(
                f"schema {self.schema_version} is not known (this application reads schema {SCHEMA_VERSION})"
            )
        if self.former_replaced_by is not None and not self.former_settings:
            raise ValueError("former_replaced_by needs former_settings")
        if self.pipeline_places and "pipeline" not in self.scopes:
            raise ValueError("pipeline_places needs the scope pipeline")
        if len(self.pipeline_places) != len(set(self.pipeline_places)):
            raise ValueError("pipeline_places names a place twice")
        unknown_fields = [f.path for f in self.result_fields if f.path not in RESULT_FIELDS]
        if unknown_fields:
            raise ValueError(
                f"result_fields names no standard field: {', '.join(unknown_fields)} (use {', '.join(RESULT_FIELDS)})"
            )
        for name, entries in (
            ("result_data", self.result_data),
            ("result_files", self.result_files),
        ):
            paths = [value_path(e) for e in entries]
            if len(paths) != len(set(paths)):
                raise ValueError(f"{name} names a path twice")
        own = [
            spec
            for each in self.settings
            for spec in (each.settings if isinstance(each, RepeatSpec) else [each])
            if spec.key
        ]
        for spec in own:
            if spec.syntax is None or spec.syntax.by is None:
                continue
            chosen = next((o for o in own if o.key == spec.syntax.by), None)
            if chosen is None:
                raise ValueError(
                    f"'{spec.syntax.by}' is no setting of the kind (syntax of '{spec.key}')"
                )
            if chosen.type != "select":
                raise ValueError(f"'{spec.syntax.by}' is not a select (syntax of '{spec.key}')")
        if self.data_fields is not None:
            source = next((o for o in own if o.key == self.data_fields.setting), None)
            if source is None or source.type != "fields":
                raise ValueError(
                    f"data_fields: '{self.data_fields.setting}' is no setting of the type fields of the kind"
                )
            if self.data_fields.files is not None:
                named = next((o for o in own if o.key == self.data_fields.files), None)
                if named is None or named.type != "fields" or named.field_shape != "files":
                    raise ValueError(
                        f"data_fields: '{self.data_fields.files}' is no setting of the type fields with the shape files of the kind"
                    )
        keys = {o.key for o in own}
        for spec in own:
            for name in spec.shown_when.named() if spec.shown_when else []:
                if name not in keys:
                    raise ValueError(
                        f"'{spec.key}' is shown when '{name}', which is no setting of the kind"
                    )
        return self


def schema() -> dict[str, Any]:
    """The JSON Schema of a manifest (what an author of a node validates against)."""
    return NodeManifest.model_json_schema(by_alias=True)


# ── reading ──────────────────────────────────────────────────────────


def _substitute(value: Any, n: int) -> Any:
    if isinstance(value, str):
        return value.replace("{n}", str(n))
    if isinstance(value, list):
        return [_substitute(v, n) for v in value]
    if isinstance(value, dict):
        return {k: _substitute(v, n) for k, v in value.items()}
    return value


def load_shared(directory: Path = NODES_DIR) -> dict[str, dict[str, Any]]:
    """The snippets of ``_shared.yaml`` by name."""
    path = directory / "_shared.yaml"
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {str(name): dict(spec) for name, spec in (data.get("settings") or {}).items()}


def menu_groups(directory: Path = NODES_DIR) -> list[str]:
    """The clusters of the "+" menu in their order (a kind in another cluster is listed last, under that name)."""
    path = directory / "_menu.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    return [str(g) for g in (data or {}).get("groups", [])]


def read_placeholders(directory: Path = NODES_DIR) -> list[PlaceholderSpec]:
    """The placeholder entries of ``_menu.yaml`` (valid, with unique keys that are no kind and a known cluster)."""
    path = directory / "_menu.yaml"
    data = (yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}) or {}
    groups = [str(g) for g in data.get("groups", [])]
    kinds = {p.stem for p in directory.glob("*.yaml") if not p.name.startswith("_")}
    found: list[PlaceholderSpec] = []
    for entry in data.get("placeholders") or []:
        try:
            spec = PlaceholderSpec.model_validate(entry)
        except ValidationError as error:
            problems = "; ".join(
                f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in error.errors()
            )
            raise ManifestError(f"{path.name}: placeholders: {problems}") from error
        if spec.group not in groups:
            raise ManifestError(
                f"{path.name}: placeholder {spec.key!r}: unknown cluster {spec.group!r}"
            )
        if spec.key in kinds or spec.key in {p.key for p in found}:
            raise ManifestError(
                f"{path.name}: placeholder {spec.key!r} is a kind or is declared twice"
            )
        found.append(spec)
    return found


def expand_settings(
    specs: list[RepeatSpec | SettingSpec], shared: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """The settings as plain dicts: shared snippets filled in, repeated blocks written out."""
    result: list[dict[str, Any]] = []

    def one(spec: SettingSpec, n: int | None) -> None:
        data = spec.model_dump(exclude_unset=True, by_alias=True)
        first = data.pop("first", None)
        if (use := data.pop("use", None)) is not None:
            if use not in shared:
                raise ValueError(f"no shared setting named {use!r}")
            data = {**shared[use], **data}
        if n is not None:
            data = _substitute(data, n)
            if n == 1 and first:
                data.update(_substitute(first, n))
        result.append(data)

    for spec in specs:
        if isinstance(spec, RepeatSpec):
            for n in range(1, spec.repeat + 1):
                for inner in spec.settings:
                    one(inner, n)
        else:
            one(spec, None)
    return result


def expand_ports(specs: list[PortSpec]) -> list[PortSpec]:
    out: list[PortSpec] = []
    for spec in specs:
        if spec.repeat is None:
            out.append(spec)
            continue
        for n in range(1, spec.repeat + 1):
            data = _substitute(spec.model_dump(exclude={"repeat"}), n)
            out.append(PortSpec(**data))
    return out


def read(path: Path) -> NodeManifest:
    """One manifest file; raises :class:`ManifestError` naming the file."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ManifestError(f"{path.name}: not valid YAML: {error}") from error
    try:
        return NodeManifest.model_validate(data)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in error.errors()
        )
        raise ManifestError(f"{path.name}: {problems}") from error


def kind_order(directory: Path = NODES_DIR) -> list[str]:
    """The kinds in the order ``_menu.yaml`` lists them (kinds it does not list follow, by name)."""
    path = directory / "_menu.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    return [str(k) for k in (data or {}).get("kinds", [])]


def read_all(directory: Path = NODES_DIR) -> list[NodeManifest]:
    """Every kind of a directory (``_menu.yaml`` and ``_shared.yaml`` are not kinds), in the listed order."""
    manifests = [read(p) for p in sorted(directory.glob("*.yaml")) if not p.name.startswith("_")]
    order = kind_order(directory)
    return sorted(
        manifests, key=lambda m: (order.index(m.kind) if m.kind in order else len(order), m.kind)
    )
