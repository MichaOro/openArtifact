"""The global stylesheets, module scripts and windows of the page shell come from slots of the core (ADR-131, addendum 9): a
distribution adds one of each, and the rendered page carries them in order without an inline script."""

from __future__ import annotations

import re
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openartifact.distribution import build_core
from openartifact.web import routes
from openartifact.web.assets import install_assets
from openartifact_core import (
    Distribution,
    DistributionContext,
    Registry,
    contribute_assets,
)
from openartifact_core.shell import (
    SCRIPTS_SLOT,
    STAGES,
    STYLES_SLOT,
    ShellAsset,
    ShellComponent,
    region_slot,
)
from tests.golden_support import without_build
from tests.test_window_rule import unknown_windows

LINK = re.compile(r'<link rel="stylesheet" href="([^"]+)">')
SCRIPT = re.compile(r"<script\b([^>]*)>", re.IGNORECASE)


def notes(root: Path, *, window: str = "extra-modal") -> Distribution:
    """A distribution ``notes`` with one stylesheet, one module script and one global window."""
    (root / "templates").mkdir()
    (root / "templates" / "notes_window.html").write_text(
        '{% from "components/modal.html" import modal %}'
        f'{{% call modal("{window}", "Notes") %}}<p>notes</p>{{% endcall %}}\n'
    )

    def register(ctx: DistributionContext) -> None:
        contribute_assets(ctx, templates=root / "templates", order=1000)
        ctx.contribute(STYLES_SLOT, "notes", ShellAsset("/static/notes/notes.css"), order=1000)
        ctx.contribute(SCRIPTS_SLOT, "notes", ShellAsset("/static/notes/notes.js"), order=1000)
        ctx.contribute(
            region_slot("windows"), "notes", ShellComponent("notes_window.html"), order=1000
        )

    return Distribution(name="notes", version="1", register=register)


@pytest.fixture
def with_notes(client: TestClient, tmp_path: Path) -> Generator[Registry, None, None]:
    """The running application with the distribution ``notes`` loaded next to distribution 0."""
    original = client.app.state.core  # type: ignore[attr-defined]
    core = build_core([notes(tmp_path)])
    client.app.state.core = core  # type: ignore[attr-defined]
    install_assets(core, routes.templates)
    try:
        yield core
    finally:
        client.app.state.core = original  # type: ignore[attr-defined]
        install_assets(original, routes.templates)


def test_distribution_0_fills_the_slots_in_the_order_the_page_had() -> None:
    core = build_core()
    styles = [(c.key, c.value.stage) for c in core.contributions(STYLES_SLOT)]
    assert styles == [
        ("tokens", "bare"),
        ("base", "bare"),
        ("components", "bare"),
        ("forms", "bare"),
        ("layout", "bare"),
        ("modal", "shell"),
        ("management", "late"),
    ]
    assert [c.value.url for c in core.contributions(SCRIPTS_SLOT)] == ["/static/js/main.js"]
    assert [c.key for c in core.contributions(region_slot("windows"))] == [
        "reader",
        "help",
        "system",
    ]
    # the header of every page is one component of the region "header" (ADR-131, addendum 9)
    assert [(c.key, c.value.template) for c in core.contributions(region_slot("header"))] == [
        ("page-header", "components/header.html")
    ]


def test_a_shell_asset_must_lie_under_static_and_have_a_known_stage() -> None:
    for url in ("https://cdn.example/x.js", "/other/x.js", "/static/../x.js", "static/x.js"):
        with pytest.raises(ValueError, match="lies under /static/"):
            ShellAsset(url)
    with pytest.raises(ValueError, match="stage of a shell asset"):
        ShellAsset("/static/x.css", "middle")
    assert STAGES == ("bare", "shell", "late")


def test_a_distribution_adds_a_stylesheet_a_script_and_a_window(
    client: TestClient, with_notes: Registry
) -> None:
    html = without_build(client.get("/").text)
    links = LINK.findall(html)
    # distribution 0's stylesheets keep their place; the one of notes comes after them, in the stage "shell"
    assert links.index("/static/css/modal.css") < links.index("/static/notes/notes.css")
    assert links.index("/static/notes/notes.css") < links.index("/static/css/management.css")
    # the module scripts: main.js first, then notes, then the page's own (a block of the page)
    sources = re.findall(r'<script type="module" src="([^"]+)"', html)
    assert sources[:2] == ["/static/js/main.js", "/static/notes/notes.js"]
    assert sources[2:] == ["/static/js/tasks/main.js"]
    # the window comes after the windows of distribution 0 and before the scripts
    assert (
        html.index('id="system-modal"')
        < html.index('id="extra-modal"')
        < html.index('<script type="module" src="/static/js/main.js"')  # not the hint in the head
    )
    # strict policy: no inline script (only the data block of the dictionary), every script from the own origin
    for attributes in SCRIPT.findall(html):
        assert "src=" in attributes or 'type="application/json"' in attributes, attributes
    for source in re.findall(r'<script[^>]* src="([^"]+)"', html):
        assert source.startswith("/static/"), source
    policy = client.get("/").headers["content-security-policy"]
    assert (
        "script-src 'self'" in policy
        and "unsafe-inline" not in policy.split("script-src")[1].split(";")[0]
    )


def test_a_window_of_a_distribution_is_checked_by_the_window_rule(tmp_path: Path) -> None:
    """The rule of ADR-065 covers every window the shell includes: one of a distribution is a manifest window or a named exception."""
    (tmp_path / "known").mkdir()
    (tmp_path / "unknown").mkdir()
    assert unknown_windows(build_core([notes(tmp_path / "known", window="confirm-modal")])) == {}
    assert unknown_windows(build_core([notes(tmp_path / "unknown")])) == {
        "extra-modal": ["notes_window.html"]
    }
