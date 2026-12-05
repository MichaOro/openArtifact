#!/usr/bin/env python3
"""Fill the page of releases (docs/handbook/releases.md) from CHANGELOG.md.

Release-please writes CHANGELOG.md for every release. This tool turns each version of it that the page does not have yet into an
entry of the page (the format is in the page itself, "How an entry is written"):

    Features                   -> New
    Bug Fixes                  -> Changed   (a fix with the scope "security" -> Security)
    Performance Improvements   -> Performance
    breaking changes           -> Update notes

The links to the commits are dropped, a scope stays as a prefix ("agents: ..."). The entries stand newest first. An entry that is
already on the page is never touched, so a hand-written one stays as it is, and a second run changes nothing.

    python3 tools/releases_page.py            write the missing entries into the page
    python3 tools/releases_page.py --check    exit 1 when the page lacks an entry of the changelog (writes nothing)

The release workflow runs it on the release pull request, so the entry of a version arrives with the version.
Nothing outside the standard library is needed.
"""

from __future__ import annotations

import argparse
import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = ROOT / "CHANGELOG.md"
PAGE = ROOT / "docs" / "handbook" / "releases.md"

#: The lists of an entry in the order of the page.
ORDER = ("New", "Changed", "Security", "Performance", "Update notes")
#: The heading of the changelog and the list it fills.
LIST_OF = {
    "features": "New",
    "bug fixes": "Changed",
    "performance improvements": "Performance",
    "breaking changes": "Update notes",
}

_VERSION_HEADING = re.compile(
    r"^##\s+\[?(\d+\.\d+\.\d+)\]?(?:\([^)]*\))?\s+\((\d{4}-\d{2}-\d{2})\)\s*$"
)
_SECTION_HEADING = re.compile(r"^###\s+(.*?)\s*$")
_BULLET = re.compile(r"^\*\s+(.*)$")
_COMMIT_LINK = re.compile(r"\s*\(\[[0-9a-f]{7,40}\]\([^)]*\)\)\s*$")
_BARE_HASH = re.compile(r"\s*\([0-9a-f]{7,40}\)")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_SCOPE = re.compile(r"^\*\*([^*:]+):\*\*\s*(.*)$")
_ENTRY = re.compile(r"^##[ \t]+(\d+\.\d+\.\d+)[ \t]+\((\d{4}-\d{2}-\d{2})\)[ \t]*$")
_FENCE = re.compile(r"^\s*(```|~~~)")


class ReleasesError(Exception):
    """The changelog or the page is not what the tool expects."""


def _key(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in version.split("."))


def _clean(line: str) -> tuple[str, str]:
    """``(scope, text)`` of a bullet of the changelog: the commit link and the markdown links are gone."""
    text = _COMMIT_LINK.sub("", line).strip()
    text = html.unescape(
        _BARE_HASH.sub("", _LINK.sub(r"\1", text))
    )  # release-please writes ">" as "&gt;"
    found = _SCOPE.match(text)
    return (found.group(1), found.group(2).strip()) if found else ("", text)


def section_of(changelog: str, version: str) -> tuple[str, str, dict[str, list[str]]]:
    """``(version, date, lists)`` of ``version`` in the changelog; ``lists`` maps the name of a list to its lines, empty lists left out."""
    lines = changelog.replace("\r\n", "\n").split("\n")
    start = next(
        (
            i
            for i, line in enumerate(lines)
            if (m := _VERSION_HEADING.match(line)) and m.group(1) == version
        ),
        None,
    )
    if start is None:
        raise ReleasesError(f"the changelog has no section for the version {version}")
    heading = _VERSION_HEADING.match(lines[start])
    assert heading is not None
    lists: dict[str, list[str]] = {}
    target: str | None = None
    for line in lines[start + 1 :]:
        if line.startswith("## "):
            break
        found = _SECTION_HEADING.match(line)
        if found:
            name = re.sub(r"^\W+", "", found.group(1)).casefold()  # "⚠ BREAKING CHANGES"
            target = LIST_OF.get(name)
            continue
        bullet = _BULLET.match(line)
        if target is None or not bullet:
            continue
        scope, text = _clean(bullet.group(1))
        if not text:
            continue
        is_security = target == "Changed" and scope == "security"
        name = "Security" if is_security else target
        shown = (
            text if is_security or not scope else f"{scope}: {text}"
        )  # the list already says "security"
        lists.setdefault(name, []).append(shown)
    return heading.group(1), heading.group(2), lists


def render_entry(version: str, date: str, lists: dict[str, list[str]]) -> str:
    """The text of one entry: the heading and the lists that have lines, in the order of the page."""
    parts = [f"## {version} ({date})\n"]
    for name in ORDER:
        if lists.get(name):
            parts.append(f"### {name}\n" + "".join(f"- {item}\n" for item in lists[name]))
    return "\n".join(parts)


def _entries_on(page: str) -> list[tuple[int, str]]:
    """``(index of the line, version)`` of every entry of the page, not counting the example inside a fence."""
    found: list[tuple[int, str]] = []
    fenced = False
    for number, line in enumerate(page.split("\n")):
        if _FENCE.match(line):
            fenced = not fenced
        elif not fenced and (m := _ENTRY.match(line)):
            found.append((number, m.group(1)))
    return found


def _versions_of(changelog: str) -> list[str]:
    seen: list[str] = []
    for line in changelog.replace("\r\n", "\n").split("\n"):
        m = _VERSION_HEADING.match(line)
        if m and m.group(1) not in seen:
            seen.append(m.group(1))
    return seen


def add_missing(page: str, changelog: str) -> str:
    """The page with an entry for every version of the changelog it lacks, each where its version belongs (newest first)."""
    for version in sorted(
        _versions_of(changelog), key=_key
    ):  # oldest first, so a newer one lands above it
        if version in {v for _, v in _entries_on(page)}:
            continue
        _, date, lists = section_of(changelog, version)
        entry = render_entry(version, date, lists)
        lines = page.split("\n")
        older = [n for n, v in _entries_on(page) if _key(v) < _key(version)]
        if older:
            at = min(
                older
            )  # the page is newest first: the first older entry is the one to go above
            lines[at:at] = [*entry.rstrip("\n").split("\n"), ""]
        else:  # older than every entry (or the first): at the end of the page
            end = len(lines)
            while end > 0 and not lines[end - 1].strip():
                end -= 1
            lines[end:] = ["", *entry.rstrip("\n").split("\n"), ""]
        page = "\n".join(lines)
    return page


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--check", action="store_true", help="write nothing, exit 1 when the page lacks an entry"
    )
    parser.add_argument("--changelog", type=Path, default=CHANGELOG)
    parser.add_argument("--page", type=Path, default=PAGE)
    args = parser.parse_args(argv)
    try:
        changelog = args.changelog.read_text(encoding="utf-8")
        page = args.page.read_text(encoding="utf-8")
        updated = add_missing(page, changelog)
    except (OSError, ReleasesError) as error:
        sys.stderr.write(f"releases_page: {error}\n")
        return 2
    if updated == page:
        print(f"{args.page.name} has an entry for every version of {args.changelog.name}")
        return 0
    added = sorted(
        {v for _, v in _entries_on(updated)} - {v for _, v in _entries_on(page)}, key=_key
    )
    if args.check:
        print(f"{args.page.name} lacks the entries of: {', '.join(added)}")
        return 1
    args.page.write_text(updated, encoding="utf-8")
    print(f"{args.page.name}: added {', '.join(added)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
