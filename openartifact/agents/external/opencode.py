"""The adapter of OpenCode (ADR-116): ``opencode run --format json`` with the prompt on its standard input.

Choices, each from a real run (OpenCode 1.19.6, 2026-11-30; the questions and answers are in ADR-116, addendum):

* ``run --format json -m provider/model``: one JSON event per line (``step_start``, ``text``, ``step_finish``, ``error``). **The events
  decide** (a ``step_finish`` with ``reason: stop`` and no ``error`` is a good run), not the exit status: a failed run printed an
  ``error`` event and exited with 1.
* The prompt is on **stdin** (``opencode run`` reads a piped stdin as its message) and never an argument.
* ``--auto``: nobody can answer a permission prompt in a job, and the job is the sandbox (a non-root user, a read-only root, no
  capabilities). Named "dangerous" by OpenCode for a machine, which this is not.
* ``OPENCODE_DISABLE_AUTOUPDATE=1`` and ``autoupdate: false`` in the config the job passes: the tools volume is changed by an install job
  only. ``share: disabled``: a session is never shared.
* ``bare`` (the default, as for Claude Code): ``OPENCODE_DISABLE_PROJECT_CONFIG=1``, ``OPENCODE_PURE=1`` (no external plugins) and
  ``OPENCODE_DISABLE_CLAUDE_CODE=1``/``OPENCODE_DISABLE_EXTERNAL_SKILLS=1``: the repository's own ``opencode.json``, plugins, MCP
  servers, ``CLAUDE.md`` and skills do not run with the model key in the environment.
* The events carry no version: the job script runs ``opencode --version`` first (``version_argv``), without the key, and says it.
* A **free model of OpenCode's own provider** (``opencode/...-free``) needs no key and no account: the run is keyless. Any other
  provider needs a key, which goes into the variable of that provider (:data:`KEY_VARIABLES`) in the CLI's environment only.
* ``base_url`` (a gateway) becomes ``provider.<name>.options.baseURL`` of the config the job passes (checked against a stand-in of
  the Anthropic API with the provider ``anthropic``).
* The provider ``openai-compatible`` is the operator's own gateway with the OpenAI interface (ADR-116, update of 2026-12-13): the config
  gets a custom provider (``npm`` ``@ai-sdk/openai-compatible``, ``options.baseURL``, the model in ``models``), the key is read by
  OpenCode from the environment (``{env:OPENARTIFACT_GATEWAY_KEY}``, a reference by name: the key itself is never in the config), and
  the model is ``custom-gateway/<name at the gateway>``, which may have slashes of its own (OpenCode splits at the first one). Checked
  against a stand-in with OpenCode 1.18.35 and 1.19.6 (2026-12-13): the package is part of the CLI, nothing is downloaded, even with no network.
* A run through the relay (``task.relay`` with the provider ``openai-compatible`` and no address, ADR-184, 5.4: a provider that is maintained in the application) uses the same custom provider: its ``baseURL`` is the
  bridge in the job (``http://127.0.0.1:<port>/v1``), the model is the provider's model id unchanged, the key variable holds the token of the run (the provider's
  key never leaves the application), and ``small_model`` is the same model, so that the relay, which refuses any other name, never sees a second one.
* ``BUN_JSC_forceRAMSize``: OpenCode is a Bun program, and its engine sizes its heap by the memory of the host, not by the limit of the
  job's container. With an unreachable model server its memory sometimes grew until the sandbox killed it; told to size itself by
  :data:`HEAP_SIZE_BYTES` it stayed near 1.2 GiB in every measured run (ADR-138).
* OpenCode has no limit of turns: ``max_turns`` is not used; the job's time limit is the guard.
"""

from __future__ import annotations

import json
import re
from typing import Any

from openartifact.agents.external.adapter import (
    GIT_TOKEN_ENV,
    MODEL_KEY_ENV,
    OUT_OF_MEMORY,
    REPOSITORY_DIRECTORY,
    TOOLS_ROOT,
    WORKSPACE_DIRECTORY,
    AdapterError,
    AgentResult,
    AgentTask,
    JobSpec,
    check_url,
    job_config,
    job_program,
    relay_address,
    relay_order,
)
from openartifact.agents.external.claude_code import (
    STDERR_QUOTE,
    _events,
    _git_order,
    _git_result,
    _text,
)
from openartifact.engine import limits
from openartifact.runtime.protocol import JobOutcome

CLI = "opencode"
COMMAND = f"{TOOLS_ROOT}/{CLI}/current/opencode"
#: The model a ping uses when none is named: a free model of OpenCode (zero retention, not used for training, per its Zen page).
DEFAULT_MODEL = "opencode/deepseek-v4.1-flash-free"
#: The variable each provider reads its key from (the provider is the part of the model before the first ``/``).
KEY_VARIABLES = {
    "opencode": "OPENCODE_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
}
MODEL = re.compile(r"[a-z0-9][a-z0-9._-]{0,40}/[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,100}")
#: The provider of the operator's own gateway with the OpenAI interface, and what its config says (ADR-116, update of 2026-12-13). The package and the
#: id of the provider are constants: nothing of an input becomes a package name. ``{`` is not in the model pattern, so a model cannot make a ``{env:...}``.
COMPATIBLE = "openai-compatible"
GATEWAY_PROVIDER_ID = "custom-gateway"
GATEWAY_PACKAGE = "@ai-sdk/openai-compatible"
GATEWAY_KEY_VARIABLE = "OPENARTIFACT_GATEWAY_KEY"
#: The name of a model at a gateway: free text with slashes of its own, no provider in front (``ai-hub/deepseek-v4-flash-sovereign``).
GATEWAY_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,100}")
NAME_AT_GATEWAY = "a name such as ai-hub/model-name, without spaces"
#: The memory OpenCode's engine believes the machine has (1 GiB): half of the least an agent job gets (``floor_memory_mb`` of its profile).
HEAP_SIZE_BYTES = 1024 * 1024 * 1024
#: What OpenCode is told in every run, as the config it reads from the environment.
CONFIG = {"share": "disabled", "autoupdate": False}


def _part(event: dict[str, Any]) -> dict[str, Any]:
    part = event.get("part")
    return part if isinstance(part, dict) else {}


def key_variable(model: str) -> str:
    """The environment variable the provider of ``model`` reads its key from; :class:`AdapterError` for a provider not supported."""
    provider = model.partition("/")[0]
    if provider not in KEY_VARIABLES:
        raise AdapterError(
            f"The provider {provider} is not supported (one of {', '.join(KEY_VARIABLES)})"
        )
    return KEY_VARIABLES[provider]


def _gateway_model(task: AgentTask, model_key: str) -> str:
    """The reference of the model of the compatible provider (``custom-gateway/<name at the gateway>``), after what a gateway run needs is checked."""
    name = task.model
    if not name:
        raise AdapterError(
            f"The provider {COMPATIBLE} needs the name of the model at the gateway, such as ai-hub/model-name"
        )
    if GATEWAY_MODEL.fullmatch(name) is None:
        raise AdapterError(f"The name of the model at the gateway is {NAME_AT_GATEWAY}")
    if (
        task.relay
    ):  # the model server is the bridge to the relay, and the key is the token of the run
        if task.base_url:
            raise AdapterError(
                "A run through the relay has no address of its own: the relay is the model server"
            )
        if not model_key:
            raise AdapterError("A run through the relay needs the token of the run")
        return f"{GATEWAY_PROVIDER_ID}/{name}"
    if not task.base_url:
        raise AdapterError(f"The provider {COMPATIBLE} needs the address of the model server")
    check_url(task.base_url, "address of the model server")
    if not model_key:
        raise AdapterError(f"The provider {COMPATIBLE} needs a model key")
    return f"{GATEWAY_PROVIDER_ID}/{name}"


def _gateway_provider(task: AgentTask) -> dict[str, Any]:
    """The custom provider of the gateway for the config of the run. The key is a reference by the name of its variable, never its value."""
    name = str(task.model)
    address = (
        f"{relay_address()}/v1"  # (the bridge in the job, ADR-184, 5.4)
        if task.relay
        else check_url(str(task.base_url), "address of the model server")
    )
    return {
        GATEWAY_PROVIDER_ID: {
            "npm": GATEWAY_PACKAGE,
            "name": "Gateway",
            "options": {
                "baseURL": address,
                "apiKey": "{env:" + GATEWAY_KEY_VARIABLE + "}",
            },
            "models": {name: {"name": name}},
        }
    }


class OpenCodeAdapter:
    """OpenCode as an external agent."""

    name = CLI

    def build(self, task: AgentTask, *, model_key: str, git_token: str | None = None) -> JobSpec:
        most = limits.current().external_prompt_chars  # MAX_PROMPT_CHARS at the default sizes
        if not task.prompt.strip() or len(task.prompt) > most:
            raise AdapterError(f"The prompt is empty or longer than {most} characters")
        compatible = task.provider == COMPATIBLE
        if task.provider is not None and not compatible and task.provider not in KEY_VARIABLES:
            raise AdapterError(
                f"The provider {task.provider} is not supported (one of {', '.join([*KEY_VARIABLES, COMPATIBLE])})"
            )
        if compatible:
            model, variable = _gateway_model(task, model_key), GATEWAY_KEY_VARIABLE
        else:
            model = task.model or DEFAULT_MODEL
            if MODEL.fullmatch(model) is None:
                raise AdapterError("The model is provider/name, such as opencode/big-pickle")
            variable = key_variable(model)
        if not 1 <= task.timeout_seconds <= 3600:
            raise AdapterError("The time limit is 1 to 3600 seconds")
        if not model_key and not model.startswith("opencode/"):
            raise AdapterError(f"The provider {model.partition('/')[0]} needs a model key")
        if task.git is None and git_token is not None:
            raise AdapterError("A git token without a repository")
        if task.git is not None and task.git.push and not git_token:
            # a repository that is only read needs no token (a public one); pushing does (ADR-116, addendum 3)
            raise AdapterError("A repository run that pushes needs a git token")
        env = {
            "OPENCODE_DISABLE_AUTOUPDATE": "1",
            "BUN_JSC_forceRAMSize": str(HEAP_SIZE_BYTES),
        }
        config: dict[str, Any] = dict(CONFIG)
        if compatible:
            config["provider"] = _gateway_provider(task)
            if task.relay:
                # the relay refuses every model name but the run's (ADR-184, 7): OpenCode's small model (titles and the like) is the same model, so that no
                # other name is ever sent. OpenCode's own words (https://opencode.ai/v1/docs/config/, read 2026-12-14): small_model "configures a separate
                # model for lightweight tasks like title generation. By default, OpenCode tries to use a cheaper model if one is available from your
                # provider, otherwise it falls back to your main model"; this provider lists one model, but the choice is not left to the default. (The
                # schema of the newest docs, https://opencode.ai/config.json, marks the key deprecated; the installed CLIs, 1.18 and 1.19, are V1 and read it.)
                config["small_model"] = model
        elif task.base_url:  # the model server (a gateway) of the model's provider
            config["provider"] = {
                model.partition("/")[0]: {
                    "options": {"baseURL": check_url(task.base_url, "address of the model server")}
                }
            }
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps(config, separators=(",", ":"))
        if task.bare:
            env |= {
                "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
                "OPENCODE_PURE": "1",
                "OPENCODE_DISABLE_CLAUDE_CODE": "1",
                "OPENCODE_DISABLE_EXTERNAL_SKILLS": "1",
            }
        order: dict[str, Any] = {
            "version": 1,
            "cli": {
                "argv": [COMMAND, "run", "--format", "json", "-m", model, "--auto"],
                "version_argv": [COMMAND, "--version"],
                "env": env,
                "key_env": variable,
                "stdin": task.prompt,
                "cwd": REPOSITORY_DIRECTORY if task.git else WORKSPACE_DIRECTORY,
            },
            "git": _git_order(task.git) if task.git else None,
            "echo_last": {
                "type": "step_finish",
                "drop": [],
                "limit_bytes": limits.current().external_answer_bytes,
            },
        }
        if task.relay:  # the job script starts the bridge to the relay before the CLI (ADR-184)
            order["relay"] = relay_order()
        secrets: dict[str, str] = {}
        if model_key:
            secrets[MODEL_KEY_ENV] = model_key
        if git_token:
            secrets[GIT_TOKEN_ENV] = git_token
        return JobSpec(
            config=job_config(task),
            code=job_program(),
            context_json=json.dumps(order),
            env=secrets,
        )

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
        git: dict[str, Any] | None = None
        version: str | None = None
        current: list[str] = []
        finished = 0
        final: dict[str, Any] | None = None
        final_text = ""
        errors: list[dict[str, Any]] = []
        tokens: dict[str, int] = {}
        cost = 0.0
        for mark, event in _events(text):
            if mark == "OA-STEP":
                steps.append(event)
                if event.get("step") == "version":
                    version = _text(event.get("version"))
            elif mark == "OA-GIT":
                git = event
            elif mark == "OA-LAST":
                continue  # a repeat of the last step_finish, which is in the stream when nothing was cut
            elif event.get("type") == "step_start":
                current = []
            elif event.get("type") == "text":
                if isinstance(_part(event).get("text"), str):
                    current.append(_part(event)["text"])
            elif event.get("type") == "step_finish":
                finished += 1
                final, final_text = event, "".join(current)
                part = _part(event)
                for key, value in (part.get("tokens") or {}).items():
                    if isinstance(value, int) and not isinstance(value, bool):
                        tokens[key] = tokens.get(key, 0) + value
                if isinstance(part.get("cost"), (int, float)):
                    cost += float(part["cost"])
            elif event.get("type") == "error":
                errors.append(event)
        common: dict[str, Any] = {
            "cli_version": version,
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
        if errors:
            data = errors[-1].get("error")
            data = data if isinstance(data, dict) else {}
            inner = data.get("data")
            detail: dict[str, Any] = inner if isinstance(inner, dict) else {}
            message = str(detail.get("message") or data.get("name") or "OpenCode reported an error")
            return AgentResult(
                **common,
                text=message[:500],
                subtype=_text(data.get("name")),
                error=message[:500],
                error_kind="cli_error",
            )
        if final is None:
            return AgentResult(**common, error=_no_verdict(outcome, steps), error_kind="no_result")
        reason = _text(_part(final).get("reason"))
        return AgentResult(
            text=final_text,
            is_error=reason != "stop",
            subtype=reason,
            num_turns=finished,
            cost_usd=cost,
            usage=tokens,
            **common,
        )


def _no_verdict(outcome: JobOutcome, steps: list[dict[str, Any]]) -> str:
    """Why the CLI gave no verdict, in a sentence."""
    for failed in (
        s for s in reversed(steps) if s.get("ok") is False and s.get("step") != "version"
    ):
        if failed.get("error") == "not_installed":
            return "The CLI is not installed: run 'openartifact external install opencode' first"
        name = str(failed.get("step") or "step")
        return f"The {name} step failed: {str(failed.get('error') or 'no reason given')[:300]}"
    if outcome.out_of_memory:
        return OUT_OF_MEMORY
    quoted = outcome.stderr.tail.strip()[-STDERR_QUOTE:]
    return f"OpenCode printed no step_finish event (exit status {outcome.exit_code})" + (
        f": {quoted}" if quoted else ""
    )
