"""The setting *On limit* of an agent node and the error kinds of an agent's failures (ADR-111).

*Wrap up* (the default) is what a limit always did (ADR-040): the agent writes its answer from what it found, the step passes with a note. *Fail* ends
the step at the limit with the keyword of the limit and spends no further request. The owner's decision (card #188, 2026-11-28): a used-up budget is an
error kind, and what to do next is the user's business."""

from __future__ import annotations

from typing import Any

from openartifact.agents.client import Completion, ProviderError, ToolCall
from openartifact.agents.loop import STALL_AFTER
from openartifact.agents.runtime import run_node
from openartifact.agents.tools import Tool
from openartifact.engine.results import NodeResult
from tests.test_agent_loop import WEATHER, Recorder, _asks, _box, _with_tools
from tests.test_agent_runtime import OK, VIEW, Scripted


async def _run(script: Scripted, tool: Recorder | None = None, **node: Any) -> NodeResult:
    return await run_node(
        _with_tools(**node),
        VIEW,
        "key",
        complete=script.complete,
        sleep=script.sleep,
        open_tools=_box(Tool("weather", "", WEATHER, tool or Recorder())),
    )


def _heavy(call_id: str = "c1") -> Completion:
    """A request that used 1,100 tokens and asks for a tool."""
    return Completion("", "tool_calls", 900, 200, 1100, 200, (ToolCall(call_id, "weather", "{}"),))


async def test_wrap_up_is_what_a_limit_does_without_the_setting_and_says_no_keyword() -> None:
    for node in ({"max_iterations": 2}, {"max_iterations": 2, "on_limit": "wrap_up"}):
        script = Scripted(_asks(("c1", "weather", "{}")), _asks(("c2", "weather", "{}")), OK)
        result = await _run(script, **node)
        assert (result.outcome, result.output, result.error_kind) == ("pass", "Fine", "")
        assert len(script.calls) == 3, "the final request was made"


async def test_fail_at_the_iteration_limit_ends_the_step_with_its_keyword_and_asks_no_more() -> (
    None
):
    script = Scripted(_asks(("c1", "weather", "{}")), _asks(("c2", "weather", "{}")), OK)
    result = await _run(script, max_iterations=2, on_limit="fail")
    assert (result.outcome, result.error_kind) == ("fail", "iterations_limit")
    assert result.reason == "The limit of 2 iterations was reached"
    assert len(script.calls) == 2, "no final request: no further tokens are spent"


async def test_fail_at_the_token_budget_names_budget_tokens() -> None:
    script = Scripted(_heavy(), OK)
    result = await _run(script, token_budget=1000, on_limit="fail")
    assert (result.outcome, result.error_kind) == ("fail", "budget_tokens")
    assert "token budget of 1000 tokens was reached" in (result.reason or "")
    assert len(script.calls) == 1


async def test_the_token_budget_still_wraps_up_by_default() -> None:
    script = Scripted(_heavy(), OK)
    result = await _run(script, token_budget=1000)
    assert (result.outcome, result.error_kind) == ("pass", "")
    assert "token budget of 1000 tokens was reached" in (result.reason or "")
    assert len(script.calls) == 2


async def test_fail_at_the_time_of_the_node_names_budget_time() -> None:
    script = Scripted(_asks(("c1", "weather", "{}")), OK)
    result = await _run(script, Recorder(3.0), total_timeout_seconds=1, on_limit="fail")
    assert (result.outcome, result.error_kind) == ("fail", "budget_time")
    assert "time limit of 1 s was reached" in (result.reason or "")
    assert len(script.calls) == 1


async def test_fail_when_the_agent_makes_no_progress_names_stalled() -> None:
    script = Scripted(*[_asks(("c1", "weather", "{}")) for _ in range(STALL_AFTER)], OK)
    result = await _run(script, on_limit="fail")
    assert (result.outcome, result.error_kind) == ("fail", "stalled")
    assert (result.reason or "").startswith("No progress: the same call with the same result")


async def test_a_request_the_provider_refuses_names_what_the_status_says() -> None:
    for status, kind in [(401, "permission_denied"), (404, "not_found"), (503, "unavailable")]:
        script = Scripted(ProviderError("no", status=status, transient=False))
        result = await _run(script)
        assert (result.outcome, result.error_kind) == ("fail", kind), status


async def test_a_node_without_a_usable_setting_is_invalid_input() -> None:
    result = await run_node(
        {"id": "n1", "name": "Ask", "kind": "agent", "config": {}},
        VIEW,
        "key",
        complete=Scripted().complete,
        sleep=Scripted().sleep,
    )
    assert (result.outcome, result.error_kind) == ("fail", "invalid_input")
