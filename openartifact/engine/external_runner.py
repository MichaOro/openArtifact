"""An agent node whose runtime is a coding-agent CLI (ADR-116, addendum 2): the node's resolved prompt goes to Claude Code or
OpenCode in a job of the runner, and what comes back becomes the node's result.

The prompts and the references in ``repo``, ``base`` and ``branch`` are resolved exactly like the internal runtime's prompts (``agents/render.py``).
The secrets (the model key, the git token) are resolved by the executor (``_with_secrets``), so the answer, the reason, the data and the
detail are masked for them and the snapshot only holds their names. Nothing here opens a second path to Docker: the job goes to the
execution runtime of the engine (the runner), through :class:`~openartifact.agents.external.service.ExternalAgents`.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from openartifact.agents import runtimes
from openartifact.agents.artifact_inputs import ArtifactInputError, artifact_values
from openartifact.agents.external import token_host
from openartifact.agents.external.adapter import (
    BRANCH_NAME_RULE,
    BRANCH_PREFIX,
    AgentResult,
    AgentTask,
    GitTarget,
    is_branch_name,
)
from openartifact.agents.external.branch_holder import HOLDER, BranchBusyError, BranchHolder
from openartifact.agents.external.job_script import (
    BRANCH,
    EXIT_BRANCH,
    EXIT_MERGE,
    EXIT_RELAY,
    protected_message,
)
from openartifact.agents.external.management import ADAPTERS, not_installed_message
from openartifact.agents.external.service import ExternalAgents
from openartifact.agents.render import (
    MappingError,
    RenderError,
    cut_input_warnings,
    fill,
    input_problems,
    parse_mapping,
    resolve_inputs,
)
from openartifact.agents.runtime import endpoint_of
from openartifact.engine.artifact_runner import CommentsGateway
from openartifact.engine.context import RunView, unresolved_references
from openartifact.engine.error_kinds import ErrorKind
from openartifact.engine.results import NodeResult, failed
from openartifact.runtime.base import ExecutionRuntime
from openartifact.runtime.policy import OperatorLimits

#: What the adapters call a failure -> the error kind of the node (ADR-112). A verdict of the CLI that says "error" is a script that failed.
KINDS: dict[str, ErrorKind] = {
    "invalid_input": "invalid_input",
    "permission_denied": "permission_denied",
    "unavailable": "unavailable",
    "refused": "refused",
    "timeout": "timeout",
    "cli_error": "script_failed",
    "no_result": "script_failed",
}
#: What a run with a provider that is maintained in the application says when there is no relay to reach it through (ADR-184, 7): before any job starts.
RELAY_OFF = (
    "The relay is not available: a provider that is maintained in OpenArtifact reaches the agent only through the relay, and this instance has none. "
    "Set OPENARTIFACT_RELAY_SOCKET (the docker-compose.yml of the deployment sets it) and restart, or use an own connection instead of the provider"
)
NO_RUNNER = (
    "External agents run in a job of the runner: this instance runs without one "
    "(OPENARTIFACT_CODE_RUNTIME=unsandboxed), so Claude Code and OpenCode cannot run here"
)


def relay_problem(socket: str) -> str | None:
    """Why the relay cannot be reached, in a sentence (``None``: it can). The application made the socket itself when it started (``relay/server.py``),
    so a file that is no socket there means that it could not (the application's log says why)."""
    if not socket:
        return RELAY_OFF
    if not Path(socket).is_socket():
        return (
            f"The relay is not available: nothing was made at {socket} (OPENARTIFACT_RELAY_SOCKET) when the application started. "
            "The log of the application from its start says why"
        )
    return None


def _provider_data(frozen: Mapping[str, Any]) -> dict[str, Any] | None:
    """The provider that is maintained in the application and the interface it is used by: names only, never a key or a token (ADR-184, 5.2)."""
    provider = frozen.get("provider")
    if not isinstance(provider, dict):
        return None
    return {
        "id": provider.get("id"),
        "name": provider.get("name"),
        "interface": frozen.get("interface"),
    }


def dry_run_text(node: Mapping[str, Any]) -> str:
    """What a dry run says instead of running the CLI: it clones, may push a branch and spends the model's tokens."""
    agent = node.get("agent") or {}
    settings = agent.get("settings") or {}
    runtime = runtimes.LABELS[runtimes.runtime_of(settings)]
    gateway = str(settings.get("ext_gateway") or "").strip()
    maintained = _provider_data(agent)
    if (
        maintained is not None
    ):  # a provider that is maintained in the application: its name and the model, never a key (ADR-184, 5.2)
        model = f" (model {settings['model']})" if settings.get("model") else ""
        runtime += f" through the provider {maintained['name']}{model} by the relay"
    elif gateway:  # the operator's own model server (ADR-116, update of 2026-12-13): the address and the model, never the secret
        model = f" (model {settings['model']})" if settings.get("model") else ""
        runtime += f" through the model server {gateway}{model}"
    repo = f" on the repository {settings['repo']}" if settings.get("repo") else ""
    branch = str(settings.get("branch") or "").strip()
    if branch:
        when_missing = (
            "the step fails when it is missing"
            if settings.get("branch_missing") == "fail"
            else "created from the base branch when it is missing"
        )
        what = f"the branch {branch} ({when_missing})"
    else:
        what = "a new branch"
    push = f" and push {what}" if settings.get("push") is not False and settings.get("repo") else ""
    target = str(settings.get("target") or "").strip()
    seen = f", with the target {target} fetched with its history" if target and repo else ""
    if seen and settings.get("bring_in") is True:
        seen += " and merged into the branch first (a conflict is left for the agent)"
    return f"run {runtime}{repo}{push}{seen}"


def _kind(result: AgentResult) -> ErrorKind:
    if result.timed_out:
        return "timeout"
    return KINDS.get(
        result.error_kind or "", "script_failed" if result.error is None else "unknown"
    )


def _data(frozen: Mapping[str, Any], result: AgentResult | None, runtime: str) -> dict[str, Any]:
    settings = frozen.get("settings") or {}
    data: dict[str, Any] = {
        "agent_id": frozen.get("agent_id"),
        "agent_version": frozen.get("version"),
        "runtime": runtime,
        "model": settings.get("model"),
        "cli_version": None,
        "git": None,
        "usage": None,
    }
    if (maintained := _provider_data(frozen)) is not None:
        data["provider"] = maintained
    if result is not None:
        git = result.git
        data.update(
            cli_version=result.cli_version,
            model=result.model or settings.get("model"),
            git=None
            if git is None
            else {
                "branch": git.branch,
                "base": git.base,
                "started_from": git.started_from,
                "commit": git.commit,
                "pushed": git.pushed,
                "created": git.created,
                "head": git.head,
                "target": git.target,
                "target_head": git.target_head,
                "target_contained": git.target_contained,
                "ahead": git.ahead,
                "behind": git.behind,
                "merged": git.merged,
                "conflicts": list(git.conflicts),
                "changed_files": list(git.changed_files),
                "reason": git.reason,
            },
            usage={"turns": result.num_turns, "cost_usd": result.cost_usd, **dict(result.usage)},
        )
    return data


async def run_external_node(
    node: Mapping[str, Any],
    view: RunView,
    values: Mapping[str, str],
    *,
    runtime: ExecutionRuntime,
    operator: OperatorLimits,
    local: bool,
    comments: CommentsGateway | None = None,
    agents: ExternalAgents | None = None,
    credential_settings: Callable[[str], Awaitable[dict[str, str]]] | None = None,
    holder: BranchHolder | None = None,
    protected: Sequence[str] = (),
    relay_socket: str = "",
    relay_grace_seconds: int = 120,
) -> NodeResult:
    """Run the node's agent in its external runtime. ``values`` are the secrets of the node by name; ``local``: the engine has no runner.
    ``credential_settings`` reads the fields of a credential (its GitHub server): the git token goes only to that server's host. ``holder``: who
    holds the branches of this process (the process's own, :data:`~openartifact.agents.external.branch_holder.HOLDER`, when none is given).
    ``protected``: the branch names the operator protects (``OPENARTIFACT_EXTERNAL_AGENTS_PROTECTED_BRANCHES``): a run never works on one.
    ``relay_socket`` and ``relay_grace_seconds``: the relay (``OPENARTIFACT_RELAY_SOCKET``, ``..._DEADLINE_GRACE_SECONDS``, ADR-184): a run with a provider that is
    maintained in the application gets a token of the relay for the time of the job and this long after it; ``values`` then also holds that provider's key."""
    frozen: dict[str, Any] = dict(node.get("agent") or {})
    settings: dict[str, Any] = frozen.get("settings") or {}
    kind = runtimes.runtime_of(settings)
    label = runtimes.LABELS.get(kind, kind)
    data = _data(frozen, None, kind)
    detail: dict[str, Any] = {
        "agent": {
            "id": frozen.get("agent_id"),
            "name": frozen.get("name"),
            "version": frozen.get("version"),
        },
        "runtime": kind,
        "model": settings.get("model"),
        "overrides": frozen.get("overrides") or {},
        "settings": {k: settings.get(k) for k in runtimes.EXTERNAL_ONLY},
        "inputs": [],
        "system_prompt": None,
        "user_prompt": None,
    }
    maintained = frozen.get("provider") if isinstance(frozen.get("provider"), dict) else None
    if maintained is not None:
        detail["provider"] = _provider_data(frozen)

    def refuse(reason: str, error_kind: ErrorKind = "invalid_input") -> NodeResult:
        return failed(reason, kind=error_kind, data=data, detail=detail)

    if local or kind not in ADAPTERS_BY_RUNTIME:
        return refuse(NO_RUNNER, "unavailable")
    if maintained is not None and (problem := relay_problem(relay_socket)):
        return refuse(problem, "unavailable")  # before anything is read, cloned or started
    try:
        mapping = parse_mapping(str((node.get("config") or {}).get("inputs") or ""))
        specs = frozen.get("inputs") or []
        from_artifact = await artifact_values(specs, view, comments)
    except (MappingError, ArtifactInputError) as error:
        return refuse(
            str(error) if isinstance(error, ArtifactInputError) else f"Input mapping: {error}"
        )
    states = resolve_inputs(specs, mapping, view, artifact=from_artifact)
    detail["inputs"] = [s.model_dump() for s in states]
    if problems := input_problems(states):
        return refuse("; ".join(problems))
    try:
        system = str(settings.get("system_prompt") or "")
        parts = []
        if settings.get("system_prompt_enabled") and system.strip():
            detail["system_prompt"] = fill(system, states, view=view)
            parts.append(detail["system_prompt"])
        detail["user_prompt"] = fill(str(settings.get("user_prompt") or ""), states, view=view)
        repo = fill(str(settings.get("repo") or ""), states, view=view).strip() or None
        base_text = fill(str(settings.get("base") or ""), states, view=view).strip()
        base = base_text or runtimes.DEFAULT_BASE
        chosen = fill(str(settings.get("branch") or ""), states, view=view).strip() or None
        target = fill(str(settings.get("target") or ""), states, view=view).strip() or None
    except RenderError as error:
        return refuse(str(error))
    if not detail["user_prompt"].strip():
        return refuse("The user prompt is empty")
    if settings.get("repo") and repo is None:
        source = "the input" if "${input." in str(settings["repo"]) else "the card"
        return refuse(
            f"The repository {settings['repo']} resolved to an empty text: {source} has no value for it"
        )
    git_secret_name = settings.get("git_secret")
    server = ""
    if repo:
        if git_secret_name and credential_settings:
            server = (await credential_settings(git_secret_name)).get("base_url", "")
        # owner/name is the short form: the address is made here, once, with the host of the credential's server (never another one)
        repo = token_host.expand_shorthand(repo, server)
    # a value of the run (${input.NAME}) that came out empty is a mistake of the mapping: the run never falls back to the default branch or to no target
    for key, label, resolved in (
        ("base", "base branch", base_text),
        ("branch", "branch", chosen or ""),
        ("target", "target", target or ""),
    ):
        text = str(settings.get(key) or "")
        if "${input." in text and not resolved and (repo or key == "target"):
            return refuse(
                f"The {label} {text} resolved to an empty text: the input has no value for it, so the run does not start"
            )
    if repo and "${input." in str(settings.get("base") or "") and BRANCH.fullmatch(base) is None:
        return refuse(f"The base branch {base[:80]} is not a branch name such as main")
    parts.append(detail["user_prompt"])
    detail["prompt_warnings"] = cut_input_warnings(states) + [
        f"reference {ref} was not resolved"
        for ref in unresolved_references(
            "\n".join(p for p in (detail["system_prompt"], detail["user_prompt"]) if p)
        )
    ]
    detail["settings"].update(repo=repo, base=base, branch=chosen, target=target)
    # (a field that is empty names no branch: the run makes its own name, as it does with none set)
    missing = str(settings.get("branch_missing") or "create")
    if repo and not chosen and missing == "fail":
        # a step that continues a branch has to be told which one: an empty field, or none, is no name to look for
        written = settings.get("branch")
        return refuse(
            f"The branch {written} resolved to an empty text: the card has no value for it, and the step fails when the branch does not exist"
            if written
            else "The step fails when the branch does not exist, and no Branch is set: set the Branch"
        )
    if chosen and repo:
        if not is_branch_name(chosen):
            return refuse(f"The branch {chosen[:80]} is not {BRANCH_NAME_RULE}")
        if chosen == base:
            return refuse(runtimes.same_as_base(chosen))
        if chosen in protected:
            return refuse(protected_message(chosen), "refused")
    if target and not repo:
        return refuse(runtimes.target_needs_repository())
    if target:
        if not is_branch_name(target):
            return refuse(f"The target {target[:80]} is not {BRANCH_NAME_RULE}")
        if target == chosen:
            return refuse(runtimes.same_as_branch(target))
    bring_in = settings.get("bring_in") is True
    if bring_in:
        # what the settings say, as the run resolved it: a card field that is empty is no target and no branch name
        problem = runtimes.bring_in_problem(target=target, branch=chosen, push=settings.get("push"))
        if problem:
            return refuse(runtimes.bring_in_resolved(problem, settings, target, chosen))
    made = f"{BRANCH_PREFIX}{str(view.execution_id or '')[:8] or 'dry'}-{str(node.get('id') or '')[:6]}"
    branch = chosen or made.rstrip("-")
    push = settings.get("push") is not False
    git = (
        GitTarget(
            url=repo,
            base=base,
            branch=branch,
            named=chosen is not None,
            missing=missing,
            push=push,
            target=target or "",
            bring_in=bring_in,
            protected=tuple(name for name in protected if is_branch_name(name)),
        )
        if repo
        else None
    )
    task = AgentTask(
        prompt="\n\n".join(parts),
        model=settings.get("model") or None,
        max_turns=settings.get("max_turns") or None,
        bare=settings.get("bare") is not False,
        base_url=settings.get("ext_gateway") or None,
        provider=runtimes.RELAY_PROVIDER.get(kind)
        if maintained is not None
        else settings.get("ext_provider") or None,
        git=git,
        timeout_seconds=settings.get("timeout_seconds") or runtimes.DEFAULT_TIMEOUT_SECONDS,
        relay=maintained
        is not None,  # (it has no provider and no address of its own: the relay is its model server)
    )
    secret, git_secret = settings.get("ext_secret"), settings.get("git_secret")
    git_token: str | None = None
    withheld: str | None = None
    if git is not None and git_secret:
        # the token goes only to the host of its credential's GitHub server, whatever address the card field names (ADR-116, addendum 3)
        if token_host.allows(git.url, server):
            git_token = values.get(git_secret)
            task = replace(task, git=replace(git, token_host=token_host.server_host(server)))
        else:
            withheld = token_host.withheld_message(server)
            if push:  # a push without the token cannot work: say so before the clone, not after the agent's work
                return refuse(f"{withheld}; the run pushes a branch", "invalid_input")
    detail["git_token"] = "used" if git_token else "withheld" if withheld else None
    service = agents or ExternalAgents(runtime, operator)
    # a run that pushes to a branch the user named holds it until it ends, in every way: a second one is refused before its job starts (ADR-183, 6.6)
    holders = holder or HOLDER
    holding = None
    if git is not None and push and git.named:
        try:
            holding = holders.take(
                git.url,
                git.branch,
                step=str(node.get("name") or node.get("id") or "agent"),
                execution_id=str(view.execution_id or ""),
            )
        except BranchBusyError as busy:
            return refuse(str(busy), "refused")
    token: str | None = None
    counters: dict[str, int] | None = None
    try:
        model_key = values.get(secret, "") if secret else ""
        if maintained is not None:
            # the provider's key is read once here and stays in the relay; the job gets the token of this run and nothing else (ADR-184, 5.3)
            try:
                token = _open_token(
                    node,
                    view,
                    maintained,
                    str(frozen.get("interface") or ""),
                    str(settings.get("model") or ""),
                    values.get(str(maintained.get("secret_name") or ""), ""),
                    lifetime_seconds=task.timeout_seconds + relay_grace_seconds,
                )
            except ValueError as error:
                return refuse(f"The relay refused the provider: {error}", "invalid_input")
            model_key = token
        result = await service.run(
            ADAPTERS[ADAPTERS_BY_RUNTIME[kind]],
            task,
            model_key=model_key,
            git_token=git_token,
            node_id=str(node.get("id") or ""),
        )
    finally:
        if (
            token is not None
        ):  # a pass, a failure, a stop, a cancel and an error all end the token with the run
            counters = _close_token(token)
        if holding is not None:
            holders.release(holding)
    if (
        counters is not None
    ):  # what the run used of the relay: the owner of the tokens counted it, the step shows it
        detail["relay"] = counters
    data = _data(frozen, result, kind)
    # `detail.turns` is the list of rounds of a step that talks to a model itself (the Trace reads it): the count the CLI reports is another thing
    detail.update(
        cli_version=result.cli_version, duration=result.duration, num_turns=result.num_turns
    )
    if result.exit_code == EXIT_BRANCH and result.git is not None and result.git.reason:
        # the job refused the name (the default branch, a name that is taken): its own words, as the reason of the step
        return failed(
            result.git.reason, kind="refused", data=data, detail=detail, output=result.text
        )
    if result.exit_code == EXIT_MERGE and result.git is not None and result.git.reason:
        # the target could not be brought in, or the agent left the merge unresolved: nothing was pushed; its own words, with the files in data.git
        return failed(
            result.git.reason, kind="script_failed", data=data, detail=detail, output=result.text
        )
    if result.exit_code == EXIT_RELAY and result.error:
        # the job could not reach the relay's socket (or its bridge could not listen): nothing was cloned and the CLI never started
        return failed(
            result.error, kind="unavailable", data=data, detail=detail, output=result.text
        )
    if result.error is not None or result.is_error:
        reason = (
            result.error
            or result.text.strip()
            or f"{label} reported an error ({result.subtype or 'no detail'})"
        )
        if reason.endswith("(error_max_turns)") and task.max_turns is not None:
            reason = (
                f"{runtimes.LABELS.get(kind, kind)} reached its limit of {task.max_turns} turns"
            )
        if "is not installed" in reason:
            reason = not_installed_message(ADAPTERS_BY_RUNTIME[kind])
        elif withheld and reason.startswith(
            "The clone step failed"
        ):  # most likely a private repository: say why no token was sent
            reason = f"{reason}. {withheld}"
        if result.cli_output_end:  # why the CLI failed, after its container is gone: the end of its own output (text, masked, at most 2 KiB)
            data["cli_output_end"] = result.cli_output_end
        return failed(reason, kind=_kind(result), data=data, detail=detail, output=result.text)
    return NodeResult(
        "pass", output=result.text, data=data, detail=detail, duration=result.duration
    )


def _open_token(
    node: Mapping[str, Any],
    view: RunView,
    provider: Mapping[str, Any],
    interface: str,
    model: str,
    key: str,
    *,
    lifetime_seconds: float,
) -> str:
    """The relay's token for this run: the frozen provider's address and key header for the interface the runtime speaks, the key read for this run, the one
    model, and a life of the job's time limit and a grace. The relay is imported here and not at the top: it imports the engine's own HTTP path, and a module-level
    import would make the two packages depend on each other both ways (``tests/test_import_structure.py``). Raises :class:`ValueError` with a sentence."""
    from openartifact.relay import tokens

    entry = (provider.get("interfaces") or {}).get(interface) or {}
    return tokens.open(
        execution_id=str(view.execution_id or ""),
        node_id=str(node.get("id") or ""),
        provider_id=str(provider.get("id") or ""),
        provider_name=str(provider.get("name") or ""),
        provider_kind=str(provider.get("kind") or ""),
        interface=interface,
        upstream_base=str(entry.get("base_url") or ""),
        key_header=str(entry.get("key_header") or "bearer"),
        key=key,
        model=model,
        lifetime_seconds=lifetime_seconds,
        allow_http=bool(provider.get("allow_http")),
        allow_private=endpoint_of(
            provider, key
        ).allow_private,  # what the internal agents have for the same provider (ADR-042)
    )


def _close_token(token: str) -> dict[str, int] | None:
    """End the run's token; what the run used of the relay (requests, refusals, bytes in and out), or ``None`` for a token that was gone already."""
    from openartifact.relay import tokens

    counters = tokens.close(token)
    return None if counters is None else counters.as_detail()


#: The CLI name of each external runtime (the key of ``ADAPTERS``).
ADAPTERS_BY_RUNTIME = runtimes.CLI_OF
__all__ = ["ADAPTERS", "NO_RUNNER", "dry_run_text", "run_external_node"]
