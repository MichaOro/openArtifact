"""The chapter page ``docs/handbook/recipes.md`` and the shape every recipe page has (``recipes-*.md``): the front matter follows the contract, the chapter
page lists and tabulates every recipe page that exists (a new recipe that is not listed fails here), and every recipe has the sections of the
chapter in the order the chapter states."""

from __future__ import annotations

import re

import pytest

from tests.handbook_examples import parse_blocks, split_front_matter
from tests.handbook_recipe_support import HANDBOOK, check_front

CHAPTER = (HANDBOOK / "recipes.md").read_text(encoding="utf-8")
RECIPES = sorted(path.stem for path in HANDBOOK.glob("recipes-*.md"))
SECTIONS = [
    "Problem",
    "Wanted result",
    "Prerequisites",
    "Nodes used",
    "The pipeline",
    "Full configuration",
    "Example values",
    "Expected result",
    "When it fails",
    "Another way",
]
_HEADING = re.compile(r"^## (.+?)\s*$")


def _headings(text: str) -> list[str]:
    """The level-2 headings of a page, outside code blocks."""
    body = split_front_matter(text)[1]
    inside = {
        n
        for block in parse_blocks(body)
        for n in range(block.line - 1, block.line + block.text.count("\n") + 1)
    }
    return [
        match[1]
        for number, line in enumerate(body.split("\n"), start=1)
        if number not in inside and (match := _HEADING.match(line))
    ]


def test_the_chapter_page_follows_the_contract() -> None:
    check_front("recipes", 2300, "0.1.0")


def test_the_chapter_lists_the_sections_in_the_order_every_recipe_has() -> None:
    table = re.findall(r"^\| \*\*(.+?)\*\* \|", CHAPTER, flags=re.MULTILINE)
    assert table == SECTIONS


def test_there_are_recipes_and_the_orders_are_those_of_the_chapter() -> None:
    assert len(RECIPES) >= 5
    orders = {
        stem: split_front_matter((HANDBOOK / f"{stem}.md").read_text(encoding="utf-8"))[0]["order"]
        for stem in RECIPES
    }
    assert all(2310 <= order <= 2399 and order % 10 == 0 for order in orders.values()), orders
    assert len(set(orders.values())) == len(orders), "one order per recipe"


@pytest.mark.parametrize("stem", RECIPES)
def test_every_recipe_has_the_sections_in_order_and_is_listed_in_the_chapter(stem: str) -> None:
    text = (HANDBOOK / f"{stem}.md").read_text(encoding="utf-8")
    found = [heading for heading in _headings(text) if heading in SECTIONS]
    assert found == SECTIONS, stem
    assert text.count(f"]({stem}.md)") == 0, "a recipe does not link itself"
    assert CHAPTER.count(f"]({stem}.md)") >= 2, f"{stem} is in the list and in the table"
    meta = split_front_matter(text)[0]
    assert meta["id"] == stem and "recipe" in meta["tags"]
    row = [
        line for line in CHAPTER.splitlines() if line.startswith("- [") and f"({stem}.md)" in line
    ]
    assert len(row) == 1, f"{stem} has one line in the list of recipes"
