"""The help documents of settings (graph/help_docs.py): the (i) of a field can open a read-me instead of a tooltip. The list of the imports
the Code node's help shows is the code's own list, a setting that names an unknown document is refused, and a setting without one is
described as before."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from openartifact import i18n
from openartifact.graph import help_docs
from openartifact.graph.localize import localize
from openartifact.graph.manifest import SettingSpec
from openartifact.graph.node_types import NODE_TYPES, node_type
from openartifact.runtime.script_host import ALLOWED_MODULES

LOCALES = Path(__file__).resolve().parent.parent / "openartifact" / "i18n" / "locales"


def _code_doc() -> dict[str, Any]:
    setting = next(s for s in node_type("script").describe()["settings"] if s["key"] == "code")
    return cast(dict[str, Any], setting["help_doc"])


def test_the_imports_the_help_shows_are_exactly_the_allowed_modules() -> None:
    section = next(s for s in _code_doc()["sections"] if s["id"] == "imports")
    shown = [m for group in section["groups"] for m in group["modules"]]
    assert len(shown) == len(set(shown)), "a module is listed in two groups"
    assert set(shown) == set(ALLOWED_MODULES), (
        f"missing in the help: {sorted(set(ALLOWED_MODULES) - set(shown))}; "
        f"not allowed but shown: {sorted(set(shown) - set(ALLOWED_MODULES))}"
    )
    assert "other" not in {g["id"] for g in section["groups"]}, (
        "a new allowed module needs a group in SCRIPT_MODULE_GROUPS (graph/help_docs.py)"
    )


def test_the_groups_name_no_module_that_is_not_allowed() -> None:
    listed = {m for _, modules in help_docs.SCRIPT_MODULE_GROUPS.values() for m in modules}
    assert listed <= ALLOWED_MODULES, sorted(listed - ALLOWED_MODULES)


def test_the_help_names_no_import_the_host_refuses() -> None:
    section = next(s for s in _code_doc()["sections"] if s["id"] == "imports")
    shown = {m for group in section["groups"] for m in group["modules"]}
    for refused in ("os", "sys", "subprocess", "socket", "pathlib", "tempfile", "urllib.request"):
        assert refused not in shown


def test_a_setting_that_names_an_unknown_help_document_is_refused() -> None:
    with pytest.raises(ValidationError, match="unknown help_doc 'nope'"):
        SettingSpec(key="a", label="A", type="text", help_doc="nope")
    assert SettingSpec(key="a", label="A", type="text", help_doc="script_code").help_doc


def test_a_setting_without_a_help_document_is_described_as_before() -> None:
    for kind in NODE_TYPES.values():
        for setting in kind.describe()["settings"]:
            if (kind.kind, setting["key"]) == ("script", "code"):
                assert setting["help_doc"]["id"] == "script_code"
            elif (kind.kind, setting["key"]) == ("workbench", "hand_over_as"):  # card #249
                assert setting["help_doc"]["id"] == "workbench_read"
            else:
                assert "help_doc" not in setting, (kind.kind, setting["key"])
    timeout = next(
        s for s in node_type("script").describe()["settings"] if s["key"] == "timeout_seconds"
    )
    assert "help_doc" not in timeout


def test_the_german_help_has_every_part_of_the_english_one() -> None:
    messages = json.loads((LOCALES / "de.json").read_text(encoding="utf-8"))
    base = "nodes.script.settings.code.help_doc"
    doc = _code_doc()
    wanted = [f"{base}.title"]
    for section in doc["sections"]:
        wanted += [f"{base}.sections.{section['id']}.{part}" for part in ("heading", "text")]
        wanted += [
            f"{base}.sections.{section['id']}.groups.{g['id']}" for g in section.get("groups", [])
        ]
    assert [key for key in wanted if key not in messages] == []


def test_the_help_is_laid_over_in_the_language_of_the_request() -> None:
    assert "de" in i18n.languages()
    description = [node_type("script").describe()]
    german = localize(description, "de")[0]
    doc = next(s for s in german["settings"] if s["key"] == "code")["help_doc"]
    assert doc["title"] == "Den Code schreiben"
    imports = next(s for s in doc["sections"] if s["id"] == "imports")
    assert [g["label"] for g in imports["groups"]][:2] == ["Text und Formate", "Zahlen"]
    # the module names stay as they are
    english = next(s for s in node_type("script").describe()["settings"] if s["key"] == "code")
    original = next(s for s in english["help_doc"]["sections"] if s["id"] == "imports")
    assert [g["modules"] for g in imports["groups"]] == [g["modules"] for g in original["groups"]]
    assert original["groups"][0]["label"] == "Text and formats"  # English left untouched


def test_every_section_of_a_document_has_a_unique_id_and_something_to_say() -> None:
    for doc_id in help_docs.ids():
        doc = help_docs.describe(doc_id)
        ids = [s["id"] for s in doc["sections"]]
        assert len(ids) == len(set(ids))
        assert all(
            s["heading"] and (s["text"] or s.get("example") or s.get("groups"))
            for s in doc["sections"]
        )


def test_the_files_part_of_the_help_says_that_only_result_files_counts_and_how_files_are_used_after() -> (
    None
):
    section = next(s for s in _code_doc()["sections"] if s["id"] == "files")
    text = section["text"]
    for needed in (
        'Only `result["files"]` makes files',
        "is not kept",  # what is written and not listed is lost
        "gone when it ends",  # the files last for the execution
        "${node:NODE.file:PATH}",  # how a later node reads one
        'open("in/PATH")',  # how a Code node opens one
        "`in/` is read only",
        "50 files, 1 MiB each and 5 MiB together",
    ):
        assert needed in text, f"the help of the field Code lacks: {needed}"
    assert "collected" not in text and "every file there" not in text, (
        "no automatic collection (ADR-119)"
    )


def test_the_german_help_says_the_same_things_about_files() -> None:
    german = json.loads((LOCALES / "de.json").read_text(encoding="utf-8"))
    text = german["nodes.script.settings.code.help_doc.sections.files.text"]
    for needed in (
        'Nur `result["files"]` macht Dateien',
        "${node:NODE.file:PFAD}",
        "in/PFAD",
        "`in/` ist nur lesbar",
        "50 Dateien",
    ):
        assert needed in text, needed
    assert "eingesammelt" not in text
    hint = german["nodes.script.settings.input_files.help"]
    assert "nur lesend" in hint and "Vertraue nie dem" in hint, (
        "the field of the input files warns about the text of a file"
    )
