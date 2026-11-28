"""Every icon name of the registry (``icon_names`` of templates/components/icons.html) has a drawing in the macro, and the rerun icon
(ADR-099: a line from the left, a tight corner, a straight line down, a tight corner and a line back to the left that ends in an arrow)
is one of them, drawn like the others (stroke only, in the 24 px box)."""

from __future__ import annotations

import re
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parent.parent / "openartifact/templates/components/icons.html"


def _names_and_drawings() -> tuple[list[str], dict[str, str]]:
    text = TEMPLATE.read_text(encoding="utf-8")
    names = re.findall(r'"([a-z0-9-]+)"', re.search(r"icon_names = \[(.*?)\]", text, re.S).group(1))  # type: ignore[union-attr]
    drawings = {
        m.group(1): m.group(2) for m in re.finditer(r'name == "([a-z0-9-]+)" %\}(.*)', text)
    }
    return names, drawings


def test_every_registered_icon_has_a_drawing() -> None:
    names, drawings = _names_and_drawings()
    assert len(names) == len(set(names)), "a name twice in the registry"
    assert [n for n in names if not drawings.get(n, "").strip().startswith("<")] == []


def test_the_rerun_icon_is_a_u_turn_with_tight_corners_and_an_arrow() -> None:
    names, drawings = _names_and_drawings()
    assert "rerun" in names
    drawing = drawings["rerun"]
    assert drawing.count("<path") == 2, "the line with its two corners, and the arrowhead"
    line = re.search(r'd="(M[^"]*)"', drawing).group(1)  # type: ignore[union-attr]
    assert line.startswith("M4 5h"), "it comes in from the left"
    assert line.count("a3 3") == 2, "two small corner radii, not a round arc"
    assert " v" in line or "v6" in line, "a straight line down between them"
    assert line.rstrip().endswith("H6"), "and goes back to the left"
    assert 'fill="' not in drawing.replace('fill="none"', ""), "stroke only, like the other icons"
