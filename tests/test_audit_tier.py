"""tools/test_audit.sh --tier core|extended|full (card #465): the local run of a tier, as the CI runs it.

The script is run for real with stub programs for everything slow (ruff, mypy, node, coverage, pytest, the checks); the stubs
write each call, one argument at a time, to a log, and the tests read what the script would have run: without ``--tier`` exactly
what it ran before (no marker, no file list), with ``--tier`` the files and the marker of the tier from tools/tier_tests.py, a
block of a tier with ``--shard``, and no global bar of ``fail_under`` for a part of the tests. A wrong tier is refused before
anything runs.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SEP = "\x1f"

STUB = """#!/usr/bin/env bash
printf '%s' "$(basename "$0")" >> "$STUB_LOG"
for arg in "$@"; do printf '\\x1f%s' "$arg" >> "$STUB_LOG"; done
printf '\\n' >> "$STUB_LOG"
exit 0
"""

# python3: the tools that choose the tests are the real ones; every other call (the checks, pytest) is a stub
PYTHON = """#!/usr/bin/env bash
if [ "${1:-}" = "tools/tier_tests.py" ] || [ "${1:-}" = "tools/shard_tests.py" ] || [ "${1:-}" = "tools/test_changed.py" ]; then
  exec "$REAL_PYTHON" "$@"
fi
printf '%s' "python3" >> "$STUB_LOG"
for arg in "$@"; do printf '\\x1f%s' "$arg" >> "$STUB_LOG"; done
printf '\\n' >> "$STUB_LOG"
exit 0
"""


@pytest.fixture
def stubs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("ruff", "mypy", "node", "coverage", "taskset"):
        (bin_dir / name).write_text(STUB, encoding="utf-8")
        (bin_dir / name).chmod(0o755)
    (bin_dir / "python3").write_text(PYTHON, encoding="utf-8")
    (bin_dir / "python3").chmod(0o755)
    log = tmp_path / "calls.log"
    log.write_text("", encoding="utf-8")
    monkeypatch.setenv("STUB_LOG", str(log))
    monkeypatch.setenv(
        "REAL_PYTHON",
        subprocess.run(
            ["which", "python3"], capture_output=True, text=True, check=True
        ).stdout.strip(),
    )
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return log


def audit(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(ROOT / "tools" / "test_audit.sh"), *args, str(tmp_path / "out")],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
        timeout=300,
    )


def calls(log: Path) -> list[list[str]]:
    return [line.split(SEP) for line in log.read_text(encoding="utf-8").splitlines() if line]


def pytest_calls(log: Path) -> list[list[str]]:
    """The calls that run tests: `coverage run ... -m pytest ...` and `python3 -m pytest ...`."""
    return [c for c in calls(log) if "pytest" in c[1:] and c[0] in ("coverage", "python3")]


def tier_files(*args: str) -> list[str]:
    done = subprocess.run(
        [os.environ["REAL_PYTHON"], "tools/tier_tests.py", *args],
        capture_output=True,
        text=True,
        check=True,
        cwd=ROOT,
    )
    return done.stdout.split()


def marker_of(call: list[str]) -> str | None:
    """The expression after `-m` that follows `pytest` (the first `-m` of `coverage run -m pytest` is the module)."""
    args = call[1:]
    after = args[args.index("pytest") + 1 :]
    return after[after.index("-m") + 1] if "-m" in after else None


def test_without_a_tier_the_script_runs_what_it_ran_before_no_marker_and_no_file_list(
    stubs: Path, tmp_path: Path
) -> None:
    done = audit(tmp_path)
    assert done.returncode == 0, done.stderr
    python, e2e = pytest_calls(stubs)[0], pytest_calls(stubs)[-1]
    assert python == ["coverage", "run", "-m", "pytest", "-p", "no:cacheprovider", "-q"]
    assert e2e[:4] == ["python3", "-m", "pytest", "-m"] and e2e[4] == "e2e"
    assert not any(a.endswith(".py") for a in e2e)
    assert ["coverage", "report", "--skip-empty", "--sort=cover"] in [
        c[:4] for c in calls(stubs) if c[0] == "coverage"
    ]


def test_the_tier_core_runs_the_files_and_the_marker_of_the_tier_and_has_no_global_bar(
    stubs: Path, tmp_path: Path
) -> None:
    done = audit(tmp_path, "--tier", "core")
    assert done.returncode == 0, done.stderr
    python, e2e = pytest_calls(stubs)[0], pytest_calls(stubs)[-1]
    assert marker_of(python) == "not e2e and core"
    assert sorted(a for a in python if a.endswith(".py")) == sorted(
        tier_files("--tier", "core", "--group", "python")
    )
    assert marker_of(e2e) == "e2e and core"
    assert sorted(a for a in e2e if a.endswith(".py")) == sorted(
        tier_files("--tier", "core", "--group", "e2e")
    )
    report = next(c for c in calls(stubs) if c[0] == "coverage" and c[1] == "report")
    assert "--fail-under=0" in report  # 95 % is the bar of the full run, not of a part
    assert "mode: full, tier core" in (tmp_path / "out" / "audit.md").read_text(encoding="utf-8")


def test_the_tier_extended_runs_only_what_a_pull_request_does_not(
    stubs: Path, tmp_path: Path
) -> None:
    assert audit(tmp_path, "--tier", "extended").returncode == 0
    python = pytest_calls(stubs)[0]
    assert marker_of(python) == "not e2e and extended"
    assert sorted(a for a in python if a.endswith(".py")) == sorted(
        tier_files("--tier", "extended", "--group", "python")
    )
    assert not set(a for a in python if a.endswith(".py")) & {
        "tests/test_security.py",
        "tests/test_access.py",
    }


def test_the_tier_full_is_the_run_without_a_tier_and_keeps_the_bar(
    stubs: Path, tmp_path: Path
) -> None:
    assert audit(tmp_path, "--tier", "full").returncode == 0
    python = pytest_calls(stubs)[0]
    assert python == ["coverage", "run", "-m", "pytest", "-p", "no:cacheprovider", "-q"]
    report = next(c for c in calls(stubs) if c[0] == "coverage" and c[1] == "report")
    assert "--fail-under=0" not in report


def test_a_block_of_a_tier_takes_the_files_of_the_block_of_that_tier(
    stubs: Path, tmp_path: Path
) -> None:
    assert audit(tmp_path, "--tier", "core", "--shard", "2/4").returncode == 0
    runs = pytest_calls(stubs)
    rules, python, e2e = runs[0], runs[1], runs[-1]
    assert all(a.startswith("tests/") for a in rules if a.endswith(".py"))
    assert sorted(a for a in python if a.endswith(".py")) == sorted(
        tier_files("--select", "core", "python", "2/4")
    )
    assert marker_of(python) == "not e2e and core"
    assert sorted(a for a in e2e if a.endswith(".py")) == sorted(
        tier_files("--select", "core", "e2e", "2/4")
    )


def test_a_wrong_tier_or_a_tier_with_the_quick_run_is_refused_before_anything_runs(
    stubs: Path, tmp_path: Path
) -> None:
    for args in (("--tier", "nightly"), ("--tier",), ("--tier", "core", "--changed")):
        done = audit(tmp_path, *args)
        assert done.returncode == 2, (args, done.stdout, done.stderr)
        assert calls(stubs) == [], args  # not a single check ran
