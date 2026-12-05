"""The rendered shell of every page route (sidebar, rail, panels of the shell, stylesheet links) is byte-identical to what it was
before the navigation moved into the core (ADR-131). The golden file is ``tests/fixtures/shell_golden.json``; a deliberate change
of the shell is a change of that file in the same commit."""

from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from openartifact.web import routes
from tests.golden_support import page_without_version

GOLDEN = Path(__file__).parent / "fixtures" / "shell_golden.json"
ASIDE = re.compile(r"<aside\b.*?</aside>", re.DOTALL)
STYLES = re.compile(r"<link rel=\"stylesheet\"[^>]*>")


def page_paths() -> list[str]:
    """Every GET page route of the web router, with its parameters filled by ``x``."""
    paths = [
        re.sub(r"\{[a-z_]+\}", "x", route.path)
        for route in routes.router.routes
        if isinstance(route, APIRoute)
        and "GET" in (route.methods or set())
        and not route.include_in_schema
        and route.path not in ("/login/sso", "/login/sso/callback", "/settings/run-limits")
    ]
    return sorted(set(paths))


def shell_of(client: TestClient, path: str) -> dict[str, object]:
    """The status of the page and, when it is drawn, the pieces of the shell that the navigation and the registry make."""
    response = client.get(path, follow_redirects=False)
    entry: dict[str, object] = {"status": response.status_code}
    if response.status_code == 200 and "text/html" in response.headers.get("content-type", ""):
        html = page_without_version(response.text)  # a release changes no golden
        entry["styles"] = STYLES.findall(html)
        entry["asides"] = ASIDE.findall(html)
    return entry


def capture(client: TestClient) -> dict[str, dict[str, object]]:
    return {path: shell_of(client, path) for path in page_paths()}


def test_the_shell_of_every_page_is_the_golden_one(client: TestClient) -> None:
    golden = json.loads(GOLDEN.read_text())
    got = capture(client)
    assert sorted(got) == sorted(golden), "the pages of the application differ from the golden file"
    for path in sorted(got):
        assert got[path] == golden[path], f"the shell of {path} changed"
    drawn = [p for p, e in got.items() if "asides" in e]
    assert len(drawn) >= 8, "too few pages drawn: the golden file would prove little"
    panels = ["".join(map(str, got[p]["asides"])) for p in drawn]  # type: ignore[call-overload]
    assert any("assistant-panel" in panel for panel in panels), (
        "no page carries the assistant panel"
    )
