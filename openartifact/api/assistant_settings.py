"""``/api/settings/assistant``: the definition of the one assistant of the instance (ADR-125).

Only the browser's router (``/api``) mounts it, not ``/api/v1``: the assistant is not something a token configures or reaches. The
system prompt is not in the answer and not in the request; a field that is not declared here is refused (422).
"""

from __future__ import annotations

import inspect
from collections.abc import Sequence
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from openartifact.agents.freeze import load_providers
from openartifact.agents.resolve import pick_provider
from openartifact.agents.tool_slot import foreign_spec
from openartifact.api.board_tools import BoardTools
from openartifact.api.contract import GATED, errors
from openartifact.api.deps import ProvidersDep, SessionDep
from openartifact.assistant import config as setting
from openartifact.assistant import registry
from openartifact.assistant.config import (
    BOUNDS,
    AssistantConfig,
    AssistantError,
    AssistantWrite,
)
from openartifact.engine import limits
from openartifact.security import require_operator

DESCRIPTION = (
    "The one assistant of the instance (ADR-125). ``provider_id`` and ``model`` (empty: the default provider and its default model; "
    "the model must be enabled for the provider, else ``422``), ``enabled_tools`` (names from ``available_tools``; it can only narrow what the assistant may use, never add a tool beyond that list, "
    "and a tool that is not named here does not exist for the model; default none), ``allow_writes`` "
    "(default off: the tools that change something are held back), ``github_credential`` (the name of an enabled credential of type ``github_pat``, "
    "or ``null``: the reading GitHub tools then use GitHub's public interface without a token; the token is used by those tools only and is never shown), and the limits of a session: ``max_iterations`` (1 to 500, default "
    "100), ``token_budget`` (1000 to 10000000, default ``null`` = none), ``total_timeout_seconds`` (1 to 1800, default 900) and "
    "``max_parallel_sessions`` (1 to 1, default 1). The assistant always uses the internal runtime, and its system prompt is fixed in "
    "the code: neither is a setting. A session keeps the definition it started with."
)


class AssistantRead(AssistantConfig):
    """The setting and the tool names it may use."""

    available_tools: list[str]


OPTIONS_DESCRIPTION = (
    "The lists the settings page chooses from (ADR-125), read from their sources: ``providers`` with their models (``active``: at least "
    "one model can be chosen; a model can be chosen when it is ``enabled`` and ``available``; ``default`` marks the default provider and "
    "the default model of a provider), ``tools`` (the names the setting accepts, ``kind`` ``read`` or ``write``, ``provider`` the one that offers it (``openartifact`` or ``github``), ``area`` the group of OpenArtifact's tools it sits in (``cards``, ``pipelines``, ``agents``, ``guards`` or ``handbook``; ``null`` for a provider without areas), one line from the "
    "tool's description), ``limits`` (default and bounds of each limit), ``message_max`` (the longest message the chat takes, in characters: the system's own limit for a card body and a comment, the content length stored now, which the window reads so that it never cuts a text) and ``current`` (what the saved setting resolves to now, with "
    "the reason when it cannot be used; a stored tool name that is no longer a tool is ignored and named there) and ``github_credentials`` "
    "(the names of the enabled GitHub access tokens that can be assigned to the assistant). Never a key: a provider shows at most the name of its secret."
)


class ModelOption(BaseModel):
    name: str
    label: str
    enabled: bool
    available: bool
    default: bool


class ProviderOption(BaseModel):
    id: str
    name: str
    kind: str
    active: bool
    default: bool
    secret_name: str | None
    models: list[ModelOption]


class ToolOption(BaseModel):
    name: str
    kind: Literal["read", "write"]
    provider: str
    area: str | None
    description: str


class LimitOption(BaseModel):
    default: int | None
    minimum: int
    maximum: int


class CurrentChoice(BaseModel):
    provider_id: str | None
    model: str | None
    problems: list[str]


class AssistantOptionsRead(BaseModel):
    providers: list[ProviderOption]
    github_credentials: list[str]
    tools: list[ToolOption]
    limits: dict[str, LimitOption]
    message_max: int
    current: CurrentChoice


def first_sentence(name: str) -> str:
    """The first sentence of a board tool's description, in one line; the name when there is none."""
    own = registry.registered(name)
    added = foreign_spec(name)
    if own:
        doc = own.description
    elif added:
        doc = added.description
    else:
        doc = inspect.getdoc(getattr(BoardTools, name, None)) or ""
    text = " ".join(doc.split())
    cut = text.find(". ")
    text = text[: cut + 1] if cut != -1 else text
    return text[:200].rstrip() or name


def build_assistant_router(prefix: str, tags: Sequence[str]) -> APIRouter:
    router = APIRouter(prefix=f"{prefix}/settings", tags=list(tags), responses=GATED)

    def shown(config: AssistantConfig) -> AssistantRead:
        return AssistantRead(**config.model_dump(), available_tools=list(setting.allowed_tools()))

    @router.get(
        "/assistant",
        response_model=AssistantRead,
        name="get_assistant",
        summary="Get the assistant's definition",
        description=DESCRIPTION,
    )
    async def get_assistant(session: SessionDep) -> AssistantRead:
        return shown(await setting.load(session))

    @router.get(
        "/assistant/options",
        response_model=AssistantOptionsRead,
        name="get_assistant_options",
        summary="List what the assistant's definition can choose from",
        description=OPTIONS_DESCRIPTION,
    )
    async def get_assistant_options(
        session: SessionDep, providers: ProvidersDep
    ) -> AssistantOptionsRead:
        config = await setting.load(session)
        provider, model, problems = pick_provider(
            {"provider_id": config.provider_id, "model": config.model},
            None,
            await load_providers(session),
        )
        return AssistantOptionsRead(
            github_credentials=await setting.github_credentials(session),
            providers=[
                ProviderOption(
                    id=p.id,
                    name=p.name,
                    kind=p.kind,
                    active=any(m.enabled and m.available for m in p.models),
                    default=p.is_default,
                    secret_name=p.secret_name,
                    models=[
                        ModelOption(
                            name=m.model_id,
                            label=m.label,
                            enabled=m.enabled,
                            available=m.available,
                            default=m.model_id == p.default_model,
                        )
                        for m in p.models
                    ],
                )
                for p in await providers.list_all()
            ],
            tools=[
                ToolOption(
                    name=name,
                    kind="write" if name in setting.write_tools() else "read",
                    provider=registry.provider_of(name),
                    area=registry.area_of(name),
                    description=first_sentence(name),
                )
                for name in setting.allowed_tools()
            ],
            limits={
                name: LimitOption(
                    default=getattr(AssistantConfig(), name) if name != "token_budget" else None,
                    minimum=low,
                    maximum=high,
                )
                for name, (low, high, _) in BOUNDS.items()
            },
            message_max=limits.content_chars(),
            current=CurrentChoice(
                provider_id=provider.id if provider else None,
                model=model,
                problems=[
                    *problems,
                    *(
                        f"Tools: '{name}' is no longer a tool of the assistant and is ignored"
                        for name in await setting.unknown_tools(session)
                    ),
                ],
            ),
        )

    @router.put(
        "/assistant",
        response_model=AssistantRead,
        name="put_assistant",
        summary="Change the assistant's definition",
        description=DESCRIPTION
        + " A field that is left out keeps its value; ``null`` clears provider, model and token budget. Publishes ``settings.changed``.",
        responses=errors(422, write=True, body=True),
        dependencies=[Depends(require_operator)],
    )
    async def put_assistant(
        payload: AssistantWrite, request: Request, session: SessionDep
    ) -> AssistantRead:
        try:
            config = await setting.save(session, payload)
        except AssistantError as error:
            raise HTTPException(422, str(error)) from None
        await session.commit()
        result = shown(config)
        request.app.state.event_bus.publish(
            "settings.changed", {"assistant": result.model_dump(mode="json")}
        )
        return result

    return router
