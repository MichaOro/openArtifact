"""Check what a machine can check of the arc42 chapters against the repository.

Three facts that went stale again and again:

* a file that arc42 names in code font (``openartifact/tasks/service.py``, ``tests/test_openapi.py``, a bare ``history-tab.js``)
  must exist in the tracked files; a pattern with ``*`` must match something;
* an ``ADR-123`` that arc42 names must be an ADR file;
* an ADR that lists an arc42 chapter under *Affected chapters* must be named in that chapter (by ``ADR-123`` or by its file name).

Everything else in the chapters is read by people. Standard library only; exits with 1 when something does not hold.

    python tools/check_arc42.py [--root DIR]
"""

from __future__ import annotations

import argparse
import fnmatch
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARC42 = Path("docs/architecture/arc42")
ADRS = Path("docs/architecture/adr")

#: A path that starts with one of these is a path of the repository and is looked up as written.
REPO_ROOTS = (
    "openartifact/",
    "openartifact_core/",
    "tests/",
    "tools/",
    "scripts/",
    "deploy/",
    "alembic/",
    "examples/",
)
#: A name without such a root is looked up by its ending, but only when it is a file of the code (a name like ``context.json`` is
#: a file of a run, not of the repository).
CODE_SUFFIXES = (".py", ".js", ".mjs", ".css", ".html", ".yaml", ".yml", ".sh")
#: Names that look like a path and are none: a file of a job or of an installation (``deploy/.env`` is made from ``.env.example``), the
#: MCP method ``tools/list`` and the info string of the key derivation.
NOT_IN_REPOSITORY = frozenset(
    {
        "script.py",
        "script.sh",
        "main.py",
        "deploy/.env",
        "tools/list",
        "openartifact/secret-store/v1",
    }
)

BACKTICKED = re.compile(r"`([^`\n]+)`")
ADR_NUMBER = re.compile(r"\bADR-(\d{3})\b")
ADR_FILE_LINK = re.compile(r"adr/(\d{3})-[a-z0-9-]+\.md")
AFFECTED = re.compile(r"^\*\*Affected chapters:\*\*(.*)$", re.MULTILINE)
CHAPTER_LINK = re.compile(r"\]\((\.\./arc42/[^)#\s]+\.md)")


def tracked_files(root: Path) -> list[str]:
    """The files the repository tracks (every file under ``root`` when it is no git checkout)."""
    try:
        out = subprocess.run(
            ["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True
        ).stdout.splitlines()
        if out:
            return out
    except (OSError, subprocess.CalledProcessError):
        pass
    return [p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()]


def chapters(root: Path) -> list[Path]:
    return sorted((root / ARC42).rglob("*.md"))


def named_files(text: str) -> list[tuple[int, str]]:
    """The file names that ``text`` puts in code font: ``(line, token)``."""
    found: list[tuple[int, str]] = []
    for number, line in enumerate(text.splitlines(), 1):
        for match in BACKTICKED.finditer(line):
            token = match.group(1).strip()
            if re.search(r"[\s<>{}$|=]|://|\.\.\.|…", token) or token.startswith(
                ("/", "./", "../")
            ):
                continue
            token = token.split(":", 1)[0].rstrip("/")
            if token.startswith(REPO_ROOTS) or token.endswith(CODE_SUFFIXES):
                found.append((number, token))
    return found


def exists(token: str, files: list[str]) -> bool:
    if token in NOT_IN_REPOSITORY:
        return True
    if "*" in token:
        pattern = token if token.startswith(REPO_ROOTS) else "*/" + token
        return any(fnmatch.fnmatch(name, pattern) for name in files)
    if token.startswith(REPO_ROOTS):
        return token in files or any(name.startswith(token + "/") for name in files)
    return any(name == token or name.endswith("/" + token) for name in files)


def missing_files(root: Path, files: list[str]) -> list[str]:
    problems = []
    for chapter in chapters(root):
        for number, token in named_files(chapter.read_text("utf-8")):
            if not exists(token, files):
                problems.append(
                    f"{chapter.relative_to(root)}:{number}: `{token}` is no file of the repository"
                )
    return problems


def adr_numbers(root: Path) -> set[str]:
    return {p.name[:3] for p in (root / ADRS).glob("[0-9][0-9][0-9]-*.md")}


def unknown_adrs(root: Path) -> list[str]:
    known = adr_numbers(root)
    problems = []
    for chapter in chapters(root):
        for number, line in enumerate(chapter.read_text("utf-8").splitlines(), 1):
            for match in ADR_NUMBER.finditer(line):
                if match.group(1) not in known:
                    problems.append(
                        f"{chapter.relative_to(root)}:{number}: ADR-{match.group(1)} is no ADR file"
                    )
    return problems


def names_adr(text: str, number: str) -> bool:
    return f"ADR-{number}" in text or f"adr/{number}-" in text


def unnamed_in_chapters(root: Path) -> list[str]:
    """An ADR that lists a chapter under *Affected chapters* is named in it."""
    problems = []
    for adr in sorted((root / ADRS).glob("[0-9][0-9][0-9]-*.md")):
        match = AFFECTED.search(adr.read_text("utf-8"))
        if not match:
            continue
        for link in sorted(set(CHAPTER_LINK.findall(match.group(1)))):
            chapter = (adr.parent / link).resolve()
            if not chapter.is_file():
                problems.append(f"{adr.name}: the chapter {link} does not exist")
            elif not names_adr(chapter.read_text("utf-8"), adr.name[:3]):
                problems.append(
                    f"{adr.name}: {chapter.relative_to(root.resolve())} does not name ADR-{adr.name[:3]}"
                )
    return problems


def problems_of(root: Path) -> list[str]:
    files = tracked_files(root)
    return missing_files(root, files) + unknown_adrs(root) + unnamed_in_chapters(root)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    problems = problems_of(args.root)
    for problem in problems:
        print(problem)
    if problems:
        print(f"{len(problems)} statement(s) of arc42 do not hold")
        return 1
    print("arc42: the files, ADR numbers and affected chapters it names hold")
    return 0


if __name__ == "__main__":
    sys.exit(main())
