"""A release changes no golden: the captures of the golden tests are the same whatever version the application reports. Versions of
different length are used, so a length that follows from the version (a content length) is covered too."""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact import version
from openartifact.app import _create_app
from tests import test_host_stack_golden, test_routes_golden, test_shell_golden
from tests.golden_support import PLACEHOLDER, page_without_version, patch_version
from tests.helpers import bare_settings

VERSIONS = ("0.1.0", "9.9.9", "10.20.300")


def test_the_route_capture_is_the_same_under_any_version(monkeypatch: pytest.MonkeyPatch) -> None:
    captures = []
    for value in VERSIONS:
        patch_version(monkeypatch, value)
        assert _create_app(bare_settings()).version == value
        captures.append(test_routes_golden.observed())
    assert captures[0] == captures[1] == captures[2]


def _pages(client: TestClient) -> dict[str, Any]:
    page = client.get("/settings/personal")
    assert page.status_code == 200
    return {
        "shell": test_shell_golden.shell_of(client, "/"),
        "page": hashlib.sha256(page_without_version(page.text).encode()).hexdigest(),
        "health": test_host_stack_golden.health_answer(client.get("/health")),
    }


def test_the_page_and_health_captures_are_the_same_under_any_version(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    captures = []
    for value in VERSIONS:
        patch_version(monkeypatch, value)
        assert client.get("/health").json()["version"] == value
        captures.append(_pages(client))
    assert captures[0] == captures[1] == captures[2]
    # the placeholder is really there: the version was replaced, not left out
    assert any(f"v{PLACEHOLDER}<" in aside for aside in captures[0]["shell"]["asides"])
    assert captures[0]["health"]["body"]["version"] == PLACEHOLDER


def test_a_module_first_imported_while_the_version_is_patched_does_not_keep_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A module of the application imported while the patch is active binds the patched version at import (the application imports
    some modules only when it is built). The later patches reach it, and once the patch is undone it holds the real version again, so
    a test that runs afterwards in the same process sees the real version."""
    real = version.__version__
    source = tmp_path / "late.py"
    source.write_text("from openartifact.version import __version__\n", encoding="utf-8")
    name = "openartifact._imported_while_patched"
    spec = importlib.util.spec_from_file_location(name, source)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    with pytest.MonkeyPatch.context() as patched:
        for value in VERSIONS:
            patch_version(patched, value)
            if value == VERSIONS[0]:
                monkeypatch.setitem(sys.modules, name, module)  # taken out again after the test
                spec.loader.exec_module(module)
            assert module.__version__ == value
    assert module.__version__ == real
    assert version.__version__ == real
