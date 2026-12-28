"""Response models of the routes that used to return plain dicts (shapes unchanged).

Optional keys are left out when the code leaves them out: the routes use ``response_model_exclude_unset``.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from openartifact.engine.limits import ContentText


class HealthRead(BaseModel):
    """``GET /health``."""

    status: str
    application: str
    version: str
    uptime_status: str


class InfoRead(BaseModel):
    """``GET /api/info``."""

    application: str
    version: str
    status: str
    environment: str


class PortRead(BaseModel):
    name: str
    label: str
    #: ``top`` / ``bottom`` for the attachment ports of tools (ADR-040); ``None``: the usual side.
    side: str | None = None
    #: When the port is there, for the editor: ``{"fn": name}`` or ``{"node": field}`` (``graph/manifest.py``).
    visible_when: dict[str, str] | None = None
    #: A function of the editor that labels the port from the node's settings.
    label_from: str | None = None


class SettingRead(BaseModel):
    """One setting of a node kind (the editor draws its field from this)."""

    key: str
    label: str
    type: str
    minimum: int | None
    maximum: int | None
    default: Any
    stored_in: str
    options: list[str] | None = None
    #: The shown text of options whose text is translated (the stored value is the option itself).
    option_labels: dict[str, str] | None = None
    #: Options shown greyed that cannot be chosen yet; options by the value of another setting; when the setting is drawn;
    #: the line it shares with its neighbours.
    disabled_options: list[str] | None = None
    options_by: dict[str, Any] | None = None
    shown_when: dict[str, Any] | None = None
    line: str | None = None
    credential_types: list[str] | None = None
    #: A ``code`` setting: the language its text is checked as (``{"language": name}`` fixed, or ``{"by": key}``, the select setting that holds it) and
    #: the languages that have a checker (``POST /api/node-types/syntax-check``); absent: the text is not checked.
    syntax: dict[str, Any] | None = None
    #: The bounds of a ``retry`` setting (ADR-073): ``max_tries`` and ``wait_ms`` as ``[min, max, default]``, ``total_wait_ms``.
    limits: dict[str, Any] | None = None
    #: A ``conditions`` setting (the If node, card #450): the operators of each value type, in display order (``name`` is stored, ``label`` is shown,
    #: ``unary``: no right value); its ``limits`` are the guard limits of the module (``max_depth``, ``max_conditions``, ``max_value_length``).
    value_types: dict[str, list[dict[str, Any]]] | None = None
    #: A ``rules`` setting (the Switch node, ADR-167): how many rules a list holds and how long the name of a rule may be (it has the ``value_types`` and
    #: ``limits`` of a ``conditions`` setting as well).
    max_rules: int | None = None
    max_name_length: int | None = None
    #: The sources a ``sources`` setting (the Build Context node, ADR-078) offers, each with its options, and how many a list holds.
    sources: list[dict[str, Any]] | None = None
    max_sources: int | None = None
    #: The changes a ``changes`` setting (the Artifact node's Update and Create, ADR-111) offers, each with what it takes, and how many a
    #: list holds.
    changes: list[dict[str, Any]] | None = None
    max_changes: int | None = None
    #: What a ``fields`` setting (a schema of flat fields, ADR-080) offers: the types, how many fields, the bounds of a field.
    field_types: list[str] | None = None
    max_fields: int | None = None
    field_limits: dict[str, Any] | None = None
    #: A ``fields`` list: the one more text each field carries (``default`` of an input, ``value`` of an output, ADR-083) and whether a field
    #: has the "required" box; a ``mapping`` setting: how many inputs it maps at most.
    field_extra: str | None = None
    field_required: bool | None = None
    #: A ``fields`` list whose new row starts required (the declared outputs of a Code node, ADR-185).
    field_start_required: bool | None = None
    #: A ``fields`` list whose rows name the variable of the code they are read from (ADR-185 update), and the other shape of rows (``files``).
    field_variable: bool | None = None
    field_shape: str | None = None
    #: A ``lines`` setting the editor shows as rows (``pairs``); the stored text is the same lines.
    presentation: str | None = None
    max_mapping: int | None = None
    max_length: int | None = None
    placeholder: str | None = None
    help: str | None = None
    #: A help document the (i) of the setting opens as an overlay (``graph/help_docs.py``): ``{id, title, sections}``.
    help_doc: dict[str, Any] | None = None
    group: str | None = None
    references: str | None = None
    #: What a ``text`` names: ``card`` is the number of a card, the editor shows its title under the field (ADR-111 add. 1).
    names: str | None = None
    #: Where it goes in the node's dialog, how prominent it is and what it inherits from (ADR-053).
    section: str = "definition"
    level: str = "core"
    inherits: str | None = None


class SyntaxCheckWrite(BaseModel):
    """``POST /api/node-types/syntax-check``: the text of a code setting and the language to check it as."""

    model_config = ConfigDict(extra="forbid")

    language: str = Field(
        min_length=1,
        max_length=40,
        description="A language that has a checker (the node's language setting).",
    )
    text: ContentText = Field(
        description="The code (at most the content length in effect, Settings > Personal > Execution, Content length). It is read, never run."
    )

    @model_validator(mode="after")
    def _text(self) -> SyntaxCheckWrite:
        if "\x00" in self.text:
            raise ValueError("the text holds a NUL character: it is not text")
        return self


class SyntaxCheckRead(BaseModel):
    """The answer of a syntax check: ``ok``, ``error`` (with the reason and, as far as the checker knows, the position; lines and columns count from
    1) or ``not_checked`` (it could not be checked: the runner is not reachable; ``message`` says why; never an error of the text)."""

    status: Literal["ok", "error", "not_checked"]
    language: str
    message: str | None = None
    line: int | None = None
    column: int | None = None
    end_line: int | None = None
    end_column: int | None = None


class ErrorKindRead(BaseModel):
    """``GET /api/error-kinds``: one keyword a failed node names its failure by (ADR-112)."""

    kind: str
    #: What the keyword means, in English (the editors show the translated label of the language files for ``kind``).
    description: str


class NodeTypeRead(BaseModel):
    """``GET /api/node-types``: one kind of node."""

    kind: str
    label: str
    scopes: list[str]
    #: Where in a pipeline a kind that is not one of its own may sit: ``stage`` (between the actions of a stage), ``line`` (between the stages,
    #: ADR-168); empty for the kinds whose place the connection rules settle.
    pipeline_places: list[str] = []
    #: In which kind of action definition it may be used (``pipeline``, ``guard``; ADR-067) and the right it needs (planned per-person rights; not
    #: evaluated yet).
    purposes: list[str] = ["pipeline", "guard"]
    requires: str | None = None
    fixed: bool
    addable: bool
    chain: bool
    ending: bool
    inputs: list[PortRead]
    outputs: list[PortRead]
    settings: list[SettingRead]
    links_to: str | None
    #: A tool node (ADR-040): attached to an Agent node's Tools port, not part of the flow.
    tool: bool = False
    #: A guard may be attached to a node of this kind inside an action definition (ADR-060).
    guardable: bool = False
    #: Why the kind cannot run on this instance (an Execute Command node while ``OPENARTIFACT_CODE_NODES_ENABLED`` is off, ADR-075);
    #: ``None``: it can. The kind stays listed and its nodes stay editable; the editor says so.
    unavailable: str | None = None
    #: The node leaves ``output`` and ``data`` for later nodes; its duration is worth showing; the keys of ``data`` it always
    #: leaves; the setting that holds the run variables it sets (``{setting, format}``).
    produces_result: bool = False
    #: The node can return text files that later nodes read as ``${node:ID.file:PATH}`` (ADR-119).
    produces_files: bool = False
    #: Files the kind leaves under a fixed name (an agent's ``output.md``, card #434).
    result_files: list[str] = []
    timed: bool = False
    result_data: list[str] = []
    #: The keys of ``data`` that are lists (card #237).
    result_lists: list[str] = []
    #: What the mapping explorer says of the values of the kind: the path as a reference writes it, a short text and a type.
    values: list[dict[str, str | None]] = []
    variables: dict[str, str] | None = None
    #: The setting of the type ``fields`` whose fields are the keys of the node's ``data`` (``{setting}``, the Hand Over Tool's document).
    data_fields: dict[str, str] | None = None
    #: How the kind connects and is drawn (``plain``, ``flow``, ``stage``, ``action``, ``pipeline``, ``output``, ``tool``, ``switch``).
    behaviour: str = "plain"
    #: Where the kind sits in the "+" menu: its cluster, the cluster's place and its own place in it.
    menu: dict[str, Any] | None = None
    menu_icon: str | None = None
    #: The size a new node of this kind gets (stages only): the editor places the node by its ports before it exists.
    default_size: dict[str, float] | None = None
    #: How its card looks: icon, size, caption, ... (``graph/manifest.py`` ``UiSpec``).
    ui: dict[str, Any] = {}
    #: A saved arrangement of the window of this kind (ADR-063): the sides left to right; only present when one is saved.
    layout: dict[str, Any] | None = None
    layout_customised: bool | None = None


class NodeTypeSettingPlace(BaseModel):
    """Where one setting of a kind sits in the window a person arranged."""

    key: str
    section: str


class NodeTypeOverlayRead(BaseModel):
    """``GET /api/node-types/overlay``: what of one kind depends on the instance or the person, laid over the catalogue
    (``/static/<build>/catalogue/node-types.<lang>.json``). Only the kinds that have something are listed; a field that is left out is
    not in the merged description either."""

    kind: str
    #: Why the kind cannot run on this instance (as ``NodeTypeRead.unavailable``).
    unavailable: str | None = None
    #: The saved arrangement of the window of the kind (as ``NodeTypeRead.layout``) with the place of every setting, in order.
    layout: dict[str, Any] | None = None
    layout_customised: bool | None = None
    settings: list[NodeTypeSettingPlace] | None = None
    #: The fields of the kind that the limits stored now change, and by setting key the fields of a setting that they change (a size, the
    #: limits of an input list): what the catalogue, made with the default limits, says otherwise.
    fields: dict[str, Any] | None = None
    setting_fields: dict[str, dict[str, Any]] | None = None


class ChainActionRead(BaseModel):
    id: str
    name: str


class ChainEntryRead(BaseModel):
    """A step of a pipeline: a stage with its actions, or a call of another pipeline (``kind: pipeline``)."""

    id: str
    kind: str
    name: str
    first_action_id: str | None
    actions: list[ChainActionRead]
    pipeline_id: str | None = None


class PipelineChainRead(BaseModel):
    """``GET /api/v1/pipelines``: a pipeline with its stages in running order."""

    id: str
    name: str
    slug: str
    stages: list[ChainEntryRead]


class ExecutionsDelete(BaseModel):
    """``POST /api/executions/delete``: the executions to delete, by id (several artifacts at once)."""

    model_config = ConfigDict(extra="forbid")

    ids: list[str] = Field(min_length=1, max_length=500)


class ExecutionsAcknowledge(BaseModel):
    """``POST /api/executions/acknowledge``: the executions the system ended without a stop by the owner (ADR-106) that were seen: by id,
    or ``all`` of the ones not acknowledged yet."""

    model_config = ConfigDict(extra="forbid")

    ids: list[str] | None = Field(default=None, min_length=1, max_length=500)
    all: bool = False

    @model_validator(mode="after")
    def _one_of(self) -> ExecutionsAcknowledge:
        if (self.ids is None) == (not self.all):
            raise ValueError("send either ids or all: true")
        return self


class ExecutionsAcknowledged(BaseModel):
    """How many executions an acknowledge marked (the ones that were not acknowledged before; asking again marks none)."""

    acknowledged: int


class ExecutionsDeleted(BaseModel):
    """What a delete of several executions did: those deleted, and those refused because they are still running."""

    deleted: int
    skipped_running: int


class DeletedCount(BaseModel):
    """``DELETE .../executions``: how many executions were deleted."""

    deleted: int
