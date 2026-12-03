"""tests/time_limits.py (card #443): a slow test is named, never failed; ``slow`` needs a reason; the report lists the slowest."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest_plugins = ["pytester"]

_BODY = """
import time
import pytest

def test_quick():
    pass

def test_a_little_slow():
    time.sleep(0.25)

def test_very_slow():
    time.sleep(0.6)

@pytest.fixture
def slow_fixture():
    time.sleep(0.4)
    yield
    time.sleep(0.4)

def test_slow_only_in_its_fixture(slow_fixture):
    pass

@pytest.mark.slow(reason="waits for a real timer")
def test_slow_with_a_reason():
    time.sleep(0.7)
"""


@pytest.fixture(autouse=True)
def _repository_on_the_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """The inner runs are processes of their own (the browser and asyncio plugins do not nest in a run): they find ``tests.time_limits`` here."""
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1]))


@pytest.fixture
def run(pytester: pytest.Pytester) -> pytest.RunResult:
    pytester.makeini(
        "[pytest]\nslow_warn_seconds = 0.2\nslow_very_seconds = 0.5\nslowest_report_count = 3\n"
    )
    pytester.makepyfile(test_inner=_BODY)
    return pytester.runpytest_subprocess("-p", "tests.time_limits", "-p", "no:cacheprovider")


def test_a_test_over_the_limit_is_named_as_slow_and_one_over_the_second_limit_as_very_slow(
    run: pytest.RunResult,
) -> None:
    run.assert_outcomes(passed=5)  # a warning, never a failure
    out = run.stdout.str()
    assert "SLOW test_inner.py::test_a_little_slow took " in out
    assert "VERY SLOW test_inner.py::test_very_slow took " in out


def test_a_quick_test_a_slow_fixture_and_a_slow_marked_test_are_not_named(
    run: pytest.RunResult,
) -> None:
    named = [line for line in run.stdout.lines if "SLOW test_inner" in line]
    assert len(named) == 2
    assert not any(n in line for line in named for n in ("test_quick", "fixture", "with_a_reason"))


def test_the_report_lists_the_slowest_call_phases_and_no_more_than_the_count(
    run: pytest.RunResult,
) -> None:
    lines = run.stdout.lines
    start = next(i for i, line in enumerate(lines) if "3 slowest tests" in line)
    rows = [line for line in lines[start + 1 :] if "test_inner.py::" in line]
    assert [r.split()[1] for r in rows] == [
        "test_inner.py::test_slow_with_a_reason",
        "test_inner.py::test_very_slow",
        "test_inner.py::test_a_little_slow",
    ]
    assert "[slow]" in rows[0]


def test_slow_without_a_reason_is_an_error_of_the_collection(pytester: pytest.Pytester) -> None:
    pytester.makepyfile(test_inner="import pytest\n\n@pytest.mark.slow\ndef test_a():\n    pass\n")
    result = pytester.runpytest_subprocess("-p", "tests.time_limits")
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(["*test_inner.py::test_a: the marker slow needs a reason*"])


def test_slow_with_an_empty_reason_is_an_error_too(pytester: pytest.Pytester) -> None:
    pytester.makepyfile(
        test_inner="import pytest\n\n@pytest.mark.slow(reason=' ')\ndef test_a():\n    pass\n"
    )
    result = pytester.runpytest_subprocess("-p", "tests.time_limits")
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(["*needs a reason*"])


def test_the_limits_come_from_the_environment_and_a_bad_value_is_refused(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytester.makepyfile(test_inner="import time\n\ndef test_a():\n    time.sleep(0.15)\n")
    monkeypatch.setenv("OPENARTIFACT_TEST_WARN_AFTER", "0.1")
    named = pytester.runpytest_subprocess("-p", "tests.time_limits").stdout.str()
    assert "SLOW test_inner.py::test_a" in named
    monkeypatch.setenv("OPENARTIFACT_TEST_WARN_AFTER", "soon")
    refused = pytester.runpytest_subprocess("-p", "tests.time_limits")
    assert refused.ret == pytest.ExitCode.USAGE_ERROR
    refused.stderr.fnmatch_lines(
        ["*OPENARTIFACT_TEST_WARN_AFTER: 'soon' is not a number of seconds*"]
    )


def test_in_github_actions_a_warning_is_an_annotation_and_the_report_goes_to_the_job_summary(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    summary = pytester.path / "summary.md"
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("OPENARTIFACT_TEST_WARN_AFTER", "0.1")
    pytester.makepyfile(test_inner="import time\n\ndef test_a():\n    time.sleep(0.15)\n")
    result = pytester.runpytest_subprocess("-p", "tests.time_limits")
    assert "::warning::SLOW test_inner.py::test_a took" in result.stdout.str()
    assert "test_inner.py::test_a" in summary.read_text()
