"""The pages of ``docs/handbook/`` as a whole: what the loader and the assistant need of the set, checked on every page in one place.

The loader (:func:`openartifact.handbook.index.load_pages`) and the page contract (:func:`tests.handbook_examples.check_page`) say what one
page has to be; this test adds what only the set can show: the cover page lists every page, a link leads somewhere, the cover page names the
version the application runs, a page is not so long that the assistant loses its start, and a heading inside a code block does not split a
section (the loader cuts sections at every line that looks like a heading, fenced or not).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from openartifact import version
from openartifact.handbook.index import COVER_ID, HandbookError, Page, load_pages, parse_page
from tests.handbook_examples import check_page

ROOT = Path(__file__).parent.parent
HANDBOOK = ROOT / "docs" / "handbook"

#: The release configuration and the mark on a line whose version number the release replaces (release-please, the generic updater).
RELEASE_CONFIG = ROOT / "release-please-config.json"
RELEASE_MARK = "x-release-please-version"

#: Pages written by a tool from the changelog: their layout and their words are the changelog's, not the handbook's rules.
GENERATED = frozenset({"releases"})

#: The most words in a page, and in a section of it (the assistant reads at most about this much of a page at once without losing the start).
PAGE_WORDS = 2500
SECTION_WORDS = 1500
#: Pages that are longer than the limit today, with the number of words they have: they may not grow. A new page is not on this list.
TOO_LONG = {
    "agents-and-prompts": 7788,
    "code-node": 3219,
    "lazy-agent": 2943,
    "lists-and-loops": 5986,
}

#: Words and shapes a page does not use: the number of a card, and the words of the work around the product. The pages here use them for what they
#: are in the product (a number in an example card, "No findings" as the answer of a model); each is named, so another one has to be argued for.
FORBIDDEN = re.compile(r"#\d+|\b(?:review|findings?|audit|workflow)s?\b", re.IGNORECASE)
ALLOWED_FORBIDDEN: dict[str, set[str]] = {
    "agents-and-prompts": {"#1", "#2", "#227", "#231", "finding", "findings"},
    "code-node": {"#1", "#2"},
    "lazy-agent": {"#1", "findings"},
    "lists-and-loops": {"findings"},
    # GitHub's own name of a pull request review is in the labels of the generated block of the GitHub node
    "node-github": {"review", "reviews"},
}

#: Pages with a line that looks like a heading inside a code block (the text of an example the page runs): the loader cuts a section there.
FENCED_HEADINGS = frozenset({"agents-and-prompts", "edit-fields"})

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_LINK = re.compile(r"\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")


def _outside_code(text: str) -> tuple[list[str], list[tuple[int, str]]]:
    """The lines of ``text`` that are not in a code block, and the lines inside blocks that start with ``#``: ``(line number, text)``."""
    plain: list[str] = []
    inside: list[tuple[int, str]] = []
    fence: str | None = None
    for number, line in enumerate(text.split("\n"), 1):
        found = _FENCE.match(line)
        if found:
            if fence is None:
                fence = found.group(1)
            elif found.group(1)[0] == fence[0] and len(found.group(1)) >= len(fence):
                fence = None
            plain.append("")
        elif fence is not None:
            plain.append("")
            if line.startswith("#"):
                inside.append((number, line))
        else:
            plain.append(line)
    return plain, inside


def _sections(plain: list[str]) -> list[tuple[str, int, int]]:
    """The headings of a page outside code blocks with the words up to the next heading of the same or a higher level, and the level."""
    heads = [
        (i, len(m.group(1)), m.group(2))
        for i, line in enumerate(plain)
        if (m := _HEADING.match(line))
    ]
    found = []
    for n, (start, level, title) in enumerate(heads):
        end = next((later for later, lvl, _ in heads[n + 1 :] if lvl <= level), len(plain))
        found.append((title, len(" ".join(plain[start:end]).split()), level))
    return found


def problems_of(directory: Path, running: str) -> list[str]:
    """Everything wrong with the handbook in ``directory``, as lines that name the page; empty when it is right."""
    problems: list[str] = []
    files = sorted(directory.rglob("*.md"))
    for path in files:
        try:
            check_page(path)
        except AssertionError as error:
            problems.append(str(error))
    try:
        pages: dict[str, Page] = load_pages(directory)
    except HandbookError as error:
        return [*problems, f"the loader refuses the set: {error}"]
    cover = pages.get(COVER_ID)
    if cover is None:
        return [*problems, "there is no index.md"]
    if cover.handbook_version != running:
        problems.append(
            f"index.md: handbook_version is {cover.handbook_version}, the application is {running}"
        )
    listed = {
        (directory / "index.md").parent.joinpath(link.split("#")[0]).resolve()
        for link in _LINK.findall("\n".join(_outside_code(cover.text)[0]))
    }
    for page in pages.values():
        if page.id != COVER_ID and (directory / page.file).resolve() not in listed:
            problems.append(f"index.md: the table of contents does not list {page.file}")
    for page in pages.values():
        problems += _page_problems(page, directory)
    return problems


def _page_problems(page: Page, directory: Path) -> list[str]:
    problems: list[str] = []
    plain, inside = _outside_code(page.text)
    for link in _LINK.findall("\n".join(plain)):
        target = link.split("#")[0]
        if re.match(r"^[a-z][a-z0-9+.-]*:", target) or not target:
            continue
        if not ((directory / page.file).parent / target).resolve().exists():
            problems.append(f"{page.file}: the link {link} leads nowhere")
    if page.id in GENERATED:
        return problems
    words = len(page.text.split())
    if words > TOO_LONG.get(page.id, PAGE_WORDS):
        problems.append(
            f"{page.file}: {words} words, the limit is {TOO_LONG.get(page.id, PAGE_WORDS)}"
        )
    heads = _sections(plain)
    for title, count, level in heads:
        if (
            level > 1 and count > SECTION_WORDS
        ):  # the heading of level 1 is the whole page, which has its own limit
            problems.append(
                f"{page.file}: the section '{title}' has {count} words, the limit is {SECTION_WORDS}"
            )
    titles = [title.casefold() for title, _, _ in heads]
    for title in sorted({t for t in titles if titles.count(t) > 1}):
        problems.append(
            f"{page.file}: the heading '{title}' is used twice (a section is found by its heading)"
        )
    if page.id not in FENCED_HEADINGS:
        for number, line in inside:
            if _HEADING.match(line):
                problems.append(
                    f"{page.file}: line {number} '{line}' is in a code block and looks like a heading"
                )
    found = {m.group(0).casefold() for m in FORBIDDEN.finditer(page.text)}
    allowed = ALLOWED_FORBIDDEN.get(page.id, set())
    for word in sorted(found - allowed):
        problems.append(f"{page.file}: uses '{word}', which a page does not use")
    for word in sorted(allowed - found):
        problems.append(
            f"{page.file}: '{word}' is allowed in this test and no longer used: remove it from the list"
        )
    return problems


def test_every_page_of_the_handbook_follows_the_contract_and_the_set_is_whole() -> None:
    problems = problems_of(HANDBOOK, version.__version__)
    assert not problems, "\n" + "\n".join(problems)


def test_the_checks_find_what_they_are_for(tmp_path: Path) -> None:
    """A small set that breaks every rule once: each problem is named, and a right set has none."""

    def page(name: str, body: str, **extra: str) -> None:
        keys = {"id": name, "title": name, "summary": "s", "order": "5", "since": "0.1.0", **extra}
        head = "\n".join(f"{k}: {v}" for k, v in keys.items())
        (tmp_path / f"{name}.md").write_text(f"---\n{head}\n---\n\n{body}\n", encoding="utf-8")

    page("index", "# Index\n\n- [Fine](fine.md)\n", order="0", handbook_version="0.1.0")
    page("fine", "# Fine\n\nText and [a link](index.md#top) and [web](https://example.com).\n")
    assert problems_of(tmp_path, "0.1.0") == []
    assert problems_of(tmp_path, "0.2.0") == [
        "index.md: handbook_version is 0.1.0, the application is 0.2.0"
    ]
    page(
        "lost",
        "# Lost\n\nSee [nothing](missing.md). Card #12 is a review.\n\n```text\n## Fake\n```\n\n## Same\n\n## Same\n",
    )
    problems = problems_of(tmp_path, "0.1.0")
    assert problems == [
        "index.md: the table of contents does not list lost.md",
        "lost.md: the link missing.md leads nowhere",
        "lost.md: the heading 'same' is used twice (a section is found by its heading)",
        "lost.md: line 6 '## Fake' is in a code block and looks like a heading",
        "lost.md: uses '#12', which a page does not use",
        "lost.md: uses 'review', which a page does not use",
    ]
    page("long", "# Long\n\n" + "word " * (PAGE_WORDS - 1))
    assert "long.md: 2501 words, the limit is 2500" in problems_of(tmp_path, "0.1.0")


def test_the_release_writes_its_version_into_the_cover_page() -> None:
    """The cover page names the newest version the handbook describes, so a release has to move it with the version of the application: the
    configuration of the release names the page, and the one marked line is the line of ``handbook_version``."""
    files = json.loads(RELEASE_CONFIG.read_text(encoding="utf-8"))["packages"]["."]["extra-files"]
    assert {"type": "generic", "path": "docs/handbook/index.md"} in files
    text = (HANDBOOK / "index.md").read_text(encoding="utf-8")
    marked = [line for line in text.splitlines() if RELEASE_MARK in line]
    assert len(marked) == 1, marked
    assert re.fullmatch(rf"handbook_version: \d+\.\d+\.\d+ # {RELEASE_MARK}", marked[0]), marked[0]
    # what the updater does to the line (the first X.Y.Z on it becomes the new version): the page is still read, and says the new version
    written = "\n".join(
        re.sub(r"\d+\.\d+\.\d+", "9.8.7", line, count=1) if RELEASE_MARK in line else line
        for line in text.splitlines()
    )
    assert parse_page(written, "index.md").handbook_version == "9.8.7"
