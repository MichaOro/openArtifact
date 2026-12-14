"""The adapter of Claude Code (ADR-116): ``claude -p`` with the prompt on its standard input and ``--output-format stream-json``.

Choices, each from S0 (a real run against a stand-in of the model server, 2026-11-29):

* ``-p --output-format stream-json --verbose``: one JSON event per line (``system/init``, ``assistant``, ``user``, ``result``).
  **The ``result`` event decides** (``is_error``, ``subtype``), not the exit status of the process.
* ``--dangerously-skip-permissions``: nobody can answer a permission prompt in a job, and the job is the sandbox (a non-root user,
  a read-only root, no capabilities). Named for containers in the CLI's own documentation.
* ``--bare`` unless the repository is trusted: without it ``-p`` runs the hooks of the repository's ``.claude/settings.json`` and
  connects the servers of its ``.mcp.json`` without asking, with the model key in the environment. It also skips the repository's
  ``CLAUDE.md``, so a trusted repository is run without it.
* ``DISABLE_AUTOUPDATER=1`` and ``DISABLE_UPDATES=1``: the tools volume is changed by an install job only; the first stops the
  background update, the second also ``claude update``. ``CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1``: no telemetry or error reports.
* ``--no-session-persistence``: nothing of the session is kept on disk (the home directory is a tmpfs anyway).
* The prompt is **never** an argument (an argument is visible to every process of the job in ``/proc``), and the model key is
  in the environment of the CLI process only. Whoever runs in that process (the CLI's tools) can read it: documented in ADR-116.
* A gateway (``base_url`` -> ``ANTHROPIC_BASE_URL``) speaks the Anthropic Messages interface. Which header it reads the key in is its own matter, so
  the provider chooses the variable: ``anthropic`` -> ``ANTHROPIC_API_KEY`` (``x-api-key``), ``anthropic-bearer`` -> ``ANTHROPIC_AUTH_TOKEN``
  (``Authorization: Bearer``), both checked with ``--bare`` against a stand-in (Claude Code 2.1.346, 2026-12-13). The model is free text and
  passes as it is (a gateway's alias may have slashes).
* A run through the relay (``task.relay`` with the provider ``anthropic-bearer`` and no address, ADR-184, 5.4: a provider that is maintained in the
  application) has the bridge in the job as its model server (``ANTHROPIC_BASE_URL=http://127.0.0.1:<port>``, no ``/v1``: Claude Code adds
  ``/v1/messages``), the token of the run in ``ANTHROPIC_AUTH_TOKEN`` (the provider's key never leaves the application, and ``ANTHROPIC_API_KEY`` is
  never set beside it) and the provider's model id unchanged in ``--model``. The relay refuses every model name but the run's, so every variable that
  makes Claude Code ask for another model is set to the run's model (:data:`MODEL_VARIABLES`, with the pages they come from).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from typing import Any

from openartifact.agents.external.adapter import (
    BRANCH_NAME_RULE,
    BRANCH_PREFIX,
    BRING_IN_RULE,
    GIT_TOKEN_ENV,
    MERGED,
    MISSING_CHOICE_RULE,
    MISSING_CHOICES,
    MODEL_KEY_ENV,
    OUT_OF_MEMORY,
    REPOSITORY_DIRECTORY,
    TOOLS_ROOT,
    WORKSPACE_DIRECTORY,
    AdapterError,
    AgentResult,
    AgentTask,
    GitResult,
    GitTarget,
    JobSpec,
    check_url,
    is_branch_name,
    job_config,
    job_program,
    relay_address,
    relay_order,
)
from openartifact.engine import limits
from openartifact.runtime.protocol import JobOutcome

CLI = "claude-code"
COMMAND = f"{TOOLS_ROOT}/{CLI}/current/claude"
ASKPASS = "/usr/local/bin/oa-git-askpass"
KEY_VARIABLES = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
#: The providers and the variable each puts the key into. The form of the key is the gateway's own matter (ADR-116, update of 2026-12-13): the CLI
#: sends ``ANTHROPIC_API_KEY`` as the header ``x-api-key`` and ``ANTHROPIC_AUTH_TOKEN`` as ``Authorization: Bearer``, and a gateway reads one of them.
KEY_OF_PROVIDER = {"anthropic": "ANTHROPIC_API_KEY", "anthropic-bearer": "ANTHROPIC_AUTH_TOKEN"}
#: The providers that only work through a gateway: a bearer token is not what the API of Anthropic itself takes.
GATEWAY_PROVIDERS = ("anthropic-bearer",)
#: The provider of a run through the relay (ADR-184): the token of the run is a bearer token, and the model server is the bridge in the job.
RELAY_PROVIDER = "anthropic-bearer"
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:\[\]/-]{0,100}")
#: The name of a model of a provider that is maintained in the application: the provider's own id as it lists it, with slashes of its own and no space (the
#: rule of the settings, ``runtimes.runtime_problems``; the same text as ``opencode.GATEWAY_MODEL``, which a test keeps equal, so that a name accepted when
#: it is saved is never refused when it is run).
PROVIDER_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,100}")
#: Every setting that makes Claude Code ask for a model, set to the run's model in a run through the relay: the relay answers 400 to any other name (ADR-184,
#: 7). What Claude Code reads today (https://code.claude.com/docs/en/model-config.md#environment-variables, https://code.claude.com/docs/en/env-vars.md
#: and https://code.claude.com/docs/en/sub-agents.md#choose-a-model, read 2026-12-14): the four aliases ``fable``, ``opus``, ``sonnet`` and ``haiku``
#: (Claude passes an alias when it starts a subagent, and ``haiku`` is also the model of the background work), the deprecated ``ANTHROPIC_SMALL_FAST_MODEL``
#: (the older name of the background model) and the default model of subagents.
MODEL_VARIABLES = (
    "ANTHROPIC_DEFAULT_FABLE_MODEL",
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
    "ANTHROPIC_SMALL_FAST_MODEL",
    "CLAUDE_CODE_SUBAGENT_MODEL",
)
#: ``CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1`` (Claude Code 2.1.257 and later): every subagent, teammate and workflow agent runs on that one model, whatever its
#: definition says and whatever Claude passes when it starts it. Without it a subagent may name its own model.
SUBAGENT_FORCE = "CLAUDE_CODE_SUBAGENT_MODEL_FORCE"
BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,100}")
GIT_URL = re.compile(r"https://[A-Za-z0-9.-]+(:[0-9]{1,5})?/[A-Za-z0-9._/~%-]+")
#: The longest prompt at the default sizes: the adapter reads the most in effect (``limits.current().external_prompt_chars``, twice the content length,
#: at least this; in a run the length it froze, ADR-178 addendum 3).
MAX_PROMPT_CHARS = 200_000
#: The keys of the result event the job script drops from its last line (the transcript keeps them); they are long and not needed.
DROP_FROM_LAST = ["modelUsage", "model_usage_since_last_result", "subagent_stats"]
#: At most this much of the job's own stderr is quoted when the CLI gave no verdict.
STDERR_QUOTE = 300


class ClaudeCodeAdapter:
    """Claude Code as an external agent."""

    name = CLI

    def __init__(self, key_variable: str = "ANTHROPIC_API_KEY") -> None:
        if key_variable not in KEY_VARIABLES:
            raise AdapterError(f"The key variable is {' or '.join(KEY_VARIABLES)}")
        self.key_variable = key_variable

    # ── building ──────────────────────────────────────────────────

    def build(self, task: AgentTask, *, model_key: str, git_token: str | None = None) -> JobSpec:
        most = limits.current().external_prompt_chars
        if not task.prompt.strip() or len(task.prompt) > most:
            raise AdapterError(f"The prompt is empty or longer than {most} characters")
        through_relay = task.relay and task.provider == RELAY_PROVIDER
        if (
            task.model is not None
            and (PROVIDER_MODEL if through_relay else MODEL).fullmatch(task.model) is None
        ):
            raise AdapterError("The model is a name such as claude-sonnet-4-5, without spaces")
        if task.max_turns is not None and not 1 <= task.max_turns <= 200:
            raise AdapterError("The number of turns is 1 to 200")
        if not 1 <= task.timeout_seconds <= 3600:
            raise AdapterError("The time limit is 1 to 3600 seconds")
        if not model_key:
            raise AdapterError("The model key is empty")
        key_variable = self.key_variable
        if task.provider is not None:
            if task.provider not in KEY_OF_PROVIDER:
                raise AdapterError(
                    f"The provider {task.provider} is not supported (one of {', '.join(KEY_OF_PROVIDER)})"
                )
            key_variable = KEY_OF_PROVIDER[task.provider]
            if through_relay:
                # the model server is the bridge to the relay, and the model of the run is the one name the relay lets through (ADR-184, 7)
                if task.base_url:
                    raise AdapterError(
                        "A run through the relay has no address of its own: the relay is the model server"
                    )
                if not task.model:
                    raise AdapterError("A run through the relay needs the model of the run")
            elif task.provider in GATEWAY_PROVIDERS and not task.base_url:
                raise AdapterError(
                    f"The provider {task.provider} needs the address of the model server"
                )
        if task.git is None and git_token is not None:
            raise AdapterError("A git token without a repository")
        if task.git is not None and task.git.push and not git_token:
            # a repository that is only read needs no token (a public one); pushing does (ADR-116, addendum 3)
            raise AdapterError("A repository run that pushes needs a git token")
        argv = [
            COMMAND,
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
        ]
        if (
            task.max_turns is not None
        ):  # without the flag the CLI has no limit of turns (its documented default)
            argv += ["--max-turns", str(task.max_turns)]
        argv += ["--dangerously-skip-permissions", "--no-session-persistence"]
        if task.bare:
            argv.append("--bare")
        if task.model:
            argv += ["--model", task.model]
        env = {
            "DISABLE_AUTOUPDATER": "1",
            "DISABLE_UPDATES": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        }
        if through_relay:
            # the bridge in the job; no /v1 (Claude Code adds /v1/messages). The token is the key (``ANTHROPIC_AUTH_TOKEN``, never ``ANTHROPIC_API_KEY`` beside it),
            # and with it Claude Code uses the main model for its background work; the variables below also pin every other way to another model.
            env["ANTHROPIC_BASE_URL"] = relay_address()
            env.update(dict.fromkeys(MODEL_VARIABLES, str(task.model)))
            env[SUBAGENT_FORCE] = "1"
        elif task.base_url:
            env["ANTHROPIC_BASE_URL"] = check_url(task.base_url, "address of the model server")
        order: dict[str, Any] = {
            "version": 1,
            "cli": {
                "argv": argv,
                "env": env,
                "key_env": key_variable,
                "stdin": task.prompt,
                "cwd": REPOSITORY_DIRECTORY if task.git else WORKSPACE_DIRECTORY,
            },
            "git": _git_order(task.git) if task.git else None,
            "echo_last": {
                "type": "result",
                "drop": DROP_FROM_LAST,
                "limit_bytes": limits.current().external_answer_bytes,
            },
        }
        if task.relay:  # the job script starts the bridge to the relay before the CLI (ADR-184)
            order["relay"] = relay_order()
        secrets = {MODEL_KEY_ENV: model_key}
        if git_token:
            secrets[GIT_TOKEN_ENV] = git_token
        return JobSpec(
            config=job_config(task),
            code=job_program(),
            context_json=json.dumps(order),
            env=secrets,
        )

    # ── parsing ───────────────────────────────────────────────────

    def parse(self, outcome: JobOutcome) -> AgentResult:
        if outcome.error is not None:
            return AgentResult(
                error=outcome.error, error_kind=outcome.error_kind, duration=outcome.duration
            )
        stream = outcome.stdout
        text = stream.head
        if stream.cut:  # the middle was dropped: the tail starts inside a line, which is not used
            text += "\n" + stream.tail.partition("\n")[2]
        steps: list[dict[str, Any]] = []
        init: dict[str, Any] = {}
        result: dict[str, Any] | None = None
        last: dict[str, Any] | None = None
        git: dict[str, Any] | None = None
        for mark, event in _events(text):
            if mark == "OA-STEP":
                steps.append(event)
            elif mark == "OA-GIT":
                git = event
            elif mark == "OA-LAST":
                last = event
            elif event.get("type") == "system" and event.get("subtype") == "init":
                init = event
            elif event.get("type") == "result":
                result = event
        verdict = last if last is not None and last.get("type") == "result" else result
        common: dict[str, Any] = {
            "cli_version": _text(init.get("claude_code_version")),
            "model": _text(init.get("model")),
            "git": _git_result(git),
            "exit_code": outcome.exit_code,
            "duration": outcome.duration,
        }
        if outcome.timed_out:
            return AgentResult(
                **common,
                error="The run exceeded its time limit",
                error_kind="timeout",
                timed_out=True,
            )
        if verdict is None:
            return AgentResult(**common, error=_no_verdict(outcome, steps), error_kind="no_result")
        cost = verdict.get("total_cost_usd")
        usage = verdict.get("usage")
        return AgentResult(
            text=str(verdict.get("result") or ""),
            is_error=verdict.get("is_error") is not False,
            subtype=_text(verdict.get("subtype")),
            num_turns=verdict["num_turns"] if isinstance(verdict.get("num_turns"), int) else None,
            cost_usd=float(cost)
            if isinstance(cost, (int, float)) and not isinstance(cost, bool)
            else None,
            usage=usage if isinstance(usage, dict) else {},
            permission_denials=tuple(
                str(d.get("tool_name"))[:64]
                for d in verdict.get("permission_denials") or []
                if isinstance(d, dict)
            ),
            **common,
        )


def _git_order(git: GitTarget) -> dict[str, Any]:
    if GIT_URL.fullmatch(git.url) is None or git.url.endswith("/") or "@" in git.url:
        raise AdapterError("The repository address is a plain https address without credentials")
    if not is_branch_name(git.branch):
        raise AdapterError(
            f"The branch is {BRANCH_NAME_RULE}"
            if git.named
            else f"The branch is a new name such as {BRANCH_PREFIX}1a2b3c"
        )
    if BRANCH.fullmatch(git.base) is None or git.branch == git.base:
        raise AdapterError("The run's branch must not be the base branch")
    if git.missing not in MISSING_CHOICES:
        raise AdapterError(MISSING_CHOICE_RULE)
    if git.target and not is_branch_name(git.target):
        raise AdapterError(f"The target is {BRANCH_NAME_RULE}")
    if git.target and git.target == git.branch:
        raise AdapterError("The run's target must not be the run's own branch")
    if git.bring_in and not (git.target and git.named and git.push):
        raise AdapterError(BRING_IN_RULE)
    if not all(is_branch_name(name) for name in git.protected):
        raise AdapterError("The operator's protected branch names are not usable")
    return {
        "url": git.url,
        "base": git.base,
        "branch": git.branch,
        "named": git.named,
        "missing": git.missing,
        "target": git.target,
        "bring_in": git.bring_in,
        "protected": list(git.protected),
        "user_name": git.user_name,
        "user_email": git.user_email,
        "commit_message": git.commit_message,
        "push": git.push,
        "username": git.username,
        "token_host": git.token_host,
        "askpass": ASKPASS,
        "depth": 1,
    }


def _text(value: Any) -> str | None:
    return value[:200] if isinstance(value, str) and value else None


def _events(text: str) -> Iterator[tuple[str, dict[str, Any]]]:
    """The JSON objects of the output: ``("", event)`` of the CLI, and ``("OA-STEP" | "OA-GIT" | "OA-LAST", data)`` of the job script."""
    for line in text.splitlines():
        mark, _, rest = line.partition(" ")
        payload = rest if mark in ("OA-STEP", "OA-GIT", "OA-LAST") else line
        if not payload.startswith("{"):
            continue
        try:
            data = json.loads(payload)
        except ValueError:
            continue
        if isinstance(data, dict):
            yield (mark if payload is rest else ""), data


def _git_result(data: dict[str, Any] | None) -> GitResult | None:
    if data is None or not isinstance(data.get("branch"), str):
        return None
    files = data.get("changed_files")
    conflicts = data.get("conflicts")
    return GitResult(
        branch=data["branch"],
        base=_text(data.get("base")),
        pushed=data.get("pushed") is True,
        started_from=_text(data.get("started_from")),
        created=data.get("created") is True,
        commit=_text(data.get("commit")),
        head=_text(data.get("head")),
        changed_files=tuple(str(f)[:300] for f in files[:50]) if isinstance(files, list) else (),
        diffstat=str(data.get("diffstat") or "")[:2000],
        reason=_text(data.get("reason")),
        target=_text(data.get("target")),
        target_head=_text(data.get("target_head")),
        target_contained=data["target_contained"]
        if isinstance(data.get("target_contained"), bool)
        else None,
        ahead=_count(data.get("ahead")),
        behind=_count(data.get("behind")),
        merged=data["merged"] if data.get("merged") in MERGED else None,
        conflicts=tuple(str(f)[:300] for f in conflicts[:50])
        if isinstance(conflicts, list)
        else (),
    )


def _count(value: Any) -> int | None:
    """A number of commits the job reported: a whole number, not a flag."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _no_verdict(outcome: JobOutcome, steps: list[dict[str, Any]]) -> str:
    """Why the CLI gave no verdict, in a sentence: the failed step of the job script, memory, or just that there is none."""
    for failed in (s for s in reversed(steps) if s.get("ok") is False):
        if failed.get("error") == "not_installed":
            return "The CLI is not installed: run 'openartifact external install claude-code' first"
        name = str(failed.get("step") or "step")
        return f"The {name} step failed: {str(failed.get('error') or 'no reason given')[:300]}"
    if outcome.out_of_memory:
        return OUT_OF_MEMORY
    quoted = outcome.stderr.tail.strip()[-STDERR_QUOTE:]
    return f"The CLI printed no result event (exit status {outcome.exit_code})" + (
        f": {quoted}" if quoted else ""
    )
