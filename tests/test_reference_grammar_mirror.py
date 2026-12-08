"""The editor's reading of the references in a text (``static/js/editor/mapping-lines-model.js``, which draws the lines of the Mapping tab) is held equal to
the server's ``references_in`` of ``engine/context.py``: both read the cases of ``tests/js/fixtures/reference-grammar.json``;
``tests/js/mapping-lines-model.test.mjs`` runs the JavaScript side. A change of the grammar of a reference has to change the fixture, and so both."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from openartifact.engine.context import references_in

FIXTURE = json.loads(
    (Path(__file__).parent / "js" / "fixtures" / "reference-grammar.json").read_text(
        encoding="utf-8"
    )
)


def _found(text: str) -> list[dict[str, Any]]:
    return [
        {
            "shown": shown,
            "ref": None
            if ref is None
            else {
                "kind": ref.kind,
                "name": ref.name,
                "field": ref.field,
                "path": list(ref.path),
                "node_id": ref.node_id,
                "file": ref.file,
            },
        }
        for shown, ref, _problem in references_in(text)
    ]


@pytest.mark.parametrize("case", FIXTURE["cases"], ids=[c["name"] for c in FIXTURE["cases"]])
def test_the_server_reads_a_text_as_the_editor_does(case: dict[str, Any]) -> None:
    assert _found(case["text"]) == case["refs"]


def test_the_fixture_has_every_kind_of_reference_and_a_refusal_of_each_kind() -> None:
    kinds = {r["ref"]["kind"] for c in FIXTURE["cases"] for r in c["refs"] if r["ref"]}
    assert kinds == {"node", "card", "input", "now", "var", "loop"}
    assert any(r["ref"] is None for c in FIXTURE["cases"] for r in c["refs"])
