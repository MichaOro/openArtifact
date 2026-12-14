"""The runtimes of an agent and what each one allows (ADR-116, addendum 2): one fixed list in code, never free input.

``internal`` is the agent as it always was: OpenArtifact asks a model of a provider and runs the tool loop itself. ``claude_code`` and
``opencode`` hand the prompt to an external coding-agent CLI that runs in a job of the runner (``agents/external/``). Which fields apply
depends on the runtime that finally applies (the agent's own, or the one a node overrides it with); a field that does not apply must be
unset, it is refused and never silently ignored (:func:`runtime_problems`).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from openartifact.agents import interfaces as ifaces
from openartifact.agents.external import claude_code, opencode, token_host
from openartifact.agents.external.adapter import (
    BRANCH_NAME_RULE,
    MISSING_CHOICE_RULE,
    MISSING_CHOICES,
    URL_PATTERN,
    is_branch_name,
)
from openartifact.credentials.refs import NAME_PATTERN

INTERNAL = "internal"
CLAUDE_CODE = "claude_code"
OPENCODE = "opencode"
RUNTIMES = (INTERNAL, CLAUDE_CODE, OPENCODE)
EXTERNAL_RUNTIMES = (CLAUDE_CODE, OPENCODE)

#: The fields only an external runtime has; with ``internal`` all of them are unset.
EXTERNAL_ONLY = (
    "ext_provider",
    "ext_secret",
    "ext_gateway",
    "repo",
    "base",
    "branch",
    "branch_missing",
    "target",
    "bring_in",
    "push",
    "git_secret",
    "max_turns",
    "bare",
    "timeout_seconds",
)
#: The fields only the internal runtime has (the tool loop, the request to a model and its limits); with an external runtime all of
#: them are unset. ``system_prompt``, the user prompt, the inputs, ``model`` and ``provider_id`` apply to both: with an external runtime
#: ``provider_id`` is a provider that is maintained in the application (ADR-184, 5.2), which excludes an own connection.
INTERNAL_ONLY = (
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
)
#: The settings of an own connection (ADR-184, 4.2): a provider of the CLI's own table, the NAME of a secret and an address. They exclude a
#: maintained provider (``provider_id``) and the other way round.
OWN_CONNECTION = ("ext_provider", "ext_secret", "ext_gateway")
#: The interface each runtime speaks (ADR-184, 5.1): a provider fits a runtime when it offers it. A later runtime adds a row here and an adapter.
INTERFACE_OF = {
    INTERNAL: ifaces.OPENAI_CHAT,
    OPENCODE: ifaces.OPENAI_CHAT,
    CLAUDE_CODE: ifaces.ANTHROPIC_MESSAGES,
}
#: The external runtimes that may use a provider maintained in the application (``provider_id``): each has an adapter that points its CLI at the relay and
#: speaks the interface of :data:`INTERFACE_OF` (ADR-184, 5.4).
MAINTAINED_RUNTIMES = (CLAUDE_CODE, OPENCODE)
#: What a run through the relay tells the adapter of its provider: OpenCode's custom provider for a server with the OpenAI interface, and for Claude Code the
#: provider whose key is a bearer token, which the token of a run is. The relay is the model server of both.
RELAY_PROVIDER = {OPENCODE: opencode.COMPATIBLE, CLAUDE_CODE: claude_code.RELAY_PROVIDER}
#: The defaults an unset external field has at a run.
DEFAULT_BASE = "main"
DEFAULT_MAX_TURNS = 20
DEFAULT_TIMEOUT_SECONDS = 900
MAX_TURNS_MIN, MAX_TURNS_MAX = 1, 200
TIMEOUT_MIN, TIMEOUT_MAX = 1, 3600

#: The name of the CLI in the tools volume, and what people call the runtime.
CLI_OF = {CLAUDE_CODE: claude_code.CLI, OPENCODE: opencode.CLI}
LABELS = {INTERNAL: "OpenArtifact", CLAUDE_CODE: "Claude Code", OPENCODE: "OpenCode"}

#: The providers of each external runtime, with the environment variable each reads its key from (the adapters' own tables).
PROVIDERS: dict[str, dict[str, str]] = {
    CLAUDE_CODE: dict(claude_code.KEY_OF_PROVIDER),
    OPENCODE: {**opencode.KEY_VARIABLES, opencode.COMPATIBLE: opencode.GATEWAY_KEY_VARIABLE},
}
#: The providers that only work through the operator's own gateway (``ext_gateway`` is needed): the two of ADR-116, update of 2026-12-13.
GATEWAY_PROVIDERS: dict[str, tuple[str, ...]] = {
    CLAUDE_CODE: claude_code.GATEWAY_PROVIDERS,
    OPENCODE: (opencode.COMPATIBLE,),
}
#: The provider OpenCode runs free models of, without a key.
KEYLESS_PROVIDER = "opencode"
#: The models offered as suggestions per runtime and provider (the field stays free text). Only what the repository itself names
#: (adapter messages, fixtures of real runs): dynamic lists (``opencode models``, the model list of the API) are a follow-up.
SUGGESTIONS: dict[str, dict[str, tuple[str, ...]]] = {
    CLAUDE_CODE: {
        "anthropic": ("sonnet", "opus", "haiku", "claude-sonnet-4-5"),
        "anthropic-bearer": (),  # the names are the gateway's own
    },
    OPENCODE: {
        "opencode": (opencode.DEFAULT_MODEL, "opencode/big-pickle"),
        "anthropic": ("anthropic/claude-sonnet-4-5",),
        "openrouter": (),
        "openai": (),
        "openai-compatible": (),  # the names are the gateway's own
    },
}
_NAME = re.compile(NAME_PATTERN)
_GIT_URL = claude_code.GIT_URL
_REFERENCE = "${"


def is_external(runtime: str | None) -> bool:
    return runtime in EXTERNAL_RUNTIMES


def runtime_of(values: Mapping[str, Any]) -> str:
    """The runtime in ``values`` (the agent's configuration, or the agent's merged with a node's overrides); not set is ``internal``."""
    return str(values.get("runtime") or INTERNAL)


def is_keyless(runtime: str, provider: str | None, model: str | None) -> bool:
    """Whether a run needs no model key: a free model of OpenCode's own provider (the default model is one)."""
    if runtime != OPENCODE or provider != KEYLESS_PROVIDER:
        return False
    return model is None or (model.startswith("opencode/") and model.endswith("-free"))


def needs_gateway(provider: str) -> str:
    """What is said of a provider that only works through the operator's own gateway when the address is not set (ADR-116, update of 2026-12-13)."""
    return f"The provider {provider} needs the address of the model server: set the Model server (gateway)"


def same_as_base(branch: str) -> str:
    """What is said of a branch named like the base branch: a run never pushes to it, so it cannot be the branch of a run."""
    return f"The branch {branch} is the base branch: a run never pushes to it, so choose another name for its branch"


def same_as_branch(target: str) -> str:
    """What is said of a target that is the run's own branch: a branch is neither compared with nor merged into itself."""
    return f"The target {target} is the branch of the run itself: choose another branch to compare with"


def target_needs_repository() -> str:
    return "A target needs a repository: set the repository, or remove the target"


#: A merge that is not pushed is lost with the working copy of the run, so the two settings contradict each other (said at save, not only at publish).
BRING_IN_NEEDS_PUSH = "Bring in the target first needs Push branch on, else the merge is lost: switch pushing on, or switch it off"


def bring_in_resolved(problem: str, settings: Mapping[str, Any], target: Any, branch: Any) -> str:
    """The reason of :func:`bring_in_problem` at a run: where a field of the card was written for a value that resolved to an empty text, say so."""
    written = (
        settings.get("target") if not target else settings.get("branch") if not branch else None
    )
    if written and "${" in str(written):
        return f"{problem}. The setting {written} resolved to an empty text: the card has no value for it"
    return problem


def bring_in_problem(*, target: Any, branch: Any, push: Any) -> str | None:
    """Why Bring in the target first cannot be on, in plain words (``None``: it can): the merge is made from the target into the branch the user named,
    and is pushed, else it would be lost (ADR-183). What is checked is what the run has: the fields of the settings, or what they resolved to."""
    if not target:
        return (
            "Bring in the target first needs a Target to bring in: set the target, or switch it off"
        )
    if not branch:
        return "Bring in the target first needs a Branch with a name, which the merge is made into and pushed: set the branch, or switch it off"
    if push is False:
        return BRING_IN_NEEDS_PUSH
    return None


def _unset(key: str, value: Any) -> bool:
    return value is None or value == [] or value == ""


def interface_problem(runtime: str, provider_name: str, offered: Mapping[str, Any]) -> str | None:
    """Why the provider ``provider_name``, which offers the interfaces ``offered``, does not fit ``runtime``, in plain words (``None``: it fits). The
    one table is :data:`INTERFACE_OF` (ADR-184, 5.1)."""
    needed = INTERFACE_OF[runtime]
    if needed in offered:
        return None
    return (
        f"{LABELS[runtime]} speaks the {ifaces.LABELS[needed]} interface, "
        f'which the provider "{provider_name}" does not offer: add it to the provider, or choose another provider'
    )


def maintained_problems(runtime: str, values: Mapping[str, Any]) -> list[str]:
    """What is wrong with a provider that is maintained in the application (``provider_id``) chosen for an external ``runtime`` (ADR-184, 5.2): the runtime
    must be one that uses it, and the settings of an own connection must be unset, since the two exclude each other. Nothing needs the record here."""
    problems: list[str] = []
    label = LABELS[runtime]
    if runtime not in MAINTAINED_RUNTIMES:
        problems.append(
            f"{label} cannot use a provider that is maintained in OpenArtifact yet, it comes later: "
            "leave provider_id empty and set provider, secret and address of an own connection"
        )
    for key in OWN_CONNECTION:
        if not _unset(key, values.get(key)):
            problems.append(
                f"{key} is a setting of an own connection and cannot be set together with a maintained provider (provider_id): use the one or the other"
            )
    return problems


def runtime_problems(values: Mapping[str, Any], *, complete: bool = False) -> list[str]:
    """What is wrong with the runtime settings in ``values``, in plain words (empty: nothing). ``complete`` also asks for what a
    run needs (a provider, a repository when it pushes, the git credential when it pushes, the name of a secret): the publish check and the run; a draft may be unfinished."""
    runtime = runtime_of(values)
    if runtime not in RUNTIMES:
        return [f"The runtime is one of {', '.join(RUNTIMES)}"]
    problems: list[str] = []
    if runtime == INTERNAL:
        for key in EXTERNAL_ONLY:
            if not _unset(key, values.get(key)):
                problems.append(
                    f"{key} is a setting of the external runtimes: leave it empty with the runtime internal"
                )
        return problems
    label = LABELS[runtime]
    for key in INTERNAL_ONLY:
        if not _unset(key, values.get(key)):
            problems.append(
                f"{key} is a setting of the internal runtime and does not apply to {label}: leave it empty"
            )
    maintained = not _unset("provider_id", values.get("provider_id"))
    if maintained:
        problems += maintained_problems(runtime, values)
    provider = (
        values.get("ext_provider") or None
    )  # (a node empties a setting of the agent with an empty text, which is no provider)
    model = values.get("model")
    catalog = PROVIDERS[runtime]
    if provider is not None and provider not in catalog:
        problems.append(
            f"The provider {provider} is not available for {label} (one of {', '.join(catalog)})"
        )
    at_gateway = runtime == OPENCODE and provider == opencode.COMPATIBLE
    if model:
        # the name of a model at a gateway is the gateway's own: no provider in front of it, and slashes of its own (ADR-116, update of 2026-12-13)
        # (so is the name of a model of a maintained provider: the provider's own, as it lists it)
        pattern = (
            opencode.GATEWAY_MODEL
            if at_gateway or maintained
            else claude_code.MODEL
            if runtime == CLAUDE_CODE
            else opencode.MODEL
        )
        if pattern.fullmatch(str(model)) is None:
            problems.append(
                f"The model at the gateway is {opencode.NAME_AT_GATEWAY}"
                if at_gateway
                else f"The model of the provider is {opencode.NAME_AT_GATEWAY}"
                if maintained
                else "The model is a name such as claude-sonnet-4-5, without spaces"
                if runtime == CLAUDE_CODE
                else "The model is provider/name, such as opencode/big-pickle"
            )
        elif (
            runtime == OPENCODE
            and not at_gateway
            and provider in catalog
            and not str(model).startswith(f"{provider}/")
        ):
            problems.append(f"The model of the provider {provider} starts with {provider}/")
    secret = values.get("ext_secret")
    for key in ("ext_secret", "git_secret"):
        name = values.get(key)
        if name and _NAME.fullmatch(str(name)) is None:
            problems.append(
                f"{key} is the NAME of a stored secret (capitals, digits, underscores), not the key itself"
            )
    gateway = values.get("ext_gateway")
    if gateway and (URL_PATTERN.fullmatch(str(gateway)) is None or "@" in str(gateway)):
        problems.append("The address of the model server is a plain address without credentials")
    repo = values.get("repo")
    if (
        repo
        and _REFERENCE not in str(repo)
        and not token_host.is_shorthand(str(repo))  # owner/name: the run makes the address
        and (_GIT_URL.fullmatch(str(repo)) is None or str(repo).endswith("/") or "@" in str(repo))
    ):
        problems.append("The repository is owner/name or a plain https address without credentials")
    base = values.get("base")
    if base and _REFERENCE not in str(base) and claude_code.BRANCH.fullmatch(str(base)) is None:
        problems.append("The base branch is a branch name such as main")
    branch = values.get("branch")
    if branch and _REFERENCE not in str(branch):
        if not is_branch_name(str(branch)):
            problems.append(f"The branch is {BRANCH_NAME_RULE}")
        elif _REFERENCE not in str(base or "") and str(branch) == str(base or DEFAULT_BASE):
            problems.append(same_as_base(str(branch)))
    missing = values.get("branch_missing")
    if missing is not None and missing not in MISSING_CHOICES:
        problems.append(MISSING_CHOICE_RULE)
    target = values.get("target")
    if target and _REFERENCE not in str(target):
        if not is_branch_name(str(target)):
            problems.append(f"The target is {BRANCH_NAME_RULE}")
        elif _REFERENCE not in str(branch or "") and str(target) == str(branch or ""):
            problems.append(same_as_branch(str(target)))
    if values.get("bring_in") is not None and not isinstance(values.get("bring_in"), bool):
        problems.append("Bring in the target first is on or off")
    elif values.get("bring_in") is True and values.get("push") is False:
        problems.append(
            BRING_IN_NEEDS_PUSH
        )  # (a target and a branch may still be coming in a draft; this cannot become right by adding one)
    if not complete:
        return problems
    if values.get("bring_in") is True:
        problem = bring_in_problem(target=target, branch=branch, push=values.get("push"))
        if problem and problem != BRING_IN_NEEDS_PUSH:  # (that one is said above)
            problems.append(problem)
    if target and not repo:
        problems.append(target_needs_repository())
    if provider is None and not maintained:
        problems.append("Choose the provider of the model")
    if provider in GATEWAY_PROVIDERS[runtime] and not gateway:
        problems.append(needs_gateway(str(provider)))
    if at_gateway and not model:
        problems.append(
            f"The provider {provider} needs the name of the model at the gateway, such as ai-hub/model-name"
        )
    elif runtime == OPENCODE and not model and provider not in (None, KEYLESS_PROVIDER):
        problems.append(f"The provider {provider} needs a model such as {provider}/name")
    if values.get("push") is not False and not repo:
        problems.append(
            "A run that pushes needs a repository: set the repository or switch pushing off"
        )
    if repo and values.get("push") is not False and not values.get("git_secret"):
        # a run that only reads a (public) repository needs no token; pushing does (ADR-116, addendum 3)
        problems.append(
            "A run that pushes needs a git credential (git_secret): choose it or switch pushing off"
        )
    if (
        not secret
        and not maintained  # (a maintained provider has its own secret: the application reads it, the job gets a token)
        and not is_keyless(runtime, provider, str(model) if model else None)
    ):
        problems.append("Name the secret that holds the model key")
    return problems


def catalog() -> dict[str, Any]:
    """The fixed lists the editor and the API show: runtimes, their providers, key variables and model suggestions."""
    return {
        "runtimes": [
            {
                "key": key,
                "label": LABELS[key],
                "cli": CLI_OF.get(key),
                #: The interface it speaks, and whether it may use a provider maintained in the application (ADR-184): the editor offers the choice for it.
                "interface": INTERFACE_OF[key],
                "maintained": key in MAINTAINED_RUNTIMES,
                "providers": [
                    {
                        "key": provider,
                        "key_variable": variable,
                        "keyless": key == OPENCODE and provider == KEYLESS_PROVIDER,
                        "needs_gateway": provider in GATEWAY_PROVIDERS.get(key, ()),
                        "models": list(SUGGESTIONS[key].get(provider, ())),
                    }
                    for provider, variable in PROVIDERS.get(key, {}).items()
                ],
            }
            for key in RUNTIMES
        ]
    }
