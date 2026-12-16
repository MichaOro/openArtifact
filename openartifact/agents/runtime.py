"""The agent runtime: what an agent node does, from the inputs of the run to the ``NodeResult``.

:func:`run_node` resolves the inputs from the run, fills the prompts, opens the tools and hands everything to the engine: the single
request with its time limits and retries (``agents/completion.py``) and the turn loop around it when tools are attached
(``agents/loop.py``: limits that end in a final answer, a conversation that does not grow without end, a note on calls that repeat,
events while it runs). The runtime writes nothing itself: the engine stores the result, and ``detail`` (the prompts as sent, every
attempt, every turn) is kept with the step only, never in the run context.

Without tools it is exactly one request, and no ``tools`` field is sent.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Mapping
from contextlib import AsyncExitStack
from typing import Any, Protocol

from openartifact.agents import client
from openartifact.agents.answer_format import AnswerRun, AnswerSink, fields_of, report_tool
from openartifact.agents.artifact_inputs import ArtifactInputError, artifact_values
from openartifact.agents.client import UNENCRYPTED_REFUSED, Endpoint
from openartifact.agents.completion import (  # noqa: F401 (the requests are part of the runtime's interface)
    BACKOFF_SECONDS,
    Attempt,
    Complete,
    OpenTools,
    Outcome,
    Sleep,
    run_completion,
)
from openartifact.agents.loop import (  # noqa: F401
    Candidate,
    Signal,
    TurnSink,
    run_turns,
    tools_used,
)
from openartifact.agents.render import (
    MappingError,
    RenderError,
    cut_input_warnings,
    fill,
    input_problems,
    parse_mapping,
    resolve_inputs,
)
from openartifact.agents.schemas import (
    AGENT_TOOL_RESULT_DEFAULT,
    ITERATIONS_DEFAULT,
    REQUEST_TIMEOUT_DEFAULT,
    RETRIES_DEFAULT,
)
from openartifact.agents.tools import Toolbox, ToolboxError
from openartifact.engine.artifact_runner import CommentsGateway
from openartifact.engine.context import RunView, unresolved_references
from openartifact.engine.error_kinds import ErrorKind
from openartifact.engine.results import NodeResult, failed
from openartifact.models import ProviderKind

#: Told while a node runs what happens in it (``signal(event, data)``: ``tool_call`` and ``turn``, see ``agents/loop.py``); the engine
#: hands the events on to the event bus, the runtime knows nothing of the bus.
AgentSignal = Signal


def endpoint_of(provider: Mapping[str, Any], api_key: str | None) -> Endpoint:
    """The endpoint of a frozen provider. The address of OpenRouter and of OpenCode Zen is fixed and never private; the address of
    another provider is just an address, a local one included."""
    fixed = client.fixed_address(str(provider.get("kind") or ""))
    if fixed is not None:
        return Endpoint(fixed, api_key, False)
    return Endpoint(str(provider.get("base_url") or ""), api_key, True)


def _fallback_of(frozen: Mapping[str, Any], api_key: str | None) -> Candidate | None:
    """The fallback model of a frozen agent (the second of its candidates), or ``None`` when it has none."""
    candidates = (frozen.get("settings") or {}).get("candidates") or []
    provider = frozen.get("fallback_provider")
    if len(candidates) < 2 or not isinstance(provider, dict):
        return None
    return Candidate(
        endpoint_of(provider, api_key),
        str(candidates[1]["model"]),
        {"id": provider["id"], "name": provider["name"], "kind": provider["kind"]},
    )


def _settings(frozen: Mapping[str, Any]) -> dict[str, Any]:
    settings = frozen.get("settings") or {}
    return {
        "system_prompt_enabled": bool(settings.get("system_prompt_enabled")),
        "temperature": settings.get("temperature"),
        "max_tokens": settings.get("max_tokens"),
        "request_timeout_seconds": settings.get("request_timeout_seconds")
        or REQUEST_TIMEOUT_DEFAULT,
        #: Not set (or 0): no time limit of the node. The assistant always stores its own (``assistant/config.py``).
        "total_timeout_seconds": settings.get("total_timeout_seconds") or None,
        "retries": RETRIES_DEFAULT if settings.get("retries") is None else settings["retries"],
        "max_iterations": settings.get("max_iterations") or ITERATIONS_DEFAULT,
        "token_budget": settings.get("token_budget"),
        "tool_result_chars": settings.get("tool_result_chars"),
        "repeat_hint_after": settings.get("repeat_hint_after"),
        "on_limit": settings.get("on_limit") or "wrap_up",
        "answer_format": settings.get("answer_format") or [],
    }


#: The settings of a frozen agent as the loop reads them (the assistant runs the loop without a node, card #268).
settings_of = _settings

NO_AGENT = "This execution has no agent for the node"
#: What the prompt of an agent gets, and only then, when its run started because the user answered the yes/no question it asked in an
#: earlier run (ADR-111). The answer itself is on the card: the agent reads it with its board tools.
ANSWERED_ADDENDUM = (
    "In an earlier run you asked a question, and the user has answered it. Read the answer (approved or rejected, and any text) with "
    "list_comments or list_open_questions before you go on; do not ask again about the same thing."
)


class StoredTurnSink(TurnSink, Protocol):
    """The sink of a node's rounds (``engine/agent_turns.py``): ``stored`` says every round written so far is kept, so the step may point
    to them instead of holding them itself, and ``visit`` is the number of this run of the node in the execution."""

    stored: bool
    visit: int | None


async def run_node(
    node: Mapping[str, Any],
    view: RunView,
    api_key: str | None,
    *,
    complete: Complete = client.complete,
    sleep: Sleep = asyncio.sleep,
    open_tools: OpenTools | None = None,
    comments: CommentsGateway | None = None,
    on_event: AgentSignal | None = None,
    turns: StoredTurnSink | None = None,
    fallback_api_key: str | None = None,
) -> NodeResult:
    """Run an agent node of a frozen pipeline: ``node["agent"]`` is what the snapshot resolved.
    ``open_tools`` opens the toolbox of the tools frozen with it (none: the agent has no tools); ``on_event`` is told what happens
    while the node runs (see :data:`AgentSignal`). ``turns`` keeps every round while the node runs (``engine/agent_turns.py``); the step then
    points to them (``detail["turns_visit"]``) instead of holding them a second time. ``fallback_api_key`` is the key of the provider of the
    fallback model, when the agent has one (ADR-173)."""
    frozen = node.get("agent")
    if not isinstance(frozen, dict):
        return failed(NO_AGENT, kind="invalid_input")
    identity = {
        "agent_id": frozen.get("agent_id"),
        "agent_version": frozen.get("version"),
    }
    if frozen.get("error"):
        return failed(str(frozen["error"]), kind="invalid_input", data=identity)
    provider, model = frozen["provider"], str(frozen["model"])
    settings = _settings(frozen)
    merged = frozen.get("settings") or {}
    detail: dict[str, Any] = {
        "agent": {"id": frozen["agent_id"], "name": frozen["name"], "version": frozen["version"]},
        "provider": {"id": provider["id"], "name": provider["name"], "kind": provider["kind"]},
        "model": model,
        "overrides": frozen.get("overrides") or {},
        "settings": settings,
        "inputs": [],
        "system_prompt": None,
        "user_prompt": None,
        "attempts": [],
        "turns": [],
    }
    data: dict[str, Any] = {
        **identity,
        "provider": provider["name"],
        "model": model,
        "usage": None,
        "finish_reason": None,
        "attempts": 0,
    }
    # only an agent with a fallback has the key: a later node reads whether the fallback answered (ADR-173)
    if _fallback_of(frozen, None) is not None:
        data["fallback_used"] = False

    def refuse(reason: str, kind: ErrorKind = "invalid_input") -> NodeResult:
        return failed(reason, kind=kind, data=data, detail=detail)

    try:
        mapping = parse_mapping(str((node.get("config") or {}).get("inputs") or ""))
    except MappingError as error:
        return refuse(f"Input mapping: {error}")
    specs = frozen.get("inputs") or []
    try:
        from_artifact = await artifact_values(specs, view, comments)
    except ArtifactInputError as error:
        return refuse(str(error))
    states = resolve_inputs(specs, mapping, view, artifact=from_artifact)
    detail["inputs"] = [s.model_dump() for s in states]
    if problems := input_problems(states):
        return refuse("; ".join(problems))
    messages: list[dict[str, str]] = []
    try:
        system = str(merged.get("system_prompt") or "")
        if settings["system_prompt_enabled"] and system.strip():
            detail["system_prompt"] = fill(system, states, view=view)
            messages.append({"role": "system", "content": detail["system_prompt"]})
        detail["user_prompt"] = fill(str(merged.get("user_prompt") or ""), states, view=view)
    except RenderError as error:
        return refuse(str(error))
    if not detail["user_prompt"].strip():
        return refuse("The user prompt is empty")
    # a reference that is still in a prompt was not resolved (card #209): the step says so, the model is not told it is a value
    detail["prompt_warnings"] = cut_input_warnings(states) + [
        f"reference {ref} was not resolved"
        for ref in unresolved_references(
            f"{detail['system_prompt'] or ''}\n{detail['user_prompt']}"
        )
    ]
    if node.get(
        "resumed_question"
    ):  # this run started because the user answered the agent's question (ADR-111): only then
        detail["user_prompt"] = f"{detail['user_prompt']}\n\n{ANSWERED_ADDENDUM}"
    messages.append({"role": "user", "content": detail["user_prompt"]})
    if (
        provider.get("kind") != ProviderKind.OPENROUTER
        and str(provider.get("base_url") or "").startswith("http://")
        and not provider.get("allow_http")
    ):
        return refuse(UNENCRYPTED_REFUSED, "refused")
    other = _fallback_of(frozen, fallback_api_key)
    if (
        other is not None
        and other.provider.get("kind") != ProviderKind.OPENROUTER
        and str(frozen["fallback_provider"].get("base_url") or "").startswith("http://")
        and not frozen["fallback_provider"].get("allow_http")
    ):
        return refuse(f"Fallback model: {UNENCRYPTED_REFUSED}", "refused")
    try:
        answer_fields = fields_of(settings["answer_format"])
    except ValueError as error:
        return refuse(f"Answer format: {error}")
    if answer_fields:
        detail["answer_format"] = answer_fields
    started = time.monotonic()  # the node's time limit covers opening the tools too
    async with AsyncExitStack() as stack:
        box = Toolbox([])
        if frozen.get("tools") and open_tools is not None:
            limit = settings["total_timeout_seconds"]
            try:
                async with asyncio.timeout(float(limit) if limit else None):
                    box = await stack.enter_async_context(open_tools())
            except ToolboxError as error:
                return refuse(str(error), "unavailable")
            except TimeoutError:
                return refuse(
                    f"The tools could not be opened within the time limit of {limit:g} s", "timeout"
                )
        # the box keeps a result as far as the model may read it (ADR-170); the loop cuts for the model at the same limit
        box.set_result_limit(settings["tool_result_chars"] or AGENT_TOOL_RESULT_DEFAULT)
        answer: AnswerRun | None = None
        if answer_fields:
            # the model reports its final answer through this tool (ADR-085): added to whatever tools the agent has
            sink = AnswerSink()
            answer = AnswerRun(
                answer_fields,
                sink,
                box.add(report_tool(answer_fields, sink)),
                str(node.get("name") or "NAME"),
            )
        result = await run_turns(
            started,
            endpoint_of(provider, api_key),
            model,
            messages,
            settings,
            box,
            data,
            detail,
            complete=complete,
            sleep=sleep,
            signal=(
                lambda event, payload: on_event(event, {"agent_node_id": node.get("id"), **payload})
            )
            if on_event
            else None,
            answer=answer,
            turns=turns,
            fallback=other,
        )
        if turns is not None and turns.stored and result.detail is not None and turns.visit:
            # the rounds are in the database, once: the step says where (the API puts them back when it is read)
            result.detail.pop("turns", None)
            result.detail["turns_visit"] = turns.visit
        later = getattr(box, "current_notes", None)
        if result.detail is not None and callable(later) and (notes := later()):
            result.detail["tool_notes"] = (
                notes  # what the tools did (a local copy was read) is known only now
            )
        return result
