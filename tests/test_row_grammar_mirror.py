"""The editor's reading of the ``name = value`` rows of a setting (``static/js/editor/mapping-text-model.js`` ``rowsOf``, which finds the row a mapping goes into) is held equal to
the server's: the inputs of an agent node (``agents/render.py`` ``parse_mapping``), the fields of Edit Fields (``engine/fields.py`` ``parse_typed_fields``) and the input files of a
Code node (``runtime/file_paths.py`` ``parse_input_lines``). Both read the cases of ``tests/js/fixtures/row-grammar.json``; ``tests/js/mapping-text-model.test.mjs`` runs the
JavaScript side. A change of how a row is split has to change the fixture, and so both."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from openartifact.agents.render import MappingError, parse_mapping
from openartifact.engine.fields import FieldsError, parse_typed_fields
from openartifact.runtime.file_paths import FilePathError, parse_input_lines

FIXTURE = json.loads(
    (Path(__file__).parent / "js" / "fixtures" / "row-grammar.json").read_text(encoding="utf-8")
)

ERRORS = {"input": MappingError, "field": FieldsError, "file": FilePathError}


def _rows(dialect: str, text: str) -> list[dict[str, Any]]:
    if dialect == "input":
        return [{"name": name, "value": value} for name, value in parse_mapping(text).items()]
    if dialect == "field":
        return [
            {"name": name, "type": kind, "value": value}
            for name, (kind, value) in parse_typed_fields(text).items()
        ]
    return [{"name": line.name, "value": line.reference} for line in parse_input_lines(text)]


@pytest.mark.parametrize("case", FIXTURE["cases"], ids=[c["name"] for c in FIXTURE["cases"]])
def test_the_server_reads_the_rows_of_a_text_as_the_editor_does(case: dict[str, Any]) -> None:
    if case.get("error"):
        with pytest.raises(ERRORS[case["dialect"]]):
            _rows(case["dialect"], case["text"])
    else:
        assert _rows(case["dialect"], case["text"]) == case["rows"]


def test_the_fixture_has_every_dialect_and_a_refusal_of_each() -> None:
    assert {c["dialect"] for c in FIXTURE["cases"]} == {"input", "field", "file"}
    for dialect in ("input", "field", "file"):
        assert any(c["dialect"] == dialect and c.get("error") for c in FIXTURE["cases"])
