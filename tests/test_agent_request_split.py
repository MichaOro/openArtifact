"""What an agent request consists of: the estimated split by part and the cached tokens the provider reports, in the step of a run
(ADR-037 addendum "What a request consists of"). The split is computed by the loop from the messages it sends; the numbers of the
provider are shown next to it as they come, a number the provider did not send stays unknown. Nothing here changes what is sent."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest

from openartifact.agents import client
from openartifact.agents.client import Completion
from openartifact.agents.context_window import (
    CHARS_PER_TOKEN,
    estimate_tokens,
    request_split,
    shape_messages,
)
from openartifact.agents.runtime import run_node
from openartifact.agents.tools import Tool
from tests.agent_support import FakeLlm, completion, fake_llm
from tests.test_agent_loop import WEATHER, Recorder, _asks, _box, _with_tools
from tests.test_agent_runtime import MESSAGES, VIEW, Scripted, _endpoint


@pytest.fixture
def llm() -> Iterator[FakeLlm]:
    with fake_llm() as server:
        yield server


# ── the split of one request ─────────────────────────────────────────


def test_the_split_counts_the_fixed_part_the_tools_the_history_and_the_results_apart() -> None:
    tools = [{"type": "function", "function": {"name": "weather", "description": "x" * 100}}]
    view: list[dict[str, Any]] = [
        {"role": "system", "content": "s" * 400},
        {"role": "user", "content": "u" * 800},
        {"role": "assistant", "content": "a" * 120},
        {"role": "tool", "tool_call_id": "c1", "content": "r" * 2000},
        {
            "role": "user",
            "content": "n" * 40,
        },  # a later user message (a note of the loop) is history, not fixed
    ]
    split = request_split(view, tools)
    assert split["fixed"]["chars"] == 1200, "the system prompt and the FIRST user message"
    assert split["history"]["chars"] == 160, "the answers and the later notes"
    assert split["results"]["chars"] == 2000
    assert split["tools"]["chars"] == len(json.dumps(tools, separators=(",", ":")))
    assert split["results"]["cut"] == 0
    for part in ("fixed", "tools", "history", "results"):
        assert split[part]["tokens"] == estimate_tokens(split[part]["chars"])
    assert estimate_tokens(CHARS_PER_TOKEN) == 1 and estimate_tokens(CHARS_PER_TOKEN + 1) == 2, (
        "rounded up"
    )


def test_a_request_without_tools_has_a_tools_part_of_nothing_and_the_tool_calls_of_an_answer_count_as_history() -> (
    None
):
    call = {"id": "c1", "type": "function", "function": {"name": "weather", "arguments": "{}"}}
    split = request_split(
        [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": None, "tool_calls": [call]},
        ],
        None,
    )
    assert split["tools"] == {"chars": 0, "tokens": 0}
    assert split["history"]["chars"] == len(json.dumps(call, separators=(",", ":")))


def test_the_split_counts_the_results_the_model_reads_cut_or_shortened() -> None:
    """The number of cut results comes from the view the model reads (``shape_messages``), so it is what the model really got."""
    conversation: list[dict[str, Any]] = [{"role": "user", "content": "go"}]
    for n in range(1, 5):  # four rounds, each with one big result and one small
        call = {"id": f"c{n}", "type": "function", "function": {"name": "w", "arguments": "{}"}}
        conversation.append({"role": "assistant", "content": None, "tool_calls": [call]})
        conversation.append({"role": "tool", "tool_call_id": f"c{n}", "content": "x" * 5000})
        conversation.append({"role": "tool", "tool_call_id": f"c{n}", "content": "small"})
    view = shape_messages(conversation, result_chars=4000)
    split = request_split(view, None)
    # the newest two rounds are cut at 4000; the two older ones are shortened to 1500: four big results are cut or shortened
    assert split["results"]["cut"] == 4
    assert split["results"]["chars"] < 4 * 5000, (
        "the cut results are smaller than what the tools returned"
    )
    untouched = request_split(shape_messages(conversation[:3], result_chars=9000), None)
    assert untouched["results"]["cut"] == 0


# ── the cached tokens of the provider ────────────────────────────────


@pytest.mark.parametrize(
    ("usage", "expected"),
    [
        (
            {"prompt_tokens": 9, "prompt_tokens_details": {"cached_tokens": 6}},
            6,
        ),  # OpenAI and compatible
        ({"prompt_tokens": 9, "prompt_cache_hit_tokens": 4}, 4),  # DeepSeek
        ({"prompt_tokens": 9, "cache_read_input_tokens": 3}, 3),  # an Anthropic-style pass-through
        ({"prompt_tokens": 9, "prompt_tokens_details": {"cached_tokens": 0}}, 0),  # said 0: it is 0
        ({"prompt_tokens": 9}, None),  # not said: unknown, never 0
        ({"prompt_tokens": 9, "prompt_tokens_details": {"cached_tokens": "many"}}, None),
        ({"prompt_tokens": 9, "prompt_tokens_details": {"cached_tokens": True}}, None),
        ({"prompt_tokens": 9, "prompt_tokens_details": {"cached_tokens": -1}}, None),
        ({"prompt_tokens": 9, "prompt_tokens_details": None}, None),
    ],
)
async def test_the_cached_tokens_are_read_from_the_fields_providers_use_and_stay_unknown_otherwise(
    llm: FakeLlm, usage: dict[str, Any], expected: int | None
) -> None:
    llm.script = [(200, completion("a", usage=usage))]
    done = await client.complete(_endpoint(llm), "small", MESSAGES, timeout=5)
    assert done.cached_tokens == expected


async def test_the_usage_of_a_completion_keeps_its_three_numbers_the_cached_ones_are_apart() -> (
    None
):
    done = Completion("a", "stop", 9, 2, 11, 200, cached_tokens=6)
    assert done.usage() == {"prompt_tokens": 9, "completion_tokens": 2, "total_tokens": 11}


# ── the step of a run ────────────────────────────────────────────────


async def test_every_round_of_the_step_has_its_split_and_what_the_provider_said_in_order() -> None:
    weather = Recorder("Sunny, 21 C")
    asks = Completion("", "tool_calls", 30, 4, 34, 200, _asks(("c1", "weather", "{}")).tool_calls)
    asks_again = Completion(
        "",
        "tool_calls",
        60,
        4,
        64,
        200,
        _asks(("c2", "weather", "{}")).tool_calls,
        cached_tokens=40,
    )
    final = Completion("Fine", "stop", 90, 3, 93, 200, cached_tokens=70)
    script = Scripted(asks, asks_again, final)
    result = await run_node(
        _with_tools(),
        VIEW,
        "key",
        complete=script.complete,
        sleep=script.sleep,
        open_tools=_box(Tool("weather", "The weather of a city", WEATHER, weather)),
    )
    turns = result.detail["turns"]  # type: ignore[index]
    assert [t["tokens"] for t in turns] == [34, 64, 93]
    assert [t["prompt_tokens"] for t in turns] == [30, 60, 90]
    assert [t["completion_tokens"] for t in turns] == [4, 4, 3]
    assert "cached_tokens" not in turns[0], "the provider said nothing in round 1: no 0 is made up"
    assert [t.get("cached_tokens") for t in turns[1:]] == [40, 70]
    # the split is computed from the messages of EACH request: the fixed part stays, the history and the results grow
    for turn, sent in zip(turns, script.calls, strict=True):
        assert turn["split"] == request_split(sent["messages"], sent.get("tools"))
    fixed = [t["split"]["fixed"]["chars"] for t in turns]
    assert fixed[0] == fixed[1] == fixed[2] > 0, "the prompts are the same in every request"
    results = [t["split"]["results"]["chars"] for t in turns]
    assert (
        results[0] == 0
        and results[1] == len("Sunny, 21 C")
        and results[2] == 2 * len("Sunny, 21 C")
    )
    history = [t["split"]["history"]["chars"] for t in turns]
    assert history[0] == 0 < history[1] < history[2]
    assert turns[0]["split"]["tools"]["chars"] > 0, "the tool descriptions are in the request"
    # the run's usage is the sum of the three requests, as before: the cached numbers do not change it
    assert result.data["usage"] == {  # type: ignore[index]
        "prompt_tokens": 180,
        "completion_tokens": 11,
        "total_tokens": 191,
    }


async def test_the_split_of_the_step_holds_numbers_and_no_text_of_the_conversation() -> None:
    secret = "the-customer-said-this-and-it-must-not-be-copied"
    weather = Recorder(secret)
    script = Scripted(_asks(("c1", "weather", "{}")), Completion("Done", "stop", 5, 2, 7, 200))
    result = await run_node(
        _with_tools(),
        VIEW,
        "key",
        complete=script.complete,
        sleep=script.sleep,
        open_tools=_box(Tool("weather", "", WEATHER, weather)),
    )
    for turn in result.detail["turns"]:  # type: ignore[index]
        split = turn["split"]
        assert set(split) == {"fixed", "tools", "history", "results"}
        flat = json.dumps(split)
        assert secret not in flat and "Login is broken" not in flat, (
            "numbers only, no message content"
        )
        assert all(
            isinstance(v, int) and not isinstance(v, bool)
            for part in split.values()
            for v in part.values()
        )


async def test_a_failed_request_still_records_what_it_consisted_of() -> None:
    from openartifact.agents.client import ProviderError

    script = Scripted(ProviderError("HTTP 400: too large", status=400))
    result = await run_node(
        _with_tools(), VIEW, "key", complete=script.complete, sleep=script.sleep, open_tools=_box()
    )
    (turn, *_) = result.detail["turns"]  # type: ignore[index]
    assert turn["error"] and turn["split"]["fixed"]["chars"] > 0
    assert "cached_tokens" not in turn and "prompt_tokens" not in turn
