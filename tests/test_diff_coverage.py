"""tools/diff_coverage.py: the coverage of the lines a pull request changed (card #465).

The tool reads the changed lines from ``git diff -U0`` and the report of ``coverage json`` and says how many of the changed
lines that can be measured were run. By default it only reports (a summary and one annotation); ``--fail-under`` turns a low
share into an error. These tests prove each part on small examples: the diff reader (added, moved, deleted and renamed
files, a hunk of one line and of many), the measurement (a line that is not a statement does not count, a file the report
does not know is named and not counted), the ranges in the text, the summary and the annotation, the threshold and the
command line with a real git repository.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

_PATH = Path(__file__).resolve().parents[1] / "tools" / "diff_coverage.py"
_SPEC = importlib.util.spec_from_file_location("diff_coverage", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
tool = importlib.util.module_from_spec(_SPEC)
sys.modules["diff_coverage"] = tool
_SPEC.loader.exec_module(tool)

DIFF = """\
diff --git a/openartifact/a.py b/openartifact/a.py
index 1111111..2222222 100644
--- a/openartifact/a.py
+++ b/openartifact/a.py
@@ -3 +3,2 @@ def f():
-    old = 1
+    new = 1
+    other = 2
@@ -10,2 +11,0 @@ def g():
-    gone = 1
-    gone = 2
@@ -20 +20 @@
-x
+y
diff --git a/openartifact/new.py b/openartifact/new.py
new file mode 100644
index 0000000..3333333
--- /dev/null
+++ b/openartifact/new.py
@@ -0,0 +1,3 @@
+a = 1
+b = 2
+c = 3
diff --git a/openartifact/removed.py b/openartifact/removed.py
deleted file mode 100644
index 4444444..0000000
--- a/openartifact/removed.py
+++ /dev/null
@@ -1,2 +0,0 @@
-a = 1
-b = 2
diff --git a/old_name.py b/openartifact/renamed.py
similarity index 90%
rename from old_name.py
rename to openartifact/renamed.py
index 5555555..6666666 100644
--- a/old_name.py
+++ b/openartifact/renamed.py
@@ -1 +1 @@
-v = 1
+v = 2
diff --git a/docs/readme.md b/docs/readme.md
--- a/docs/readme.md
+++ b/docs/readme.md
@@ -1 +1 @@
-x
+y
"""


def report(files: dict[str, tuple[list[int], list[int]]]) -> dict[str, Any]:
    """A coverage.py JSON report: path -> (executed lines, missing lines)."""
    return {
        "files": {
            path: {"executed_lines": run, "missing_lines": missing}
            for path, (run, missing) in files.items()
        }
    }


def test_the_changed_lines_are_the_added_ones_of_each_file_and_a_deleted_file_has_none() -> None:
    changed = tool.changed_lines(DIFF)
    assert changed["openartifact/a.py"] == {
        3,
        4,
        20,
    }  # a hunk of one line, of two, and one of the same size
    assert changed["openartifact/new.py"] == {1, 2, 3}
    assert changed["openartifact/renamed.py"] == {1}  # the new name counts
    assert "openartifact/removed.py" not in changed  # nothing of it is left to cover
    assert changed["docs/readme.md"] == {
        1
    }  # the diff reader keeps every file, the measurement picks the sources
    assert "old_name.py" not in changed


def test_a_hunk_header_with_one_number_means_one_line_and_zero_added_lines_add_nothing() -> None:
    assert tool.parse_hunk("@@ -1 +7 @@ x") == (7, 1)
    assert tool.parse_hunk("@@ -1,2 +7,4 @@") == (7, 4)
    assert tool.parse_hunk("@@ -5,2 +4,0 @@") == (4, 0)
    assert tool.parse_hunk("not a hunk") is None


def test_only_statements_count_and_a_line_that_is_not_one_is_left_out() -> None:
    rep = report({"openartifact/a.py": ([3, 4], [20])})
    result = tool.measure({"openartifact/a.py": {3, 4, 5, 20}}, rep)
    # line 5 is neither run nor missing: a blank, a comment, a def line the report does not hold
    assert result.covered == 2
    assert result.missing == {"openartifact/a.py": [20]}
    assert result.measured == 3
    assert result.percent == pytest.approx(66.666, abs=0.01)


def test_a_source_file_the_report_does_not_know_is_named_and_not_counted() -> None:
    rep = report({"openartifact/a.py": ([1], [])})
    result = tool.measure({"openartifact/a.py": {1}, "openartifact/cli.py": {4, 5}}, rep)
    assert result.unmeasured == [
        "openartifact/cli.py"
    ]  # omitted from the coverage run (see pyproject.toml)
    assert result.measured == 1
    assert result.percent == 100.0


def test_only_the_python_files_of_the_source_are_measured_and_the_tests_and_the_tools_are_not() -> (
    None
):
    changed = {
        "openartifact/a.py": {1},
        "tests/test_a.py": {1},
        "tools/x.py": {1},
        "openartifact/static/js/app.js": {1},
        "docs/readme.md": {1},
    }
    assert tool.sources(changed) == {"openartifact/a.py": {1}}


def test_a_change_without_any_measurable_line_is_a_full_pass_and_says_so() -> None:
    result = tool.measure({}, report({}))
    assert result.measured == 0
    assert result.percent == 100.0
    assert "no changed line of the source to measure" in tool.summary(result, 0)


def test_the_missing_lines_are_written_as_ranges() -> None:
    assert tool.ranges([3, 4, 5, 9, 11, 12]) == "3-5, 9, 11-12"
    assert tool.ranges([]) == ""


def test_the_summary_names_the_share_the_files_and_the_lines_that_no_test_ran() -> None:
    rep = report({"openartifact/a.py": ([1, 2], [3, 4, 5]), "openartifact/b.py": ([1], [])})
    result = tool.measure(
        {"openartifact/a.py": {1, 2, 3, 4, 5}, "openartifact/b.py": {1}, "openartifact/c.py": {1}},
        rep,
    )
    text = tool.summary(result, 0)
    assert "50.0 %" in text  # 3 of 6: two of a.py, one of b.py
    assert "3 of 6 changed lines" in text
    assert "openartifact/a.py" in text and "3-5" in text
    assert "openartifact/b.py" not in text.split("Lines no test ran")[-1]  # b is fully covered
    assert "openartifact/c.py" in text  # named as not measured
    assert "report only" in tool.summary(result, 0)
    assert "at least 80" in tool.summary(result, 80)


def test_the_annotation_is_one_line_a_notice_when_it_passes_and_an_error_when_it_fails_the_bar() -> (
    None
):
    rep = report({"openartifact/a.py": ([1], [2])})
    result = tool.measure({"openartifact/a.py": {1, 2}}, rep)
    notice = tool.annotation(result, 0)
    assert notice.startswith("::notice title=Diff coverage::") and "\n" not in notice
    assert "50.0 %" in notice
    failing = tool.annotation(result, 80)
    assert failing.startswith("::error title=Diff coverage::") and "80" in failing
    assert tool.annotation(result, 50).startswith("::notice")  # exactly the bar passes


def test_the_threshold_is_off_at_zero_and_a_share_below_it_fails() -> None:
    rep = report({"openartifact/a.py": ([1], [2, 3])})
    result = tool.measure({"openartifact/a.py": {1, 2, 3}}, rep)
    assert not tool.fails(result, 0)  # the default: report only
    assert tool.fails(result, 50)
    assert not tool.fails(result, 33.0)
    assert not tool.fails(tool.measure({}, report({})), 99)  # nothing to measure never fails


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def test_the_command_line_reads_a_real_diff_and_writes_the_summary_and_the_annotation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    (repo / "openartifact").mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main")
    (repo / "openartifact" / "m.py").write_text("a = 1\nb = 2\nc = 3\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "base")
    base = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()
    (repo / "openartifact" / "m.py").write_text("a = 1\nb = 20\nc = 30\nd = 4\n", encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "change")
    coverage = tmp_path / "coverage.json"
    coverage.write_text(
        json.dumps(report({"openartifact/m.py": ([1, 2, 4], [3])})), encoding="utf-8"
    )
    summary_file = tmp_path / "summary.md"
    monkeypatch.chdir(repo)

    code = tool.main(["--base", base, "--coverage", str(coverage), "--summary", str(summary_file)])

    out = capsys.readouterr().out
    assert code == 0  # report only
    assert "::notice title=Diff coverage::" in out
    assert "2 of 3 changed lines" in out  # lines 2, 3 and 4 changed; 2 and 4 ran, 3 did not
    assert "66.7 %" in summary_file.read_text(encoding="utf-8")
    assert (
        "`openartifact/m.py`: 3"
        in summary_file.read_text(encoding="utf-8").split("Lines no test ran")[-1]
    )
    assert tool.main(["--base", base, "--coverage", str(coverage), "--fail-under", "90"]) == 1


def test_a_diff_file_replaces_git_and_a_missing_report_is_refused_with_the_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    diff = tmp_path / "x.diff"
    diff.write_text(DIFF, encoding="utf-8")
    missing = tmp_path / "none.json"
    assert tool.main(["--diff", str(diff), "--coverage", str(missing)]) == 2
    assert "coverage report" in capsys.readouterr().err
    coverage = tmp_path / "c.json"
    coverage.write_text(
        json.dumps(report({"openartifact/a.py": ([3, 4, 20], [])})), encoding="utf-8"
    )
    assert tool.main(["--diff", str(diff), "--coverage", str(coverage)]) == 0
    assert "3 of 3 changed lines" in capsys.readouterr().out
