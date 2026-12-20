"""The rules of the budgets themselves (ADR-189): a value above its ceiling fails, a ceiling looser than the headroom fails (the ratchet),
a value without a ceiling and a ceiling without a value fail; and the statistics of a module graph."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openartifact.web.static import GraphStats, LazyEdge, ModuleGraph, StaticUrls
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


def _lazy_edges(tmp_path: Path, text: str) -> list[LazyEdge]:
    (tmp_path / "js").mkdir(exist_ok=True)
    (tmp_path / "js" / "m.js").write_text(text)
    (tmp_path / "js" / "z.js").write_text("export const z = 1;\n")
    return ModuleGraph([tmp_path], StaticUrls("")).lazy_edges("js/m.js")


def test_an_import_call_after_a_string_that_holds_a_comment_opener_is_still_seen(
    tmp_path: Path,
) -> None:
    text = 'const c = "a/*"; const d = () => import("./z.js"); const e = "*/";\n'
    assert _lazy_edges(tmp_path, text) == [LazyEdge("js/m.js", "./z.js", "js/z.js")]


def test_an_import_call_in_a_comment_or_a_string_is_no_edge_but_one_in_a_template_hole_is(
    tmp_path: Path,
) -> None:
    text = (
        '// import("./z.js")\n/* import("./z.js") */\nconst a = "import(\'./z.js\')";\n'
        'const b = `import("./z.js") ${ await import("./z.js") }`;\n'
    )
    assert _lazy_edges(tmp_path, text) == [LazyEdge("js/m.js", "./z.js", "js/z.js")]


def test_a_method_called_import_is_no_import_call(tmp_path: Path) -> None:
    text = 'lib.import("./z.js"); my$import("./z.js"); myimport("./z.js"); import("./z.js");\n'
    assert _lazy_edges(tmp_path, text) == [LazyEdge("js/m.js", "./z.js", "js/z.js")]


def test_the_allowlist_covers_exactly_one_computed_import_of_its_module(tmp_path: Path) -> None:
    allowed: dict[tuple[str, str | None], str] = {("js/m.js", None): "the plugin module"}
    one = _lazy_edges(tmp_path, "const a = await import(part.module);\n")
    assert support.lazy_import_problems(one, allowed) == []
    two = _lazy_edges(tmp_path, "await import(part.module);\nawait import(other.module);\n")
    assert len(support.lazy_import_problems(two, allowed)) == 1
