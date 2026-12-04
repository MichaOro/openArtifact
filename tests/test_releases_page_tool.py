"""The page of releases (``docs/handbook/releases.md``) is filled from ``CHANGELOG.md`` by ``tools/releases_page.py``.

The tool turns the sections that release-please writes (Features, Bug Fixes, Performance Improvements, breaking changes) into the
lists of the page, newest entry first, and leaves an entry that is already there alone. The release workflow runs it on the release
pull request, so the page and the version change together; this file holds the conversion and the page against the changelog."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

from openartifact.assistant.tools_updates import parse_releases, version_tuple

from .handbook_examples import check_page

_PATH = Path(__file__).resolve().parents[1] / "tools" / "releases_page.py"
_SPEC = importlib.util.spec_from_file_location("releases_page", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
tool = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(tool)

ROOT = Path(__file__).resolve().parents[1]

CHANGELOG = """# Changelog

## [0.4.0](https://github.com/o/r/compare/v0.3.0...v0.4.0) (2026-12-20)


### ⚠ BREAKING CHANGES

* **config:** the setting OPENARTIFACT_OLD is gone, use OPENARTIFACT_NEW

### Features

* **agents:** write the rounds of a step while it works (card [#430](https://github.com/o/r/issues/430)) ([0130920](https://github.com/o/r/commit/0130920aaaa))
* a plain line without a scope (9c467d6), and a menu Settings &gt; Personal ([51f5beb](https://github.com/o/r/commit/51f5bebbbbb))

### Bug Fixes

* **security:** the token is not logged ([c53dbcc](https://github.com/o/r/commit/c53dbccdddd))
* **board:** a card keeps its lane after a reload ([d0831df](https://github.com/o/r/commit/d0831dfeeee))

### Performance Improvements

* **graph:** the editor draws edges once ([1111111](https://github.com/o/r/commit/1111111fff))

## [0.3.0](https://github.com/o/r/compare/v0.2.0...v0.3.0) (2026-12-04)


### Features

* If node on a condition tree ([3255fbb](https://github.com/o/r/commit/3255fbb5ggg))
"""

PAGE = """---
id: releases
title: Releases
summary: What each version brought.
order: 90
since: 0.1.0
---

# Releases

## How an entry is written

```text
## 1.2.0 (2027-03-01)

### New
- One line for each new feature.
```

## 0.1.0 (2026-12-01)

### New
- The first release.
"""


def test_the_sections_of_the_changelog_become_the_lists_of_an_entry() -> None:
    version, date, lists = tool.section_of(CHANGELOG, "0.4.0")
    assert (version, date) == ("0.4.0", "2026-12-20")
    assert lists == {
        "New": [
            "agents: write the rounds of a step while it works (card #430)",
            "a plain line without a scope, and a menu Settings > Personal",
        ],
        "Changed": ["board: a card keeps its lane after a reload"],
        "Security": ["the token is not logged"],
        "Performance": ["graph: the editor draws edges once"],
        "Update notes": ["config: the setting OPENARTIFACT_OLD is gone, use OPENARTIFACT_NEW"],
    }


def test_a_version_the_changelog_does_not_have_is_an_error() -> None:
    with pytest.raises(tool.ReleasesError, match=r"no section for the version 9\.9\.9"):
        tool.section_of(CHANGELOG, "9.9.9")


def test_an_entry_has_the_lists_in_the_order_of_the_page_and_only_the_ones_with_lines() -> None:
    text = tool.render_entry("0.3.0", "2026-12-04", {"Update notes": ["x"], "New": ["a", "b"]})
    assert text == "## 0.3.0 (2026-12-04)\n\n### New\n- a\n- b\n\n### Update notes\n- x\n"


def test_the_entries_the_tool_writes_are_read_back_by_the_parser_of_the_page() -> None:
    page = tool.add_missing(PAGE, CHANGELOG)
    entries, notes = parse_releases(page.split("---", 2)[2])
    assert notes == []
    by_version = {e["version"]: e for e in entries}
    assert by_version["0.4.0"]["date"] == "2026-12-20"
    assert by_version["0.4.0"]["security"] == ["the token is not logged"]
    assert by_version["0.4.0"]["update_notes"] == [
        "config: the setting OPENARTIFACT_OLD is gone, use OPENARTIFACT_NEW"
    ]
    assert by_version["0.3.0"]["new"] == ["If node on a condition tree"]


def test_the_entries_stand_newest_first_above_the_oldest_and_the_example_stays_untouched() -> None:
    page = tool.add_missing(PAGE, CHANGELOG)
    entries, _ = parse_releases(page.split("---", 2)[2])
    assert [e["version"] for e in entries] == ["0.4.0", "0.3.0", "0.1.0"]
    assert page.count("## 1.2.0 (2027-03-01)") == 1  # the example inside the fence, not an entry
    assert page.index("## 0.4.0") < page.index("## 0.3.0") < page.index("## 0.1.0 (2026-12-01)")
    assert page.index("## How an entry is written") < page.index("## 0.4.0")


def test_an_entry_that_is_on_the_page_is_not_touched_and_a_second_run_changes_nothing() -> None:
    edited = PAGE.replace("- The first release.", "- The first release, worded by hand.")
    once = tool.add_missing(edited, CHANGELOG)
    assert "- The first release, worded by hand." in once
    assert tool.add_missing(once, CHANGELOG) == once


def test_a_version_between_two_entries_goes_between_them() -> None:
    changelog = CHANGELOG.replace("[0.3.0]", "[0.2.0]").replace("v0.3.0)", "v0.2.0)")
    page = tool.add_missing(PAGE, changelog)
    # 0.4.0 and 0.2.0 are new, 0.1.0 is old
    assert [e["version"] for e in parse_releases(page.split("---", 2)[2])[0]] == [
        "0.4.0",
        "0.2.0",
        "0.1.0",
    ]


def test_a_release_with_only_lines_the_page_has_no_list_for_still_has_one_line() -> None:
    changelog = "# Changelog\n\n## [0.5.0](https://x/compare/a...b) (2027-01-01)\n\n\n### Features\n\n* **a:** one ([abcdef1](https://x/commit/abcdef1))\n"
    _, _, lists = tool.section_of(changelog, "0.5.0")
    assert lists == {"New": ["a: one"]}


def test_the_page_of_the_repository_has_an_entry_for_every_version_of_the_changelog() -> None:
    """The release pull request carries both: when it raises the version it adds the entry, so this holds on it as well."""
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    page_path = ROOT / "docs" / "handbook" / "releases.md"
    versions = re.findall(r"^## \[(\d+\.\d+\.\d+)\]", changelog, re.MULTILINE)
    assert versions, "the changelog has no version"
    page = page_path.read_text(encoding="utf-8")
    entries, notes = parse_releases(page.split("---", 2)[2])
    assert notes == []
    on_page = {e["version"] for e in entries}
    assert sorted(set(versions) - on_page, key=lambda v: version_tuple(v) or (0,)) == []
    assert tool.add_missing(page, changelog) == page
    check_page(page_path)
