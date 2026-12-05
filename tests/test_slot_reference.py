"""The slot reference (``docs/reference/slots.md``) is generated from the registration of distribution 0 by
``tools/slot_reference.py`` and committed; it cannot drift from the code: this test builds the registry again, renders it in
memory and fails when the committed file differs."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from typing import Any

import pytest

from openartifact import version
from openartifact.distribution import build_core

_PATH = Path(__file__).resolve().parents[1] / "tools" / "slot_reference.py"
_SPEC = importlib.util.spec_from_file_location("slot_reference", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
tool = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(tool)


def test_the_committed_reference_is_the_one_the_registration_gives() -> None:
    committed = tool.REFERENCE.read_text(encoding="utf-8") if tool.REFERENCE.is_file() else ""
    assert committed == tool.render(tool.describe()), (
        "docs/reference/slots.md differs from the registration of distribution 0: run tools/slot_reference.py "
        "and commit the file"
    )


def test_every_slot_is_there_once_in_the_section_of_its_owner() -> None:
    described = build_core().describe(adaptation=True)
    text = tool.render(described)
    core_part, _, distribution_part = text.partition("## Slots of distribution 0 (`openartifact`)")
    assert distribution_part, "the slots of distribution 0 have no section of their own"
    for slot in described["slots"]:
        heading = f"### `{slot['name']}`\n"
        assert text.count(heading) == 1, slot["name"]
        section = core_part if slot["owner"] == "core" else distribution_part
        assert heading in section, slot["name"]
    assert "### `http.middleware`\n" in core_part
    assert "### `openartifact.nav`\n" in distribution_part


def test_a_slot_shows_its_owner_kind_arrangement_and_built_ins_with_order_and_level() -> None:
    text = tool.render(build_core().describe(adaptation=True))
    navigation = text.split("### `openartifact.nav`\n", 1)[1].split("\n### ", 1)[0]
    assert "- owner `openartifact`, additive, arrangeable\n" in navigation
    assert re.search(r"\| 1 \| `board` \| 100 \| hidable \|", navigation)
    assert re.search(r"\| `settings` \| 400 \| locked \|", navigation)
    middleware = text.split("### `http.middleware`\n", 1)[1].split("\n### ", 1)[0]
    assert "- owner `core`, additive, not arrangeable\n" in middleware
    assert re.search(r"\| 1 \| `security-headers` \| 100 \| ordered \|", middleware)


def test_the_output_depends_on_the_registration_only() -> None:
    first = tool.render(build_core().describe(adaptation=True))
    assert tool.render(build_core().describe(adaptation=True)) == first
    assert version.__version__ not in first, "the reference must not change with a release"


def test_a_page_region_is_split_and_markup_in_a_description_is_escaped() -> None:
    described: dict[str, Any] = {
        "core_api_version": "9.9",
        "slots": [
            {
                "name": "extra.tabs",
                "kind": "additive",
                "owner": "extra",
                "description": "the tabs [page region of extra.page; contract: a <button> with data-tab=<name> | one *per* part]",
                "arrangeable": True,
                "groups": [],
                "contributions": [],
            }
        ],
    }
    text = tool.render(described)
    assert "## Slots of the distribution `extra` (`extra`)" in text
    assert "- the tabs\n" in text
    assert (
        "- Page region of the page id `extra.page`. Contract: a \\<button\\> with data-tab=\\<name\\> \\| one \\*per\\* part\n"
    ) in text
    assert "No built-in contribution." in text


def test_check_mode_fails_for_a_file_that_differs_and_passes_after_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "docs" / "reference" / "slots.md"
    monkeypatch.setattr(tool, "ROOT", tmp_path)
    monkeypatch.setattr(tool, "REFERENCE", target)
    monkeypatch.setattr(tool, "describe", lambda: build_core().describe(adaptation=True))
    assert tool.main(["--check"]) == 1
    assert (
        "docs/reference/slots.md differs from the registration: run tools/slot_reference.py"
        in capsys.readouterr().out
    )
    assert tool.main([]) == 0
    assert target.read_text(encoding="utf-8").startswith("# Slot reference\n")
    assert tool.main(["--check"]) == 0
    target.write_text(
        target.read_text(encoding="utf-8").replace("| 100 |", "| 101 |", 1), encoding="utf-8"
    )
    assert tool.main(["--check"]) == 1
