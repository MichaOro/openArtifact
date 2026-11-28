"""No e2e module imports a fixture of ``tests/e2e/conftest.py`` by name.

A fixture imported into a test module is registered a second time for that module: for a session fixture like ``base_url`` that is a second
server on the SAME data directory. Where the module runs in a worker that has served the first one, the lock of ADR-094 (one process per data
directory) refuses the second and the tests of the module end in 'the application did not start' (found in the full browser run of 2026-11-29,
``test_tool_edges.py``, 8 errors at setup, only when another module ran before it on the same worker). The fixtures of ``conftest.py`` need no
import: pytest finds them."""

from __future__ import annotations

import ast
from pathlib import Path

E2E = Path(__file__).parent / "e2e"


def _fixtures(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and any(
            "fixture" in ast.unparse(deco) for deco in node.decorator_list
        ):
            names.add(node.name)
    return names


def test_no_e2e_module_imports_a_fixture_of_the_conftest() -> None:
    fixtures = _fixtures(ast.parse((E2E / "conftest.py").read_text(encoding="utf-8")))
    assert fixtures, "the conftest declares fixtures (else this test looks at nothing)"
    found = []
    for path in sorted(E2E.glob("test_*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module == "tests.e2e.conftest":
                found += [f"{path.name}: {a.name}" for a in node.names if a.name in fixtures]
    assert not found, "a fixture imported from the conftest is registered twice: " + "; ".join(
        found
    )
