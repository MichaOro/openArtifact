"""What a step of an agent with a fallback model records for the display and for later nodes (ADR-173 section 5): ``data.fallback_used``,
that a step of an agent without a fallback has no new key, and that a mock replays a fallback run unchanged."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from openartifact.engine.dry_run import mocked
from openartifact.engine.results import FileLimits
from openartifact.graph.mock import clean_mock
from tests.test_agent_runtime import OK
from tests.test_agent_switch import ANSWER, Played, _down, _frozen, _refused, _run, _timeout

NO_FALLBACK_KEYS = {"agent_id", "agent_version", "provider", "model", "usage", "finish_reason"}


async def test_fallback_used_is_true_after_a_switch() -> None:
    played = Played(main=[_timeout(), _timeout()], backup=[ANSWER])
    result = await _run(played)
    assert result.outcome == "pass" and played.models == ["main", "main", "backup"]
    assert result.data["fallback_used"] is True
    assert result.data["fallback_used"] is (len(result.data["fallback"]) > 0)


async def test_fallback_used_is_false_while_the_main_model_answers() -> None:
    played = Played(main=[OK], backup=[ANSWER])
    result = await _run(played)
    assert played.models == ["main"]
    assert result.data["fallback_used"] is False
    assert "fallback" not in result.data, (
        "the list of skipped models is there only from the switch on"
    )


async def test_fallback_used_stays_true_for_a_step_whose_fallback_failed_too() -> None:
    played = Played(main=[_down(503)], backup=[_down(503)])
    result = await _run(played, _frozen(retries=0))
    assert result.outcome == "fail" and played.models == ["main", "backup"]
    assert result.data["fallback_used"] is True and len(result.data["fallback"]) == 1


async def test_fallback_used_is_false_for_a_step_that_fails_for_a_reason_no_other_model_would_cure() -> (
    None
):
    played = Played(main=[_refused(400, "bad request")], backup=[ANSWER])
    result = await _run(played)
    assert (result.outcome, result.error_kind) == ("fail", "refused")
    assert played.models == ["main"]
    assert result.data["fallback_used"] is False and "fallback" not in result.data


async def test_fallback_used_is_false_for_a_step_that_fails_before_any_request() -> None:
    node = _frozen()
    node["config"] = {"agent_id": "a1", "inputs": ""}  # the required input has no value
    played = Played(main=[OK], backup=[ANSWER])
    result = await _run(played, node)
    assert result.outcome == "fail" and result.reason == "required input 'ticket' is not mapped"
    assert played.models == []
    assert result.data["fallback_used"] is False


async def test_a_second_visit_of_the_node_starts_again_with_fallback_used_false() -> None:
    played = Played(main=[_down(503), _down(503), OK], backup=[ANSWER])
    first, second = await _run(played), await _run(played)
    assert (first.data["fallback_used"], second.data["fallback_used"]) == (True, False)


@pytest.mark.parametrize("script", [[OK], [_down(503), _down(503)]], ids=["passes", "fails"])
async def test_a_step_of_an_agent_without_a_fallback_has_no_new_key(script: list[Any]) -> None:
    played = Played(main=script)
    result = await _run(played, _frozen(fallback=False))
    assert "fallback_used" not in result.data and "fallback" not in result.data
    assert set(result.data) >= NO_FALLBACK_KEYS
    assert "fallback_used" not in json.dumps(result.detail) and "fallback" not in result.detail


async def test_a_mock_replays_the_fallback_fields_of_a_step_unchanged() -> None:
    played = Played(main=[_timeout(), _timeout()], backup=[ANSWER])
    run = await _run(played)
    kept = json.loads(json.dumps(run.data))  # a stored step holds its data as JSON
    # what "Keep as mock" and "Use the result of the last run" send: the data of the step without the marks of a dry run
    stored = clean_mock(
        "agent", {"enabled": True, "outcome": run.outcome, "output": run.output, "data": kept}
    )
    assert stored["data"]["fallback_used"] is True
    assert stored["data"]["fallback"] == run.data["fallback"]
    replayed = await mocked(
        {"kind": "agent", "name": "Ask", "mock": stored}, SimpleNamespace(files=FileLimits())
    )
    assert replayed.data == {**kept, "mock": True}
    assert replayed.output == "From the fallback"
