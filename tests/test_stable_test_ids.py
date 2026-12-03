"""A test id that holds the time of the run changes with every collection and breaks the distribution of the CI blocks (card #443)."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _ids(path: str) -> list[str]:
    done = subprocess.run(
        [sys.executable, "-m", "pytest", path, "--collect-only", "-q", "-p", "no:cacheprovider"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return [line for line in done.stdout.splitlines() if "::" in line]


@pytest.mark.slow(
    reason="collects the test files twice in a process of its own, a second apart (the old id held the time)"
)
def test_the_ids_of_the_forged_cookie_test_do_not_change_from_one_collection_to_the_next() -> None:
    first = _ids("tests/test_oidc_refusals.py")
    time.sleep(1.1)  # the old id held the time in seconds
    second = _ids("tests/test_oidc_refusals.py")
    assert first == second
    forged = [i for i in first if "signed_but_unreadable_or_too_old" in i]
    assert [i.rsplit("[", 1)[1] for i in forged] == ["not-json]", "json-but-no-object]", "too-old]"]
