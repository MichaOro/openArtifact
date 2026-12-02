"""The time limit of an agent node is off unless it is set, and a set limit keeps a reserve for the answer (card #433).

Before, an agent without the setting got 900 s, which ended a healthy run of 75 rounds without an answer (card #264). Now no value means
no limit; a value that was stored stays as it is. With a limit, the last fifth of the time is the answer's: from 80 % on no new tool call
is started and the agent writes its answer from what it has (``ANSWER_RESERVE_SHARE`` in ``agents/loop.py``).
"""

from __future__ import annotations

import asyncio
import math
import time
from typing import Any

from openartifact.agents.client import Completion
from openartifact.agents.loop import ANSWER_RESERVE_SHARE, WRAP_UP_PROMPT, Budget
from openartifact.agents.runtime import run_node, settings_of
from openartifact.agents.schemas import AgentConfig
from openartifact.agents.tools import Tool
from tests.test_agent_loop import WEATHER, Recorder, _asks, _box, _with_tools
from tests.test_agent_runtime import OK, VIEW, Scripted, _frozen


async def _run(script: Any, tool: Recorder | None = None, **node: Any) -> Any:
    return await run_node(
        _with_tools(**node),
        VIEW,
        "key",
        complete=script.complete,
        sleep=script.sleep,
        open_tools=_box(Tool("weather", "", WEATHER, tool or Recorder())),
    )


def test_an_agent_without_the_setting_has_no_time_limit() -> None:
    assert settings_of(_frozen())["total_timeout_seconds"] is None
    assert settings_of({"settings": {"total_timeout_seconds": 0}})["total_timeout_seconds"] is None
    budget = Budget(None, 100, None, time.monotonic() - 100_000)
    assert budget.left() == math.inf
    assert budget.limit(0, 0) is None and not budget.in_reserve()


def test_a_stored_value_stays() -> None:
    assert settings_of({"settings": {"total_timeout_seconds": 600}})["total_timeout_seconds"] == 600
    assert (
        settings_of({"settings": {"total_timeout_seconds": 1800}})["total_timeout_seconds"] == 1800
    )
    config = AgentConfig.loads('{"user_prompt": "Hi", "total_timeout_seconds": 900}')
    assert config.total_timeout_seconds == 900


async def test_a_long_run_without_the_setting_is_not_cut_off() -> None:
    """The tool takes longer than the 1 s with which the same run is cut off when the limit is set (see the next test)."""
    script = Scripted(_asks(("c1", "weather", "{}")), OK)
    result = await _run(script, Recorder(1.2))
    assert (result.outcome, result.output, result.reason) == ("pass", "Fine", None)
    assert len(script.calls) == 2 and "tools" in script.calls[1]


async def test_with_a_limit_a_run_that_reaches_it_ends_with_a_partial_answer() -> None:
    script = Scripted(_asks(("c1", "weather", "{}")), OK)
    result = await _run(script, Recorder(1.2), total_timeout_seconds=1)
    assert (result.outcome, result.output) == ("pass", "Fine")
    assert "the time limit of 1 s was reached" in (result.reason or "")
    assert "tools" not in script.calls[1]


async def test_the_reserve_asks_for_the_answer_before_the_limit_is_over() -> None:
    """The tool ends at 90 % of the time: no new tool call is started, the agent is told to write its answer now."""
    script = Scripted(_asks(("c1", "weather", "{}")), OK)
    tool = Recorder(0.9)
    result = await _run(script, tool, total_timeout_seconds=1)
    assert (result.outcome, result.output) == ("pass", "Fine")
    assert len(script.calls) == 2 and len(tool.seen) == 1, "the second request is the answer's"
    assert "tools" not in script.calls[1]
    last = script.calls[1]["messages"][-1]
    assert last["role"] == "user" and "Write your final answer now" in last["content"]
    assert "the time reserved for the answer" in last["content"]
    assert "Write your final answer now" in WRAP_UP_PROMPT
    note = result.reason or ""
    assert "the time reserved for the answer" in note and "was reached" in note
    assert "written without tools" in note and "may be incomplete" in note
    assert result.data["iterations"] == 2


class _Late:
    """The first request takes 85 % of a second and then asks for a tool."""

    def __init__(self) -> None:
        self.script = Scripted(_asks(("c1", "weather", "{}")), OK)

    async def complete(self, *args: Any, **more: Any) -> Completion:
        if not self.script.calls:
            await asyncio.sleep(0.85)
        return await self.script.complete(*args, **more)

    async def sleep(self, seconds: float) -> None:
        await self.script.sleep(seconds)


async def test_a_tool_call_asked_for_after_the_reserve_began_is_not_started() -> None:
    late, tool = _Late(), Recorder()
    result = await _run(late, tool, total_timeout_seconds=1)
    assert (result.outcome, result.output) == ("pass", "Fine")
    assert tool.seen == [], "the tool was never called"
    wrap_up = result.detail["turns"][-1]["wrap_up"]
    assert "the time reserved for the answer" in wrap_up


async def test_on_limit_fail_has_no_reserve_it_fails_at_the_limit_only() -> None:
    script = Scripted(_asks(("c1", "weather", "{}")), OK)
    result = await _run(script, Recorder(0.9), total_timeout_seconds=1, on_limit="fail")
    assert (result.outcome, result.output) == ("pass", "Fine"), "90 % of the time is no limit"
    script = Scripted(_asks(("c1", "weather", "{}")), OK)
    result = await _run(script, Recorder(1.2), total_timeout_seconds=1, on_limit="fail")
    assert (result.outcome, result.error_kind) == ("fail", "budget_time")


def test_the_reserve_is_the_last_fifth_and_only_with_a_limit() -> None:
    assert ANSWER_RESERVE_SHARE == 0.8
    now = time.monotonic()
    assert not Budget(100, 100, None, now - 79).in_reserve()
    assert Budget(100, 100, None, now - 81).in_reserve()
    assert not Budget(100, 100, None, now - 81, reserve=False).in_reserve()
    found = Budget(100, 100, None, now - 81).limit(0, 0)
    assert found is not None and found[1] == "budget_time"
    assert found[0].startswith("the time reserved for the answer")
    assert Budget(100, 100, None, now - 101).limit(0, 0) == (
        "the time limit of 100 s",
        "budget_time",
    )


async def test_the_timeout_of_a_request_holds_without_a_time_limit() -> None:
    script = Scripted(3)
    result = await _run(script, request_timeout_seconds=1, retries=0)
    assert (result.outcome, result.error_kind) == ("fail", "timeout")
    assert "Timeout after 1 s" in (result.reason or "")
