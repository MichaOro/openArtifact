"""The switch to the fallback model of an agent (ADR-173): which failures of the main model turn the request over to the fallback, what the
limits of the node count over both models, what the step records, and everything that must stay as it was (a step without a fallback)."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import pytest

from openartifact.agents.client import Completion, Endpoint, ProviderError, ToolCall, status_error
from openartifact.agents.resolve import ProviderInfo, freeze
from openartifact.agents.runtime import run_node
from openartifact.agents.schemas import AgentConfig, InputSpec
from tests.test_agent_loop import Recorder, _asks, _box
from tests.test_agent_runtime import OK, VIEW

MAIN = "Local/main"
BACKUP = "Backup/backup"
ANSWER = Completion("From the fallback", "stop", 5, 2, 7, 200)
TOOL = {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}
FORMAT = [{"name": "verdict", "type": "choice", "required": True, "choices": ["ship", "fix"]}]


def _timeout() -> TimeoutError:
    return TimeoutError()


def _down(status: int = 503, text: str = "down") -> ProviderError:
    return ProviderError(
        f"HTTP {status}: {text}", status=status, transient=status in (408, 429) or status >= 500
    )


def _refused(status: int, text: str = "no") -> ProviderError:
    return status_error(status, {"error": {"message": text}})


def _providers() -> dict[str, ProviderInfo]:
    def info(pid: str, name: str, model: str, default: bool) -> ProviderInfo:
        return ProviderInfo(
            pid,
            "openai_compatible",
            name,
            f"https://{pid}.example/v1",
            f"KEY_{pid}",
            True,
            model,
            default,
            frozenset({model}),
        )

    return {"p1": info("p1", "Local", "main", True), "p2": info("p2", "Backup", "backup", False)}


def _frozen(*, fallback: bool = True, tools: bool = False, **settings: Any) -> dict[str, Any]:
    second: dict[str, Any] = (
        {"fallback_provider_id": "p2", "fallback_model": "backup"} if fallback else {}
    )
    config = AgentConfig(
        user_prompt="Ticket: ${input.ticket}",
        inputs=[InputSpec(name="ticket", required=True)],
        provider_id="p1",
        model="main",
        **second,
        **{"retries": 1, **settings},
    ).model_dump()
    agent = {"id": "a1", "name": "Triage", "active": True, "version": 1, "config": config}
    node_config = {"agent_id": "a1", "inputs": "ticket = ${var.ticket}"}
    frozen = freeze(agent, node_config, _providers())
    assert frozen["error"] is None, frozen["error"]
    if tools:
        frozen["tools"] = [
            {
                "node_id": "t1",
                "name": "Weather",
                "kind": "http_tool",
                "tool_name": "weather",
                "config": {},
            }
        ]
    return {"id": "n1", "name": "Ask", "kind": "agent", "config": node_config, "agent": frozen}


Outcomes = list[Any]


class Played:
    """A stand-in for ``client.complete`` that plays each model of the agent on its own: ``script[model]`` holds what its next requests do (an
    exception is raised, a ``Completion`` is returned, a function is called with the messages), the requests and the waits are recorded."""

    def __init__(self, **script: Outcomes) -> None:
        self.script = {model: list(plays) for model, plays in script.items()}
        self.calls: list[dict[str, Any]] = []
        self.waits: list[float] = []

    @property
    def models(self) -> list[str]:
        return [call["model"] for call in self.calls]

    async def complete(
        self, endpoint: Endpoint, model: str, messages: Any, **more: Any
    ) -> Completion:
        self.calls.append(
            {"model": model, "key": endpoint.api_key, "messages": list(messages), **more}
        )
        play = self.script[model].pop(0)
        if isinstance(play, Exception):
            raise play
        if callable(play):
            play = play(messages)
            if isinstance(play, Exception):
                raise play
        return play  # type: ignore[no-any-return]

    async def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)


async def _run(played: Played, node: dict[str, Any] | None = None, **more: Any) -> Any:
    return await run_node(
        node or _frozen(),
        VIEW,
        "key-main",
        complete=played.complete,
        sleep=played.sleep,
        fallback_api_key="key-backup",
        **more,
    )


# -- what switches ---------------------------------------------------------------------------------------------------------------------


async def test_a_timeout_of_the_main_model_after_its_tries_is_answered_by_the_fallback() -> None:
    played = Played(main=[_timeout(), _timeout()], backup=[ANSWER])
    result = await _run(played)
    assert (result.outcome, result.output) == ("pass", "From the fallback")
    assert played.models == [
        "main",
        "main",
        "backup",
    ]  # retries=1: the main model had its two tries first
    assert played.waits == [3.0]
    assert [c["key"] for c in played.calls] == [
        "key-main",
        "key-main",
        "key-backup",
    ]  # each model with the key of its provider
    # the same request: the messages are the same
    assert played.calls[2]["messages"] == played.calls[0]["messages"]
    assert (result.data["provider"], result.data["model"]) == ("Backup", "backup")
    assert (result.detail["provider"]["name"], result.detail["model"]) == ("Backup", "backup")
    (skipped,) = result.data["fallback"]
    assert (skipped["provider"], skipped["model"], skipped["error_kind"]) == (
        "Local",
        "main",
        "timeout",
    )
    assert (
        skipped["reason"].startswith("Timeout after")
        and "gave up after 2 attempts" in skipped["reason"]
    )
    (turn,) = result.detail["turns"]
    assert (turn["provider"], turn["model"]) == ("Backup", "backup")
    assert [(a["model"], a["error"] is None) for a in turn["attempts"]] == [
        (MAIN, False),
        (MAIN, False),
        (BACKUP, True),
    ]
    assert result.data["attempts"] == 3 and result.data["usage"]["total_tokens"] == 7


@pytest.mark.parametrize("status", [500, 503, 408, 429])
async def test_a_failure_that_can_pass_switches_only_after_the_tries_of_the_main_model(
    status: int,
) -> None:
    played = Played(main=[_down(status), _down(status), _down(status)], backup=[ANSWER])
    result = await _run(played, _frozen(retries=2))
    assert result.outcome == "pass"
    assert played.models == ["main", "main", "main", "backup"]  # three tries, then the switch
    assert played.waits == [3.0, 10.0]
    assert result.data["fallback"][0]["error_kind"] == "unavailable"


async def test_no_connection_switches_after_the_tries_too() -> None:
    played = Played(
        main=[ProviderError("The connection failed", transient=True)] * 2, backup=[ANSWER]
    )
    result = await _run(played)
    assert result.outcome == "pass" and played.models == ["main", "main", "backup"]
    assert result.data["fallback"][0]["error_kind"] == "unavailable"


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (_refused(402, "Insufficient credits"), "refused"),
        (
            _refused(
                429, "You exceeded your current quota, please check your plan and billing details"
            ),
            "unavailable",
        ),
        (_refused(429, "Your credit balance is too low"), "unavailable"),
    ],
)
async def test_an_exhausted_quota_switches_at_once_without_further_tries(
    error: ProviderError, kind: str
) -> None:
    played = Played(main=[error], backup=[ANSWER])
    result = await _run(played, _frozen(retries=4))
    assert result.outcome == "pass" and played.models == ["main", "backup"]
    assert played.waits == []  # a retry does not help: no wait, no second try
    (skipped,) = result.data["fallback"]
    assert skipped["error_kind"] == kind and skipped["reason"] == error.message


async def test_a_plain_rate_limit_is_not_a_quota_and_is_tried_again_first() -> None:
    played = Played(
        main=[_refused(429, "Too many requests"), _refused(429, "Too many requests")],
        backup=[ANSWER],
    )
    result = await _run(played)
    assert played.models == ["main", "main", "backup"] and played.waits == [3.0]
    assert result.outcome == "pass"


async def test_the_switch_works_between_tool_calls_and_holds_for_the_rest_of_the_step() -> None:
    weather = Recorder("Sunny")
    played = Played(
        main=[_asks(("c1", "weather", '{"city": "Bonn"}')), _timeout(), _timeout()],
        backup=[_asks(("c2", "weather", '{"city": "Ulm"}')), ANSWER],
    )
    from openartifact.agents.tools import Tool

    result = await _run(
        played, _frozen(tools=True), open_tools=_box(Tool("weather", "The weather", TOOL, weather))
    )
    assert (result.outcome, result.output) == ("pass", "From the fallback")
    assert played.models == [
        "main",
        "main",
        "main",
        "backup",
        "backup",
    ]  # the main model is not asked again after the switch
    assert weather.seen == [{"city": "Bonn"}, {"city": "Ulm"}]
    # the fallback read what the main model had found: the same conversation
    assert played.calls[3]["messages"] == played.calls[1]["messages"]
    assert [(t["provider"], t["model"]) for t in result.detail["turns"]] == [
        ("Local", "main"),
        ("Backup", "backup"),
        ("Backup", "backup"),
    ]
    assert [len(result.data["fallback"]), result.data["iterations"]] == [1, 3]
    assert result.data["usage"]["total_tokens"] == 4 + 4 + 7  # the usage counts both models


# -- what does not switch -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (_refused(400, "bad request"), "refused"),
        (_refused(401, "bad key"), "permission_denied"),
        (_refused(403, "no access"), "permission_denied"),
        (_refused(404, "no model"), "not_found"),
        (_refused(422, "unprocessable"), "refused"),
        (ProviderError("The address of the provider is not valid"), "unavailable"),
    ],
)
async def test_a_failure_another_model_would_not_cure_ends_the_step_as_it_does_without_a_fallback(
    error: ProviderError, kind: str
) -> None:
    played = Played(main=[error], backup=[ANSWER])
    result = await _run(played)
    assert (result.outcome, result.error_kind, result.reason) == ("fail", kind, error.message)
    assert played.models == ["main"]  # the fallback was never asked
    assert "fallback" not in result.data
    # exactly the step of an agent without a fallback
    plain = Played(main=[error])
    bare = await _run(plain, _frozen(fallback=False))
    assert (bare.outcome, bare.error_kind, bare.reason) == (
        result.outcome,
        result.error_kind,
        result.reason,
    )


async def test_a_used_up_token_budget_ends_the_step_and_asks_no_other_model() -> None:
    big = Completion(
        "", "tool_calls", 600, 600, 1200, 200, (ToolCall("c1", "weather", '{"city": "Bonn"}'),)
    )
    played = Played(main=[big], backup=[ANSWER])
    from openartifact.agents.tools import Tool

    result = await _run(
        played,
        _frozen(tools=True, token_budget=1000, on_limit="fail"),
        open_tools=_box(Tool("weather", "The weather", TOOL, Recorder("Sunny"))),
    )
    assert (result.outcome, result.error_kind) == ("fail", "budget_tokens")
    assert played.models == ["main"]


async def test_an_answer_that_does_not_fit_the_format_fails_without_asking_the_fallback() -> None:
    text = Completion("I think ship it", "stop", 3, 3, 6, 200)
    played = Played(main=[text, text], backup=[ANSWER])
    result = await _run(played, _frozen(answer_format=FORMAT))
    assert (result.outcome, result.error_kind) == ("fail", "result_missing")
    assert "did not report a result" in result.reason
    assert played.models == ["main", "main"]


async def test_the_time_of_the_node_that_is_used_up_does_not_switch() -> None:
    played = Played(main=[_timeout()], backup=[ANSWER])
    node = _frozen(retries=0, total_timeout_seconds=1)
    original = played.complete

    async def late(endpoint: Endpoint, model: str, messages: Any, **more: Any) -> Completion:
        time.sleep(1.05)  # the one second of the node is over when the main model fails
        return await original(endpoint, model, messages, **more)

    result = await run_node(
        node, VIEW, "k", complete=late, sleep=played.sleep, fallback_api_key="k2"
    )
    assert result.outcome == "fail" and result.error_kind == "timeout"
    assert played.models == ["main"]  # no time was left for the fallback
    assert result.data is not None and "fallback" not in result.data


# -- both fail, nothing to fall back to -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("second", "kind"),
    [
        (_down(503), "unavailable"),
        (_refused(400, "bad request"), "refused"),
        (_timeout(), "timeout"),
    ],
)
async def test_a_fallback_that_fails_too_ends_the_step_naming_both_models_and_the_kind_of_the_last(
    second: Exception, kind: str
) -> None:
    played = Played(main=[_down(503)], backup=[second])
    result = await _run(played, _frozen(retries=0))
    last = second.message if isinstance(second, ProviderError) else "Timeout after 60 s"
    assert result.outcome == "fail" and result.error_kind == kind
    assert result.reason == f"main {MAIN}: HTTP 503: down; fallback {BACKUP}: {last}"
    assert played.models == ["main", "backup"]
    assert result.data["fallback"][0]["reason"] == "HTTP 503: down"
    assert result.detail["turns"][0]["error"] == result.reason


async def test_a_fallback_that_fails_after_tools_ran_is_not_asked_a_third_time() -> None:
    from openartifact.agents.tools import Tool

    played = Played(
        main=[_asks(("c1", "weather", '{"city": "Bonn"}')), _down(503)],
        backup=[_down(503)],
    )
    result = await _run(
        played,
        _frozen(tools=True, retries=0),
        open_tools=_box(Tool("weather", "The weather", TOOL, Recorder("Sunny"))),
    )
    assert (result.outcome, result.error_kind) == ("fail", "unavailable")
    assert played.models == [
        "main",
        "main",
        "backup",
    ]  # both models failed the request: no wrap-up request is made
    assert (
        "main Local/main: HTTP 503: down; fallback Backup/backup: HTTP 503: down" in result.reason
    )


async def test_a_step_without_a_fallback_keeps_its_reason_kind_and_data() -> None:
    played = Played(main=[_down(503), _down(503)])
    result = await _run(played, _frozen(fallback=False))
    assert (result.outcome, result.error_kind) == ("fail", "unavailable")
    assert result.reason == "HTTP 503: down (gave up after 2 attempts)"
    assert played.models == ["main", "main"]
    assert "fallback" not in result.data and "fallback" not in result.detail
    (turn,) = result.detail["turns"]
    assert "model" not in turn and "provider" not in turn
    assert all("model" not in a for a in turn["attempts"])


async def test_a_step_without_a_switch_records_the_main_model_as_before() -> None:
    played = Played(main=[OK], backup=[ANSWER])
    result = await _run(played)
    assert played.models == ["main"] and result.output == "Fine"
    assert (result.data["provider"], result.data["model"]) == ("Local", "main")
    assert "fallback" not in result.data
    (turn,) = result.detail["turns"]
    assert (turn["provider"], turn["model"]) == ("Local", "main")


async def test_a_second_visit_of_the_node_starts_at_the_main_model_again() -> None:
    played = Played(main=[_down(503), _down(503), OK], backup=[ANSWER])
    first = await _run(played)
    second = await _run(played)
    assert (first.output, second.output) == ("From the fallback", "Fine")
    assert played.models == ["main", "main", "backup", "main"]
    assert "fallback" not in second.data


# -- what both models share --------------------------------------------------------------------------------------------------------------


async def test_the_request_timeout_applies_afresh_to_the_fallback_not_grown_by_the_main_model() -> (
    None
):
    played = Played(main=[_timeout(), _timeout()], backup=[ANSWER])
    await _run(played, _frozen(request_timeout_seconds=10))
    assert [c["timeout"] for c in played.calls] == [
        10,
        15,
        10,
    ]  # a timeout makes the next try of the SAME model longer only


async def test_the_time_limit_of_the_node_is_one_clock_over_both_models() -> None:
    played = Played(main=[], backup=[ANSWER])

    async def hang(endpoint: Endpoint, model: str, messages: Any, **more: Any) -> Completion:
        if model == "main":
            time.sleep(1.2)
            raise _down(503)
        played.calls.append({"model": model, **more})
        return ANSWER

    result = await run_node(
        _frozen(retries=0, total_timeout_seconds=3, request_timeout_seconds=60),
        VIEW,
        "k",
        complete=hang,
        sleep=played.sleep,
        fallback_api_key="k2",
    )
    assert result.outcome == "pass"
    (backup,) = played.calls
    assert (
        backup["timeout"] <= 3 - 1.2
    )  # the one clock of the node: the main model used 1.2 s of the 3


async def test_the_token_budget_counts_over_both_models() -> None:
    from openartifact.agents.tools import Tool

    first = Completion(
        "", "tool_calls", 300, 300, 600, 200, (ToolCall("c1", "weather", '{"city": "Bonn"}'),)
    )
    second = Completion(
        "", "tool_calls", 300, 300, 600, 200, (ToolCall("c2", "weather", '{"city": "Ulm"}'),)
    )
    played = Played(main=[first, _down(503)], backup=[second, ANSWER])
    result = await _run(
        played,
        _frozen(tools=True, retries=0, token_budget=1000),
        open_tools=_box(Tool("weather", "The weather", TOOL, Recorder("Sunny"))),
    )
    # 600 tokens of the main model and 600 of the fallback are over the budget of 1000: the agent is asked for its answer, by the fallback
    assert played.models == ["main", "main", "backup", "backup"]
    assert result.outcome == "pass"
    assert any("token budget of 1000 tokens" in note for note in [result.reason or ""])
    assert result.data["usage"]["total_tokens"] == 600 + 600 + 7


async def test_the_rounds_count_over_both_models() -> None:
    from openartifact.agents.tools import Tool

    def calls(n: int) -> Completion:
        return _asks((f"c{n}", "weather", '{"city": "Bonn"}'))

    played = Played(main=[calls(1), _down(503)], backup=[calls(2), ANSWER])
    result = await _run(
        played,
        _frozen(tools=True, retries=0, max_iterations=3, on_limit="fail"),
        open_tools=_box(Tool("weather", "The weather", TOOL, Recorder("Sunny"))),
    )
    # round 1 at the main model, round 2 at the fallback, round 3 is the limit: the next answer that calls a tool ends the step
    assert played.models == ["main", "main", "backup", "backup"]
    assert result.data["max_iterations"] == 3 and result.data["iterations"] == 3


# -- the context window of the fallback ----------------------------------------------------------------------------------------------


def _roomy(limit: int) -> Callable[[Any], Completion | Exception]:
    """A model that takes no more than ``limit`` characters of conversation."""

    def play(messages: Any) -> Completion | Exception:
        size = sum(len(str(m.get("content") or "")) for m in messages)
        if size > limit:
            return _refused(
                400,
                "This model's maximum context length is 4096 tokens, however you requested more",
            )
        return ANSWER

    return play


async def test_a_fallback_with_a_smaller_context_window_reads_the_conversation_shortened() -> None:
    from openartifact.agents.tools import Tool

    long = "x" * 20_000
    played = Played(
        main=[_asks(("c1", "weather", '{"city": "Bonn"}')), _timeout(), _timeout()],
        backup=[_roomy(8_000), _roomy(8_000)],
    )
    result = await _run(
        played,
        _frozen(tools=True),
        open_tools=_box(Tool("weather", "The weather", TOOL, Recorder(long))),
    )
    assert (result.outcome, result.output) == ("pass", "From the fallback")
    assert played.models == [
        "main",
        "main",
        "main",
        "backup",
        "backup",
    ]  # too long once, then the shorter conversation
    long_ask, short_ask = played.calls[3]["messages"], played.calls[4]["messages"]
    assert len(long_ask[-1]["content"]) > 19_000
    assert len(short_ask[-1]["content"]) < 4_000 and "cut for the model" in short_ask[-1]["content"]
    assert [m["role"] for m in short_ask] == [
        m["role"] for m in long_ask
    ]  # the same conversation, only shorter


async def test_a_fallback_that_cannot_take_even_the_shortened_conversation_fails_with_a_sentence_that_says_so() -> (
    None
):
    from openartifact.agents.tools import Tool

    played = Played(
        main=[_asks(("c1", "weather", '{"city": "Bonn"}')), _timeout(), _timeout()],
        backup=[_roomy(100), _roomy(100)],
    )
    result = await _run(
        played,
        _frozen(tools=True),
        open_tools=_box(Tool("weather", "The weather", TOOL, Recorder("x" * 20_000))),
    )
    assert (result.outcome, result.error_kind) == ("fail", "refused")
    assert (
        "does not fit the context window of the fallback model, also not shortened" in result.reason
    )
    assert result.reason.startswith(f"main {MAIN}: Timeout after")
    assert f"fallback {BACKUP}:" in result.reason


# -- the goal gate of card #591 ----------------------------------------------------------------------------------------------------------


async def test_an_agent_with_an_answer_format_whose_main_model_only_times_out_ends_with_its_result() -> (
    None
):
    report = Completion(
        "", "tool_calls", 4, 2, 6, 200, (ToolCall("r1", "report_result", '{"verdict": "ship"}'),)
    )
    played = Played(main=[_timeout(), _timeout()], backup=[report])
    result = await _run(played, _frozen(answer_format=FORMAT))
    assert result.outcome == "pass" and result.data["verdict"] == "ship"
    assert played.models == ["main", "main", "backup"]
    assert result.data["fallback"][0]["error_kind"] == "timeout"
    assert (result.data["provider"], result.data["model"]) == ("Backup", "backup")
