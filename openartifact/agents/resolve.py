"""From a published agent and a node's overrides to the configuration a run uses (pure functions).

One rule, used by the snapshot of an execution, the preview and the editor's display:

- A node's setting that is not set (``None``) is inherited from the agent; one that is set overrides
  that field only (:func:`overrides_of`).
- The provider is the node's, else the agent's, else the default provider.
- The model is the node's; else the agent's if the provider in effect is the one the agent's model was
  chosen for; else the provider's default model. It must be enabled for the provider.

- The fallback (ADR-173) is the node's, else the agent's: its provider is the one named, else the main model's provider; its model
  follows the same rule as the main model. A node clears the fallback of its agent by setting either of the two to the empty text.
  ``candidates`` lists the models in the order they are tried: the main model, then the fallback when there is one (at most two).

Beyond that nothing is guessed: what cannot be resolved is a problem the node fails with.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from openartifact.agents import interfaces as ifaces
from openartifact.agents import runtimes
from openartifact.agents.schemas import OVERRIDABLE, SettingState
from openartifact.models import ProviderKind


@dataclass(frozen=True)
class ProviderInfo:
    """A provider as far as resolving needs it; ``models`` are the ids that may be used. ``interfaces`` are the interfaces it
    offers, ``{name: {"base_url", "key_header"}}`` (``agents/interfaces.py``, ADR-184): its own address as ``openai_chat`` and the
    ones the owner stated; a provider of before the column has the first only."""

    id: str
    kind: str
    name: str
    base_url: str
    secret_name: str | None
    allow_http: bool
    default_model: str | None
    is_default: bool
    models: frozenset[str]
    interfaces: dict[str, dict[str, str]] = field(default_factory=dict, hash=False)

    def frozen(self) -> dict[str, Any]:
        """What a snapshot keeps of the provider (never a key, only the name of its secret)."""
        return {
            "id": self.id,
            "kind": self.kind,
            "name": self.name,
            "base_url": self.base_url,
            "secret_name": self.secret_name,
            "allow_http": self.allow_http,
            "interfaces": interfaces_of(self),
        }


#: The one runtime that may use a provider of a kind, for the kinds that are for one runtime only (ADR-184, 5.5, by the owner's decision): OpenCode's own service is
#: for OpenCode and for nothing else, so an internal agent, the assistant and Claude Code are refused it (:func:`kind_problem`).
ONLY_FOR = {ProviderKind.OPENCODE_ZEN.value: runtimes.OPENCODE}


def kind_problem(provider: ProviderInfo, runtime: str, role: str = "provider") -> str | None:
    """Why ``provider`` may not be used by ``runtime``, in a sentence (``None``: it may): its kind is for another runtime only. ``role`` names what the provider is
    for in the sentence (``provider``, ``fallback provider``)."""
    only = ONLY_FOR.get(provider.kind)
    if only is None or only == runtime:
        return None
    return (
        f'The {role} "{provider.name}" is of the kind {ProviderKind(provider.kind).label}, '
        f"which only {runtimes.LABELS[only]} can use: choose another provider"
    )


def interfaces_of(provider: ProviderInfo) -> dict[str, dict[str, str]]:
    """The interfaces the provider offers as a copy: what was loaded, and always its own address as ``openai_chat`` (a provider
    built without the stated ones offers just that)."""
    return ifaces.effective(
        provider.base_url, {n: e for n, e in provider.interfaces.items() if n != ifaces.OPENAI_CHAT}
    )


def overrides_of(node_config: Mapping[str, Any] | None) -> dict[str, Any]:
    """The fields a node sets for itself."""
    config = node_config or {}
    return {key: config[key] for key in OVERRIDABLE if config.get(key) is not None}


def _implied(own: Mapping[str, Any]) -> dict[str, Any]:
    """A node that sets a system prompt of its own uses it: switching the system prompt on is part of that override
    (unless the node says otherwise itself), so the node has no switch to touch."""
    if "system_prompt_enabled" not in own and str(own.get("system_prompt") or "").strip():
        return {"system_prompt_enabled": True}
    return {}


def merged(
    agent_config: Mapping[str, Any], node_config: Mapping[str, Any] | None
) -> dict[str, Any]:
    """The agent's overridable fields with the node's overrides on top."""
    return {
        **{key: agent_config.get(key) for key in OVERRIDABLE},
        **(own := overrides_of(node_config)),
        **_implied(own),
    }


def setting_states(
    agent_config: Mapping[str, Any], node_config: Mapping[str, Any] | None
) -> list[SettingState]:
    own = overrides_of(node_config)
    shown = {**own, **_implied(own)}
    return [
        SettingState(
            key=key,
            value=shown.get(key, agent_config.get(key)),
            inherited=agent_config.get(key),
            overridden=key in own,
        )
        for key in OVERRIDABLE
    ]


def _default(providers: Mapping[str, ProviderInfo]) -> ProviderInfo | None:
    return next((p for p in providers.values() if p.is_default), None)


def pick_provider(
    agent_config: Mapping[str, Any],
    node_config: Mapping[str, Any] | None,
    providers: Mapping[str, ProviderInfo],
    *,
    use_default: bool = True,
    runtime: str = runtimes.INTERNAL,
) -> tuple[ProviderInfo | None, str | None, list[str]]:
    """The provider and model in effect and what is wrong with them (see the module docstring). ``use_default=False``: a run that has to choose its
    provider (an external agent, ADR-184, 5.2) never takes the default provider. ``runtime`` is the one that will use it (the internal one, the assistant
    included, unless an external agent says otherwise): a provider of a kind that is for another runtime only is refused (:func:`kind_problem`)."""
    own = overrides_of(node_config)
    wanted = own.get("provider_id") or agent_config.get("provider_id")
    default = _default(providers) if use_default else None
    provider = providers.get(wanted) if wanted else default
    if provider is None:
        return (
            None,
            None,
            [
                "The provider of the agent no longer exists"
                if wanted
                else "No provider is set and there is no default provider"
            ],
        )
    if refused := kind_problem(provider, runtime):
        return provider, None, [refused]
    model = own.get("model")
    if not model:
        chosen_for = agent_config.get("provider_id") or (default.id if default else None)
        if chosen_for == provider.id:
            model = agent_config.get("model")
        model = model or provider.default_model
    if not model:
        return (
            provider,
            None,
            [f'No model is set and provider "{provider.name}" has no default model'],
        )
    if model not in provider.models:
        return (
            provider,
            model,
            [f'Model "{model}" is not enabled for provider "{provider.name}"'],
        )
    return provider, model, []


def pick_maintained(
    agent_config: Mapping[str, Any],
    node_config: Mapping[str, Any] | None,
    providers: Mapping[str, ProviderInfo],
    runtime: str,
) -> tuple[ProviderInfo | None, str | None, list[str]]:
    """The provider that is maintained in the application and the model an external agent of ``runtime`` uses, and what is wrong with them (ADR-184, 5.2):
    the provider is the node's, else the agent's and never the default one, the model must be enabled for it (the rule of the internal agents), and the
    provider must offer the interface the runtime speaks."""
    provider, model, problems = pick_provider(
        agent_config, node_config, providers, use_default=False, runtime=runtime
    )
    # a provider of a kind that is for another runtime says so, and that is the reason a person reads: it offers the interface this runtime speaks or not,
    # the interface rule (the kind of OpenCode Zen declares one interface only) refuses the runtimes that speak another one by itself
    if provider is not None and kind_problem(provider, runtime) is None:
        found = runtimes.interface_problem(runtime, provider.name, interfaces_of(provider))
        if found:
            problems = [found, *problems]
    return provider, model, problems


def pick_fallback(
    agent_config: Mapping[str, Any],
    node_config: Mapping[str, Any] | None,
    providers: Mapping[str, ProviderInfo],
    main: tuple[ProviderInfo | None, str | None],
) -> tuple[ProviderInfo | None, str | None, list[str]]:
    """The fallback provider and model in effect and what is wrong with them (``None``, ``None``, nothing: there is no fallback).
    ``main`` is the provider and model in effect (:func:`pick_provider`): a fallback needs a main model it can follow."""
    own = overrides_of(node_config)
    if "" in (own.get("fallback_provider_id"), own.get("fallback_model")):
        return None, None, []  # the node switches the fallback of its agent off
    wanted = own.get("fallback_provider_id") or agent_config.get("fallback_provider_id")
    model = own.get("fallback_model")
    if not (wanted or model or agent_config.get("fallback_model")):
        return None, None, []
    main_provider, main_model = main
    if main_provider is None or main_model is None:
        return None, None, ["A fallback is set but there is no usable main model to fall back from"]
    provider = providers.get(wanted) if wanted else main_provider
    if provider is None:
        return None, None, ["The provider of the fallback no longer exists"]
    if refused := kind_problem(provider, runtimes.INTERNAL, "fallback provider"):
        return None, None, [refused]
    if not model:
        chosen_for = agent_config.get("fallback_provider_id") or agent_config.get("provider_id")
        if chosen_for == provider.id or (chosen_for is None and provider.is_default):
            model = agent_config.get("fallback_model")
        model = model or provider.default_model
    if not model:
        return (
            None,
            None,
            [f'No fallback model is set and provider "{provider.name}" has no default model'],
        )
    if model not in provider.models:
        return (
            None,
            None,
            [f'Fallback model "{model}" is not enabled for provider "{provider.name}"'],
        )
    if (provider.id, model) == (main_provider.id, main_model):
        return (
            None,
            None,
            ["The fallback is the main model: choose another model or another provider"],
        )
    return provider, model, []


def candidates_of(
    main: tuple[ProviderInfo | None, str | None], fallback: tuple[ProviderInfo | None, str | None]
) -> list[dict[str, str]]:
    """The models a node run may use, in the order they are tried: the main model, then the fallback (an entry without a provider or model is left out)."""
    return [
        {"provider_id": provider.id, "model": model}
        for provider, model in (main, fallback)
        if provider is not None and model is not None
    ]


def freeze(
    agent: Mapping[str, Any] | None,
    node_config: Mapping[str, Any] | None,
    providers: Mapping[str, ProviderInfo],
) -> dict[str, Any]:
    """What the snapshot of an execution keeps for one agent node.

    ``agent`` is ``{"id", "name", "active", "version", "config"}`` of the published version, or
    ``None`` when the node's agent does not exist. ``error`` says why the node cannot run (``None``: it
    can); the start of the execution is never refused because of it.
    """
    wanted = (node_config or {}).get("agent_id")
    if agent is None:
        reason = "No agent is chosen" if not wanted else "The agent of this node no longer exists"
        return {"agent_id": wanted or None, "error": reason}
    frozen: dict[str, Any] = {
        "agent_id": agent["id"],
        "name": agent["name"],
        "active": bool(agent["active"]),
        "version": agent.get("version"),
        "error": None,
    }
    if agent.get("config") is None:
        frozen["error"] = f'Agent "{agent["name"]}" has no published version'
        return frozen
    config = agent["config"]
    own = overrides_of(node_config)
    settings = merged(config, node_config)
    runtime = runtimes.runtime_of(settings)
    if runtimes.is_external(runtime):
        # a coding-agent CLI in a job of the runner (ADR-116): an own connection has no provider of OpenArtifact, the runtime's own settings are checked;
        # a provider that is maintained in the application (ADR-184, 5.2) is frozen with its interfaces and the one this runtime speaks
        settings["runtime"] = runtime
        problems = runtimes.runtime_problems(settings, complete=True)
        chosen: ProviderInfo | None = None
        model = settings.get("model")
        if settings.get("provider_id") and runtime in runtimes.MAINTAINED_RUNTIMES:
            chosen, picked, found = pick_maintained(config, node_config, providers, runtime)
            problems += found
            model = picked or model
            settings["provider_id"] = chosen.id if chosen else settings["provider_id"]
            settings["model"] = model
        frozen.update(
            config=config,
            overrides=own,
            settings=settings,
            inputs=config.get("inputs") or [],
            provider=chosen.frozen() if chosen else None,
            interface=runtimes.INTERFACE_OF[runtime] if chosen else None,
            model=model,
            runtime=runtime,
        )
        if not frozen["active"]:
            frozen["error"] = f'Agent "{agent["name"]}" is inactive'
        elif problems:
            frozen["error"] = "; ".join(problems)
        return frozen
    provider, model, problems = pick_provider(config, node_config, providers)
    fallback, fallback_model, fallback_problems = pick_fallback(
        config, node_config, providers, (provider, model)
    )
    problems += fallback_problems
    # an internal runtime (the agent's, or the node's) with a setting of an external one is refused, never ignored
    problems = runtimes.runtime_problems(settings) + problems
    settings["provider_id"] = provider.id if provider else settings.get("provider_id")
    settings["model"] = model
    # a node with a problem does not run: it has no candidates
    settings["candidates"] = (
        [] if problems else candidates_of((provider, model), (fallback, fallback_model))
    )
    frozen.update(
        config=config,
        overrides=own,
        settings=settings,
        inputs=config.get("inputs") or [],
        provider=provider.frozen() if provider else None,
        model=model,
        fallback_provider=fallback.frozen() if fallback else None,
        runtime=runtimes.INTERNAL,
    )
    if not frozen["active"]:
        frozen["error"] = f'Agent "{agent["name"]}" is inactive'
    elif problems:
        frozen["error"] = "; ".join(problems)
    return frozen
