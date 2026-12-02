"""The definition one session of the assistant keeps (ADR-125).

:func:`freeze_assistant` reads the setting once, when a session starts, and returns a new dictionary shaped like the frozen agent
of a node (``agents/freeze.py``), which is what ``agents.runtime.run_node`` takes as ``node["agent"]``. Changing the setting or a
provider afterwards does not touch a definition that was frozen; only the name of the provider's secret is in it, never a key.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.agents import runtimes
from openartifact.agents.freeze import load_providers
from openartifact.agents.resolve import pick_provider
from openartifact.assistant import config as setting
from openartifact.assistant.config import AssistantError
from openartifact.assistant.prompt import SYSTEM_PROMPT

AGENT_ID = "assistant"
NAME = "Assistant"


async def freeze_assistant(session: AsyncSession) -> dict[str, Any]:
    """The assistant as one session keeps it. An unknown provider, a model that cannot be used or no provider at all is an
    :class:`AssistantError`: a session is not started with a definition that cannot run."""
    config = await setting.load(session)
    provider, model, problems = pick_provider(
        {"provider_id": config.provider_id, "model": config.model},
        None,
        await load_providers(session),
    )
    if problems or provider is None or model is None:
        raise AssistantError(f"Provider: {problems[0] if problems else 'none is set'}")
    # the tools that change something are held back while *Allow writes* is off (as for an agent node)
    tools = [
        name
        for name in setting.allowed_tools()
        if name in config.enabled_tools
        and (config.allow_writes or name not in setting.write_tools())
    ]
    limits = {
        "max_iterations": config.max_iterations,
        "token_budget": config.token_budget,
        "total_timeout_seconds": config.total_timeout_seconds,
        "max_parallel_sessions": config.max_parallel_sessions,
    }
    return {
        "agent_id": AGENT_ID,
        "name": NAME,
        "active": True,
        "version": None,
        "error": None,
        "config": {},
        "overrides": {},
        "settings": {
            "system_prompt_enabled": True,
            "system_prompt": SYSTEM_PROMPT,
            "user_prompt": "",
            "provider_id": provider.id,
            "model": model,
            "runtime": runtimes.INTERNAL,
            **limits,
        },
        "inputs": [],
        "provider": provider.frozen(),
        "model": model,
        "runtime": runtimes.INTERNAL,
        "tools": tools,
        "allow_writes": config.allow_writes,
        "github_credential": config.github_credential,
        "limits": limits,
    }
