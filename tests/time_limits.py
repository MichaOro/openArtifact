"""Time limits per test (card #443): report and warn, never fail.

What is measured is the phase ``call`` of a test: not its set-up, not its tear-down, not the time of its fixtures.
From ``slow_warn_seconds`` (5) a test is named as slow, from ``slow_very_seconds`` (30) as very slow. Both are only
warnings: the one hard limit stays ``timeout`` of pytest-timeout (pyproject.toml). The values are set in pyproject.toml
and overridden by ``OPENARTIFACT_TEST_WARN_AFTER`` and ``OPENARTIFACT_TEST_VERY_SLOW_AFTER`` (seconds); they are
the durations of a test without load, a CI runner is slower, so crossing one is a hint and no verdict.

A test that is slow for a good reason carries ``@pytest.mark.slow(reason="...")`` and is not named; a ``slow`` without
a reason is an error of the collection. At the end of every run the slowest tests (``slowest_report_count``, 50; 0
turns it off) are listed with file, test and duration; in GitHub Actions the warnings are also ``::warning::``
annotations and the report is appended to the job summary.

The module is a plugin that ``tests/conftest.py`` names in ``pytest_plugins``; it has no test of its own.
"""

from __future__ import annotations

import os
from typing import Any

import pytest

WARN_ENV = "OPENARTIFACT_TEST_WARN_AFTER"
VERY_SLOW_ENV = "OPENARTIFACT_TEST_VERY_SLOW_AFTER"
_DURATIONS = pytest.StashKey[list[tuple[str, float, bool]]]()
_LIMITS = pytest.StashKey[tuple[float, float, int]]()


def _seconds(config: pytest.Config, ini: str, env: str) -> float:
    raw = os.environ.get(env) or str(config.getini(ini))
    try:
        value = float(raw)
    except ValueError:
        value = -1.0
    if value <= 0:
        source = env if os.environ.get(env) else ini
        raise pytest.UsageError(f"{source}: {raw!r} is not a number of seconds above zero")
    return value


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addini(
        "slow_warn_seconds", "a test whose call takes longer is named as slow", default="5"
    )
    parser.addini(
        "slow_very_seconds", "a test whose call takes longer is named as very slow", default="30"
    )
    parser.addini(
        "slowest_report_count",
        "how many of the slowest tests the report lists (0: none)",
        default="50",
    )


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "slow(reason): a test that is slow for a stated reason; it is not named in the time warnings",
    )
    warn = _seconds(config, "slow_warn_seconds", WARN_ENV)
    very = _seconds(config, "slow_very_seconds", VERY_SLOW_ENV)
    if very < warn:
        raise pytest.UsageError(f"the very slow limit ({very}s) is below the slow limit ({warn}s)")
    try:
        count = int(str(config.getini("slowest_report_count")))
    except ValueError:
        count = -1
    if count < 0:
        raise pytest.UsageError("slowest_report_count must be a whole number, 0 or more")
    config.stash[_LIMITS] = (warn, very, count)
    config.stash[_DURATIONS] = []
    config.pluginmanager.register(_Recorder(config.stash[_DURATIONS]), "time-limits-recorder")


class _Recorder:
    def __init__(self, seen: list[tuple[str, float, bool]]) -> None:
        self.seen = seen

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.when == "call":
            self.seen.append((report.nodeid, report.duration, "slow" in report.keywords))


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        for mark in item.iter_markers("slow"):
            reason = mark.kwargs.get("reason", mark.args[0] if mark.args else None)
            if not isinstance(reason, str) or not reason.strip():
                raise pytest.UsageError(
                    f"{item.nodeid}: the marker slow needs a reason, @pytest.mark.slow(reason='why it takes long')"
                )


def _lines(config: pytest.Config) -> tuple[list[str], list[str]]:
    warn, very, count = config.stash[_LIMITS]
    seen = config.stash[_DURATIONS]
    named = sorted((d for d in seen if d[1] >= warn and not d[2]), key=lambda d: -d[1])
    notes = [
        f"{'VERY SLOW' if d >= very else 'SLOW'} {node} took {d:.1f}s "
        f"(limit {very if d >= very else warn:g}s; mark it slow(reason=...) if it must be)"
        for node, d, _ in named
    ]
    top = [
        f"{d:8.2f}s  {node}{'  [slow]' if slow else ''}"
        for node, d, slow in sorted((d for d in seen if d[1] >= 0.005), key=lambda d: -d[1])[:count]
    ]
    return notes, top


def pytest_terminal_summary(terminalreporter: Any, config: pytest.Config) -> None:
    if _LIMITS not in config.stash:
        return
    notes, top = _lines(config)
    ci = os.environ.get("GITHUB_ACTIONS") == "true"
    if notes:
        terminalreporter.section("slow tests (a warning, no failure)")
        for note in notes:
            terminalreporter.write_line(f"::warning::{note}" if ci else note)
    if top:
        terminalreporter.section(f"the {len(top)} slowest tests (phase call)")
        for line in top:
            terminalreporter.write_line(line)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary and top:
        with open(summary, "a", encoding="utf-8") as out:
            out.write("### Slowest tests (phase call)\n\n```\n" + "\n".join(top) + "\n```\n")
