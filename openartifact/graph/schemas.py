"""Request and response models of the pipeline and action API."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    GetCoreSchemaHandler,
    GetJsonSchemaHandler,
    StringConstraints,
    model_validator,
)
from pydantic_core import CoreSchema, PydanticKnownError, core_schema

from openartifact.graph.node_types import (
    NODE_TYPES,
    TIMER_MAX_SECONDS,
    TIMER_MIN_SECONDS,
    kind_of,
)
from openartifact.models import GraphKind, NodeKind
from openartifact.schemas_common import UtcDateTime

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]

Coordinate = Annotated[float, Field(allow_inf_nan=False, ge=-1e6, le=1e6)]
Extent = Annotated[float, Field(allow_inf_nan=False, gt=0, le=1e6)]  # width or height
Seconds = Annotated[int, Field(ge=TIMER_MIN_SECONDS, le=TIMER_MAX_SECONDS)]


def _known_kinds() -> list[str]:
    """The kinds the registry knows: the built-in ones in the order of the enum, then the ones a distribution added."""
    built_in = [k.value for k in NodeKind]
    return built_in + [str(k) for k in NODE_TYPES if str(k) not in built_in]


def _one_of(names: list[str]) -> str:
    quoted = [repr(n) for n in names]
    return ", ".join(quoted[:-1]) + f" or {quoted[-1]}" if len(quoted) > 1 else quoted[0]


class _KindName:
    """A kind of node as the registry knows it (not the closed enum): validation and the OpenAPI list read ``NODE_TYPES``.

    An unknown name fails with the same error the enum gave (type ``enum``, "Input should be 'a', 'b' or 'c'")."""

    #: ``True`` for what the API says about a node that is already stored (:data:`StoredKindName`).
    lenient = False

    @classmethod
    def __get_pydantic_core_schema__(cls, source: Any, handler: GetCoreSchemaHandler) -> CoreSchema:
        def known(value: Any, built_in: Any) -> Any:
            try:
                kind = kind_of(value)
            except (ValueError, TypeError):
                if cls.lenient and isinstance(value, str):
                    return value
                raise PydanticKnownError("enum", {"expected": _one_of(_known_kinds())}) from None
            return built_in(kind) if isinstance(kind, NodeKind) else kind

        enum_schema = handler(NodeKind)
        return core_schema.no_info_wrap_validator_function(
            known,
            enum_schema,
            # a kind of a distribution is a plain string: it goes out as its name, the document still shows the enum
            serialization=core_schema.wrap_serializer_function_ser_schema(
                lambda value, _next: str(value), schema=enum_schema
            ),
        )

    @classmethod
    def __get_pydantic_json_schema__(cls, schema: CoreSchema, handler: GetJsonSchemaHandler) -> Any:
        js = handler(schema)
        handler.resolve_ref_schema(js)["enum"] = _known_kinds()
        return js


class _StoredKindName(_KindName):
    """The kind of a stored node as the API reads it back: a name nobody registers (the distribution that added the kind was removed
    later) is passed on as the plain string and the node is shown as one of an unknown kind, instead of failing the whole page or answer
    (ADR-131, addendum 7). The document of the API is the same as for :data:`KindName`."""

    lenient = True


KindName = Annotated[NodeKind | str, _KindName]
StoredKindName = Annotated[NodeKind | str, _StoredKindName]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


Purpose = Literal["pipeline", "guard"]

#: At most this many tags on a definition, each this long.
MAX_TAGS, MAX_TAG_LENGTH, MAX_DESCRIPTION = 20, 32, 1000
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_DESCRIPTION)]


def _clean_tags(tags: list[str]) -> list[str]:
    """The tags trimmed and without empty ones or repeats (the first spelling stays; case does not make a tag a new one)."""
    clean: list[str] = []
    for tag in tags:
        text = " ".join(str(tag).split())
        if not text:
            continue
        if len(text) > MAX_TAG_LENGTH:
            raise ValueError(f"a tag has at most {MAX_TAG_LENGTH} characters")
        if text.lower() not in (c.lower() for c in clean):
            clean.append(text)
    if len(clean) > MAX_TAGS:
        raise ValueError(f"at most {MAX_TAGS} tags")
    return clean


Tags = Annotated[list[str], Field(max_length=100)]


class GraphCreate(_Strict):
    """Body of ``POST /api/pipelines`` and ``POST /api/actions``. ``purpose`` (actions only, ADR-067): ``pipeline`` (used by the
    stages of a pipeline, the default) or ``guard`` (used only by guards)."""

    name: Name
    purpose: Purpose = "pipeline"
    description: Description = ""
    tags: Tags = Field(default_factory=list)

    @model_validator(mode="after")
    def _tidy(self) -> GraphCreate:
        self.tags = _clean_tags(self.tags)
        return self


class GraphUpdate(_Strict):
    """Body of ``PATCH /api/pipelines/{id}`` (or ``/api/actions/{id}``): the new ``name`` and/or, for an action definition, its
    ``purpose``. A purpose cannot change while the definition is used on the other side (a stage or a guard) or holds a node of a
    kind that is not for the new purpose: the answer says where."""

    name: Name | None = None
    purpose: Purpose | None = None
    description: Description | None = None
    tags: Tags | None = None

    @model_validator(mode="after")
    def _something(self) -> GraphUpdate:
        if self.tags is not None:
            self.tags = _clean_tags(self.tags)
        if (
            self.name is None
            and self.purpose is None
            and self.description is None
            and self.tags is None
        ):
            raise ValueError("send a name, a purpose, a description or tags")
        return self


class NodeCreate(_Strict):
    """Body of ``POST /api/pipelines/{id}/nodes``. Actions need ``stage_id`` and are placed relative to it."""

    kind: KindName
    name: Name | None = None
    x: Coordinate = 0.0
    y: Coordinate = 0.0
    stage_id: str | None = None
    seconds: Seconds | None = None
    config: dict[str, Any] | None = None


class NodeUpdate(_Strict):
    """Body of ``PATCH``: any of name, position, size (stages), fail_enabled (outputs), seconds (timers),
    definition_id (what an action or a pipeline node links to; ``null`` unlinks), config (the settings
    of Code and HTTP nodes, merged per key; ``null`` as a value resets a key)."""

    name: Name | None = None
    x: Coordinate | None = None
    y: Coordinate | None = None
    width: Extent | None = None
    height: Extent | None = None
    fail_enabled: bool | None = None
    definition_id: str | None = None
    seconds: Seconds | None = None
    config: dict[str, Any] | None = None
    #: The mock of a node: the result it hands over in a dry run (``enabled``, ``outcome``, ``output``, ``data``, ``reason``); ``null`` removes it
    #: (ADR-087). Kept in the draft only.
    mock: dict[str, Any] | None = None
    #: The test cases of a Trigger: ``[{name, inputs}]``; ``null`` removes them (ADR-087). Kept in the draft only.
    cases: list[dict[str, Any]] | None = None


EdgeStyle = Literal["curved", "straight", "elbow"]
Slot = Annotated[int, Field(ge=0, le=2)]


class EdgeCreate(_Strict):
    """Body of ``POST /api/pipelines/{id}/edges``. An existing edge on the same output is replaced."""

    source_id: str
    source_port: str
    target_id: str
    target_port: str
    style: EdgeStyle = "curved"
    source_slot: Slot = 0
    target_slot: Slot = 0


class EdgeUpdate(_Strict):
    """Body of ``PATCH /api/pipelines/{id}/edges/{edge_id}``."""

    style: EdgeStyle


class _Timestamps(BaseModel):
    created_at: UtcDateTime
    updated_at: UtcDateTime


class GraphRead(_Timestamps):
    """A pipeline or action definition as returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    status: str
    kind: GraphKind
    slug: str
    #: What an action definition is for (``pipeline`` or ``guard``, ADR-067); every pipeline is ``pipeline``.
    purpose: Purpose = "pipeline"
    #: What it is for, in a sentence or two, and the short labels to find it by (the management pages, ADR-069).
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    #: The version executions use (ADR-070; ``None``: nothing published, the draft runs) and whether the draft differs from it.
    published_version: int | None = Field(default=None, validation_alias="published_number")
    draft_changed: bool = False


class GraphVersionRead(BaseModel):
    """A published version. ``source_number``: the version it repeats (a rollback), else ``None``; ``current``: executions use it."""

    number: int
    published_at: UtcDateTime
    published_via: str
    source_number: int | None
    current: bool
    node_count: int = 0


class GraphVersionDetail(GraphVersionRead):
    """A published version with the frozen graph (``nodes`` and ``edges`` as the graph had them), for showing it read-only."""

    name: str = ""
    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]
    #: For a pipeline: its stages in the order it runs them with their actions, as ``GET /stages`` says (to draw the picture).
    stages: list[dict[str, Any]] | None = None


class GraphListRead(GraphRead):
    """A pipeline or action in the list: with the number of its nodes (the management pages draw it on the card)."""

    node_count: int = 0
    #: A pipeline only: ``observing`` while its published version has the observe mode on and runs are observed, ``ended`` while the
    #: observation is over and starts are refused (ADR-088); ``None`` otherwise. The management page shows a chip for it.
    observe: Literal["observing", "ended"] | None = None


class GraphUse(BaseModel):
    """One place a definition is used: ``kind`` says what the place is (``pipeline``, ``stage``, ``guard``, ``artifact``,
    ``execution``), ``name`` names it and ``href`` is where to go (empty when there is no page for it)."""

    kind: str
    name: str
    href: str = ""
    detail: str = ""


class GraphUses(BaseModel):
    """Where a pipeline or an action definition is used (the Usage tab of the management pages)."""

    uses: list[GraphUse]
    #: How many artifacts start in a pipeline and how many runs it has had (pipelines only; ``None`` for an action).
    artifacts: int | None = None
    executions: int | None = None


class NodeRead(BaseModel):
    """A node as returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    kind: StoredKindName
    stage_id: str | None
    name: str
    x: float
    y: float
    width: float | None
    height: float | None
    fail_enabled: bool
    seconds: int | None
    #: Settings of Code and HTTP nodes, defaults filled in (``{}`` for other kinds).
    config: dict[str, Any] = Field(default_factory=dict)
    definition_id: str | None
    definition_name: str | None = None
    definition_slug: str | None = None
    definition_fail_enabled: bool | None = None
    #: The number of this placement while the same action definition is placed more than once in the pipeline ("Check #2", ADR-082);
    #: ``None`` for a single placement and for every other node. A label for people: references name the node by its id.
    placement_number: int | None = None
    #: The mock of this node (the draft's, ADR-087) and, on a Trigger, its test cases; ``None`` while there are none.
    mock: dict[str, Any] | None = None
    cases: list[dict[str, Any]] | None = None
    #: Hints about the node's ``${node...}`` / ``${var...}`` references (unknown or ambiguous node
    #: names, malformed references) on a node just created or changed; the node is saved anyway.
    warnings: list[str] = Field(default_factory=list)
    #: What a change of an error output did beyond this node (ADR-061 addendum): ``definition_on`` (the action
    #: definition got On Fail too), ``definition_stays_on`` (other uses still need it), ``disconnected`` (connections
    #: that went with a connector). Machine readable; the editor turns them into short messages. Only on a change.
    notices: list[dict[str, Any]] = Field(default_factory=list)
    #: Other nodes of this graph changed with it (the uses of one definition): reload the graph.
    reload: bool = False


class EdgeRead(BaseModel):
    """An edge as returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    source_id: str
    source_port: str
    target_id: str
    target_port: str
    style: str
    source_slot: int
    target_slot: int


class LastResult(BaseModel):
    """The newest stored result of a node of a real run, in the shape of a mock (ADR-087)."""

    found: bool
    outcome: Literal["pass", "fail"] = "pass"
    output: str = ""
    reason: str = ""
    #: Why the node failed in that run (ADR-112); empty for a pass.
    error_kind: str = ""
    data: dict[str, Any] = Field(default_factory=dict)
    #: The text files of that run that are still known: the prompts of an agent step (``system_prompt.md``, ``user_prompt.md``, ADR-139). The files a
    #: node made are gone when its execution ended, so they are not here (ADR-172). ``[{path, content}]``.
    files: list[dict[str, str]] = Field(default_factory=list)


class FindingReferenceRead(BaseModel):
    """The reference a finding is about (ADR-164)."""

    key: str = Field(
        description="The setting of the node the reference stands in (the first one, when the same text stands in more than one)."
    )
    text: str = Field(
        description="The reference as it is written, for example `${node:ID.data.items}`."
    )
    source_id: str | None = Field(
        description="The node the reference names when it names one: its id, or a name only one node has. `null` for a name no node has or more than one has."
    )
    about: Literal["data", "flow"] = Field(
        description="`data`: the finding is about what the reference names (a node or a value that is not there). `flow`: it is about the order the nodes run in (`node_not_before`, `loop_later_in_branch`, `loop_outside`, `node_elsewhere`)."
    )


class FindingRead(BaseModel):
    """One thing the check before publishing found (ADR-082): an ``error`` cannot work, a ``warning`` may."""

    level: Literal["error", "warning"]
    code: str = Field(
        description="A stable word (``node_missing``, ``secret_missing``, ``input_not_given`` ...)."
    )
    node_id: str | None = Field(description="The node it is about.")
    node_name: str = Field(description="The name the editor shows for that node.")
    message: str = Field(description="What is wrong, in plain words.")
    blocking: bool = Field(
        default=False,
        description="True for a secret written in plain text (ADR-102): the publication is refused even when the caller acknowledges the findings.",
    )
    reference: FindingReferenceRead | None = Field(
        default=None,
        description="The reference in a setting the finding is about, when it is about one (ADR-164); `null` for the others.",
    )


class PublishCheck(BaseModel):
    """The check of a draft: its findings, errors first (``GET .../check``)."""

    findings: list[FindingRead]
    errors: int
    warnings: int
    notes: list[str] = Field(
        default_factory=list,
        description="What could not be checked (the code of a node while the runner is not reachable): never a finding, so no acknowledgement is needed for it.",
    )


class GraphContract(BaseModel):
    """The inputs and outputs of an action or a pipeline **as the version that runs declares them** (ADR-083 add. 2): the published version,
    else the draft of a graph that was never published. While the draft has changes, the pipelines that use the graph keep this contract."""

    graph_id: str
    kind: str = Field(description="`action` or `pipeline`.")
    version: int | None = Field(
        description="The published version number; `null` while nothing is published."
    )
    running: Literal["published", "draft"] = Field(
        description="Which version the contract comes from: `draft` only for a graph that was never published (the engine runs its draft then)."
    )
    draft_changed: bool = Field(
        description="The draft differs from the published version: a newer contract waits for Publish."
    )
    inputs: list[dict[str, Any]] = Field(
        description="What the Trigger declares: `name`, `type`, `required`, `default`, `description`."
    )
    outputs: list[dict[str, Any]] = Field(
        description="What the Output (action) or Complete (pipeline) declares: `name`, `type`, `value`, `description`."
    )


class PublishRequest(BaseModel):
    """The body of a publish. ``acknowledge`` says the caller has seen the findings and publishes anyway."""

    acknowledge: bool = Field(
        default=False,
        description="Publish although the check found something. Without it a draft with findings is refused with 409 and the findings.",
    )


class PublishedGraph(BaseModel):
    """What publishing answers: the graph as it is now and the version that was made."""

    graph: GraphListRead
    version: GraphVersionRead


class GraphDetail(BaseModel):
    """A pipeline or action definition with its nodes and edges (``GET /api/pipelines/{id}``)."""

    graph: GraphRead
    nodes: list[NodeRead]
    edges: list[EdgeRead]
