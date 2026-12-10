"""The turn loop of an agent node: ask the model, run the tools its answer calls, send the results back, ask again.

This is the engine of an agent node, apart from the node itself (``agents/runtime.py`` resolves the inputs and the prompts and hands
the engine a ``NodeResult``) and from the single request (``agents/completion.py``: time limits and retries). It is driven by the
two stand-ins the tests use (``complete`` and ``sleep``) and by a :class:`Budget`; it knows neither the event bus nor the database.

**The limits are a loose safety net, not the way an agent is held in check** (the guards judge its health, ADR-060). A limit that
is reached - the iterations, the time of the node, the token budget - or a run that makes no progress (:data:`STALL_AFTER` identical
calls with identical results in a row) does not fail the node: the agent gets **one more request without tools** to write its answer
from what it has found (:func:`_wrap_up`), and the step passes with a note that the answer may be incomplete. The same happens when
a request fails for good after tools have run (a model that could not answer a large prompt in time): the last request is made from
a much shorter conversation. Only when that request fails too, the node fails, and says so.

**A fallback model** (ADR-173): an agent that names one is asked at the fallback when the main model cannot answer (:func:`switching`): after
its tries with a timeout, a network error, 408, 429 or 5xx, and at once with a used-up quota or credit. The same request is asked again, the
conversation goes on with the fallback for the rest of the step, and the limits of the node count over both models. A failure of the request
that no other model would cure (a refused request, a key that is not accepted) and the limits of the agent itself never switch.

**What the model reads** is a view of the conversation (``agents/context_window.py``): a tool result is cut at the node's
*tool result* limit, older rounds are shortened, so the prompt does not grow by everything every tool returned. The step keeps the
full result (up to 16 KiB).

**A call made over and over** gets a note for the model: from the n-th identical call in the run (the same tool with the same
arguments, whatever came in between; ``repeat_hint_after`` of the agent, default :data:`REPEAT_HINT_AFTER`, 0 is off) the model reads
a line of the system after the result. The note is not part of the result: the step keeps the result and its size as the tool gave them,
and the call carries the note as ``hint`` (the trace shows it). It blocks nothing. Whether a repetition is healthy (a web search of
ten different pages is not one, ten times the same file is) is the guard's to judge (``agent.repeat_total``).

While it runs the loop tells what happens through ``signal(event, data)`` - ``tool_call`` (a call of a tool node started and ended)
and ``turn`` (a request started and ended, with the start of the answer text and the tokens) - names, counts and states, never
arguments or results.
"""

from __future__ import annotations

import hashlib
import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from openartifact.agents.answer_format import REMINDER, AnswerRun, rendering
from openartifact.agents.client import Completion, Endpoint, is_too_long
from openartifact.agents.completion import Complete, Outcome, Sleep, run_completion
from openartifact.agents.context_window import (
    WRAP_UP_OLDER_CHARS,
    WRAP_UP_RESULT_CHARS,
    as_read,
    fingerprint,
    request_split,
    shape_messages,
)
from openartifact.agents.schemas import AGENT_TOOL_RESULT_DEFAULT
from openartifact.agents.tools import Toolbox, args_key
from openartifact.engine.context import NODE_OUTPUT_LIMIT_BYTES
from openartifact.engine.error_kinds import ErrorKind
from openartifact.engine.results import NodeResult, failed

#: What the loop tells while it runs: ``signal(event, data)``; the engine hands it on to the event bus.
Signal = Callable[[str, dict[str, Any]], None]


#: Where the loop hands every round while it works: ``sink(number, round)``, when the model has answered and again when the calls are done. It
#: never raises. The agent node keeps its rounds in ``engine/agent_turns.py``, the assistant in ``assistant/turn_log.py``; what else a sink
#: offers (the node's ``stored`` and ``visit``) is for its own user, the loop reads nothing but the call.
class TurnSink(Protocol):
    async def __call__(self, number: int, turn: dict[str, Any]) -> None: ...


#: The default of ``repeat_hint_after``: the identical call (same tool, same arguments) in the run from which the model reads a note.
REPEAT_HINT_AFTER = 3
#: Identical calls with identical results in a row after which the agent is asked to answer (no progress).
STALL_AFTER = 8
#: The most seconds one tool call may take (the time of the node, when less is left): a tool that does not answer becomes an error
#: text for the model, it does not hold the run until the time limit of the node.
TOOL_CALL_SECONDS = 300.0
#: What the final request may take beyond the time limit of the node (seconds, or the request timeout when that is less).
WRAP_UP_GRACE_SECONDS = 120.0
#: The share of the time limit after which a node starts no new tool call and asks for its answer (only with a time limit set, and
#: not with *On limit: Fail*). The final request needs time of its own: a model that writes a long answer takes tens of seconds, and
#: the card #264 run lost 75 rounds of work because its last request ran into the limit. A fifth of the time is room for that
#: request and one retry, and still leaves four fifths for the work; a smaller reserve is lost to one slow request, a larger one
#: cuts healthy runs short.
ANSWER_RESERVE_SHARE = 0.8
#: How much of the answer text a ``turn`` event carries.
EVENT_TEXT_CHARS = 300

WRAP_UP_PROMPT = (
    "You have reached {reason}. Do not call any tool now. Write your final answer now, with what you have found so far, "
    "and say clearly what is still missing or uncertain."
)
FAILED_PROMPT = (
    "The last request could not be answered ({error}). Do not call any tool now. Answer with what you have found so far, "
    "and say clearly what is still missing or uncertain."
)
ANSWER_WRAP_UP_PROMPT = (
    "You have reached {reason}. Give your final answer now by calling the tool {tool} with what you have found so far "
    "(use the fields for what is missing or uncertain as far as they allow). Do not call any other tool."
)
ANSWER_FAILED_PROMPT = (
    "The last request could not be answered ({error}). Give your final answer now by calling the tool {tool} with what you have "
    "found so far. Do not call any other tool."
)
REPEAT_NOTE = (
    "You have made exactly this call {count} times in this run; the result has not changed."
)
#: The notices of the progress of a run (:func:`progress_rounds`): the model reads them after the result of a round, relative to the
#: iteration limit of its node. They never ask it to give up: it is told where it is and what to do when it has what it needs.
PROGRESS_NOTE = (
    "Progress: round {round} of {limit}. If you already have what you need, write your answer now; "
    "if something is missing, say so in the answer."
)
PROGRESS_LAST_NOTE = (
    "Progress: round {round} of {limit}, the last round whose tool calls are run. Write your answer now from what you have and "
    "name what is missing; a tool call in your next reply is not run."
)
#: The shares of the iteration limit after which the model reads a progress notice (the last round before the limit comes besides).
PROGRESS_SHARES = (0.5, 0.8)
#: What ``data["limit_reached"]`` of the step says for the error kind of the limit that ended the work.
LIMIT_NAMES: dict[str | None, str] = {
    "iterations_limit": "iterations",
    "budget_time": "time",
    "budget_tokens": "tokens",
    "stalled": "no_progress",
}


def progress_rounds(limit: int) -> dict[int, bool]:
    """The rounds after which the model reads a progress notice, for a node with ``limit`` iterations: ``{round: is_last}``.

    The tools of a round run only while it is below the limit (the request at the limit that calls a tool ends in the final request
    without tools), so the last round whose tools run is ``limit - 1``: its notice is the last one and tells the model so. The others come
    after :data:`PROGRESS_SHARES` of the limit (rounded up), each only below the last one and never twice in a round. No notice comes before the
    second round, so a limit of 1 or 2 has none (the one round of a limit of 2 is too early to say anything)."""
    last = limit - 1
    if last < 2:
        return {}
    found = {
        number: False
        for number in (math.ceil(limit * share) for share in PROGRESS_SHARES)
        if 2 <= number < last
    }
    found[last] = True
    return dict(sorted(found.items()))


def tools_used(turns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What each tool node was asked, from the turns of a run: ``[{"node": id, "name": ..., "calls": n, "errors": m}]`` in the order
    the nodes were first used. Calls of records without a tool node (before this was kept) are left out."""
    found: dict[str, dict[str, Any]] = {}
    for turn in turns:
        for call in turn.get("tool_calls") or []:
            node = str(call.get("node_id") or "")
            if not node:
                continue
            entry = found.setdefault(
                node, {"node": node, "name": call.get("node_name") or "", "calls": 0, "errors": 0}
            )
            entry["calls"] += 1
            entry["errors"] += 1 if call.get("error") else 0
    return list(found.values())


def summed(
    total: dict[str, int | None] | None, usage: dict[str, int | None]
) -> dict[str, int | None]:
    """Usage of all turns: a number the provider never sent stays ``None``."""
    if total is None:
        return dict(usage)
    return {
        key: None
        if total.get(key) is None and value is None
        else (total.get(key) or 0) + (value or 0)
        for key, value in usage.items()
    }


@dataclass
class Budget:
    """The limits of one node run. ``reason`` says which one is reached, in words for the note and the step."""

    #: The time limit of the node; ``None``: no limit (the default).
    total_seconds: float | None
    iterations: int
    tokens: int | None
    started: float
    #: Whether the time before the limit is reserved for the answer (:data:`ANSWER_RESERVE_SHARE`); not with *On limit: Fail*.
    reserve: bool = True

    def left(self) -> float:
        if self.total_seconds is None:
            return math.inf
        return self.total_seconds - (time.monotonic() - self.started)

    def in_reserve(self) -> bool:
        """Whether the time for the answer has begun: no new tool call is started from now on."""
        if self.total_seconds is None or not self.reserve:
            return False
        return time.monotonic() - self.started >= self.total_seconds * ANSWER_RESERVE_SHARE

    def limit(self, turns: int, tokens_used: int) -> tuple[str, ErrorKind] | None:
        """The limit that is reached after ``turns`` requests and ``tokens_used`` tokens, in words and as an error kind (ADR-112), or ``None``."""
        if turns >= self.iterations:
            return f"the limit of {self.iterations} iterations", "iterations_limit"
        if self.total_seconds is not None and self.left() <= 0:
            return f"the time limit of {self.total_seconds:g} s", "budget_time"
        if self.total_seconds is not None and self.in_reserve():
            share = round(ANSWER_RESERVE_SHARE * 100)
            return (
                f"the time reserved for the answer (the last {100 - share} % of the time limit of {self.total_seconds:g} s)",
                "budget_time",
            )
        if self.tokens is not None and tokens_used >= self.tokens:
            return f"the token budget of {self.tokens} tokens", "budget_tokens"
        return None

    def reason(self, turns: int, tokens_used: int) -> str | None:
        """The limit that is reached after ``turns`` requests and ``tokens_used`` tokens, in words, or ``None``."""
        found = self.limit(turns, tokens_used)
        return found[0] if found else None


@dataclass(frozen=True)
class Candidate:
    """The model an agent turns to when its main model cannot answer: where to ask, which model, and the provider as the step shows it
    (``{"id", "name", "kind"}``)."""

    endpoint: Endpoint
    model: str
    provider: dict[str, Any]


def switching(outcome: Outcome) -> bool:
    """Whether the failed request of the main model is one another model may cure: a failure that can pass (a timeout, a network error, 408,
    429, 5xx) after the tries the model had, or a used-up quota or credit (which is not tried again). A refused request (400), a key that is not
    accepted (401, 403) and an address the node may not reach would fail at the other model for the same reason: they end the step."""
    return outcome.completion is None and (
        outcome.quota or (outcome.transient and outcome.kind in ("timeout", "unavailable"))
    )


def _clip(text: str | None, size: int = EVENT_TEXT_CHARS) -> str:
    cleaned = " ".join((text or "").split())
    return cleaned if len(cleaned) <= size else cleaned[: size - 1].rstrip() + "…"


async def run_turns(
    started: float,
    endpoint: Endpoint,
    model: str,
    messages: list[dict[str, Any]],
    settings: dict[str, Any],
    box: Toolbox,
    data: dict[str, Any],
    detail: dict[str, Any],
    *,
    complete: Complete,
    sleep: Sleep,
    signal: Signal | None = None,
    answer: AnswerRun | None = None,
    turns: TurnSink | None = None,
    fallback: Candidate | None = None,
) -> NodeResult:
    """The turns of the node (see the module docstring). ``messages`` is the whole conversation and grows; ``detail`` and ``data``
    are filled for the step. With ``answer`` (the answer format, ADR-085) the node ends with a checked document the model reported
    through the report tool, not with free text. With ``turns`` every round is handed on when it is made (the model has answered) and
    when its tool calls are done, so a stop or a crash in between loses nothing (card #430). With ``fallback`` the request of the main model that
    fails for a reason :func:`switching` names is asked again at the fallback, and the step goes on there (see the module docstring)."""
    total = (
        float(settings["total_timeout_seconds"]) if settings.get("total_timeout_seconds") else None
    )
    budget = Budget(
        total,
        int(settings["max_iterations"]) if box else 1,
        settings.get("token_budget"),
        started,
        reserve=settings.get("on_limit") != "fail",
    )
    result_chars = int(settings.get("tool_result_chars") or AGENT_TOOL_RESULT_DEFAULT)
    schemas = box.schemas() if box else None
    attempts: list[dict[str, Any]] = []
    hints: dict[str, str] = {}
    notes: list[str] = list(
        getattr(box, "notes", ()) or ()
    )  # a wanted tool the server does not have
    if notes:
        detail["tool_notes"] = list(notes)
    notes += (
        detail.get("prompt_warnings") or []
    )  # kept in the step even when the run ends in an error
    hint_after = settings.get("repeat_hint_after")
    hint_after = REPEAT_HINT_AFTER if hint_after is None else int(hint_after)
    made: dict[str, int] = {}  # how often each call (tool and arguments) was made in this run
    state: dict[str, Any] = {
        "last": None,
        "repeats": 0,
        "same_result": 0,
        "last_result": None,
        "reminded": False,
        "request_kind": "unavailable",  # the error kind of the last request that failed (ADR-112)
        "limit": None,  # which limit ended the work (a key of :data:`LIMIT_NAMES`), ``None``: none did
        "at": 0,  # which model is asked: 0 the main model, 1 the fallback (once switched, for the rest of the step)
        "compact": False,  # the fallback could not take the conversation as the main model reads it: it reads the short view
        "spent": False,  # the request that failed was asked at both models: nothing more to ask
    }
    main = Candidate(
        endpoint, model, dict(detail.get("provider") or {"name": data.get("provider")})
    )
    chain = [main, fallback] if fallback is not None else [main]
    skipped: list[
        dict[str, Any]
    ] = []  # the models that did not answer and why (``data["fallback"]``)

    def named(candidate: Candidate) -> str:
        return f"{candidate.provider.get('name')}/{candidate.model}"

    def tell(event: str, payload: dict[str, Any]) -> None:
        if signal is not None:
            signal(event, payload)

    async def persist(asked: list[dict[str, Any]] | None = None) -> None:
        """Hand the latest round to the sink: as the model read the results (cut as for it), with the fingerprints and sizes the guards read,
        and, for the first round, the prompts (the step has them only when it ends)."""
        if turns is None or not detail["turns"]:
            return
        number = len(detail["turns"])
        turn = dict(detail["turns"][-1])
        turn["tool_calls"] = [
            {
                **call,
                "result": as_read(str(call.get("result") or ""), result_chars),
                "result_cut": int(call.get("result_chars") or 0) > result_chars,
            }
            for call in turn["tool_calls"]
        ]
        if asked is not None:
            turn["asked"] = asked
        if number == 1:
            turn["prompts"] = {
                "system": detail.get("system_prompt"),
                "user": detail.get("user_prompt"),
            }
        await turns(number, turn)

    def finish(result: NodeResult) -> NodeResult:
        detail["attempts"] = attempts
        detail["duration_ms"] = round((time.monotonic() - started) * 1000)
        data["attempts"] = len(attempts)
        data["iterations"] = len(detail["turns"])
        data["max_iterations"] = budget.iterations
        data["limit_reached"] = LIMIT_NAMES.get(state["limit"])
        if used := tools_used(detail["turns"]):
            data["tools"] = (
                used  # the step says which tool nodes were used and how often (the flow shows their state)
            )
        if answer is not None:
            detail["answer"] = {
                "tool": answer.tool,
                "calls": answer.sink.calls,
                "refused": answer.sink.refused,
                "document": answer.sink.document,
            }
        result.duration = time.monotonic() - started
        return result

    def fail(reason: str, kind: ErrorKind) -> NodeResult:
        return finish(failed(reason, kind=kind, data=data, detail=detail))

    def used_tokens() -> int:
        return int((data["usage"] or {}).get("total_tokens") or 0)

    def compact(view: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The conversation as the final request after a limit reads it: results cut short, older rounds shorter still."""
        return shape_messages(
            view,
            result_chars=min(result_chars, WRAP_UP_RESULT_CHARS),
            older_chars=WRAP_UP_OLDER_CHARS,
            hints=None,
        )

    def read_view() -> list[dict[str, Any]]:
        """What the model that is asked reads of ``messages``."""
        view = shape_messages(messages, result_chars=result_chars, hints=hints)
        return compact(view) if state["compact"] else view

    async def ask(
        view: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None,
        allowed: float,
        limit: float | None,
        wrap_up: str | None = None,
    ) -> Completion | None:
        """One request (one turn of the step); ``None`` when it failed, the error is in the turn. The request that the main model cannot answer
        is asked again at the fallback within the time that is left of ``allowed`` (:func:`switching`)."""
        number = len(detail["turns"]) + 1
        begun = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        tell(
            "turn",
            {"state": "started", "turn": number, **({"wrap_up": wrap_up} if wrap_up else {})},
        )
        clock = time.monotonic()
        tries: list[tuple[Candidate, Outcome]] = []

        async def request(asking: list[dict[str, Any]]) -> Outcome:
            candidate = chain[state["at"]]
            outcome = await run_completion(
                candidate.endpoint,
                candidate.model,
                asking,
                temperature=settings["temperature"],
                max_tokens=settings["max_tokens"],
                request_timeout=settings["request_timeout_seconds"],
                total_timeout=max(allowed - (time.monotonic() - clock), 0.0),
                limit=limit,
                retries=settings["retries"],
                complete=complete,
                sleep=sleep,
                tools=tools,
                quota_stops=state["at"] == 0 and fallback is not None,
            )
            tries.append((candidate, outcome))
            return outcome

        outcome = await request(view)
        if (
            state["at"] == 0
            and fallback is not None
            and switching(outcome)
            and allowed - (time.monotonic() - clock) > 0
        ):
            # the time of the node is one clock: the fallback gets what the main model left
            state["at"] = 1
            skipped.append(
                {
                    "provider": main.provider.get("name"),
                    "model": main.model,
                    "error_kind": outcome.kind,
                    "reason": outcome.error,
                }
            )
            data["fallback"] = detail["fallback"] = skipped  # also when the fallback fails too
            data["fallback_used"] = True
            outcome = await request(view)
        if (
            outcome.completion is None
            and state["at"] == 1
            and is_too_long(outcome.http_status, outcome.error or "")
        ):
            # the fallback has a smaller context window: ask again from the short view, which every later request of the step reads too
            shorter = compact(view)
            state["compact"] = True
            if shorter != view and allowed - (time.monotonic() - clock) > 0:
                outcome = await request(shorter)
            if outcome.completion is None and is_too_long(outcome.http_status, outcome.error or ""):
                outcome.error = (
                    f"The conversation does not fit the context window of the fallback model, also not shortened "
                    f"({outcome.error})"
                )
        turn: dict[str, Any] = {
            "started_at": begun,
            "attempts": [
                {**a.to_data(), **({"model": named(c)} if fallback is not None else {})}
                for c, o in tries
                for a in o.attempts
            ],
            "text": None,
            "finish_reason": None,
            "tool_calls": [],
            # what this request consisted of (an estimate from the messages: numbers only, ADR-037 addendum)
            "split": request_split(view, tools),
        }
        if fallback is not None:
            turn["provider"], turn["model"] = (
                chain[state["at"]].provider.get("name"),
                chain[state["at"]].model,
            )
        if wrap_up:
            turn["wrap_up"] = wrap_up
        detail["turns"].append(turn)
        attempts.extend(turn["attempts"])
        if outcome.completion is None:
            data["status"] = outcome.http_status
            turn["error"] = outcome.error or "The request failed"
            if skipped:  # the fallback was asked: the step names both models and what each said
                turn["error"] = (
                    f"main {skipped[0]['provider']}/{skipped[0]['model']}: {skipped[0]['reason']}; "
                    f"fallback {named(chain[1])}: {turn['error']}"
                )
            state["spent"] = len({id(c) for c, _ in tries}) > 1
            state["request_kind"] = outcome.kind or "unavailable"
            tell("turn", {"state": "finished", "turn": number, "error": _clip(turn["error"], 200)})
            await persist()
            return None
        if (
            state["at"] == 1
        ):  # the fallback answered: the step says so and which model the main one did not
            detail["provider"], detail["model"] = chain[1].provider, chain[1].model
            data["provider"], data["model"] = chain[1].provider.get("name"), chain[1].model
        done = outcome.completion
        turn["text"], turn["finish_reason"] = done.text, done.finish_reason
        # the tokens of this round: the Execution Trace shows them per round
        turn["tokens"] = done.usage().get("total_tokens")
        turn["prompt_tokens"] = done.prompt_tokens
        turn["completion_tokens"] = done.completion_tokens
        if done.cached_tokens is not None:  # only when the provider said so: no 0 is made up
            turn["cached_tokens"] = done.cached_tokens
        data["usage"] = detail["usage"] = summed(data["usage"], done.usage())
        data["finish_reason"] = detail["finish_reason"] = done.finish_reason
        tell(
            "turn",
            {
                "state": "finished",
                "turn": number,
                "text": _clip(done.text),
                "finish_reason": done.finish_reason,
                "tokens": done.usage().get("total_tokens"),
                "prompt_tokens": done.prompt_tokens,
                "completion_tokens": done.completion_tokens,
                **({"cached_tokens": done.cached_tokens} if done.cached_tokens is not None else {}),
                "split": turn["split"],
                "total_tokens": data["usage"].get("total_tokens") if data["usage"] else None,
                "tool_calls": len(done.tool_calls),
            },
        )
        await persist(
            [{"tool": c.name, "args_key": args_key(c.arguments)} for c in done.tool_calls]
        )
        return done

    async def limit_reached(reason: str, kind: ErrorKind) -> NodeResult:
        """A limit ended the loop. With the setting *On limit: Fail* (ADR-112) the step fails with the kind of the limit and no further request is
        made (no more tokens); otherwise (today's behaviour) the agent answers from what it has found."""
        state["limit"] = kind
        if settings.get("on_limit") == "fail":
            said = f"{reason[:1].upper()}{reason[1:]}"
            return fail(said if kind == "stalled" else f"{said} was reached", kind)
        return await wrap_up(reason)

    async def wrap_up(reason: str, failure: str | None = None) -> NodeResult:
        """The final request without tools, from a shortened conversation: the agent answers from what it has found. ``reason`` is
        the limit that was reached; ``failure`` is the error of a request that could not be answered (then there is no limit)."""
        view = shape_messages(
            messages,
            result_chars=min(result_chars, WRAP_UP_RESULT_CHARS),
            older_chars=WRAP_UP_OLDER_CHARS,
            hints=None,
        )
        if answer is not None:
            asked = (
                ANSWER_FAILED_PROMPT.format(error=_clip(failure, 200), tool=answer.tool)
                if failure
                else ANSWER_WRAP_UP_PROMPT.format(reason=reason, tool=answer.tool)
            )
        else:
            asked = (
                FAILED_PROMPT.format(error=_clip(failure, 200))
                if failure
                else WRAP_UP_PROMPT.format(reason=reason)
            )
        view.append({"role": "user", "content": asked})
        grace = min(float(settings["request_timeout_seconds"]), WRAP_UP_GRACE_SECONDS)
        allowed = max(budget.left(), grace)
        what = "a failed request" if failure else reason
        done = await ask(
            view,
            tools=box.schemas(only=answer.tool) if answer is not None else None,
            allowed=allowed,
            limit=allowed,
            wrap_up=what,
        )
        cause = (
            f"A request failed ({_clip(failure, 200)})"
            if failure
            else f"{reason[:1].upper()}{reason[1:]} was reached"
        )
        if done is None:
            last = detail["turns"][-1].get("error") or "the request failed"
            return fail(
                f"{cause}, and the final answer could not be written: {last}", state["request_kind"]
            )
        if answer is not None:
            # the final request offered the report tool only: its call is the answer (one try, no repair here)
            reported = next((c for c in done.tool_calls if c.name == answer.tool), None)
            if reported is None:
                return fail(
                    f"{cause}, and the agent did not report a result with the tool {answer.tool}",
                    "result_missing",
                )
            await report(done, reported)
            if answer.sink.document is None:
                return fail(
                    f"{cause}, and the answer did not fit the answer format: "
                    + "; ".join((answer.sink.refused or [["it was not accepted"]])[-1]),
                    "result_invalid",
                )
            notes.append(
                f"{cause[:1].lower()}{cause[1:]}: this answer was reported from what the agent had found by then and may be incomplete"
            )
            return conclude_answer()
        if not done.text.strip():
            return fail(f"{cause}, and the model wrote no final answer", "result_missing")
        notes.append(
            f"{cause[:1].lower()}{cause[1:]}: this answer was written without tools from what the agent had found by then and may be incomplete"
        )
        return conclude(done)

    def conclude_answer() -> NodeResult:
        """The step ends with the document the model reported (ADR-085): its fields are the node's data, its text the output."""
        assert answer is not None and answer.sink.document is not None
        document = answer.sink.document
        data.update(document)
        data["repaired"] = answer.sink.repaired
        data["answer_calls"] = answer.sink.calls
        if answer.sink.repaired:
            notes.append("the answer was corrected once: " + "; ".join(answer.sink.refused[0]))
        files = answer.sink.files
        if files:
            # a text that does not fit the document is a file of the node (ADR-142): the step lists it, never shows its text
            listed: list[dict[str, Any]] = [
                {
                    "path": f.path,
                    "size": len(f.content.encode("utf-8")),
                    "sha256": hashlib.sha256(f.content.encode("utf-8")).hexdigest(),
                }
                for f in files
            ]
            data.setdefault("files", listed)  # a field called files stays what the model reported
            detail["files"] = listed
            notes.append(
                f"{'a text does' if len(files) == 1 else 'texts do'} not fit the answer the run keeps, so "
                f"{'it is the file' if len(files) == 1 else 'they are the files'} "
                + ", ".join(f"{f.path} (${{node:{answer.name}.file:{f.path}}})" for f in files)
                + " of this node and the field names the file"
            )
        result = NodeResult(
            "pass",
            output=rendering(document),
            reason=("Note: " + "; ".join(notes)) if notes else None,
            data=data,
            detail=detail,
        )
        result.files = list(files)
        return finish(result)

    async def report(done: Completion, call: Any) -> None:
        """Run the call of the report tool of the last request (the final one: no more tools follow) and keep it in the step."""
        assert answer is not None
        before = answer.sink.calls
        record = await box.call_within(
            call.id, call.name, call.arguments, min(max(budget.left(), 0.0), TOOL_CALL_SECONDS)
        )
        if record.error and answer.sink.calls == before:
            answer.sink.refuse(
                record.result
            )  # the arguments were no JSON object: the tool never saw the call
        detail["turns"][-1]["tool_calls"].append(call_data(call, record))
        await persist()

    def call_data(call: Any, record: Any) -> dict[str, Any]:
        """A call as the step keeps it: what the tool node returned, and the fingerprint of the arguments (the same as the guards' facts)
        and the length of the result (a guard sees these, never the texts)."""
        return {
            **record.to_data(),
            "args_key": args_key(call.arguments),
            "result_chars": len(record.result),
        }

    def conclude(done: Completion) -> NodeResult:
        if not done.text.strip():
            return fail(
                "The model returned no text"
                + (f" (finish reason: {done.finish_reason})" if done.finish_reason else ""),
                "result_missing",
            )
        if done.finish_reason == "length":
            notes.append("the model stopped at its token limit, the answer may be incomplete")
        if len(done.text.encode("utf-8")) > NODE_OUTPUT_LIMIT_BYTES:
            notes.append(
                f"the answer is longer than the {NODE_OUTPUT_LIMIT_BYTES // 1024} KiB the run context "
                "keeps: later nodes read its beginning, the step keeps all of it"
            )
        return finish(
            NodeResult(
                "pass",
                output=done.text,
                reason=("Note: " + "; ".join(notes)) if notes else None,
                data=data,
                detail=detail,
            )
        )

    def watch(
        call_id: str, name: str, arguments: str, result: str, entry: dict[str, Any]
    ) -> str | None:
        """Count a call that repeats; the reason when the run makes no progress. The note for the model is kept with the call (``entry``)."""
        key = fingerprint(name, arguments)
        made[key] = made.get(key, 0) + 1
        if hint_after > 0 and made[key] >= hint_after:
            hints[call_id] = entry["hint"] = REPEAT_NOTE.format(count=made[key])
            entry["repeats"] = made[key]  # the trace says it in the language of the user
        if key == state["last"]:
            state["repeats"] += 1
            state["same_result"] = state["same_result"] + 1 if result == state["last_result"] else 0
        else:
            state.update(last=key, repeats=1, same_result=0)
        state["last_result"] = result
        if state["same_result"] + 1 >= STALL_AFTER:
            return (
                f"no progress: the same call with the same result {state['repeats']} times in a row"
            )
        return None

    while True:
        done = await ask(
            read_view(),
            tools=schemas,
            allowed=budget.left(),
            limit=total,
        )
        if done is None:
            error = detail["turns"][-1]["error"]
            if not state["spent"] and any(t["tool_calls"] for t in detail["turns"][:-1]):
                # tools have run: do not lose what they found, write the answer from a shorter conversation
                return await wrap_up("a request that failed", failure=error)
            return fail(error, state["request_kind"])
        if not done.tool_calls:
            if answer is None:
                return conclude(done)
            # the answer format asks for the tool: a text answer gets one reminder, then the step fails
            if state["reminded"]:
                return fail(
                    f"The agent did not report a result: it answered in text although its answer format asks for the tool {answer.tool}",
                    "result_missing",
                )
            state["reminded"] = True
            messages.append({"role": "assistant", "content": done.text.strip() or "(no answer)"})
            messages.append({"role": "user", "content": REMINDER.format(tool=answer.tool)})
            continue
        reporting = answer is not None and any(c.name == answer.tool for c in done.tool_calls)
        if (len(detail["turns"]) >= budget.iterations or budget.in_reserve()) and not reporting:
            found = budget.limit(len(detail["turns"]), used_tokens())
            return await limit_reached(*(found or ("the iteration limit", "iterations_limit")))
        messages.append(
            {
                "role": "assistant",
                "content": done.text or None,
                "tool_calls": [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {"name": c.name, "arguments": c.arguments},
                    }
                    for c in done.tool_calls
                ],
            }
        )
        turn = detail["turns"][-1]
        stalled: str | None = None
        progress = progress_rounds(budget.iterations).get(len(detail["turns"]))
        if progress is not None:  # the trace says it in the language of the user
            turn["progress"] = {
                "round": len(detail["turns"]),
                "of": budget.iterations,
                "last": progress,
            }
        try:
            for call in done.tool_calls:
                node_id, node_name = box.node_of(call.name)
                number = len(detail["turns"])
                base = {
                    "tool_node_id": node_id,
                    "tool_node_name": node_name,
                    "tool": call.name,
                    "turn": number,
                    "args_key": args_key(
                        call.arguments
                    ),  # a hash: the guards tell the same call from the same tool for other things
                }
                if node_id:
                    tell("tool_call", {"state": "started", **base})
                reports = answer is not None and call.name == answer.tool
                seen = answer.sink.calls if answer is not None else 0
                record = await box.call_within(
                    call.id,
                    call.name,
                    call.arguments,
                    min(max(budget.left(), 0.0), TOOL_CALL_SECONDS),
                )
                if reports and answer is not None and record.error and answer.sink.calls == seen:
                    answer.sink.refuse(
                        record.result
                    )  # the arguments were no JSON object: the tool never saw the call
                if node_id:
                    tell(
                        "tool_call",
                        {
                            "state": "finished",
                            **base,
                            "ok": not record.error,
                            "duration_ms": record.duration_ms,
                        },
                    )
                turn["tool_calls"].append(call_data(call, record))
                messages.append({"role": "tool", "tool_call_id": call.id, "content": record.result})
                if answer is not None and reports:
                    if answer.sink.document is not None:
                        return (
                            conclude_answer()
                        )  # the checked answer ends the node: no further request
                    if len(answer.sink.refused) >= 2:
                        return fail(
                            "The answer did not fit the answer format, also after one correction: "
                            + "; ".join(answer.sink.refused[-1]),
                            "result_invalid",
                        )
                stalled = (
                    watch(call.id, call.name, call.arguments, record.result, turn["tool_calls"][-1])
                    or stalled
                )
        finally:
            await (
                persist()
            )  # also when a stop or an error interrupts the calls: what they gave so far is kept
        if progress is not None:
            # on the result of the last call of the round, after the note of a repeated call when it has one; the result itself stays
            note = (PROGRESS_LAST_NOTE if progress else PROGRESS_NOTE).format(
                round=len(detail["turns"]), limit=budget.iterations
            )
            last_id = done.tool_calls[-1].id
            hints[last_id] = f"{hints[last_id]} {note}" if last_id in hints else note
        if stalled:
            return await limit_reached(stalled, "stalled")
        if found := budget.limit(len(detail["turns"]), used_tokens()):
            return await limit_reached(*found)
