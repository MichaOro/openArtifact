"""What a node's mock and a Trigger's test cases are checked for before they are stored (dry run): each refusal says in plain words what is wrong."""

from __future__ import annotations

from typing import Any

import pytest

from openartifact.graph import mock
from openartifact.graph.mock import MockError, clean_cases, clean_mock


def _circular() -> dict[str, Any]:
    data: dict[str, Any] = {}
    data["self"] = data
    return data


# ── a mock ───────────────────────────────────────────────────────────


def test_a_mock_gets_its_defaults_and_keeps_an_error_kind_only_for_a_failure() -> None:
    assert clean_mock("code", {}) == {
        "enabled": True,
        "outcome": "pass",
        "output": "",
        "data": {},
        "reason": "",
    }
    failing = clean_mock("code", {"outcome": "fail", "error_kind": "invalid_input", "data": None})
    assert failing["error_kind"] == "invalid_input" and failing["data"] == {}
    # a passing mock has no error: the kind is dropped, not kept
    assert "error_kind" not in clean_mock("code", {"error_kind": "invalid_input"})


@pytest.mark.parametrize(
    ("kind", "value", "message"),
    [
        ("if", {}, r"^A if hands over no result of its own, so it takes no mock$"),
        ("code", [], r"^A mock is an object with outcome, output, data and reason$"),
        ("code", {"colour": 1}, r"^A mock has no field 'colour'$"),
        ("code", {"outcome": "maybe"}, r"^The outcome of a mock is 'pass' or 'fail'$"),
        ("code", {"output": 3}, r"^The output and the reason of a mock are text$"),
        ("code", {"reason": None}, r"^The output and the reason of a mock are text$"),
        ("code", {"data": [1]}, r"^The data of a mock is a JSON object$"),
        (
            "code",
            {"outcome": "fail", "error_kind": "nonsense"},
            r"^The error kind of a mock is one of the keywords of the error kinds$",
        ),
        ("code", {"enabled": "yes"}, r"^'enabled' is true or false$"),
        ("code", {"data": {"x": {1, 2}}}, r"^The data of a mock is not valid JSON$"),
        ("code", {"data": _circular()}, r"^The data of a mock is not valid JSON$"),
        (
            "code",
            {"output": "x" * (mock.MAX_MOCK_BYTES + 1)},
            # a whole value and 64 KiB at the default size of a value (card #632 WP7; it was 64 KiB)
            r"^A mock may hold at most 1024 KiB \(it holds 1025 KiB\): the output, the reason and the data together, a whole value and 64 KiB "
            r"\(Settings > Personal > Execution > Size of a value kept whole\)$",
        ),
        (
            "code",
            {"output": "token ${secret:API}"},
            r"^A mock must not name a secret \(\$\{secret:\.\.\.\}\)",
        ),
        ("code", {"reason": "the key is hunter22"}, r"^A mock must not hold the value of a secret"),
    ],
)
def test_a_mock_that_cannot_be_stored_is_refused_in_plain_words(
    kind: str, value: Any, message: str
) -> None:
    with pytest.raises(MockError, match=message):
        clean_mock(kind, value, {"hunter22"})


def test_a_short_secret_is_not_looked_for_in_a_mock() -> None:
    assert clean_mock("code", {"output": "abc"}, {"abc", ""})["output"] == "abc"


# ── test cases ───────────────────────────────────────────────────────


def test_test_cases_are_stored_as_names_with_their_inputs() -> None:
    cases = [{"name": "first", "inputs": {"a": "1"}}, {"name": "second"}]
    assert clean_cases(cases) == [
        {"name": "first", "inputs": {"a": "1"}},
        {"name": "second", "inputs": {}},
    ]


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("cases", r"^The test cases are a list$"),
        (
            [{"name": f"c{i}"} for i in range(mock.MAX_CASES + 1)],
            r"^At most 20 test cases fit on a Trigger$",
        ),
        (["case"], r"^A test case has a name and its inputs$"),
        ([{"name": "a", "other": 1}], r"^A test case has a name and its inputs$"),
        ([{"name": " "}], r"^A test case needs a name of up to 60 characters$"),
        ([{"name": "n" * 61}], r"^A test case needs a name of up to 60 characters$"),
        ([{"name": "a"}, {"name": "a"}], r"^There are two test cases named 'a'$"),
        (
            [{"name": "a", "inputs": []}],
            r"^The inputs of a test case are text values by input name$",
        ),
        (
            [{"name": "a", "inputs": {"k": 1}}],
            r"^The inputs of a test case are text values by input name$",
        ),
        (
            [{"name": "a", "inputs": {"k": "v" * (mock.MAX_CASE_BYTES + 1)}}],
            r"^A test case is too large$",
        ),
        ([{"name": "a", "inputs": {"k": "${secret:API}"}}], r"^A mock must not name a secret"),
        (
            [{"name": "a", "inputs": {"k": "is hunter22"}}],
            r"^A mock must not hold the value of a secret",
        ),
    ],
)
def test_test_cases_that_cannot_be_stored_are_refused_in_plain_words(
    value: Any, message: str
) -> None:
    with pytest.raises(MockError, match=message):
        clean_cases(value, {"hunter22"})
