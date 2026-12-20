"""The number icons of a folded lane, drawn by the server (ADR-190): the same size and the same lines as the browser draws them.

This mirrors ``static/js/components/card-id-model.js`` (``layoutOf``, ``idRows``): every icon is three digit columns wide, a number of
more digits is spread over lines of three digits counted from the right, and the highest number of the lane decides how many lines every
icon has. The page puts these icons into the strip of a folded lane at first paint; ``card-id-icon.js`` keeps the elements that match
(the same ``data-shape``) and only adds the title and the accessible name when the cards arrive.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

COLUMNS = 3


@dataclass(frozen=True)
class StripIcon:
    id: str
    number: int
    shape: str
    lines: list[tuple[str, str]]  # (mark, digits) per line


@dataclass(frozen=True)
class StripIcons:
    cols: int
    rows: int
    icons: list[StripIcon]


def _lines(number: int, rows: int) -> list[tuple[str, str]]:
    text = str(max(0, number))
    groups: list[str] = []
    end = len(text)
    while end > 0:
        groups.insert(0, text[max(0, end - COLUMNS) : end])
        end -= COLUMNS
    padded = [""] * max(0, rows - len(groups)) + groups
    return [("#" if digits else "", digits) for digits in padded]


def strip_icons(strip: Sequence[tuple[str, int]] | None) -> StripIcons:
    """The icons of a lane's strip (``[id, number]`` pairs in board order); an open lane (none) has none."""
    pairs = list(strip or [])
    digits = max([1, *(len(str(max(0, number))) for _, number in pairs)])
    rows = -(-digits // COLUMNS)
    return StripIcons(
        cols=COLUMNS,
        rows=rows,
        icons=[
            StripIcon(id, number, f"{number}/{COLUMNS}x{rows}", _lines(number, rows))
            for id, number in pairs
        ],
    )
