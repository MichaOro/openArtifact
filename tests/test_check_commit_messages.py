"""tools/check_commit_messages.py: the commit subject format that release-please reads."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "tools" / "check_commit_messages.py"
_SPEC = importlib.util.spec_from_file_location("check_commit_messages", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
tool = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(tool)


@pytest.mark.parametrize(
    "subject",
    [
        "feat: a new thing",
        "fix(board): the lane count",
        "feat(api)!: remove the old route",
        "chore(main): release 0.2.0",
        "merge: feature into integration",
        "revert: undo the change",
        "Merge pull request #13 from MichaOro/feat/agent-sandbox",
        "Merge branch 'main' into feat/x",
        'Revert "feat: a thing"',
        "fixup! fix: a thing",
    ],
)
def test_good_subjects_pass(subject: str) -> None:
    assert tool.check_subjects([subject]) == []


@pytest.mark.parametrize(
    ("subject", "reason"),
    [
        ("Update README", "expected 'type\\(scope\\)!: text'"),
        ("feature: a thing", "expected 'type\\(scope\\)!: text'"),
        ("feat:no space", "expected 'type\\(scope\\)!: text'"),
        ("feat(): empty scope", "expected 'type\\(scope\\)!: text'"),
        ("fix: ", "expected 'type\\(scope\\)!: text'"),
        ("Feat: capital type", "expected 'type\\(scope\\)!: text'"),
        ("fix: " + "x" * 300, "longer than 200 characters"),
    ],
)
def test_bad_subjects_are_reported_with_the_reason(subject: str, reason: str) -> None:
    problems = tool.check_subjects([subject])
    assert len(problems) == 1
    with pytest.raises(AssertionError, match=reason):
        raise AssertionError(problems[0])


def test_blank_lines_are_skipped_and_every_bad_line_is_listed() -> None:
    problems = tool.check_subjects(["", "fix: ok", "nope", "also nope\r\n"])
    assert [p.split(":")[0] for p in problems] == ["'nope'", "'also nope'"]


def test_main_reads_stdin_and_fails_on_a_bad_subject(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO("fix: fine\nbroken subject\n"))
    assert tool.main([]) == 1
    out = capsys.readouterr().out
    assert "commit subject 'broken subject'" in out
    assert "Commit messages" in out


def test_main_range_checks_real_commits(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)

    git("init", "-q")
    git("config", "user.email", "t@example.org")
    git("config", "user.name", "t")
    git("commit", "-q", "--allow-empty", "-m", "chore: base")
    git("commit", "-q", "--allow-empty", "-m", "bad subject")
    git("commit", "-q", "--allow-empty", "-m", "feat(x): good")
    import os

    cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        assert tool.main(["--range", "HEAD~2..HEAD"]) == 1
    finally:
        os.chdir(cwd)
    out = capsys.readouterr().out
    assert "'bad subject'" in out
    assert "'feat(x): good'" not in out
