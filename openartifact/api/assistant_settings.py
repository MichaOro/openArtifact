"""``/api/settings/assistant``: the definition of the one assistant of the instance (ADR-124).

Only the browser's router (``/api``) mounts it, not ``/api/v1``: the assistant is not something a token configures or reaches. The
system prompt is not in the answer and not in the request; a field that is not declared here is refused (422).
"""

from __future__ import annotations

from collections.abc import Sequence

from fastapi import APIRouter, Depends, HTTPException, Request

from openartifact.api.contract import GATED, errors
from openartifact.api.deps import SessionDep
from openartifact.assistant import config as setting
from openartifact.assistant.config import AssistantConfig, AssistantError, AssistantWrite
from openartifact.security import require_operator

DESCRIPTION = (
    "The one assistant of the instance (ADR-124). ``provider_id`` and ``model`` (empty: the default provider and its default model; "
    "the model must be enabled for the provider, else ``422``), ``enabled_tools`` (names from ``available_tools``), ``allow_writes`` "
    "(default off: the tools that change something are held back), and the limits of a session: ``max_iterations`` (1 to 500, default "
    "100), ``token_budget`` (1000 to 10000000, default ``null`` = none), ``total_timeout_seconds`` (1 to 1800, default 900) and "
    "``max_parallel_sessions`` (1 to 1, default 1). The assistant always uses the internal runtime, and its system prompt is fixed in "
    "the code: neither is a setting. A session keeps the definition it started with."
)


class AssistantRead(AssistantConfig):
    """The setting and the tool names it may use."""

    available_tools: list[str]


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
