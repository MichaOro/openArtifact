"""The tool result limit of an agent (ADR-170): 100000 characters unless set, no upper limit, and nothing else cuts a result below it.

The assistant keeps its own, smaller limit (12000 characters, 16 KiB), and the tools that read a card body in parts keep their own bounds.
"""

from __future__ import annotations

import json
from collections.abc import Generator, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.agents.runtime import run_node
from openartifact.agents.schemas import (
    AGENT_TOOL_RESULT_DEFAULT,
    TOOL_RESULT_DEFAULT,
    TOOL_RESULT_MAX,
    TOOL_RESULT_MIN,
    AgentConfig,
)
from openartifact.agents.tools import TOOL_RESULT_LIMIT_BYTES, Tool, Toolbox
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine.agent_turns import fit
from openartifact.graph.node_types import SettingError, node_type
from openartifact.models import NodeKind
from tests.agent_support import HEADERS, SECURE, FakeLlm, fake_llm, make_agent, make_provider
from tests.test_agent_loop import WEATHER, Recorder, _asks, _box, _with_tools
from tests.test_agent_node import _flow, _run
from tests.test_agent_runtime import OK, VIEW, Scripted


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    with TestClient(_create_app(migrated_settings.model_copy(update=SECURE))) as client:
        client.headers.update(HEADERS)
        yield client


@pytest.fixture
def llm() -> Iterator[FakeLlm]:
    with fake_llm() as server:
        yield server


# ── the bounds ───────────────────────────────────────────────────────


def test_the_default_of_an_agent_is_100000_and_the_tools_of_a_card_keep_their_own() -> None:
    assert AGENT_TOOL_RESULT_DEFAULT == 100000
    assert (TOOL_RESULT_MIN, TOOL_RESULT_MAX, TOOL_RESULT_DEFAULT) == (500, 100000, 12000), (
        "the tools that read a card body in parts keep their bounds"
    )


def test_the_agent_accepts_a_million_characters_and_refuses_less_than_the_minimum() -> None:
    assert AgentConfig(tool_result_chars=1_000_000).tool_result_chars == 1_000_000
    assert AgentConfig(tool_result_chars=500).tool_result_chars == 500
    with pytest.raises(ValueError, match="tool_result_chars"):
        AgentConfig(tool_result_chars=499)


def test_the_node_setting_has_no_upper_bound_and_keeps_the_minimum() -> None:
    setting = next(s for s in node_type(NodeKind.AGENT).settings if s.key == "tool_result_chars")
    assert (setting.minimum, setting.maximum) == (500, None)
    assert setting.validate(1_000_000) == 1_000_000
    with pytest.raises(SettingError, match="'tool_result_chars' must be at least 500"):
        setting.validate(499)


def test_the_agent_api_and_the_node_take_a_million_characters(
    api: TestClient, llm: FakeLlm
) -> None:
    make_provider(api, llm)
    agent = make_agent(api, tool_result_chars=1_000_000)
    assert agent["published"]["tool_result_chars"] == 1_000_000
    refused = api.post(
        "/api/agents",
        json={"name": "Low", "draft": {"user_prompt": "Hi", "tool_result_chars": 499}},
    )
    assert refused.status_code == 422 and "tool_result_chars" in refused.text
    run = _run(api, _flow(api, make_agent(api, "Plain"), tool_result_chars=2_000_000))
    step = next(r for r in run["node_results"] if r["kind"] == "agent")
    detail = api.get(
        f"/api/tasks/{run['task']['id']}/executions/{run['execution_id']}/steps/{step['id']}"
    ).json()["detail"]
    assert detail["settings"]["tool_result_chars"] == 2_000_000


# ── what the model reads ─────────────────────────────────────────────


async def _read(result_chars: int | None, size: int) -> tuple[Any, str]:
    """Run an agent whose tool returns ``size`` characters; the result and what the model read of it in the next request."""
    script = Scripted(_asks(("c1", "weather", "{}")), OK)
    node = {} if result_chars is None else {"tool_result_chars": result_chars}
    result = await run_node(
        _with_tools(**node),
        VIEW,
        "key",
        complete=script.complete,
        sleep=script.sleep,
        open_tools=_box(Tool("weather", "", WEATHER, Recorder("x" * size))),
    )
    return result, script.calls[1]["messages"][-1]["content"]


async def test_a_result_of_50000_characters_reaches_the_model_whole_by_default() -> None:
    result, sent = await _read(None, 50_000)
    assert sent == "x" * 50_000, "no cut at 12000 and none at 16 KiB"
    (call,) = result.detail["turns"][0]["tool_calls"]
    assert call["result"] == "x" * 50_000 and call["result_chars"] == 50_000


async def test_a_result_of_200000_characters_reaches_the_model_whole_with_a_limit_of_300000() -> (
    None
):
    result, sent = await _read(300_000, 200_000)
    assert sent == "x" * 200_000
    (call,) = result.detail["turns"][0]["tool_calls"]
    assert call["result"] == "x" * 200_000


async def test_a_result_is_cut_at_100000_characters_when_no_limit_is_set() -> None:
    _, sent = await _read(None, 150_000)
    assert sent.startswith("x" * 100_000) and "[cut for the model: 50000 more characters" in sent
    assert len(sent) < 100_200


async def test_a_result_is_cut_at_the_limit_of_the_node_with_the_note() -> None:
    result, sent = await _read(1000, 10_000)
    assert sent.startswith("x" * 1000) and "[cut for the model: 9000 more characters" in sent
    assert len(sent) < 1200
    (call,) = result.detail["turns"][0]["tool_calls"]
    assert call["result_chars"] == 10_000, "the step keeps what the tool returned"


async def test_a_result_beyond_the_limit_of_the_box_is_cut_there_with_the_note() -> None:
    """The box keeps up to four bytes for each character of the limit; what is longer is cut there and says so."""
    result, sent = await _read(300_000, 1_500_000)
    assert sent.startswith("x" * 300_000) and "[cut for the model:" in sent and len(sent) < 300_200
    (call,) = result.detail["turns"][0]["tool_calls"]
    assert call["result"].endswith("[cut: the result is longer than 1200000 bytes]")
    assert call["result_chars"] == 1_200_000


async def test_a_toolbox_follows_the_limit_of_the_node_and_never_goes_below_16_kib() -> None:
    def box(size: int) -> Toolbox:
        return Toolbox([Tool("t", "", WEATHER, Recorder("x" * size))])

    plain = box(30_000)
    assert plain.result_limit_bytes == TOOL_RESULT_LIMIT_BYTES
    cut = (await plain.call("c", "t", "{}")).result
    assert len(cut.encode()) == TOOL_RESULT_LIMIT_BYTES
    assert cut.endswith("[cut: the result is longer than 16 KiB]")
    plain.set_result_limit(100)  # a small limit of the node does not shrink the box
    assert plain.result_limit_bytes == TOOL_RESULT_LIMIT_BYTES
    plain.set_result_limit(100_000)
    assert plain.result_limit_bytes == 400_000
    assert (await plain.call("c", "t", "{}")).result == "x" * 30_000
    wide = box(500_000)
    wide.set_result_limit(100_000)
    cut = (await wide.call("c", "t", "{}")).result
    assert len(cut.encode()) == 400_000 and cut.endswith(
        "[cut: the result is longer than 400000 bytes]"
    )


# ── the assistant keeps its own limit ────────────────────────────────


def test_the_assistant_reads_12000_characters_and_its_box_cuts_at_16_kib() -> None:
    from openartifact.assistant.session import loop_settings

    settings = loop_settings({"settings": {}})
    assert settings["tool_result_chars"] == TOOL_RESULT_DEFAULT == 12000
    assert Toolbox([]).result_limit_bytes == TOOL_RESULT_LIMIT_BYTES == 16 * 1024


async def test_the_assistant_loop_cuts_a_result_at_12000_characters() -> None:
    from openartifact.agents.loop import run_turns
    from openartifact.assistant.session import loop_settings
    from tests.test_agent_runtime import ENDPOINT

    script = Scripted(_asks(("c1", "weather", "{}")), OK)
    box = Toolbox([Tool("weather", "", WEATHER, Recorder("y" * 30_000))])
    messages: list[dict[str, Any]] = [{"role": "user", "content": "go"}]
    data: dict[str, Any] = {"usage": None, "finish_reason": None, "attempts": 0}
    detail: dict[str, Any] = {"turns": [], "attempts": []}
    import time

    await run_turns(
        time.monotonic(),
        ENDPOINT,
        "small",
        messages,
        loop_settings({"settings": {}}),
        box,
        data,
        detail,
        complete=script.complete,
        sleep=script.sleep,
    )
    sent = script.calls[1]["messages"][-1]["content"]
    assert sent.startswith("y" * 12000) and "[cut for the model:" in sent and len(sent) < 12200
    (call,) = detail["turns"][0]["tool_calls"]
    assert call["result"].endswith("[cut: the result is longer than 16 KiB]")


# ── what the store keeps ─────────────────────────────────────────────


def test_a_result_of_100000_characters_is_stored_whole_at_the_default_limit_of_the_step() -> None:
    from openartifact.engine.storage import STEP_OUTPUT_CHARS

    payload = {"tool_calls": [{"tool": "a", "arguments": "{}", "result": "r" * 100_000}]}
    kept, size = fit(payload, STEP_OUTPUT_CHARS, 8 * 1024 * 1024)
    (call,) = kept["tool_calls"]
    assert call["result"] == "r" * 100_000 and "cut" not in call and size > 100_000


def test_a_result_of_a_million_characters_is_cut_by_the_store_and_the_round_is_not_lost() -> None:
    from openartifact.engine.storage import STEP_OUTPUT_CHARS

    payload = {
        "tokens": 7,
        "tool_calls": [{"tool": "a", "arguments": "{}", "result": "r" * 1_000_000}],
    }
    kept, size = fit(payload, STEP_OUTPUT_CHARS, 8 * 1024 * 1024)
    (call,) = kept["tool_calls"]
    assert call["cut"] is True and call["result"].endswith(
        f"[truncated: {1_000_000 - STEP_OUTPUT_CHARS} characters left out]"
    )
    assert kept["tokens"] == 7 and "omitted" not in kept and size < 8 * 1024 * 1024
    json.dumps(kept)  # what is stored is plain JSON


def test_a_round_of_several_large_results_over_the_room_of_the_run_keeps_its_numbers() -> None:
    payload = {
        "tokens": 7,
        "tool_calls": [
            {"tool": "a", "args_key": "k", "arguments": "{}", "result": "r" * 100_000}
            for _ in range(3)
        ],
    }
    kept, size = fit(payload, 256 * 1024, 200_000)
    assert kept["omitted"] == "run_limit" and size < 200_000
    assert all(c["result"] == "" and c["cut"] is True for c in kept["tool_calls"])


async def test_a_million_characters_through_the_loop_do_not_break_the_run() -> None:
    result, sent = await _read(1_000_000, 1_000_000)
    assert result.outcome == "pass" and sent == "x" * 1_000_000
