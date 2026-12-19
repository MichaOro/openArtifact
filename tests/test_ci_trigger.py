"""tools/ci_trigger.py: a push to a branch that has an open pull request does not run the CI twice (card #465).

The pull request run is the one the rulesets require, so the push run steps aside. The check only asks GitHub for the open
pull requests of the branch; whatever goes wrong (no network, no permission, a limit of the API, a reply that is not a list)
means *run*, never skip.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

_PATH = Path(__file__).resolve().parents[1] / "tools" / "ci_trigger.py"
_SPEC = importlib.util.spec_from_file_location("ci_trigger", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
tool = importlib.util.module_from_spec(_SPEC)
sys.modules["ci_trigger"] = tool
_SPEC.loader.exec_module(tool)


class Fetching:
    """A fetch that answers with the given replies in turn (an exception is raised) and notes the calls."""

    def __init__(self, replies: list[Any]) -> None:
        self.replies = replies
        self.calls: list[tuple[str, str | None]] = []

    def __call__(self, url: str, token: str | None) -> Any:
        self.calls.append((url, token))
        reply = self.replies[min(len(self.calls), len(self.replies)) - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply


def test_an_open_pull_request_of_the_branch_means_the_push_run_steps_aside() -> None:
    fetch = Fetching([[{"number": 7}]])
    assert tool.should_skip("o/r", "feat/x", "tok", fetch) is True
    url, token = fetch.calls[0]
    assert "repos/o/r/pulls" in url and "state=open" in url and "head=o%3Afeat%2Fx" in url
    assert token == "tok"


def test_no_open_pull_request_means_run() -> None:
    assert tool.should_skip("o/r", "feat/x", "tok", Fetching([[]])) is False


def test_every_failure_means_run_and_a_refused_token_is_tried_once_without_it() -> None:
    assert (
        tool.should_skip("o/r", "b", "tok", Fetching([OSError("down"), OSError("down")])) is False
    )
    assert (
        tool.should_skip("o/r", "b", "tok", Fetching([{"message": "Bad credentials"}])) is False
    )  # not a list
    # the token has no right to read pull requests: the same public question without it
    fetch = Fetching([OSError("403"), [{"number": 1}]])
    assert tool.should_skip("o/r", "b", "tok", fetch) is True
    assert [t for _, t in fetch.calls] == ["tok", None]


def test_a_missing_repository_or_branch_means_run_without_asking() -> None:
    fetch = Fetching([[{"number": 1}]])
    assert tool.should_skip("", "b", None, fetch) is False
    assert tool.should_skip("o/r", "", None, fetch) is False
    assert fetch.calls == []


def test_a_push_to_main_or_develop_always_runs_also_while_a_pull_request_of_it_is_open() -> None:
    """ADR-187: each commit of main and develop keeps its own result. The pull request of develop into main is open while a
    release is prepared and a newer push cancels its runs, so a push run of develop that stepped aside would leave commits
    without a result."""
    fetch = Fetching([[{"number": 42}]])
    assert tool.should_skip("o/r", "develop", "tok", fetch) is False
    assert tool.should_skip("o/r", "main", "tok", fetch) is False
    assert fetch.calls == []
    # only the two branches themselves
    assert tool.should_skip("o/r", "feat/develop", "tok", fetch) is True


def test_the_command_line_writes_skip_to_the_output_file_and_only_for_a_push(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "out"
    monkeypatch.setattr(tool, "fetch_json", lambda url, token: [{"number": 3}])
    for key, value in {
        "GITHUB_REPOSITORY": "o/r",
        "BRANCH": "feat/x",
        "EVENT": "push",
        "GITHUB_OUTPUT": str(out),
    }.items():
        monkeypatch.setenv(key, value)
    assert tool.main() == 0
    assert out.read_text(encoding="utf-8") == "skip=true\n"
    out.write_text("", encoding="utf-8")
    monkeypatch.setenv("EVENT", "pull_request")  # the pull request run never steps aside
    assert tool.main() == 0
    assert out.read_text(encoding="utf-8") == "skip=false\n"
