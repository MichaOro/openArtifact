"""Check commit subject lines against ``type(scope)!: text`` (the input of release-please).

Allowed types: feat, fix, perf, docs, test, refactor, style, chore, build, ci, revert, merge. The scope
is optional, ``!`` marks a breaking change. Subjects that git itself writes (``Merge branch ...``,
``Merge pull request ...``, ``Revert "..."``, ``fixup!``/``squash!``) pass. Standard library only; exits
with 1 when a subject does not match.

    python tools/check_commit_messages.py --range origin/main..HEAD
    python tools/check_commit_messages.py --range "origin/main..HEAD ^<baseline>"   # not the baseline and its ancestors
    git log --format=%s origin/main..HEAD | python tools/check_commit_messages.py
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Iterable

TYPES = (
    "feat",
    "fix",
    "perf",
    "docs",
    "test",
    "refactor",
    "style",
    "chore",
    "build",
    "ci",
    "revert",
    "merge",
)
SUBJECT = re.compile(rf"^(?:{'|'.join(TYPES)})(?:\([a-z0-9][a-z0-9_./-]*\))?!?: \S.*$")
GIT_WRITTEN = re.compile(
    r'^(?:Merge (?:branch|pull request|remote-tracking branch|tag) |Revert "|(?:fixup|squash)! )'
)
MAX_LENGTH = 200


def check_subject(subject: str) -> str | None:
    """Return the reason a subject line is wrong, or None when it is fine."""
    if GIT_WRITTEN.match(subject):
        return None
    if len(subject) > MAX_LENGTH:
        return f"longer than {MAX_LENGTH} characters"
    if SUBJECT.match(subject):
        return None
    return f"expected 'type(scope)!: text' with type one of {', '.join(TYPES)}"


def check_subjects(subjects: Iterable[str]) -> list[str]:
    """Return one message per wrong subject line; blank lines are skipped."""
    problems = []
    for subject in subjects:
        subject = subject.rstrip("\r\n")
        if not subject.strip():
            continue
        reason = check_subject(subject)
        if reason is not None:
            problems.append(f"{subject!r}: {reason}")
    return problems


def _subjects_in_range(revision_range: str) -> list[str]:
    result = subprocess.run(
        ["git", "log", "--format=%s", *revision_range.split()],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.splitlines()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument(
        "--range", dest="revision_range", help="a git range, e.g. origin/main..HEAD"
    )
    args = parser.parse_args(argv)
    subjects = (
        _subjects_in_range(args.revision_range)
        if args.revision_range
        else sys.stdin.read().splitlines()
    )
    problems = check_subjects(subjects)
    for problem in problems:
        print(f"::error::commit subject {problem}")
    if problems:
        print("See docs/guides/CI-CD.md, section 'Commit messages'.")
        return 1
    print(f"{len(subjects)} commit subject(s) fine")
    return 0


if __name__ == "__main__":
    sys.exit(main())
