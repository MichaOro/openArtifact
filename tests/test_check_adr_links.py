"""tools/check_adr_links.py: relations on both sides, known statuses and valid update dates in the ADRs."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

_TOOL = Path(__file__).resolve().parents[1] / "tools" / "check_adr_links.py"
_SPEC = importlib.util.spec_from_file_location("check_adr_links", _TOOL)
assert _SPEC is not None and _SPEC.loader is not None
tool = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = tool  # the dataclasses of the tool look their module up here
_SPEC.loader.exec_module(tool)


def adr(
    directory: Path,
    number: int,
    *,
    status: str = "Accepted",
    amends: str = "—",
    amended_by: str = "—",
    supersedes: str = "—",
    superseded_by: str = "—",
    body: str = "",
) -> None:
    """Write ``NNN-title.md`` with the header block of the template."""
    (directory / f"{number:03d}-title.md").write_text(
        f"# ADR-{number:03d}: A title\n\n"
        f"**Status:** {status}  \n**Date:** 2026-11-22  \n"
        f"**Supersedes:** {supersedes}  \n**Superseded by:** {superseded_by}  \n"
        f"**Amends:** {amends}  \n**Amended by:** {amended_by}  \n"
        f"**Implemented in:** documentation only\n\n## 1. Context\n\n{body}",
        encoding="utf-8",
    )


def link(number: int) -> str:
    return f"[ADR-{number:03d}]({number:03d}-title.md)"


def test_relations_on_both_sides_pass(tmp_path: Path) -> None:
    adr(
        tmp_path,
        1,
        amended_by=link(2) + " (the note names [ADR-009](009-title.md), which is no relation)",
    )
    adr(tmp_path, 2, amends=link(1) + " (what changes), " + link(3), amended_by="—")
    adr(tmp_path, 3, amended_by=link(2), status="Superseded", superseded_by=link(4))
    adr(tmp_path, 4, supersedes=link(3))
    assert tool.check(tmp_path) == []


def test_an_amendment_that_stands_on_one_side_only_is_found(tmp_path: Path) -> None:
    adr(tmp_path, 1)
    adr(tmp_path, 2, amends=link(1))
    assert tool.check(tmp_path) == [
        "002-title.md: Amends ADR-001, but 001-title.md has no 'Amended by' line naming ADR-002"
    ]


def test_the_older_side_alone_is_found_too(tmp_path: Path) -> None:
    adr(tmp_path, 1, amended_by=link(2))
    adr(tmp_path, 2)
    assert tool.check(tmp_path) == [
        "001-title.md: Amended by ADR-002, but 002-title.md has no 'Amends' line naming ADR-001"
    ]


def test_a_replacement_that_stands_on_one_side_only_is_found(tmp_path: Path) -> None:
    adr(tmp_path, 1, status="Superseded")
    adr(tmp_path, 2, supersedes=link(1))
    assert tool.check(tmp_path) == [
        "002-title.md: Supersedes ADR-001, but 001-title.md has no 'Superseded by' line naming ADR-002"
    ]


def test_a_reference_to_an_adr_that_does_not_exist_is_found(tmp_path: Path) -> None:
    adr(tmp_path, 1, amends=link(7))
    assert tool.check(tmp_path) == ["001-title.md: Amends names ADR-007, which does not exist"]


def test_an_adr_that_names_itself_is_found(tmp_path: Path) -> None:
    adr(tmp_path, 1, amends=link(1), amended_by=link(1))
    assert tool.check(tmp_path) == [
        "001-title.md: Amends names the ADR itself",
        "001-title.md: Amended by names the ADR itself",
    ]


@pytest.mark.parametrize(
    "status",
    ["Accepted", "Proposed", "Deprecated", "Accepted (closed 2026-12-04: no further addenda)"],
)
def test_the_known_statuses_pass(tmp_path: Path, status: str) -> None:
    adr(tmp_path, 1, status=status)
    assert tool.check(tmp_path) == []


def test_a_status_that_is_not_in_the_list_is_found(tmp_path: Path) -> None:
    adr(tmp_path, 1, status="Approved")
    assert tool.check(tmp_path) == [
        "001-title.md: unknown status 'Approved' (one of Proposed, Accepted, Superseded, Deprecated)"
    ]


def test_a_missing_status_is_found(tmp_path: Path) -> None:
    (tmp_path / "001-title.md").write_text(
        "# ADR-001: A title\n\n**Date:** 2026-11-22\n", encoding="utf-8"
    )
    assert tool.check(tmp_path) == ["001-title.md: no status in the header"]


def test_the_header_may_follow_a_note_and_be_a_bullet_list(tmp_path: Path) -> None:
    (tmp_path / "001-title.md").write_text(
        "# ADR-001: A title\n\n> Renamed: a note under the title.\n\n- **Status:** Accepted\n"
        "- **Amended by:** [ADR-002](002-title.md) (a note),\n  [ADR-003](003-title.md)\n"
        "- **Relates to:** [ADR-009](009-title.md)\n\n## 1. Context\n",
        encoding="utf-8",
    )
    adr(tmp_path, 2, amends=link(1))
    adr(tmp_path, 3, amends=link(1))
    assert tool.check(tmp_path) == []


@pytest.mark.parametrize(
    "heading",
    [
        "## Update (2026-12-05): what changed",
        "## Update 2026-11-24: an older form",
        "### Update (2026-02-28)",
    ],
)
def test_an_update_section_with_a_valid_date_passes(tmp_path: Path, heading: str) -> None:
    adr(tmp_path, 1, body=f"{heading}\n\ntext\n")
    assert tool.check(tmp_path) == []


@pytest.mark.parametrize(
    "heading",
    [
        "## Update (2026-13-01): month thirteen",
        "## Update (2026-02-30): no such day",
        "## Update (2026-12-5): no zero",
        "## Update: no date at all",
        "## Update (soon): not a date",
    ],
)
def test_an_update_section_without_a_valid_date_is_found(tmp_path: Path, heading: str) -> None:
    adr(tmp_path, 1, body=f"text\n\n{heading}\n\ntext\n")
    [problem] = tool.check(tmp_path)
    assert problem.startswith("001-title.md: line ")
    assert f"the update section has no valid date: {heading!r}" in problem


def test_a_heading_in_a_code_block_is_not_an_update_section(tmp_path: Path) -> None:
    adr(tmp_path, 1, body="```\n## Update (YYYY-MM-DD): title\n```\n")
    assert tool.check(tmp_path) == []


def test_a_listed_relation_is_not_checked_and_a_stale_entry_is_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    adr(tmp_path, 1)
    adr(tmp_path, 2, amends=link(1))
    monkeypatch.setattr(tool, "UNCHECKED", {(2, "Amends", 1): "a reason"})
    assert tool.check(tmp_path) == []
    adr(tmp_path, 1, amended_by=link(2))
    assert tool.check(tmp_path) == [
        "002-title.md: Amends ADR-001 is listed as unchecked, but both sides state it now: drop the entry"
    ]


def test_the_command_line_exits_with_1_and_names_the_fault(tmp_path: Path) -> None:
    adr(tmp_path, 1)
    adr(tmp_path, 2, amends=link(1))
    run = subprocess.run(
        [sys.executable, str(_TOOL), "--dir", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 1
    assert "002-title.md: Amends ADR-001, but 001-title.md has no 'Amended by' line" in run.stdout
    adr(tmp_path, 1, amended_by=link(2))
    run = subprocess.run(
        [sys.executable, str(_TOOL), "--dir", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert (run.returncode, run.stdout) == (0, "")


def test_the_adrs_of_the_repository_pass() -> None:
    assert tool.check() == []


def test_every_unchecked_relation_has_a_reason() -> None:
    assert tool.UNCHECKED
    assert all(reason.strip() for reason in tool.UNCHECKED.values())


def test_the_static_job_of_ci_runs_the_check() -> None:
    ci = (_TOOL.parents[1] / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    static_job = ci.split("\n  static:\n", 1)[1].split("\n  type-check:\n", 1)[0]
    assert "run: python tools/check_adr_links.py" in static_job
