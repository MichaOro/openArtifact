"""The engine of an agent node (agents/loop.py, context_window.py, completion.py): limits that end in a final answer, a conversation
that does not grow without end, calls that repeat, a request that cannot be answered, the events while it runs (card #104).

The stand-ins are the ones of the other agent tests: ``Scripted`` for the model and ``Recorder`` for a tool."""

from __future__ import annotations

import json
from itertools import pairwise
from typing import Any

import pytest

from openartifact.agents.client import Completion, ProviderError
from openartifact.agents.completion import ATTEMPT_TIMEOUT_CAP, TIMEOUT_GROWTH, run_completion
from openartifact.agents.context_window import fingerprint, request_split, shape_messages
from openartifact.agents.loop import REPEAT_HINT_AFTER, STALL_AFTER, Budget
from openartifact.agents.runtime import run_node
from openartifact.agents.schemas import AgentConfig
from openartifact.agents.tools import Tool
from openartifact.graph import field_schema
from tests.test_agent_loop import WEATHER, Recorder, _asks, _box, _with_tools
from tests.test_agent_runtime import ENDPOINT, OK, VIEW, Scripted, _transient


async def _run(
    script: Scripted, tool: Tool | None = None, events: list[Any] | None = None, **node: Any
) -> Any:
    return await run_node(
        _with_tools(**node),
        VIEW,
        "key",
        complete=script.complete,
        sleep=script.sleep,
        open_tools=_box(tool or Tool("weather", "", WEATHER, Recorder("Sunny"))),
        on_event=(lambda event, data: events.append((event, data))) if events is not None else None,
    )


# ── the limits end in an answer ──────────────────────────────────────


async def test_the_token_budget_ends_in_an_answer_from_what_the_agent_has() -> None:
    script = Scripted(_asks(("c1", "weather", "{}")), OK)  # the first answer used 4 tokens
    result = await _run(script, token_budget=3)
    assert (result.outcome, result.output) == ("pass", "Fine")
    assert "the token budget of 3 tokens was reached" in result.reason
    assert "tools" not in script.calls[1]


async def test_the_final_request_reads_a_short_conversation_and_is_told_to_answer_now() -> None:
    huge = "y" * 9000
    script = Scripted(_asks(("c1", "weather", "{}")), _asks(("c2", "weather", "{}")), OK)
    await _run(script, Tool("weather", "", WEATHER, Recorder(huge)), max_iterations=2)
    final = script.calls[2]["messages"]
    assert final[-1]["role"] == "user" and "Do not call any tool now" in final[-1]["content"]
    tool_results = [m["content"] for m in final if m["role"] == "tool"]
    assert tool_results and all(len(c) < 3300 for c in tool_results), (
        "a much shorter view than 12000 characters"
    )


async def test_a_request_that_fails_for_good_after_tools_ran_still_ends_in_an_answer() -> None:
    """The case of the owner's run: after seven rounds the model did not answer in time, four times. The agent answers from what the
    tools found instead of failing the node and losing it."""
    script = Scripted(
        _asks(("c1", "weather", "{}")),
        ProviderError("Timeout after 60 s", transient=False),
        OK,
    )
    result = await _run(script)
    assert (result.outcome, result.output) == ("pass", "Fine")
    assert (
        "a request that failed for good was reached" not in result.reason
    )  # said in words, not as a limit
    assert "Timeout after 60 s" in result.reason and "may be incomplete" in result.reason
    assert [bool(t.get("wrap_up")) for t in result.detail["turns"]] == [False, False, True]


async def test_when_the_final_request_fails_too_the_node_fails_and_says_so() -> None:
    script = Scripted(
        _asks(("c1", "weather", "{}")),
        ProviderError("Timeout after 60 s", transient=False),
        ProviderError("HTTP 500: down", transient=False),
    )
    result = await _run(script)
    assert result.outcome == "fail"
    assert (
        "Timeout after 60 s" in result.reason
        and "final answer could not be written: HTTP 500: down" in result.reason
    )


async def test_a_request_that_fails_before_any_tool_ran_fails_as_before() -> None:
    script = Scripted(ProviderError("HTTP 401: no", status=401))
    result = await _run(script)
    assert (result.outcome, result.reason) == ("fail", "HTTP 401: no")
    assert len(script.calls) == 1


def test_the_budget_names_the_limit_that_is_reached() -> None:
    import time

    now = time.monotonic()
    budget = Budget(total_seconds=100, iterations=5, tokens=1000, started=now)
    assert budget.reason(5, 0) == "the limit of 5 iterations"
    assert budget.reason(1, 1000) == "the token budget of 1000 tokens"
    assert budget.reason(1, 10) is None
    assert Budget(1, 5, None, now - 10).reason(1, 0) == "the time limit of 1 s"


# ── the model reads a view of the conversation ───────────────────────


def _conversation(rounds: int, size: int) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = [{"role": "user", "content": "Go"}]
    for n in range(rounds):
        messages.append({"role": "assistant", "content": None, "tool_calls": [{"id": f"c{n}"}]})
        messages.append({"role": "tool", "tool_call_id": f"c{n}", "content": f"{n}" * size})
    return messages


def test_older_rounds_are_shortened_and_the_last_ones_cut_at_the_limit() -> None:
    messages = _conversation(5, 5000)
    shaped = shape_messages(messages, result_chars=4000, older_chars=300)
    tools = [m["content"] for m in shaped if m["role"] == "tool"]
    assert [len(c) < 400 for c in tools] == [True, True, True, False, False], (
        "the last two rounds stay (cut at 4000)"
    )
    assert "shortened: an earlier result of 5000 characters" in tools[0]
    assert tools[4].startswith("4" * 4000) and "cut for the model: 1000 more characters" in tools[4]
    assert [len(m["content"]) for m in messages if m["role"] == "tool"] == [5000] * 5, (
        "the conversation itself is not changed"
    )


def test_a_hint_goes_on_the_result_it_is_for() -> None:
    shaped = shape_messages(_conversation(2, 10), result_chars=100, hints={"c1": "Note: same call"})
    assert shaped[-1]["content"].endswith("\n[System note: Note: same call]")
    assert "Note" not in shaped[2]["content"]


def test_the_same_call_is_the_same_whatever_the_order_of_the_arguments() -> None:
    assert fingerprint("get", '{"a": 1, "b": 2}') == fingerprint("get", '{"b":2,"a":1}')
    assert fingerprint("get", '{"path": "a"}') != fingerprint("get", '{"path": "b"}')
    assert fingerprint("get", "{broken") == "get:{broken"


async def test_the_prompt_does_not_grow_by_everything_every_tool_returned() -> None:
    answers = [_asks((f"c{n}", "weather", json.dumps({"n": n}))) for n in range(6)]
    script = Scripted(*answers, OK)
    await _run(script, Tool("weather", "", WEATHER, Recorder("z" * 8000)))
    sizes = [
        sum(len(str(m.get("content") or "")) for m in call["messages"]) for call in script.calls
    ]
    # without shortening the prompt grows by 8000 characters a turn; once the last two rounds are in full, older results count 1500
    assert all(b - a < 1700 for a, b in pairwise(sizes[3:])), sizes
    assert sizes[-1] < sizes[1] * 4, sizes


# ── calls that repeat ────────────────────────────────────────────────


NOTE = "\n[System note: You have made exactly this call {n} times in this run; the result has not changed.]"


def _same(times: int, city: str = "Bonn") -> list[Any]:
    return [_asks((f"c{n}", "weather", json.dumps({"city": city}))) for n in range(times)]


def _results_read(script: Scripted) -> list[str]:
    """The tool results of the last request, as the model read them."""
    return [m["content"] for m in script.calls[-1]["messages"] if m["role"] == "tool"]


async def test_the_third_same_call_gets_a_note_of_the_system_and_the_second_does_not() -> None:
    assert REPEAT_HINT_AFTER == 3, "the default of repeat_hint_after"
    script = Scripted(*_same(4), OK)
    result = await _run(script)
    assert _results_read(script) == [
        "Sunny",
        "Sunny",
        "Sunny" + NOTE.format(n=3),
        "Sunny" + NOTE.format(n=4),
    ], "from the third call on, in an own line after the result"
    stored = [c["result"] for t in result.detail["turns"] for c in t["tool_calls"]]
    assert stored == ["Sunny"] * 4, "the protocol keeps what the tool returned"


async def test_another_call_in_between_does_not_reset_the_count() -> None:
    bonn, rome, oslo = ('{"city": "Bonn"}', '{"city": "Rome"}', '{"city": "Oslo"}')
    calls = [bonn, rome, bonn, oslo, bonn]
    script = Scripted(*[_asks((f"c{n}", "weather", a)) for n, a in enumerate(calls)], OK)
    await _run(script)
    assert _results_read(script) == ["Sunny", "Sunny", "Sunny", "Sunny", "Sunny" + NOTE.format(n=3)]


@pytest.mark.parametrize("after", [2, 5])
async def test_the_threshold_of_the_node_decides_from_which_call_the_note_comes(after: int) -> None:
    script = Scripted(*_same(6), OK)
    await _run(script, repeat_hint_after=after)
    read = _results_read(script)
    assert [("System note" in r) for r in read] == [n + 1 >= after for n in range(6)]
    assert read[after - 1].endswith(NOTE.format(n=after))


async def test_zero_switches_the_note_off() -> None:
    script = Scripted(*_same(5), OK)
    result = await _run(script, repeat_hint_after=0)
    assert _results_read(script) == ["Sunny"] * 5
    assert all("hint" not in c for t in result.detail["turns"] for c in t["tool_calls"])


async def test_two_runs_count_apart() -> None:
    for _ in range(2):
        script = Scripted(*_same(2), OK)
        await _run(script)
        assert _results_read(script) == ["Sunny", "Sunny"], "two calls in a run, not four in all"


async def test_the_note_is_in_the_trace_beside_the_result_and_does_not_change_its_size() -> None:
    script = Scripted(*_same(3), OK)
    result = await _run(script)
    calls = [c for t in result.detail["turns"] for c in t["tool_calls"]]
    assert [c.get("hint") for c in calls] == [
        None,
        None,
        "You have made exactly this call 3 times in this run; the result has not changed.",
    ]
    assert [c.get("repeats") for c in calls] == [None, None, 3]
    assert [(c["result"], c["result_chars"]) for c in calls] == [("Sunny", 5)] * 3, (
        "the result and its size are the tool's own (the health views read result_chars)"
    )


async def test_the_note_is_handed_to_the_sink_with_the_round() -> None:
    class Sink:
        stored = True
        visit = None

        def __init__(self) -> None:
            self.rounds: dict[int, dict[str, Any]] = {}

        async def __call__(self, number: int, turn: dict[str, Any]) -> None:
            self.rounds[number] = turn

    sink = Sink()
    script = Scripted(*_same(3), OK)
    await run_node(
        _with_tools(),
        VIEW,
        "key",
        complete=script.complete,
        sleep=script.sleep,
        open_tools=_box(Tool("weather", "", WEATHER, Recorder("Sunny"))),
        turns=sink,  # type: ignore[arg-type]
    )
    assert [sink.rounds[n]["tool_calls"][0].get("hint") is not None for n in (1, 2, 3)] == [
        False,
        False,
        True,
    ]


def test_the_note_is_counted_with_the_history_of_a_request_not_with_the_results() -> None:
    note = "You have made exactly this call 3 times in this run; the result has not changed."
    plain = shape_messages(_conversation(2, 40), result_chars=100)
    noted = shape_messages(_conversation(2, 40), result_chars=100, hints={"c1": note})
    before, after = request_split(plain, None), request_split(noted, None)
    assert after["results"] == before["results"], "the results are the tools' own"
    assert after["history"]["chars"] > before["history"]["chars"]
    assert after["fixed"] == before["fixed"]


async def test_different_arguments_are_no_repetition() -> None:
    script = Scripted(
        *[_asks((f"c{n}", "weather", json.dumps({"city": f"C{n}"}))) for n in range(5)], OK
    )
    await _run(script)
    assert all(
        "same call" not in m["content"] for m in script.calls[-1]["messages"] if m["role"] == "tool"
    )


async def test_a_run_that_makes_no_progress_is_asked_to_answer() -> None:
    same = [_asks((f"c{n}", "weather", '{"city": "Bonn"}')) for n in range(STALL_AFTER)]
    script = Scripted(*same, OK)
    result = await _run(script)
    assert (result.outcome, result.output) == ("pass", "Fine")
    assert "no progress" in result.reason and len(script.calls) == STALL_AFTER + 1


# ── the model reads how far it is, relative to the limit of the node ──


def _distinct(times: int) -> list[Any]:
    """``times`` rounds with a call of their own each (no repeated call, so no other note is in the way)."""
    return [_asks((f"c{n}", "weather", json.dumps({"n": n}))) for n in range(times)]


def _progress_read(script: Scripted) -> dict[int, str]:
    """The progress notices of the last request, by the round whose result carries them."""
    found: dict[int, str] = {}
    results = [m["content"] for m in script.calls[-1]["messages"] if m["role"] == "tool"]
    for number, content in enumerate(results, start=1):
        if "Progress: round" in content:
            found[number] = content
    return found


@pytest.mark.parametrize(
    ("limit", "rounds"),
    [
        (100, [50, 80, 99]),
        (40, [20, 32, 39]),
        (10, [5, 8, 9]),
        (5, [3, 4]),
        (4, [2, 3]),
        (3, [2]),
        (2, []),
        (1, []),
    ],
)
async def test_the_model_reads_its_progress_at_half_four_fifths_and_before_the_last_round(
    limit: int, rounds: list[int]
) -> None:
    # the rounds that run tools are 1 .. limit - 1; the request after them is answered without a tool call
    script = Scripted(*_distinct(max(limit - 1, 0)), OK)
    result = await _run(script, max_iterations=limit)
    assert result.outcome == "pass" and result.output == "Fine"
    read = _progress_read(script)
    assert sorted(read) == rounds, "the rounds with a notice: distinct, none before the second"
    for number in rounds:
        assert f"Progress: round {number} of {limit}" in read[number]
        assert read[number].startswith("Sunny\n[System note: Progress: round"), (
            "after the result, in the line of the system, like the note of a repeated call"
        )
        assert read[number].count("Progress:") == 1, "never two notices in one round"


async def test_the_notice_of_the_last_round_says_that_the_next_reply_runs_no_tool() -> None:
    script = Scripted(*_distinct(9), OK)
    await _run(script, max_iterations=10)
    last = _progress_read(script)[9]
    assert "round 9 of 10" in last and "Write your answer now" in last
    assert "not run" in last, "a tool call in the next reply is not run: the model is told so"
    half = _progress_read(script)[5]
    assert "If you already have what you need, write your answer now" in half
    assert "not run" not in half


async def test_the_limit_of_the_node_decides_not_a_fixed_number() -> None:
    script = Scripted(*_distinct(5), OK)
    await _run(script, max_iterations=6)
    assert sorted(_progress_read(script)) == [3, 5]
    assert "round 3 of 6" in _progress_read(script)[3]


async def test_the_notice_changes_neither_the_result_nor_its_size_in_the_step() -> None:
    script = Scripted(*_distinct(9), OK)
    result = await _run(script, max_iterations=10)
    calls = [c for t in result.detail["turns"] for c in t["tool_calls"]]
    assert [(c["result"], c["result_chars"]) for c in calls] == [("Sunny", 5)] * 9
    assert all("hint" not in c for c in calls), "the note of a repeated call is a field of its own"


async def test_the_trace_has_the_progress_of_the_round_and_a_round_without_notice_has_none() -> (
    None
):
    script = Scripted(*_distinct(9), OK)
    result = await _run(script, max_iterations=10)
    assert [t.get("progress") for t in result.detail["turns"]] == [
        None,
        None,
        None,
        None,
        {"round": 5, "of": 10, "last": False},
        None,
        None,
        {"round": 8, "of": 10, "last": False},
        {"round": 9, "of": 10, "last": True},
        None,
    ]


async def test_the_progress_is_handed_to_the_sink_with_the_round() -> None:
    class Sink:
        stored = True
        visit = None

        def __init__(self) -> None:
            self.rounds: dict[int, dict[str, Any]] = {}

        async def __call__(self, number: int, turn: dict[str, Any]) -> None:
            self.rounds[number] = turn

    sink = Sink()
    script = Scripted(*_distinct(4), OK)
    await run_node(
        _with_tools(max_iterations=5),
        VIEW,
        "key",
        complete=script.complete,
        sleep=script.sleep,
        open_tools=_box(Tool("weather", "", WEATHER, Recorder("Sunny"))),
        turns=sink,  # type: ignore[arg-type]
    )
    assert [sink.rounds[n].get("progress") for n in (1, 2, 3, 4)] == [
        None,
        None,
        {"round": 3, "of": 5, "last": False},
        {"round": 4, "of": 5, "last": True},
    ]


async def test_the_notice_comes_with_the_note_of_a_repeated_call_in_one_line() -> None:
    script = Scripted(*_same(4), OK)
    result = await _run(script, max_iterations=5)
    read = _results_read(script)
    assert read[2] == "Sunny" + NOTE.format(n=3).replace(
        "changed.]",
        "changed. Progress: round 3 of 5. If you already have what you need, write your answer now; "
        "if something is missing, say so in the answer.]",
    )
    assert read[3].count("[System note:") == 1 and "Progress: round 4 of 5" in read[3]
    assert [c.get("hint") for t in result.detail["turns"] for c in t["tool_calls"]][2] == (
        "You have made exactly this call 3 times in this run; the result has not changed."
    ), "the trace field of the repeated call stays its own"


async def test_a_round_with_several_calls_carries_the_notice_on_its_last_result() -> None:
    first = _asks(("a1", "weather", '{"n": 1}'), ("a2", "weather", '{"n": 2}'))
    script = Scripted(first, _asks(("b1", "weather", '{"n": 3}')), OK)
    await _run(script, max_iterations=4)
    results = [m["content"] for m in script.calls[-1]["messages"] if m["role"] == "tool"]
    assert [("Progress:" in r) for r in results] == [False, False, True]


async def test_a_node_that_fails_at_its_limit_reads_the_notices_too() -> None:
    script = Scripted(*_distinct(4), _asks(("last", "weather", '{"n": 99}')))
    result = await _run(script, max_iterations=5, on_limit="fail")
    assert result.outcome == "fail"
    assert sorted(_progress_read(script)) == [3, 4]


async def test_a_round_without_tool_call_gets_no_notice_of_its_own() -> None:
    script = Scripted(*_distinct(2), OK)
    result = await _run(script, max_iterations=4)
    assert [t.get("progress") for t in result.detail["turns"]] == [
        None,
        {"round": 2, "of": 4, "last": False},
        None,
    ]
    assert len(script.calls) == 3 and "Progress:" not in str(script.calls[0]["messages"])


# ── the data of the step says the rounds and the limit ───────────────


async def test_the_data_of_a_normal_end_has_the_rounds_and_no_limit() -> None:
    script = Scripted(*_distinct(2), OK)
    result = await _run(script, max_iterations=7)
    assert (result.outcome, result.output) == ("pass", "Fine")
    assert (result.data["iterations"], result.data["max_iterations"]) == (3, 7)
    assert result.data["limit_reached"] is None
    assert "limit" not in (result.reason or ""), "the output and the note are not changed"


async def test_the_data_names_the_limit_that_ended_the_work_and_the_note_stays() -> None:
    script = Scripted(*_distinct(2), OK)
    result = await _run(script, max_iterations=2)
    assert (result.data["iterations"], result.data["max_iterations"]) == (3, 2)
    assert result.data["limit_reached"] == "iterations"
    assert "the limit of 2 iterations was reached" in result.reason


async def test_the_data_names_the_token_budget_and_no_progress() -> None:
    tokens = await _run(Scripted(_asks(("c1", "weather", "{}")), OK), token_budget=3)
    assert tokens.data["limit_reached"] == "tokens" and tokens.data["max_iterations"] == 100
    stuck = await _run(Scripted(*_same(STALL_AFTER), OK))
    assert stuck.data["limit_reached"] == "no_progress"


async def test_a_limit_that_fails_the_node_is_in_the_data_too() -> None:
    result = await _run(Scripted(*_distinct(3)), max_iterations=2, on_limit="fail")
    assert result.outcome == "fail" and result.error_kind == "iterations_limit"
    assert result.data["limit_reached"] == "iterations" and result.data["max_iterations"] == 2


async def test_a_request_that_failed_for_good_is_no_limit() -> None:
    script = Scripted(
        _asks(("c1", "weather", "{}")), ProviderError("Timeout after 60 s", transient=False), OK
    )
    result = await _run(script)
    assert result.outcome == "pass" and result.data["iterations"] == 3
    assert result.data["limit_reached"] is None, (
        "the wrap-up came from a failed request, not a limit"
    )


def test_the_new_data_names_are_not_free_for_an_answer_format() -> None:
    for name in ("max_iterations", "limit_reached", "fallback", "fallback_used"):
        with pytest.raises(
            ValueError, match=f"The field name '{name}' is used by the agent's own data"
        ):
            field_schema.normalise(
                [{"name": name, "type": "text"}], None, field_schema.RESERVED_NAMES["agent_data"]
            )


# ── a tool that does not answer ──────────────────────────────────────


async def test_a_tool_that_hangs_becomes_an_error_for_the_model_and_the_run_goes_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("openartifact.agents.loop.TOOL_CALL_SECONDS", 0.2)
    script = Scripted(_asks(("c1", "weather", "{}")), OK)
    result = await _run(
        script, Tool("weather", "", WEATHER, Recorder(5.0)), total_timeout_seconds=600
    )
    assert (result.outcome, result.output) == ("pass", "Fine")
    assert result.reason is None, "the time limit of the node was not reached"
    answers = [m["content"] for m in script.calls[1]["messages"] if m["role"] == "tool"]
    assert answers == ["Error: the tool weather did not answer within 1 s"]


# ── a request after a timeout gets more time ─────────────────────────


async def test_after_a_timeout_the_next_attempt_may_take_longer() -> None:
    script = Scripted(
        60.0, 60.0, OK
    )  # the first two requests do not answer in time (slept over the limit)
    seen: list[float] = []
    original = script.complete

    async def spy(endpoint: Any, model: str, messages: Any, **more: Any) -> Completion:
        seen.append(more["timeout"])
        return await original(endpoint, model, messages, **more)

    outcome = await run_completion(
        ENDPOINT,
        "m",
        [{"role": "user", "content": "x"}],
        request_timeout=0.05,
        total_timeout=100,
        retries=2,
        complete=spy,
        sleep=script.sleep,
    )
    assert outcome.completion is not None
    assert (
        seen[0] == 0.05
        and seen[1] == pytest.approx(0.05 * TIMEOUT_GROWTH)
        and seen[2] == pytest.approx(0.05 * TIMEOUT_GROWTH**2)
    )
    assert ATTEMPT_TIMEOUT_CAP == 300.0


async def test_a_failure_that_is_no_timeout_keeps_the_limit() -> None:
    script = Scripted(_transient(503), OK)
    seen: list[float] = []
    original = script.complete

    async def spy(endpoint: Any, model: str, messages: Any, **more: Any) -> Completion:
        seen.append(more["timeout"])
        return await original(endpoint, model, messages, **more)

    await run_completion(
        ENDPOINT,
        "m",
        [{"role": "user", "content": "x"}],
        request_timeout=7,
        retries=1,
        complete=spy,
        sleep=script.sleep,
    )
    assert seen == [7, 7]


# ── what the engine tells while it runs ──────────────────────────────


async def test_the_turns_and_the_calls_are_told_with_names_counts_and_states_only() -> None:
    events: list[Any] = []
    script = Scripted(_asks(("c1", "weather", '{"city": "Secretville"}')), OK)
    await _run(
        script,
        Tool("weather", "", WEATHER, Recorder("SECRET-RESULT"), node_id="t1", node_name="T1"),
        events,
    )
    kinds = [(e, d.get("state")) for e, d in events]
    assert kinds == [
        ("turn", "started"),
        ("turn", "finished"),
        ("tool_call", "started"),
        ("tool_call", "finished"),
        ("turn", "started"),
        ("turn", "finished"),
    ]
    first_done = events[1][1]
    assert first_done["turn"] == 1 and first_done["tool_calls"] == 1 and first_done["tokens"] == 4
    assert events[2][1]["turn"] == 1 and events[2][1]["tool_node_id"] == "t1"
    assert events[-1][1]["text"] == "Fine" and events[-1][1]["total_tokens"] == 11
    assert "Secretville" not in repr(events) and "SECRET-RESULT" not in repr(events)


async def test_the_final_request_is_told_with_its_reason() -> None:
    events: list[Any] = []
    script = Scripted(_asks(("c1", "weather", "{}")), _asks(("c2", "weather", "{}")), OK)
    await _run(script, events=events, max_iterations=2)
    started = [d for e, d in events if e == "turn" and d["state"] == "started"]
    assert [d.get("wrap_up") for d in started] == [None, None, "the limit of 2 iterations"]


def test_the_limits_are_a_loose_safety_net() -> None:
    from openartifact.agents.schemas import (
        AGENT_TOOL_RESULT_DEFAULT,
        ITERATIONS_DEFAULT,
        ITERATIONS_MAX,
        TOKEN_BUDGET_MIN,
        TOTAL_TIMEOUT_DEFAULT,
        TOTAL_TIMEOUT_MAX,
    )

    assert (ITERATIONS_DEFAULT, ITERATIONS_MAX) == (100, 500)
    assert (TOTAL_TIMEOUT_DEFAULT, TOTAL_TIMEOUT_MAX) == (900, 1800)
    assert AgentConfig().token_budget is None and AgentConfig().tool_result_chars is None
    assert AgentConfig().repeat_hint_after is None, "not set: the default of 3 applies"
    assert AgentConfig(repeat_hint_after=0).repeat_hint_after == 0, "0 switches the note off"
    with pytest.raises(ValueError, match="repeat_hint_after"):
        AgentConfig(repeat_hint_after=-1)
    assert (TOKEN_BUDGET_MIN, AGENT_TOOL_RESULT_DEFAULT) == (1000, 100000)
    with pytest.raises(ValueError, match="token_budget"):
        AgentConfig(token_budget=999)
    with pytest.raises(ValueError, match="tool_result_chars"):
        AgentConfig(tool_result_chars=499)
