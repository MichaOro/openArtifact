"""What a main page costs to load before anything runs, counted, never timed (ADR-189): its HTML in bytes, and the modules it loads (the
count, the bytes and the depth of the import graph the page's module scripts start). Ceilings are in ``tests/perf_budget.json``."""

from __future__ import annotations

from fastapi.testclient import TestClient

from openartifact.web.static import ModuleGraph
from tests.perf_budget_support import MODULE_SCRIPT, PAGES, budget_problems


def test_the_html_of_every_main_page_stays_within_its_size_ceiling(
    rendered_pages: dict[str, str],
) -> None:
    measured = {key: len(html.encode("utf-8")) for key, html in rendered_pages.items()}
    assert set(measured) == set(PAGES)
    assert budget_problems("html", measured) == []


def test_the_module_graph_of_every_main_page_stays_within_its_ceilings(
    perf_api: TestClient, rendered_pages: dict[str, str]
) -> None:
    graph: ModuleGraph = perf_api.app._module_graph  # type: ignore[attr-defined]
    measured: dict[str, int] = {}
    for key, html in rendered_pages.items():
        entries = MODULE_SCRIPT.findall(html)
        assert entries, f"{key} starts no module"
        stats = graph.stats(*entries)
        measured |= {
            f"{key}.modules": stats.modules,
            f"{key}.bytes": stats.bytes,
            f"{key}.depth": stats.depth,
        }
    assert budget_problems("modules", measured) == []
