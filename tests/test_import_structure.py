"""The import structure of the package: the dependencies of its modules run one way, and the way does not loop.

Two rules, checked over the source with :mod:`ast` (nothing is imported to check them):

- **No cycle among module-level imports.** A module-level import runs while the importing module is being loaded, so a loop of
  them can leave one module half-initialized and break the start of the application. Imports inside a function and under
  ``if TYPE_CHECKING:`` are left out: they are the documented way some modules defer a dependency (they run later, or never at
  run time), so a loop through one of them does no harm. Such loops exist; the rule keeps anyone from closing one at module level.
- **The API and the web layer are leaves.** Nothing outside ``openartifact.api``, ``openartifact.web`` and the composition root
  (``openartifact.app``) imports them, at any level (module, function, ``TYPE_CHECKING``): the API depends on the domain, never
  the reverse. A name the domain needs lives in the domain (e.g. ``agents/board_tool_names.py``, ADR-079).

An import of ``a.b.c`` also loads the packages ``a`` and ``a.b``; those are counted as dependencies too, except the packages the
importing module itself sits in (they are already loading when it runs).

A third check is a ratchet, not a rule: **no new two-way dependency between packages.** The packages are the first-level
subpackages of ``openartifact`` (``engine``, ``graph``, ...); a module of package A that imports a module of package B at module
level makes A depend on B. Top-level modules (``openartifact.security``, ...) are not packages and are left out. Some pairs depend
on each other in both directions today; they are listed in :data:`TWO_WAY_PACKAGE_PAIRS`. A pair that is not listed fails the
test, and a listed pair that no longer depends both ways must be removed from the list, so the list can only shrink.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

PACKAGE = "openartifact"
ROOT = Path(__file__).parent.parent / PACKAGE

#: Modules that may import the API and the web layer besides those layers themselves, with the reason.
COMPOSITION_ROOT = {
    "openartifact.app": "the composition root wires the routers and the services together",
    "openartifact.http_routes": "contributes the routers of the API and the pages to the core's slot (ADR-131, add. 5)",
    "openartifact.app_services": "the services the composition root built, moved from app.py into the core's slot app.services (ADR-131, add. 12)",
    "openartifact.mcp_slots": "contributes the MCP tools and the gate of distribution 0 to the core's MCP slots (ADR-131, add. 28)",
    "openartifact.http_stack": "the middleware and error handlers the composition root installed, moved from app.py into the core's slots (ADR-131, add. 10)",
}
#: The layers nothing else may import.
LEAF_LAYERS = ("openartifact.api", "openartifact.web")

#: The pairs of packages that depend on each other at module level today, each with the modules that cause it. The list may only
#: shrink: a new pair fails the test, and a pair that no longer depends both ways has to be removed. Keys are sorted pairs.
TWO_WAY_PACKAGE_PAIRS: dict[tuple[str, str], str] = {
    (
        "activity",
        "comments",
    ): "activity.recorder uses comments.schemas; comments.service records through activity.recorder.",
    (
        "activity",
        "tasks",
    ): "activity.service reads tasks.service; tasks.service, card_sweeper, lane_entry and rule_moves record "
    "through activity.recorder and activity.schemas.",
    (
        "agents",
        "credentials",
    ): "agents.providers, runtimes, tools, local_tools and external.service resolve credentials.refs "
    "(providers also credentials.store); credentials.testing uses agents.client.",
    (
        "agents",
        "engine",
    ): "eleven agents modules (loop, runtime, tools, local_tools, ...) use engine.context, results, "
    "error_kinds and the runners; engine.executors, external_runner, needed_fields and snapshot use agents modules.",
    (
        "agents",
        "graph",
    ): "agents.answer_format, freeze, local_tools, schemas and service use graph.field_schema, node_types "
    "and effects; graph.validators, preflight and editing use agents.tool_config, render, tool_slot, board_tool_names "
    "and service.",
    (
        "comments",
        "engine",
    ): "comments.answer resumes a run through engine.resume and engine.schemas; six engine modules "
    "(runner, executors, storage, history, ...) use comments.schemas.",
    (
        "comments",
        "tasks",
    ): "comments.answer and comments.service use tasks.service; tasks.service, card_sweeper, lane_entry, "
    "node_gateway and rule_moves use comments.schemas (tasks.service also comments.questions).",
    (
        "credentials",
        "engine",
    ): "credentials.testing uses engine.http_runner and engine.postgres_runner; engine.executors, "
    "context, agent_turns, http_runner and postgres_runner use credentials.refs (executors also credentials.store).",
    (
        "credentials",
        "graph",
    ): "credentials.store uses graph.node_types; graph.validators uses credentials.refs.",
    (
        "engine",
        "graph",
    ): "sixteen engine modules (runner, flow, context, ...) use graph modules; graph.node_types and "
    "preflight use engine.conditions, branching, fields, run_files and context, graph.validators, repository, mock "
    "and kind_slots use engine.context, fields, error_kinds and executors.",
    ("engine", "guards"): "engine.runner uses guards.monitor; guards.service uses engine.snapshot.",
}


@dataclass(frozen=True)
class Import:
    """One import of a module of the package: where it is, what it loads, and whether it runs when the importer is loaded."""

    importer: str
    target: str
    line: int
    module_level: bool


def _module_name(path: Path) -> str:
    parts = list(path.relative_to(ROOT.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _sources() -> dict[str, Path]:
    return {
        _module_name(path): path
        for path in sorted(ROOT.rglob("*.py"))
        if "__pycache__" not in path.parts
    }


def _is_type_checking(test: ast.expr) -> bool:
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def _imports_in(name: str, path: Path, modules: set[str]) -> list[Import]:
    """Every import of a module of the package in one file, resolved to the modules it loads."""
    is_package = path.name == "__init__.py"
    own_package = name if is_package else name.rpartition(".")[0]
    found: list[Import] = []

    def loaded(dotted: str) -> list[str]:
        """``a.b.c`` loads ``a``, ``a.b`` and ``a.b.c``: the ones that are modules of the package."""
        parts = dotted.split(".")
        return [
            ".".join(parts[:i]) for i in range(1, len(parts) + 1) if ".".join(parts[:i]) in modules
        ]

    def add(node: ast.Import | ast.ImportFrom, module_level: bool) -> None:
        targets: list[str] = []
        if isinstance(node, ast.Import):
            for alias in node.names:
                targets += loaded(alias.name)
        else:
            if node.level:
                base_parts = own_package.split(".")
                base_parts = base_parts[: len(base_parts) - (node.level - 1)]
                base = ".".join([*base_parts, *([node.module] if node.module else [])])
            else:
                base = node.module or ""
            targets += loaded(base)
            for alias in node.names:
                # ``from package import module`` loads the module; ``from module import name`` only the module.
                if f"{base}.{alias.name}" in modules:
                    targets.append(f"{base}.{alias.name}")
        for target in dict.fromkeys(targets):
            if target != name:
                found.append(Import(name, target, node.lineno, module_level))

    def visit(nodes: list[ast.stmt], module_level: bool) -> None:
        for node in nodes:
            if isinstance(node, ast.Import | ast.ImportFrom):
                add(node, module_level)
            elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                visit(node.body, False)
            elif isinstance(node, ast.If) and _is_type_checking(node.test):
                visit(node.body, False)
                visit(node.orelse, module_level)
            else:
                # A class body, a ``try``, a ``with`` or a plain ``if`` at module level runs while the module loads.
                for field in ("body", "orelse", "finalbody", "handlers", "cases"):
                    children = getattr(node, field, None) or []
                    for child in children:
                        if isinstance(child, ast.ExceptHandler | ast.match_case):
                            visit(child.body, module_level)
                    visit([c for c in children if isinstance(c, ast.stmt)], module_level)

    visit(ast.parse(path.read_text(encoding="utf-8"), filename=str(path)).body, True)
    return found


def _all_imports() -> list[Import]:
    sources = _sources()
    modules = set(sources)
    return [imp for name, path in sources.items() for imp in _imports_in(name, path, modules)]


def _runtime_graph(imports: list[Import]) -> dict[str, dict[str, int]]:
    """The module-level imports as ``importer -> {target: line}``, without the packages the importer sits in."""
    graph: dict[str, dict[str, int]] = {}
    for imp in imports:
        if not imp.module_level or imp.importer.startswith(imp.target + "."):
            continue
        graph.setdefault(imp.importer, {}).setdefault(imp.target, imp.line)
    return graph


def _cycles(graph: dict[str, dict[str, int]]) -> list[list[str]]:
    """One concrete loop per strongly connected component of the graph (Tarjan), as a path that starts and ends at one module."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    components: list[set[str]] = []

    def connect(node: str) -> None:
        index[node] = low[node] = len(index)
        stack.append(node)
        on_stack.add(node)
        for nxt in graph.get(node, {}):
            if nxt not in index:
                connect(nxt)
                low[node] = min(low[node], low[nxt])
            elif nxt in on_stack:
                low[node] = min(low[node], index[nxt])
        if low[node] == index[node]:
            component: set[str] = set()
            while True:
                member = stack.pop()
                on_stack.discard(member)
                component.add(member)
                if member == node:
                    break
            if len(component) > 1:
                components.append(component)

    for node in sorted(graph):
        if node not in index:
            connect(node)

    loops = []
    for component in components:
        start = min(component)
        # The shortest way from ``start`` back to itself inside the component.
        previous: dict[str, str] = {}
        queue = [start]
        while queue and start not in previous:
            current = queue.pop(0)
            for nxt in sorted(graph.get(current, {})):
                if nxt in component and nxt not in previous:
                    previous[nxt] = current
                    queue.append(nxt)
        path = [start]
        node = previous[start]
        while node != start:
            path.append(node)
            node = previous[node]
        path.append(start)
        loops.append(path[::-1])
    return loops


def _describe(loop: list[str], graph: dict[str, dict[str, int]]) -> str:
    steps = [f"{a} (line {graph[a][b]}) -> {b}" for a, b in pairwise(loop)]
    return "\n    " + "\n    ".join(steps)


def _in_layer(module: str, layers: tuple[str, ...]) -> bool:
    return any(module == layer or module.startswith(layer + ".") for layer in layers)


def _packages(sources: dict[str, Path]) -> set[str]:
    """The first-level subpackages of the package, by their short name (``engine``, ``graph``, ...)."""
    return {
        name.split(".")[1]
        for name, path in sources.items()
        if name.count(".") == 1 and path.name == "__init__.py"
    }


def _package_of(module: str, packages: set[str]) -> str | None:
    parts = module.split(".")
    return parts[1] if len(parts) > 1 and parts[1] in packages else None


def _package_edges(
    graph: dict[str, dict[str, int]], packages: set[str]
) -> dict[tuple[str, str], set[str]]:
    """``(A, B) -> the modules of A that import a module of B at module level``, for packages A != B."""
    edges: dict[tuple[str, str], set[str]] = {}
    for importer, targets in graph.items():
        source = _package_of(importer, packages)
        for target in targets:
            sink = _package_of(target, packages)
            if source and sink and source != sink:
                edges.setdefault((source, sink), set()).add(importer)
    return edges


def _ratchet_problems(
    edges: dict[tuple[str, str], set[str]], allowed: dict[tuple[str, str], str]
) -> list[str]:
    """What breaks the ratchet: a two-way pair missing from ``allowed``, and an entry of ``allowed`` that is not two-way."""
    two_way = {tuple(sorted(pair)) for pair in edges if (pair[1], pair[0]) in edges}
    problems = []
    for a, b in sorted(two_way - set(allowed)):
        problems.append(
            f"new two-way package dependency {a} <-> {b}: "
            f"{a} -> {b} from {', '.join(sorted(edges[(a, b)]))}; "
            f"{b} -> {a} from {', '.join(sorted(edges[(b, a)]))}"
        )
    for a, b in sorted(set(allowed) - two_way):
        problems.append(
            f"{a} <-> {b} is no longer a two-way package dependency: remove it from TWO_WAY_PACKAGE_PAIRS "
            "(the list may only shrink)"
        )
    return problems


def test_the_source_is_found_and_the_imports_are_resolved() -> None:
    imports = _all_imports()
    assert len(_sources()) > 100, "the package's modules were not found"
    # ``from package import module`` loads the package and the module (lines left out: they move with every edit).
    edges = {(imp.importer, imp.target, imp.module_level) for imp in imports}
    validators = "openartifact.graph.validators"
    assert {
        (validators, "openartifact.agents", True),
        (validators, "openartifact.agents.tool_config", True),
        (validators, "openartifact.agents.board_tool_names", True),
    } <= edges
    assert any(not imp.module_level for imp in imports), (
        "the function-local imports were not told apart"
    )


def test_relative_deferred_and_type_checking_imports_are_classified(tmp_path: Path) -> None:
    """The package itself uses no relative import, so the forms it does not use are checked on a written module."""
    source = tmp_path / "m.py"
    source.write_text(
        "from typing import TYPE_CHECKING\n"
        "from . import sibling\n"
        "from ..other import name\n"
        "from .sibling import thing\n"
        "import openartifact.api.x as x\n"
        "if TYPE_CHECKING:\n"
        "    from openartifact.web import y\n"
        "else:\n"
        "    import openartifact.z\n"
        "class C:\n"
        "    import openartifact.k\n"
        "def f() -> None:\n"
        "    from openartifact.api import x\n",
        encoding="utf-8",
    )
    modules = {
        "openartifact",
        "openartifact.api",
        "openartifact.api.x",
        "openartifact.web",
        "openartifact.web.y",
        "openartifact.z",
        "openartifact.k",
        "openartifact.pkg",
        "openartifact.pkg.sibling",
        "openartifact.other",
    }
    found = {
        (imp.target, imp.line, imp.module_level)
        for imp in _imports_in("openartifact.pkg.m", source, modules)
    }
    assert {
        ("openartifact.pkg", 2, True),
        ("openartifact.pkg.sibling", 2, True),
        ("openartifact.other", 3, True),
        ("openartifact.pkg.sibling", 4, True),
        ("openartifact.api.x", 5, True),
        ("openartifact.web.y", 7, False),
        ("openartifact.z", 9, True),
        ("openartifact.k", 11, True),
        ("openartifact.api.x", 13, False),
    } <= found


def test_module_level_imports_have_no_cycle() -> None:
    graph = _runtime_graph(_all_imports())
    loops = _cycles(graph)
    assert not loops, (
        "the module-level imports form a cycle, which can break the start of the application; move the shared name to the module "
        "both depend on, or defer one import into the function that needs it:"
        + "".join(_describe(loop, graph) for loop in loops)
    )


def test_nothing_outside_the_api_and_web_layers_imports_them() -> None:
    offending = [
        f"{imp.importer} (line {imp.line}, {'module level' if imp.module_level else 'deferred'}) imports {imp.target}"
        for imp in _all_imports()
        if _in_layer(imp.target, LEAF_LAYERS)
        and not _in_layer(imp.importer, LEAF_LAYERS)
        and imp.importer not in COMPOSITION_ROOT
    ]
    assert not offending, (
        "the API and the web layer depend on the domain, never the reverse; move what the domain needs out of them:\n    "
        + "\n    ".join(offending)
    )


def test_no_new_two_way_dependency_between_packages() -> None:
    sources = _sources()
    packages = _packages(sources)
    assert {"engine", "graph", "agents", "tasks"} <= packages, "the packages were not found"
    unsorted = [pair for pair in TWO_WAY_PACKAGE_PAIRS if pair != tuple(sorted(pair))]
    assert not unsorted, f"write the pairs of TWO_WAY_PACKAGE_PAIRS sorted: {unsorted}"
    problems = _ratchet_problems(
        _package_edges(_runtime_graph(_all_imports()), packages), TWO_WAY_PACKAGE_PAIRS
    )
    assert not problems, (
        "the module-level dependencies between packages may only lose two-way pairs, never gain one; cut one direction, "
        "or defer the import into the function that needs it:\n    " + "\n    ".join(problems)
    )


def test_the_ratchet_names_a_new_two_way_pair_with_the_modules_of_both_directions() -> None:
    graph = {
        "openartifact.a.one": {"openartifact.b.two": 1},
        "openartifact.b.two": {"openartifact.c.three": 1},
        "openartifact.b.four": {"openartifact.a": 1, "openartifact.a.five": 2},
        "openartifact.top": {"openartifact.a.one": 1},
        "openartifact.a.five": {"openartifact.top": 1},
    }
    edges = _package_edges(graph, {"a", "b", "c"})
    assert edges == {
        ("a", "b"): {"openartifact.a.one"},
        ("b", "c"): {"openartifact.b.two"},
        ("b", "a"): {"openartifact.b.four"},
    }
    assert _ratchet_problems(edges, {("a", "b"): "listed"}) == []
    assert _ratchet_problems(edges, {}) == [
        "new two-way package dependency a <-> b: a -> b from openartifact.a.one; b -> a from openartifact.b.four"
    ]


def test_the_ratchet_asks_to_remove_a_listed_pair_that_is_no_longer_two_way() -> None:
    edges = {("a", "b"): {"openartifact.a.one"}}
    assert _ratchet_problems(edges, {("a", "b"): "listed"}) == [
        "a <-> b is no longer a two-way package dependency: remove it from TWO_WAY_PACKAGE_PAIRS (the list may only shrink)"
    ]
    assert _ratchet_problems({}, {("c", "d"): "listed"}) == [
        "c <-> d is no longer a two-way package dependency: remove it from TWO_WAY_PACKAGE_PAIRS (the list may only shrink)"
    ]
