"""The configuration of an agent, its bounds, and the models of the agent and provider APIs.

:class:`AgentConfig` is what a draft and a published version hold. Its fields that a node may override
are listed in :data:`OVERRIDABLE`; their bounds are defined here once and used by the agent's own
validation and by the node's settings (``graph/node_types.py``).
"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

from openartifact.agents import runtimes
from openartifact.agents.interfaces import KeyHeader
from openartifact.engine import limits
from openartifact.engine.limits import ContentText
from openartifact.graph import field_schema
from openartifact.page_tags.schemas import TagNames
from openartifact.schemas_common import BODY_MAX_LENGTH, UtcDateTime
from openartifact.validation import names

MAX_INPUTS = 30
#: A prompt and the default of an input are content texts: at most the length in effect (:data:`~openartifact.engine.limits.ContentText`); this
#: is the length at the default sizes (ADR-178 addendum 3).
PROMPT_MAX_CHARS = BODY_MAX_LENGTH
NAME_MAX = 100
DESCRIPTION_MAX = 2000
MODEL_ID_MAX = 200
MAX_AGENTS = 500
MAX_PROVIDERS = 50
MAX_MODELS_PER_PROVIDER = 2000

TEMPERATURE_MIN, TEMPERATURE_MAX = 0, 2
MAX_TOKENS_MIN, MAX_TOKENS_MAX = 1, 8192
REQUEST_TIMEOUT_MIN, REQUEST_TIMEOUT_MAX, REQUEST_TIMEOUT_DEFAULT = 1, 300, 60
#: The limits of a node run are a loose safety net, not the way an agent is held in check (the guards judge its health, ADR-060): a
#: long review may take many minutes and many tool calls. A limit that is reached makes the agent write its answer from what it has
#: (agents/loop.py), it does not fail the node.
#: The default is the assistant's (``assistant/config.py``); an agent has none: not set means no time limit (card #433).
TOTAL_TIMEOUT_MIN, TOTAL_TIMEOUT_MAX, TOTAL_TIMEOUT_DEFAULT = 1, 1800, 900
RETRIES_MIN, RETRIES_MAX, RETRIES_DEFAULT = 0, 4, 3
ITERATIONS_MIN, ITERATIONS_MAX, ITERATIONS_DEFAULT = 1, 500, 100
#: The fewest characters of one tool result the agent's model reads (``tool_result_chars``); there is no most. Not set: :data:`AGENT_TOOL_RESULT_DEFAULT`;
#: older results are shortened more (``agents/context_window.py``), the step keeps the result as the model read it (ADR-170).
TOOL_RESULT_MIN = 500
AGENT_TOOL_RESULT_DEFAULT = 100000
#: The bounds and the default of ``max_chars`` of the tools that read a card body in parts (``api/board_tools.py``, ``assistant/tools_cards.py``) and the
#: limit of the assistant's tool results: they are not the agent's setting and keep their own numbers.
TOOL_RESULT_MAX, TOOL_RESULT_DEFAULT = 100000, 12000
#: The most tokens (prompts and answers of all requests) a node run may use; not set: no budget.
TOKEN_BUDGET_MIN, TOKEN_BUDGET_MAX = 1000, 10_000_000
#: The identical call (in the whole run) from which the model reads a note; 0 switches the note off, not set: 3 (``agents/loop.py``).
REPEAT_HINT_MIN, REPEAT_HINT_MAX = 0, 1000

#: The fields of an agent's configuration a node may set for itself (an override).
OVERRIDABLE = (
    "system_prompt_enabled",
    "system_prompt",
    "user_prompt",
    "provider_id",
    "model",
    "fallback_provider_id",
    "fallback_model",
    "temperature",
    "max_tokens",
    "request_timeout_seconds",
    "total_timeout_seconds",
    "retries",
    "max_iterations",
    "token_budget",
    "tool_result_chars",
    "repeat_hint_after",
    "on_limit",
    "answer_format",
    # the runtime and what only the external runtimes have (ADR-116, addendum 2): a node may change all of them
    "runtime",
    *runtimes.EXTERNAL_ONLY,
)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


#: Where the value of an input comes from: a value the action's node maps, or the artifact the run belongs to (ADR-064).
INPUT_SOURCES = ("value", "artifact")
#: What an artifact input delivers: the title, the body, both together, the number or all comments (oldest first).
ARTIFACT_PARTS = ("title", "body", "title_body", "number", "comments")


class InputSpec(_Strict):
    """One declared input of an agent, used in its prompts as ``${input.NAME}``.

    Every input has a source (ADR-064). A ``value`` input has a ``type`` and is mapped in the action's node: a required
    one has no default, an optional one without a mapping is its default, or the empty text when it has none. An
    ``artifact`` input has a ``part`` of the artifact the run belongs to and is fixed by the definition: the node cannot
    map it, so it has no required flag and no default.
    """

    name: str
    source: Literal["value", "artifact"] = "value"
    type: Literal["string", "number", "boolean"] | None = None
    part: Literal["title", "body", "title_body", "number", "comments"] | None = None
    required: bool = False
    default: str | float | bool | None = None
    description: str = Field(default="", max_length=200)

    @model_validator(mode="before")
    @classmethod
    def _older_shapes(cls, data: Any) -> Any:
        """Inputs stored before the source existed: no source is a value; the type ``artifact`` is the artifact."""
        if not isinstance(data, dict):
            return data
        data = dict(data)
        if data.get("type") == "artifact":
            data["type"] = None
            data["source"] = "artifact"
            data.setdefault("part", "title_body")
        return data

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return names.check(names.DATA_NAME, value)

    @model_validator(mode="after")
    def _by_source(self, info: ValidationInfo) -> InputSpec:
        if self.source == "artifact":
            # an artifact input is fixed by the definition: what the node could ask is normalised away
            self.type = None
            self.part = self.part or "title_body"
            self.required = False
            self.default = None
            return self
        self.part = None
        self.type = self.type or "string"
        value = self.default
        if value is None or value == "":
            self.default = None
            return self
        if self.required:
            raise ValueError(f"input '{self.name}' is required, so it cannot have a default")
        ok = (
            (self.type == "string" and isinstance(value, str))
            or (self.type == "boolean" and isinstance(value, bool))
            or (
                self.type == "number"
                and isinstance(value, int | float)
                and not isinstance(value, bool)
            )
        )
        if not ok:
            raise ValueError(f"the default of input '{self.name}' is not a {self.type}")
        if (
            isinstance(value, str)
            and not limits.is_stored(info)
            and (problem := limits.content_too_long(len(value)))
        ):
            raise ValueError(f"the default of input '{self.name}' is too long: {problem}")
        return self


class AgentConfig(_Strict):
    """What an agent is configured with: the content of a draft and of a published version."""

    system_prompt_enabled: bool = False
    system_prompt: ContentText = ""
    user_prompt: ContentText = ""
    inputs: list[InputSpec] = Field(default_factory=list, max_length=MAX_INPUTS)
    provider_id: str | None = Field(default=None, max_length=36)
    model: str | None = Field(default=None, max_length=MODEL_ID_MAX)
    #: The model that may take over when the main one fails (ADR-173); not set: no fallback. Not set provider: the main model's provider;
    #: not set model: that provider's default model. Only the internal runtime has them.
    fallback_provider_id: str | None = Field(default=None, max_length=36)
    fallback_model: str | None = Field(default=None, max_length=MODEL_ID_MAX)
    temperature: float | None = Field(default=None, ge=TEMPERATURE_MIN, le=TEMPERATURE_MAX)
    max_tokens: int | None = Field(default=None, ge=MAX_TOKENS_MIN, le=MAX_TOKENS_MAX)
    #: The limits are optional too (ADR-046): ``None`` is "not set", and the runtime default applies.
    request_timeout_seconds: int | None = Field(
        default=None, ge=REQUEST_TIMEOUT_MIN, le=REQUEST_TIMEOUT_MAX
    )
    total_timeout_seconds: int | None = Field(
        default=None, ge=TOTAL_TIMEOUT_MIN, le=TOTAL_TIMEOUT_MAX
    )
    retries: int | None = Field(default=None, ge=RETRIES_MIN, le=RETRIES_MAX)
    #: How many requests one run of the node may make while the model calls tools (ADR-040).
    max_iterations: int | None = Field(default=None, ge=ITERATIONS_MIN, le=ITERATIONS_MAX)
    #: How many tokens a run of the node may use in all (not set: no budget); at the budget the agent answers from what it has.
    token_budget: int | None = Field(default=None, ge=TOKEN_BUDGET_MIN, le=TOKEN_BUDGET_MAX)
    #: How many characters of one tool result the model reads (not set: 100000, no upper limit, ADR-170); the step keeps the result as read.
    tool_result_chars: int | None = Field(default=None, ge=TOOL_RESULT_MIN)
    #: From which identical call in the run (same tool, same arguments, whatever came in between) the model reads a note after the result
    #: (not set: 3, 0: no note). The note blocks nothing and is not part of the result (ADR-072 addendum).
    repeat_hint_after: int | None = Field(default=None, ge=REPEAT_HINT_MIN, le=REPEAT_HINT_MAX)
    #: What happens when a limit ends the loop (ADR-112): ``wrap_up`` (not set: today's behaviour) writes the answer from what the agent has; ``fail``
    #: fails the step with the error kind of the limit (``budget_tokens``, ``budget_time``, ``iterations_limit``, ``stalled``).
    on_limit: Literal["wrap_up", "fail"] | None = None
    #: The shape of the agent's final answer (ADR-085): a flat list of fields (``graph/field_schema.py``); empty: the answer is free text.
    #: The model reports it through a tool with these fields and the server checks it; the checked fields become the node's ``data``.
    answer_format: list[dict[str, Any]] = Field(
        default_factory=list, max_length=field_schema.MAX_FIELDS
    )
    #: Where the agent runs (ADR-116, addendum 2): ``internal`` (OpenArtifact asks the model and runs the tools), ``claude_code`` or
    #: ``opencode`` (a coding-agent CLI in a job of the runner). The fields below are the external runtimes' and unset with ``internal``;
    #: the internal runtime's own fields (provider, limits, answer format) must be unset with an external one (422, never ignored).
    runtime: Literal["internal", "claude_code", "opencode"] = "internal"
    #: The provider of the model, a key of the runtime's catalog (``agents/runtimes.py``); ``model`` is the model (free text).
    ext_provider: str | None = Field(default=None, max_length=40)
    #: The NAME of the stored secret that holds the model key (never the key). Empty only for a free model of OpenCode.
    ext_secret: str | None = Field(default=None, max_length=64)
    #: The address of a model server (a gateway) instead of the provider's own.
    ext_gateway: str | None = Field(default=None, max_length=500)
    #: The repository to clone (a plain https address); may hold references such as ``${card.repo}``. ``base``: its branch (``main``).
    repo: str | None = Field(default=None, max_length=500)
    base: str | None = Field(default=None, max_length=200)
    #: The name of the branch the run works on and pushes (ADR-183): one that exists is continued; may hold references such as
    #: ``${card.branch}``. Not set: the run makes a branch of its own (``openartifact/run-...``).
    branch: str | None = Field(default=None, max_length=200)
    #: What a run does when ``branch`` is not in the repository (ADR-183): ``create`` it from the base branch (not set: this) or ``fail`` the step.
    branch_missing: Literal["create", "fail"] | None = None
    #: The branch the work goes back to (ADR-183): the run fetches it with its history, so that the agent can read the difference to it
    #: (``git diff origin/TARGET...HEAD``). Nothing is ever pushed to it. May hold references such as ``${card.target}``. Not set: no target.
    target: str | None = Field(default=None, max_length=200)
    #: Merge the target into the branch before the CLI starts (ADR-183): a clean merge is committed, a conflicted one is left for the CLI to resolve as the
    #: prompt says. Needs a ``target``, a ``branch`` and ``push`` on. Not set: no.
    bring_in: bool | None = None
    #: Whether the run pushes its new branch (not set: yes).
    push: bool | None = None
    #: The NAME of the stored secret with the git token of the repository.
    git_secret: str | None = Field(default=None, max_length=64)
    max_turns: int | None = Field(
        default=None, ge=runtimes.MAX_TURNS_MIN, le=runtimes.MAX_TURNS_MAX
    )
    #: ``--bare``: the repository's own hooks, MCP servers and plugins do not run (not set: yes).
    bare: bool | None = None
    timeout_seconds: int | None = Field(
        default=None, ge=runtimes.TIMEOUT_MIN, le=runtimes.TIMEOUT_MAX
    )
    #: Whether the inputs are in effect (ADR-045); switched off they are kept but the agent has none.
    #: ``None`` (agents from before the switch): in effect when any input is declared.
    inputs_enabled: bool | None = None
    #: Whether the agent's own provider, model and limits are in effect; switched off they are kept and the
    #: defaults of the backend apply. ``None``: in effect when any of them differs from the default.
    limits_enabled: bool | None = None

    @property
    def inputs_on(self) -> bool:
        return self.inputs_enabled if self.inputs_enabled is not None else bool(self.inputs)

    @property
    def limits_on(self) -> bool:
        if runtimes.is_external(self.runtime):
            return (
                True  # an external runtime has no switch: its model and limits are always in effect
            )
        if self.limits_enabled is not None:
            return self.limits_enabled
        return any(getattr(self, key) != getattr(_DEFAULT_CONFIG, key) for key in LIMIT_KEYS)

    def effective(self) -> AgentConfig:
        """The configuration a run, the preview and the publish check use: a switched-off area is empty
        (inputs) or the defaults (model and limits); the draft itself keeps everything."""
        changes: dict[str, Any] = {}
        if not self.inputs_on:
            changes["inputs"] = []
        if not self.limits_on:
            changes.update({key: getattr(_DEFAULT_CONFIG, key) for key in LIMIT_KEYS})
        return self.model_copy(update=changes) if changes else self

    @field_validator("system_prompt", "user_prompt")
    @classmethod
    def _no_nul(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("a prompt must not contain NUL characters")
        return value

    @field_validator("answer_format")
    @classmethod
    def _answer_format(cls, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        try:
            return field_schema.normalise(value, None, field_schema.RESERVED_NAMES["agent_data"])
        except ValueError as error:
            raise ValueError(str(error)) from None

    @field_validator(
        "provider_id",
        "model",
        "fallback_provider_id",
        "fallback_model",
        "ext_provider",
        "ext_secret",
        "ext_gateway",
        "repo",
        "base",
        "branch",
        "target",
        "git_secret",
    )
    @classmethod
    def _blank_is_none(cls, value: str | None) -> str | None:
        return (value or "").strip() or None

    @model_validator(mode="after")
    def _runtime_fields(self) -> AgentConfig:
        """The settings fit the runtime: what does not apply is unset, the provider is one of the runtime's, the model fits the CLI."""
        if problems := runtimes.runtime_problems(self.model_dump()):
            raise ValueError("\n".join(problems))
        return self

    @model_validator(mode="after")
    def _fallback_differs(self) -> AgentConfig:
        """A fallback that names the main model itself is no fallback (ADR-173); what needs the providers is checked when publishing."""
        if (
            self.fallback_model
            and self.fallback_model == self.model
            and self.fallback_provider_id in (None, self.provider_id)
        ):
            raise ValueError(
                "The fallback model is the main model: choose another model or another provider"
            )
        return self

    @model_validator(mode="after")
    def _unique_inputs(self) -> AgentConfig:
        names = [i.name for i in self.inputs]
        for name in names:
            if names.count(name) > 1:
                raise ValueError(f"input '{name}' is declared twice")
        return self

    @classmethod
    def loads(cls, text: str | None) -> AgentConfig:
        """The configuration of a stored JSON text (an empty or broken one is the default)."""
        try:
            data = json.loads(text or "{}")
        except ValueError:
            data = {}
        data = data if isinstance(data, dict) else {}
        if "limits_enabled" not in data:
            # stored before ADR-046: the four limits were always written, with the default when nobody chose
            # one; that value is the runtime default, so reading it as "not set" changes no run
            data = {k: v for k, v in data.items() if LEGACY_LIMIT_DEFAULTS.get(k, object()) != v}
        # what was stored is read as it is: a content length lowered later never makes a stored prompt unreadable (ADR-178 3.8)
        return cls.model_validate(data, context=limits.STORED)

    def dumps(self) -> str:
        return json.dumps(self.model_dump(mode="json"), ensure_ascii=False, sort_keys=True)


#: What drafts stored for the limits before they could be left unset (ADR-046).
#: (The values are the defaults of that time, kept as they were: a draft that stored them meant exactly these.)
LEGACY_LIMIT_DEFAULTS: dict[str, Any] = {
    "request_timeout_seconds": REQUEST_TIMEOUT_DEFAULT,
    "total_timeout_seconds": 600,
    "retries": RETRIES_DEFAULT,
    "max_iterations": 10,
}

#: The settings that "Model & Limits" switches (ADR-045).
LIMIT_KEYS = (
    "provider_id",
    "model",
    "fallback_provider_id",
    "fallback_model",
    "temperature",
    "max_tokens",
    "request_timeout_seconds",
    "total_timeout_seconds",
    "retries",
    "max_iterations",
    "token_budget",
    "tool_result_chars",
    "repeat_hint_after",
    "on_limit",
)
_DEFAULT_CONFIG = AgentConfig()


# ── agents ───────────────────────────────────────────────────────────


class AgentCreate(_Strict):
    name: str = Field(min_length=1, max_length=NAME_MAX)
    description: str = Field(default="", max_length=DESCRIPTION_MAX)
    active: bool = True
    draft: AgentConfig | None = None
    #: Tags of the agents page by name (ADR-176); one the page does not have is refused (422).
    tags: TagNames = Field(default_factory=list)


class AgentUpdate(_Strict):
    name: str | None = Field(default=None, min_length=1, max_length=NAME_MAX)
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX)
    active: bool | None = None
    #: The tags it carries from now on (all of them; ``[]`` takes every tag off); left out: unchanged.
    tags: TagNames | None = None


class VersionRead(BaseModel):
    """A published version. ``source_number``: the version it repeats (a rollback), else ``None``."""

    number: int
    published_at: UtcDateTime
    published_via: str
    source_number: int | None
    current: bool
    config: AgentConfig | None = None


class AgentRead(BaseModel):
    """An agent in a list: no prompts, only what a list shows."""

    id: str
    name: str
    description: str
    active: bool
    published_number: int | None
    #: Whether the draft differs from the published version (or nothing is published yet).
    draft_changed: bool
    #: How many agent nodes refer to it.
    node_count: int
    #: What a list says of the agent without loading it (ADR-069): the beginning of the user prompt, whether the system prompt is
    #: in effect, and the agent's own provider and model when its limits are in effect. They come from the published version, or
    #: from the draft while nothing is published (``shown_from``).
    user_prompt_start: str = ""
    system_prompt_enabled: bool = False
    #: ``internal``, ``claude_code`` or ``opencode`` (ADR-116, addendum 2).
    runtime: str = "internal"
    provider_id: str | None = None
    model: str | None = None
    shown_from: Literal["published", "draft"] = "draft"
    #: The tags of the agents page it carries, in their order (ADR-176).
    tags: list[str] = Field(default_factory=list)
    created_at: UtcDateTime
    updated_at: UtcDateTime


class AgentDetail(AgentRead):
    """An agent with its draft, the published configuration and its versions (newest first)."""

    draft: AgentConfig
    published: AgentConfig | None
    versions: list[VersionRead]
    #: Why the draft cannot be published as it is (empty: it can).
    problems: list[str] = Field(default_factory=list)


class AgentUse(BaseModel):
    """An agent node that refers to the agent, where it sits and what it sets for itself."""

    node_id: str
    node_name: str
    graph_id: str
    graph_name: str
    graph_slug: str
    overrides: list[str]
    #: ``action`` or ``pipeline`` (an agent node sits in an action; the field is there for what the graph editor may allow later).
    graph_kind: str = "action"
    #: The node is in the draft of its graph (what the editor shows). ``False``: only the published version of the graph still has it.
    in_draft: bool = True
    #: The published version of the graph has this node (with this agent). ``False`` for a node of the draft that was not published yet.
    published: bool = False
    #: The number of the graph's published version that holds the node (``None`` while it is not published).
    published_number: int | None = None


class PublishResult(BaseModel):
    """The agent after publishing: ``changed`` lists the fields that differ from the version before,
    ``overriding`` the nodes that set one of those fields themselves (they keep their own value)."""

    agent: AgentDetail
    version: VersionRead
    changed: list[str]
    overriding: list[AgentUse]


class PreviewRequest(_Strict):
    """What to preview: the draft (default), the published version or a numbered one, with example
    values for the inputs. With ``node_id`` the node's overrides and input mapping are applied."""

    source: Literal["draft", "published"] = "draft"
    version: int | None = Field(default=None, ge=1)
    values: dict[str, str] = Field(default_factory=dict)
    #: Example values of card fields (name -> text) for the ``${card.NAME}`` of the prompts; without them they stay as written.
    card: dict[str, str] = Field(default_factory=dict)
    node_id: str | None = None


class InputState(BaseModel):
    """How one input got its value. ``state``: ``mapped`` (from the node's mapping), ``sample`` (an
    example value of a preview), ``default``, ``unset`` (optional, no value: empty text), ``pending``
    (a preview cannot know it: the mapping reads the run), ``artifact`` (an input of the artifact, fixed by the agent),
    ``stale`` (a mapping line of the node for an input that now comes from the artifact: ignored) or ``error``."""

    name: str
    type: str
    required: bool
    state: str
    source: str | None = None
    value: str | None = None
    error: str | None = None
    #: ``value`` or ``artifact`` (ADR-064), and for an artifact input which part of the artifact.
    origin: str = "value"
    part: str | None = None


class SettingState(BaseModel):
    """One setting as it takes effect: its value and whether the node overrides the agent's."""

    key: str
    value: Any
    inherited: Any
    overridden: bool


class PreviewRead(BaseModel):
    """The prompts as they would be sent (no request is made). ``system_prompt`` is ``None`` when the
    system prompt is switched off."""

    agent_id: str
    version: int | None
    system_prompt: str | None
    user_prompt: str
    inputs: list[InputState]
    settings: list[SettingState]
    provider: str | None
    model: str | None
    problems: list[str]


class RuntimeProviderRead(BaseModel):
    """A provider of an external runtime: its key, the variable its key goes into, whether a run needs no key or a gateway, the model suggestions."""

    key: str
    key_variable: str | None
    keyless: bool
    #: The provider only works through the operator's own gateway: ``ext_gateway`` is needed (ADR-116, update of 2026-12-13).
    needs_gateway: bool
    models: list[str]


class RuntimeKindRead(BaseModel):
    """One runtime of an agent; ``cli`` is the name of the CLI in the tools volume (``None``: the internal runtime)."""

    key: str
    label: str
    cli: str | None
    #: The interface the runtime speaks (``agents/interfaces.py``) and whether it may use a provider that is maintained in the application (ADR-184): the editor's Model source.
    interface: str
    maintained: bool
    providers: list[RuntimeProviderRead]


class RuntimeCatalog(BaseModel):
    """The fixed list of runtimes with their providers (the one registry in ``agents/runtimes.py``)."""

    runtimes: list[RuntimeKindRead]


# ── providers ────────────────────────────────────────────────────────


class ModelRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    model_id: str
    label: str
    source: str
    enabled: bool
    available: bool


class ModelCreate(_Strict):
    model_id: str = Field(min_length=1, max_length=MODEL_ID_MAX)
    label: str = Field(default="", max_length=MODEL_ID_MAX)
    enabled: bool = True

    @field_validator("model_id")
    @classmethod
    def _plain(cls, value: str) -> str:
        value = value.strip()
        if not value or any(ord(c) < 33 or ord(c) == 127 for c in value):
            raise ValueError("a model id has no spaces or control characters")
        return value


class ModelUpdate(_Strict):
    label: str | None = Field(default=None, max_length=MODEL_ID_MAX)
    enabled: bool | None = None


class InterfaceEntry(_Strict):
    """One interface a provider states besides the one its own address implies (ADR-184): ``base_url`` is the address of that
    interface (``anthropic_messages``: without ``/v1``, the path ``/v1/messages`` is added), ``key_header`` how the key goes to it:
    ``bearer`` (``Authorization: Bearer``, the default) or ``x-api-key``."""

    base_url: str = Field(max_length=500)
    key_header: KeyHeader = "bearer"

    @field_validator("base_url")
    @classmethod
    def _trimmed(cls, value: str) -> str:
        return value.strip()


class ProviderWrite(_Strict):
    """A provider as it is created. ``kind`` ``openrouter`` and ``opencode_zen`` (OpenCode's own service, for OpenCode only) have a fixed address
    (``base_url`` must be absent); ``openai_compatible`` needs ``base_url``. ``models`` are models defined by hand (only for
    ``openai_compatible``); the first one is used for the test when the endpoint has no ``/models``.
    ``interfaces`` are the interfaces besides the one the address implies (``anthropic_messages``, not for a kind with a fixed address); each is proved by the test."""

    kind: Literal["openrouter", "openai_compatible", "opencode_zen"]
    name: str = Field(min_length=1, max_length=60)
    base_url: str | None = Field(default=None, max_length=500)
    secret_name: str | None = Field(default=None, max_length=64)
    allow_http: bool = False
    default_model: str | None = Field(default=None, max_length=MODEL_ID_MAX)
    is_default: bool = False
    models: list[ModelCreate] = Field(default_factory=list, max_length=50)
    interfaces: dict[str, InterfaceEntry] = Field(default_factory=dict, max_length=8)

    @field_validator("base_url", "secret_name", "default_model")
    @classmethod
    def _blank_is_none(cls, value: str | None) -> str | None:
        return (value or "").strip() or None


class ProviderUpdate(_Strict):
    """Changes of a provider; a change of ``base_url``, ``secret_name``, ``allow_http`` or ``interfaces`` is tested
    like a new provider before it is saved. ``interfaces`` replaces all of them (``{}`` takes them away)."""

    name: str | None = Field(default=None, min_length=1, max_length=60)
    base_url: str | None = Field(default=None, max_length=500)
    secret_name: str | None = Field(default=None, max_length=64)
    allow_http: bool | None = None
    default_model: str | None = Field(default=None, max_length=MODEL_ID_MAX)
    is_default: bool | None = None
    interfaces: dict[str, InterfaceEntry] | None = Field(default=None, max_length=8)


class CheckStep(BaseModel):
    """One step of a connection test."""

    name: str
    ok: bool
    message: str


class CheckResult(BaseModel):
    """The result of a connection test. ``ok``: the endpoint is reachable under the safety rules and
    answers like an OpenAI-compatible API. ``models`` is what its ``/models`` lists (empty when it has
    none); ``warnings`` are things to know that do not fail the test (an ``http`` address)."""

    ok: bool
    steps: list[CheckStep]
    warnings: list[str] = Field(default_factory=list)
    models: list[str] = Field(default_factory=list)
    #: Whether the endpoint has a usable ``/models`` (false: models are defined by hand).
    lists_models: bool = False
    #: The interfaces the test found served that the owner did not state, as they are stored (``{name: {"base_url", "key_header"}}``).
    detected_interfaces: dict[str, dict[str, str]] = Field(default_factory=dict)


class ProviderRead(BaseModel):
    """A provider with its models. The API key is never part of it, only the name of its secret and
    whether a secret of that name exists. ``interfaces`` are the ones the owner stated besides the one the address implies
    (``openai_chat`` is ``base_url`` itself and is not listed); ``{}`` when there are none."""

    id: str
    kind: str
    name: str
    base_url: str
    secret_name: str | None
    secret_exists: bool
    allow_http: bool
    default_model: str | None
    is_default: bool
    interfaces: dict[str, InterfaceEntry] = Field(default_factory=dict)
    checked_at: UtcDateTime | None
    check_ok: bool | None
    check_message: str | None
    models: list[ModelRead]
    warnings: list[str] = Field(default_factory=list)
    created_at: UtcDateTime
    updated_at: UtcDateTime


class ProviderSummary(BaseModel):
    """A provider as a row, without its model tables (``GET /api/providers?view=summary``): every field of
    :class:`ProviderRead` but ``models``, which one provider's own read (``GET /api/providers/{ref}``) brings. ``model_count`` is
    how many models it has, ``enabled_model_count`` how many of them are switched on. Never an API key either."""

    id: str
    kind: str
    name: str
    base_url: str
    secret_name: str | None
    secret_exists: bool
    allow_http: bool
    default_model: str | None
    is_default: bool
    interfaces: dict[str, InterfaceEntry] = Field(default_factory=dict)
    checked_at: UtcDateTime | None
    check_ok: bool | None
    check_message: str | None
    model_count: int
    enabled_model_count: int
    warnings: list[str] = Field(default_factory=list)
    created_at: UtcDateTime
    updated_at: UtcDateTime
