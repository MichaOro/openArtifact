"""The rules of the budgets themselves (ADR-189): a value above its ceiling fails, a ceiling looser than the headroom fails (the ratchet),
a value without a ceiling and a ceiling without a value fail; and the statistics of a module graph."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openartifact.web.static import GraphStats, ModuleGraph, StaticUrls
from tests import perf_budget_support as support


@pytest.fixture
def budget(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "budget.json"
    path.write_text(json.dumps({"sql": {"a": 10, "b": 5}, "modules": {}, "html": {}}))
    monkeypatch.setattr(support, "BUDGET_FILE", path)


def test_a_value_at_or_below_its_ceiling_within_the_headroom_is_fine(budget: None) -> None:
    assert support.budget_problems("sql", {"a": 10, "b": 5}) == []
    assert support.budget_problems("sql", {"a": 9, "b": 5}) == []


def test_a_value_above_its_ceiling_is_reported(budget: None) -> None:
    [problem] = support.budget_problems("sql", {"a": 11, "b": 5})
    assert "sql/a is 11, above its ceiling of 10" in problem


def test_a_ceiling_looser_than_the_headroom_must_be_lowered_with_the_value(budget: None) -> None:
    # 10 percent above 9 is 10 (rounded up): a ceiling of 10 is fine; above a value of 8 only 9 is
    assert support.budget_problems("sql", {"a": 9, "b": 5}) == []
    [problem] = support.budget_problems("sql", {"a": 8, "b": 5})
    assert "sql/a is 8 but its ceiling is 10" in problem
    assert "the 9 the ratchet allows" in problem


def test_a_value_without_a_ceiling_and_a_ceiling_without_a_value_are_reported(budget: None) -> None:
    problems = support.budget_problems("sql", {"a": 10, "c": 3})
    assert any("sql/c has no ceiling" in p for p in problems)
    assert any("sql/b has a ceiling but nothing measures it" in p for p in problems)


def test_the_ceilings_of_the_file_are_numbers_of_the_known_sections() -> None:
    data = json.loads(support.BUDGET_FILE.read_text())
    assert set(data) == set(support.HEADROOM)
    assert all(isinstance(v, int) and v >= 0 for section in data.values() for v in section.values())


def test_the_statistics_of_a_graph_count_each_module_once_and_its_levels(tmp_path: Path) -> None:
    files = {
        "js/a.js": 'import "./b.js";\nimport "./c.js";\n',
        "js/b.js": 'import "./d.js";\n',
        "js/c.js": 'import "./d.js";\n',
        "js/d.js": "export const d = 1;\n",
        "js/other.js": 'import "./d.js";\n',
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text)
    graph = ModuleGraph([tmp_path], StaticUrls(""))
    expected = sum(len(files[n].encode()) for n in ("js/a.js", "js/b.js", "js/c.js", "js/d.js"))
    assert graph.stats("js/a.js") == GraphStats(modules=4, bytes=expected, depth=3)
    assert graph.stats("/static/js/a.js", "js/other.js").modules == 5
    assert graph.stats("js/missing.js") == GraphStats(0, 0, 0)
