#!/usr/bin/env python3
"""The coverage of the lines a pull request changed (card #465): the share of the changed lines of the source that a test ran.

A pull request runs only the tests of tier ``core``, which do not cover every line of the application (the full run does,
and the 95 % bar of ``fail_under`` is for that run). So a pull request has no global bar; this tool looks at what the
pull request itself changed: the added and changed lines come from ``git diff -U0``, the lines that were run or missed come
from the report of ``coverage json``. Only a line the report holds as a statement counts (a blank, a comment or a ``def``
line of a decorator is not one); a source file the report does not know (omitted from the run, see ``pyproject.toml``) is
named and not counted. Standard library only.

    tools/diff_coverage.py --base BASE [--coverage coverage.json] [--summary FILE] [--fail-under N]
    tools/diff_coverage.py --diff FILE [...]      the diff from a file instead of ``git diff -U0 BASE HEAD``

By default it only reports: the summary (a table of the lines no test ran) goes to ``--summary`` (default: the step summary
of the job, ``$GITHUB_STEP_SUMMARY``, else the standard output) and one annotation goes to the standard output. With
``--fail-under N`` (N above 0) a share below N is an error; the default 0 is off, because ``core`` alone does not cover all lines
(see docs/guides/testing.md, Coverage). Exit code: 0, 1 below the bar, 2 when the diff or the report cannot be read.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SOURCE_PREFIX = "openartifact/"
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def parse_hunk(line: str) -> tuple[int, int] | None:
    """(first line, number of lines) of the new side of a hunk header, or None when the line is not one."""
    match = HUNK.match(line)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2)) if match.group(2) is not None else 1


def changed_lines(diff: str) -> dict[str, set[int]]:
    """The lines of the new side that a diff (``-U0``) adds or changes, per file; a deleted file has none."""
    out: dict[str, set[int]] = {}
    current: str | None = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            target = line[4:].split("\t")[0]
            current = (
                target[2:] if target.startswith("b/") else None
            )  # /dev/null: the file was deleted
            continue
        hunk = parse_hunk(line)
        if hunk is not None and current is not None:
            first, count = hunk
            if count:
                out.setdefault(current, set()).update(range(first, first + count))
    return out


def sources(changed: dict[str, set[int]]) -> dict[str, set[int]]:
    """Only the Python files of the application: what ``coverage`` measures (tests, tools and web files are not)."""
    return {
        path: lines
        for path, lines in changed.items()
        if path.startswith(SOURCE_PREFIX) and path.endswith(".py")
    }


@dataclass
class Result:
    covered: int = 0
    measured: int = 0
    missing: dict[str, list[int]] = field(default_factory=dict)
    unmeasured: list[str] = field(default_factory=list)

    @property
    def percent(self) -> float:
        return 100.0 if self.measured == 0 else 100.0 * self.covered / self.measured


def measure(changed: dict[str, set[int]], report: dict[str, Any]) -> Result:
    result = Result()
    known = report.get("files", {})
    for path in sorted(changed):
        entry = known.get(path)
        if entry is None:
            result.unmeasured.append(path)
            continue
        run = set(entry.get("executed_lines", ()))
        missed = set(entry.get("missing_lines", ()))
        hit = changed[path] & run
        miss = changed[path] & missed
        result.covered += len(hit)
        result.measured += len(hit) + len(miss)
        if miss:
            result.missing[path] = sorted(miss)
    return result


def ranges(lines: list[int]) -> str:
    """3-5, 9, 11-12 for the lines [3, 4, 5, 9, 11, 12]."""
    parts: list[str] = []
    start = prev = None
    for n in sorted(lines):
        if start is None:
            start = prev = n
        elif prev is not None and n == prev + 1:
            prev = n
        else:
            parts.append(str(start) if start == prev else f"{start}-{prev}")
            start = prev = n
    if start is not None:
        parts.append(str(start) if start == prev else f"{start}-{prev}")
    return ", ".join(parts)


def fails(result: Result, fail_under: float) -> bool:
    return fail_under > 0 and result.measured > 0 and result.percent < fail_under


def summary(result: Result, fail_under: float) -> str:
    bar = f"at least {fail_under:g} % are required" if fail_under > 0 else "report only, no bar"
    lines = ["### Diff coverage (the lines this change adds or changes)", ""]
    if result.measured == 0:
        lines.append(f"There is no changed line of the source to measure ({bar}).")
    else:
        lines.append(
            f"**{result.percent:.1f} %**: {result.covered} of {result.measured} changed lines of the source are run by the tests of "
            f"this run ({bar})."
        )
    if result.missing:
        lines += ["", "Lines no test ran:", ""]
        lines += [f"- `{path}`: {ranges(miss)}" for path, miss in result.missing.items()]
    if result.unmeasured:
        lines += ["", "Not in the coverage report (omitted from the run), not counted:", ""]
        lines += [f"- `{path}`" for path in result.unmeasured]
    lines += [
        "",
        "A pull request runs the tests of tier `core` only; a line that only an `extended` test runs is shown here as missed "
        "and is covered by the nightly full run, which holds the 95 % bar.",
    ]
    return "\n".join(lines) + "\n"


def annotation(result: Result, fail_under: float) -> str:
    if result.measured == 0:
        return "::notice title=Diff coverage::no changed line of the source to measure"
    text = f"{result.percent:.1f} % ({result.covered} of {result.measured} changed lines are run by the tests of this run)"
    if fails(result, fail_under):
        return f"::error title=Diff coverage::{text}, below the bar of {fail_under:g} %"
    return f"::notice title=Diff coverage::{text}"


def read_diff(args: argparse.Namespace) -> str:
    if args.diff:
        return Path(args.diff).read_text(encoding="utf-8")
    done = subprocess.run(
        ["git", "diff", "-U0", "--no-color", "--no-ext-diff", args.base, "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise OSError(f"git diff {args.base} HEAD failed: {done.stderr.strip()}")
    return done.stdout


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--base", help="the revision the change is measured against (git diff -U0 BASE HEAD)"
    )
    parser.add_argument("--diff", help="a file with the output of git diff -U0 instead of git")
    parser.add_argument("--coverage", default="coverage.json", help="the report of coverage json")
    parser.add_argument(
        "--summary",
        help="append the summary to this file (default: $GITHUB_STEP_SUMMARY, else stdout)",
    )
    parser.add_argument(
        "--fail-under",
        type=float,
        default=0.0,
        help="the least share in percent (0, the default: only report)",
    )
    args = parser.parse_args(argv)
    if not args.base and not args.diff:
        parser.error("--base or --diff is needed")
    try:
        report = json.loads(Path(args.coverage).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        print(
            f"error: no readable coverage report {args.coverage} (coverage json): {error}",
            file=sys.stderr,
        )
        return 2
    try:
        diff = read_diff(args)
    except OSError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    result = measure(sources(changed_lines(diff)), report)
    text = summary(result, args.fail_under)
    target = args.summary or os.environ.get("GITHUB_STEP_SUMMARY")
    if target:
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(text)
    else:
        print(text)
    print(annotation(result, args.fail_under))
    return 1 if fails(result, args.fail_under) else 0


if __name__ == "__main__":
    sys.exit(main())
