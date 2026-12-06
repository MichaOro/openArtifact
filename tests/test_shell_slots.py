"""The tools of the header and the modules of every page (ADR-131, addendum 24): distribution 0 alone changes no page, a distribution adds a
tool to the header and a module to every page, the layout hides what is hidable and cannot hide what is locked, and the two sides of the client
slots (server region, ``static/js/shell-parts.js``) agree."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections.abc import Callable, Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.distribution import build_core
from openartifact.ui.modules import manifest
from openartifact.ui.regions.shell import HEADER_TOOLS_SLOT, MODULES_SLOT, PAGE
from openartifact_core import (
    Distribution,
    DistributionContext,
    PageComponent,
    contribute_assets,
    page_modules,
)
from tests.golden_support import without_build

JS = Path(__file__).parent.parent / "openartifact" / "static" / "js"
BLOCK = re.compile(r'<script type="application/json" id="page-modules">(.*?)</script>', re.S)
TOOLS = re.compile(r'<div class="app-header__tools">(.*?)\n    </div>\n</header>', re.S)


def extra(templates: Path | None = None) -> Distribution:
    """A distribution with one header tool (a button, drawn by the server) and one module that runs on every page."""

    def register(ctx: DistributionContext) -> None:
        if templates is not None:
            contribute_assets(ctx, templates=templates)
            ctx.contribute(
                HEADER_TOOLS_SLOT,
                "extra",
                PageComponent("regions/extra_tool.html", module="/static/extra/tool.js"),
                order=150,
            )
        ctx.contribute(
            MODULES_SLOT,
            "extra",
            PageComponent("", module="/static/extra/everywhere.js", config={"n": 1}),
            order=400,
        )

    return Distribution("extra", "0.1", register, needs=("openartifact",))


@pytest.fixture
def templates(tmp_path: Path) -> Path:
    (tmp_path / "regions").mkdir()
    (tmp_path / "regions" / "extra_tool.html").write_text(
        '        <button type="button" class="icon-button" data-extra-tool>X</button>\n'
    )
    return tmp_path


@pytest.fixture
def start(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Generator[Callable[..., TestClient], None, None]:
    def make(*found: Distribution, layout: str = "") -> TestClient:
        monkeypatch.setattr("openartifact.distribution.discover", lambda group: list(found))
        monkeypatch.chdir(migrated_settings.data_dir)
        settings = migrated_settings
        if layout:
            path = tmp_path / "layout.yaml"
            path.write_text(layout)
            settings = migrated_settings.model_copy(update={"layout": str(path)})
        client = TestClient(_create_app(settings))
        client.__enter__()
        started.append(client)
        return client

    started: list[TestClient] = []
    yield make
    for client in reversed(started):
        client.__exit__(None, None, None)


def keys(core_client: TestClient, slot: str) -> list[str]:
    return [c.key for c in core_client.app.state.core.contributions(slot)]  # type: ignore[attr-defined]


# ── distribution 0 alone ─────────────────────────────────────────────────────────────────────────────────────


def test_distribution_0_alone_has_the_built_in_parts_and_no_manifest(
    start: Callable[..., TestClient],
) -> None:
    core = build_core()
    assert [c.key for c in core.contributions(HEADER_TOOLS_SLOT)] == [
        "language",
        "theme",
        "signout",
    ]
    assert [c.key for c in core.contributions(MODULES_SLOT)] == [
        "stop-banner",
        "system-overlay",
        "notifications",
        "assistant",
    ]
    assert page_modules(core, PAGE) == {}
    assert manifest(core, PAGE) is None
    page = start().get("/").text
    assert 'id="page-modules"' not in page
    assert "data-language-toggle" in page and "data-theme-toggle" in page


# ── a distribution adds to the header and to every page ─────────────────────────────────────────────────────


def test_a_distribution_adds_a_tool_between_the_built_in_ones_and_a_module_to_every_page(
    start: Callable[..., TestClient], templates: Path
) -> None:
    client = start(extra(templates))
    page = client.get("/").text
    tools = TOOLS.search(page)
    assert tools is not None
    order = [
        tools.group(1).index(m)
        for m in ("data-language-toggle", "data-extra-tool", "data-theme-toggle")
    ]
    assert order == sorted(order)
    for path in ("/", "/pipelines", "/executions", "/settings/personal"):
        found = BLOCK.search(client.get(path).text)
        assert found is not None, path
        slots = json.loads(without_build(found.group(1)))["slots"]
        assert [e["module"] for e in slots[MODULES_SLOT]["entries"]] == [
            "/static/extra/everywhere.js"
        ]
        assert slots[MODULES_SLOT]["entries"][0]["config"] == {"n": 1}
        assert slots[MODULES_SLOT]["order"] == [
            "stop-banner",
            "system-overlay",
            "notifications",
            "assistant",
            "extra",
        ]
        assert [e["module"] for e in slots[HEADER_TOOLS_SLOT]["entries"]] == [
            "/static/extra/tool.js"
        ]


def test_a_module_only_part_draws_nothing_and_a_tool_without_a_template_is_no_button(
    start: Callable[..., TestClient],
) -> None:
    client = start(extra())
    tools = TOOLS.search(client.get("/").text)
    assert tools is not None
    assert tools.group(1).count("<button") == 2  # language, theme (no auth: no sign-out)
    assert BLOCK.search(client.get("/").text) is not None


# ── the layout hides what is hidable ─────────────────────────────────────────────────────────────────────────


def test_the_layout_hides_a_tool_and_the_assistant_and_the_manifest_says_so(
    start: Callable[..., TestClient],
) -> None:
    client = start(
        layout=f"hide:\n  {HEADER_TOOLS_SLOT}: [theme]\n  {MODULES_SLOT}: [assistant]\n"
        "  shell.region.panels: [assistant]\n"
    )
    page = client.get("/").text
    assert "data-theme-toggle" not in page and "data-language-toggle" in page
    assert "data-assistant-panel" not in page
    found = BLOCK.search(page)
    assert found is not None
    slots = json.loads(found.group(1))["slots"]
    assert slots[MODULES_SLOT]["hidden"] == ["assistant"]
    assert slots[MODULES_SLOT]["order"] == ["stop-banner", "system-overlay", "notifications"]
    assert slots[HEADER_TOOLS_SLOT]["hidden"] == ["theme"]
    assert slots[MODULES_SLOT]["entries"] == []


def test_the_sign_out_the_stop_banner_and_the_system_overlay_cannot_be_hidden(
    start: Callable[..., TestClient],
) -> None:
    client = start(
        layout=f"hide:\n  {HEADER_TOOLS_SLOT}: [signout]\n  {MODULES_SLOT}: [stop-banner, system-overlay]\n"
    )
    assert keys(client, HEADER_TOOLS_SLOT) == ["language", "theme", "signout"]
    assert keys(client, MODULES_SLOT) == [
        "stop-banner",
        "system-overlay",
        "notifications",
        "assistant",
    ]
    assert 'id="page-modules"' not in client.get("/").text
    refused = [(r.slot, r.key) for r in client.app.state.core.hide_refused]  # type: ignore[attr-defined]
    assert (HEADER_TOOLS_SLOT, "signout") in refused
    assert (MODULES_SLOT, "stop-banner") in refused


# ── the two sides agree ──────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed to read the JS side")
def test_the_built_in_parts_of_the_js_slots_are_those_of_the_servers_regions() -> None:
    script = (
        "import * as p from './shell-parts.js';"
        "console.log(JSON.stringify({ tools: [p.HEADER_TOOLS_SLOT, p.BUILTIN_HEADER_TOOLS],"
        " modules: [p.MODULES_SLOT, p.BUILTIN_MODULES] }));"
    )
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=JS,
        capture_output=True,
        text=True,
        check=True,
    )
    js = json.loads(done.stdout)
    core = build_core()
    for name, slot in (("tools", HEADER_TOOLS_SLOT), ("modules", MODULES_SLOT)):
        assert js[name] == [slot, [c.key for c in core.contributions(slot)]]


def test_main_js_runs_the_shell_modules_through_the_slot_and_imports_none_of_them_statically() -> (
    None
):
    source = (JS / "main.js").read_text()
    assert not re.search(r'^import "\./(assistant|components)/', source, re.M)
    assert "runSlot(MODULES_SLOT" in source and "runSlot(HEADER_TOOLS_SLOT" in source
