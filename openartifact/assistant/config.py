"""The setting ``assistant.config`` (ADR-125): the one assistant of the instance, kept as JSON in ``app_settings``.

What it holds is only what the user may choose: provider, model, the tools that are on, *Allow writes* and the limits of a
session. The system prompt is not here and cannot be put here (``extra`` is forbidden); the runtime is always the internal one.
A key without a row has the defaults. The limits have the bounds of an agent (``agents/schemas.py``), so the two never differ.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.agents.board_tool_names import (
    ASSISTANT_EXCLUDED_TOOLS,
    BOARD_TOOLS,
    RUN_ONLY_TOOLS,
    WRITE_TOOLS,
)
from openartifact.agents.freeze import load_providers
from openartifact.agents.resolve import pick_provider
from openartifact.agents.schemas import (
    ITERATIONS_DEFAULT,
    ITERATIONS_MAX,
    ITERATIONS_MIN,
    MODEL_ID_MAX,
    TOKEN_BUDGET_MAX,
    TOKEN_BUDGET_MIN,
    TOTAL_TIMEOUT_DEFAULT,
    TOTAL_TIMEOUT_MAX,
    TOTAL_TIMEOUT_MIN,
)
from openartifact.agents.tool_slot import foreign
from openartifact.assistant import registry
from openartifact.models.credentials import Credential
from openartifact.models.settings import AppSetting

KEY = "assistant.config"
#: Sessions at the same time: one for now (bounds 1 to 1). The field exists so that a later card can widen the bound without
#: a change of the stored shape.
PARALLEL_MIN, PARALLEL_MAX, PARALLEL_DEFAULT = 1, 1, 1

#: Every limit with its bounds and its name in an error.
BOUNDS: dict[str, tuple[int, int, str]] = {
    "max_iterations": (ITERATIONS_MIN, ITERATIONS_MAX, "Requests per session"),
    "token_budget": (TOKEN_BUDGET_MIN, TOKEN_BUDGET_MAX, "Token budget"),
    "total_timeout_seconds": (TOTAL_TIMEOUT_MIN, TOTAL_TIMEOUT_MAX, "Time limit (seconds)"),
    "max_parallel_sessions": (PARALLEL_MIN, PARALLEL_MAX, "Parallel sessions"),
}


class AssistantError(ValueError):
    """The assistant cannot be set or frozen as it is; the message says why in plain words."""


def allowed_tools() -> tuple[str, ...]:
    """The names an assistant may be given: the board tools, without those only an agent inside a run has (ADR-111) and those that start or stop
    work (card #261), and the tools
    of the assistant itself that ``assistant/registry.py`` lists (card #259), and the tools other distributions add to the slot
    ``openartifact.agent-tools`` for the assistant (after the others, in the order of the slot).

    This is the allow-list: a name that is not here is refused by the setting, and a tool the assistant lacks is not there for the
    model, whatever the prompt says. A later card adds its tools to the registry, not here."""
    board = tuple(
        name
        for name in BOARD_TOOLS
        if name not in RUN_ONLY_TOOLS and name not in ASSISTANT_EXCLUDED_TOOLS
    )
    return board + registry.read_names() + registry.write_names() + registry.foreign_names()


def write_tools() -> tuple[str, ...]:
    """The names on the allow-list that change something: the write tools of the board and of the registry (*Allow writes*)."""
    return (
        WRITE_TOOLS
        + registry.write_names()
        + tuple(s.name for s in foreign("assistant") if s.writes)
    )


class AssistantConfig(BaseModel):
    """The setting as stored and as read. ``None`` for provider and model: the default provider and its default model."""

    model_config = ConfigDict(extra="forbid", strict=True)

    provider_id: str | None = Field(default=None, max_length=36)
    model: str | None = Field(default=None, max_length=MODEL_ID_MAX)
    enabled_tools: list[str] = Field(default_factory=list)
    allow_writes: bool = False
    #: The name of the GitHub credential (type ``github_pat``) the user assigned to the assistant (card #290): its token is used by the reading
    #: GitHub tools only. ``None``: no token, the tools use GitHub's public interface. The name only; the value is never part of the setting.
    github_credential: str | None = Field(default=None, max_length=64)
    max_iterations: int = ITERATIONS_DEFAULT
    #: ``None``: no budget (as for an agent).
    token_budget: int | None = None
    total_timeout_seconds: int = TOTAL_TIMEOUT_DEFAULT
    max_parallel_sessions: int = PARALLEL_DEFAULT

    @field_validator("provider_id", "model", "github_credential")
    @classmethod
    def _text(cls, value: str | None) -> str | None:
        value = (value or "").strip()
        return value or None

    @field_validator("enabled_tools")
    @classmethod
    def _tools(cls, value: list[str]) -> list[str]:
        known = allowed_tools()
        unknown = [name for name in value if name not in known]
        if unknown:
            raise ValueError(f"Tools: '{unknown[0]}' is not a tool of the assistant")
        return [name for name in known if name in set(value)]  # one each, in the order of the list

    @field_validator(
        "max_iterations", "token_budget", "total_timeout_seconds", "max_parallel_sessions"
    )
    @classmethod
    def _bounds(cls, value: int | None, info: Any) -> int | None:
        low, high, what = BOUNDS[info.field_name]
        if value is not None and not low <= value <= high:
            raise ValueError(f"{what}: use a number from {low} to {high}")
        return value


class AssistantWrite(BaseModel):
    """A change: a field that is left out keeps its value; ``null`` clears provider, model and the token budget."""

    model_config = ConfigDict(extra="forbid", strict=True)

    provider_id: str | None = None
    model: str | None = None
    enabled_tools: list[str] | None = None
    allow_writes: bool | None = None
    github_credential: str | None = None
    max_iterations: int | None = None
    token_budget: int | None = None
    total_timeout_seconds: int | None = None
    max_parallel_sessions: int | None = None


#: What a ``null`` means: these fields may be cleared, the others cannot be empty.
_CLEARABLE = {"provider_id", "model", "token_budget", "github_credential"}


def defaults() -> dict[str, Any]:
    return AssistantConfig().model_dump()


def _stored(row: AppSetting | None) -> dict[str, Any] | None:
    """The stored row as a dictionary; ``None`` when there is none or it is not a JSON object."""
    if row is None:
        return None
    try:
        data = json.loads(row.value)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _without_unknown_tools(data: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """The stored dictionary without the tool names that are no longer on the allow-list (a card removed the tool, or a hand edit),
    and those names. Only names are dropped: the list can only get shorter, so the tool set never grows by this (card 286)."""
    tools = data.get("enabled_tools")
    if not isinstance(tools, list):
        return data, []
    known = set(allowed_tools())
    gone = [n for n in tools if isinstance(n, str) and n not in known]
    if not gone:
        return data, []
    return {**data, "enabled_tools": [n for n in tools if n not in gone]}, gone


async def load(session: AsyncSession) -> AssistantConfig:
    """The setting in effect. A row that is no longer valid (edited by hand) gives the defaults: the assistant is never started
    from a half-read definition. A tool name that is no longer a tool of the assistant is the one exception: it is left out and the
    rest is kept (:func:`unknown_tools` reports it)."""
    data = _stored(await session.get(AppSetting, KEY))
    if data is None:
        return AssistantConfig()
    try:
        return AssistantConfig.model_validate(_without_unknown_tools(data)[0])
    except (ValueError, ValidationError):
        return AssistantConfig()


async def unknown_tools(session: AsyncSession) -> list[str]:
    """The names in the stored ``enabled_tools`` that are no longer tools of the assistant: ignored at runtime, shown as a problem."""
    data = _stored(await session.get(AppSetting, KEY))
    return _without_unknown_tools(data)[1] if data is not None else []


def first_error(error: ValidationError) -> str:
    """The first problem of a validation in words (the text of the rule, without the pydantic prefix)."""
    first = error.errors()[0]
    message = str(first["msg"]).removeprefix("Value error, ")
    return message if first["type"] == "value_error" else f"{first['loc'][0]}: {message}"


async def check_provider(session: AsyncSession, config: AssistantConfig) -> None:
    """Refuse a provider or model that does not exist or cannot be used; nothing set means the default provider, which may
    be missing: that is the error of the session, not of the setting."""
    if config.provider_id is None and config.model is None:
        return
    providers = await load_providers(session)
    _, _, problems = pick_provider(
        {"provider_id": config.provider_id, "model": config.model}, None, providers
    )
    if problems:
        raise AssistantError(f"Provider: {problems[0]}")


GITHUB_TYPE = "github_pat"


async def github_credentials(session: AsyncSession) -> list[str]:
    """The names of the credentials the assistant may be given for GitHub: enabled, of type ``github_pat``. Names only, never a value."""
    rows = await session.execute(
        select(Credential.name)
        .where(Credential.type == GITHUB_TYPE, Credential.enabled.is_(True))
        .order_by(Credential.name)
    )
    return [str(name) for name in rows.scalars()]


async def check_github_credential(session: AsyncSession, config: AssistantConfig) -> None:
    """Refuse an assigned credential that does not exist, is switched off or is not a GitHub access token."""
    name = config.github_credential
    if name is None:
        return
    found = await session.scalar(select(Credential).where(Credential.name == name))
    if found is None:
        raise AssistantError(f"GitHub token: there is no credential named '{name}'")
    if found.type != GITHUB_TYPE:
        raise AssistantError(f"GitHub token: '{name}' is not a GitHub access token")
    if not found.enabled:
        raise AssistantError(f"GitHub token: the credential '{name}' is switched off")


async def save(session: AsyncSession, change: AssistantWrite) -> AssistantConfig:
    """Apply the change to the setting and store it; the caller commits. Everything is checked before anything is written."""
    merged = (await load(session)).model_dump()
    for name in change.model_fields_set:
        value = getattr(change, name)
        if value is None and name not in _CLEARABLE:
            raise AssistantError(f"{name}: a value is needed (it cannot be cleared)")
        merged[name] = value
    try:
        config = AssistantConfig.model_validate(merged)
    except ValidationError as error:
        raise AssistantError(first_error(error)) from None
    await check_provider(session, config)
    await check_github_credential(session, config)
    stored = json.dumps(config.model_dump())
    row = await session.get(AppSetting, KEY)
    if row is None:
        session.add(AppSetting(key=KEY, value=stored))
    else:
        row.value = stored
    return config
