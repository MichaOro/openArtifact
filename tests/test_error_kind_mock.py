"""The mock of a node names the keyword of a simulated failure (ADR-111): what a condition on ``${(Node).error_kind}`` reads in a dry run."""

from __future__ import annotations

import pytest

from openartifact.engine.dry_run import mocked
from openartifact.graph.mock import MockError, clean_mock


def test_a_failing_mock_may_name_the_keyword_and_a_wrong_one_is_refused() -> None:
    kept = clean_mock("http", {"outcome": "fail", "error_kind": "timeout", "reason": "slow"})
    assert kept["error_kind"] == "timeout"
    assert "error_kind" not in clean_mock("http", {"outcome": "pass", "error_kind": "timeout"})
    assert "error_kind" not in clean_mock("http", {"outcome": "fail"}), "unnamed: unknown"
    with pytest.raises(MockError, match="error kind"):
        clean_mock("http", {"outcome": "fail", "error_kind": "Timeout!"})


async def test_the_dry_run_hands_over_the_keyword_of_a_failing_mock() -> None:
    named = await mocked({"mock": {"outcome": "fail", "error_kind": "not_found"}}, None)
    assert (named.outcome, named.error_kind) == ("fail", "not_found")
    unnamed = await mocked({"mock": {"outcome": "fail"}}, None)
    assert unnamed.error_kind == "unknown"
    passing = await mocked({"mock": {"outcome": "pass", "error_kind": "timeout"}}, None)
    assert passing.error_kind == ""
