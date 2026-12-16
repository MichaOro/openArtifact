"""The HTTP routes are identical to what they were before they became a slot of the core (ADR-131, addendum 5): the whole route
table in its order (path, methods, name, endpoint, whether it is in the schema), the mounts, and the OpenAPI document (as a
hash, plus the list of its paths). Route matching depends on the order. ``tests/fixtures/routes_golden.json`` changes only with a
deliberate change of a route, in the same commit (``python -m tests.test_routes_golden`` writes it)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.routing import APIRoute
from starlette.routing import BaseRoute, Mount, Route

from openartifact.app import _create_app
from tests.golden_support import openapi_without_version
from tests.helpers import bare_settings

GOLDEN = Path(__file__).parent / "fixtures" / "routes_golden.json"


def _endpoint(route: BaseRoute) -> str:
    """The qualified name of what answers; an object that is no function (a mounted application) by its class."""
    target = getattr(route, "endpoint", None) or getattr(route, "app", None)
    if target is None:
        return ""
    if not hasattr(target, "__qualname__"):
        target = type(target)
    return f"{target.__module__}.{target.__qualname__}"


def _dependency_names(dependencies: list[Any]) -> list[str]:
    return [_name(d.dependency) for d in dependencies]


def _name(target: Any) -> str:
    if not hasattr(target, "__qualname__"):
        target = type(target)
    return f"{target.__module__}.{target.__qualname__}"


def _walk(branch: Any, out: list[dict[str, Any]]) -> None:
    """The routes one included router really answers, in the order they are tried (this FastAPI includes routers lazily)."""
    for item in branch.effective_candidates():
        if hasattr(item, "effective_candidates"):
            _walk(item, out)
            continue
        out.append(
            {
                "kind": "included",
                "path": item.path,
                "methods": sorted(item.methods),
                "name": item.name,
                "endpoint": _name(item.endpoint),
                "include_in_schema": item.include_in_schema,
                "tags": [str(t) for t in item.tags],
                "dependencies": _dependency_names(item.dependencies),
                "responses": sorted(str(code) for code in item.responses),
            }
        )
    for item in branch.effective_low_priority_routes():
        out.append({"kind": "low-priority", "path": item.path, "name": item.name})


def route_table(app: FastAPI) -> list[dict[str, Any]]:
    table: list[dict[str, Any]] = []
    for route in app.router.routes:
        if hasattr(route, "effective_candidates"):
            _walk(route, table)
            continue
        entry: dict[str, Any] = {
            "kind": type(route).__name__,
            "path": getattr(route, "path", ""),
            "name": getattr(route, "name", ""),
            "endpoint": _endpoint(route),
        }
        if isinstance(route, APIRoute | Route):
            entry["methods"] = sorted(route.methods or [])
        if isinstance(route, APIRoute):
            entry["include_in_schema"] = route.include_in_schema
        if isinstance(route, Mount):
            entry["mount_app"] = type(route.app).__name__
        table.append(entry)
    return table


def observed() -> dict[str, Any]:
    app = _create_app(bare_settings())
    schema = app.openapi()
    # the application's version is replaced by a placeholder, so a release changes no golden
    text = json.dumps(openapi_without_version(schema), sort_keys=True)
    return {
        "routes": route_table(app),
        "openapi_paths": sorted(schema["paths"]),
        "openapi_sha256": hashlib.sha256(text.encode()).hexdigest(),
    }


def test_the_route_table_the_mounts_and_the_openapi_document_are_as_they_were() -> None:
    expected = json.loads(GOLDEN.read_text(encoding="utf-8"))
    got = observed()
    changed = [key for key in expected if got.get(key) != expected[key]]
    assert got == expected, (
        f"The HTTP API is not what the golden holds (changed: {', '.join(changed)}). If a route, a request or a response model "
        "was changed ON PURPOSE, write the golden anew in the same commit: python3 -m tests.test_routes_golden. "
        "If not, this change of the API is unintended."
    )


if __name__ == "__main__":
    GOLDEN.write_text(json.dumps(observed(), indent=1, sort_keys=True) + "\n", encoding="utf-8")
