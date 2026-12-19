"""What a main page costs to load before anything runs, counted, never timed (ADR-189): its HTML in bytes, and the modules it loads (the
count, the bytes and the depth of the import graph the page's module scripts start). Ceilings are in ``tests/perf_budget.json``.

The modules that load later are chunks: the closure of a file that a literal ``import("./x.js")`` names. A chunk has its own ceilings
(modules and bytes), it is never part of the closure of a page, and every ``import()`` of the static files is a chunk or is on the
allowlist of ``tests/perf_budget_support.py``."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from openartifact.web.static import ModuleGraph
from tests.perf_budget_support import (
    LAZY_ALLOWLIST,
    MODULE_SCRIPT,
    PAGES,
    STATIC_CHUNK_ROOTS,
    budget_problems,
)

STATIC = Path(__file__).resolve().parents[1] / "openartifact" / "static"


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


def _entries_of(rendered_pages: dict[str, str]) -> list[str]:
    return [entry for html in rendered_pages.values() for entry in MODULE_SCRIPT.findall(html)]


def test_every_import_call_of_the_static_modules_names_a_file_or_is_allowed(
    perf_api: TestClient,
) -> None:
    graph: ModuleGraph = perf_api.app._module_graph  # type: ignore[attr-defined]
    modules = [p.relative_to(STATIC).as_posix() for p in (STATIC / "js").rglob("*.js")]
    assert modules
    problems: list[str] = []
    used: set[tuple[str, str | None]] = set()
    for edge in graph.lazy_edges(*modules):
        key = (edge.source, edge.specifier)
        if key in LAZY_ALLOWLIST:
            used.add(key)
        elif edge.specifier is None:
            problems.append(
                f"{edge.source}: import() with a specifier that is not a string literal; write the path out, or put "
                "it on LAZY_ALLOWLIST in tests/perf_budget_support.py with a reason"
            )
        elif edge.target is None:
            problems.append(
                f'{edge.source}: import("{edge.specifier}") names no file of openartifact/static (a relative path to an '
                "existing module is required); fix the path, or put it on LAZY_ALLOWLIST with a reason"
            )
    problems += [
        f"LAZY_ALLOWLIST names {key} but no such import() exists: remove it"
        for key in LAZY_ALLOWLIST
        if key not in used
    ]
    assert problems == []


def test_no_chunk_root_is_in_the_static_closure_of_a_page(
    perf_api: TestClient, rendered_pages: dict[str, str]
) -> None:
    graph: ModuleGraph = perf_api.app._module_graph  # type: ignore[attr-defined]
    problems: list[str] = []
    still_static: set[str] = set()
    for key, html in rendered_pages.items():
        entries = MODULE_SCRIPT.findall(html)
        closure = set(graph.paths(*entries))
        for root in graph.chunks_for(*entries):
            if root not in closure:
                continue
            still_static.add(root)
            if root not in STATIC_CHUNK_ROOTS:
                problems.append(
                    f"{key}: {root} is an import() target and also in the static closure of the page, so it is no chunk; "
                    "remove the static import that reaches it, or the import()"
                )
    problems += [
        f"STATIC_CHUNK_ROOTS names {root} but no page reaches it statically any more: remove it"
        for root in STATIC_CHUNK_ROOTS
        if root not in still_static
    ]
    assert problems == []


def test_every_chunk_a_page_can_load_stays_within_its_ceilings(
    perf_api: TestClient, rendered_pages: dict[str, str]
) -> None:
    graph: ModuleGraph = perf_api.app._module_graph  # type: ignore[attr-defined]
    measured: dict[str, int] = {}
    for root in graph.chunks_for(*_entries_of(rendered_pages)):
        stats = graph.stats(root)
        measured |= {f"{root}.modules": stats.modules, f"{root}.bytes": stats.bytes}
    assert budget_problems("chunks", measured) == []
