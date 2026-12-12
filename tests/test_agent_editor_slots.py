"""The tabs and the side blocks of the agent editor (ADR-131, addendum 25): distribution 0 alone gives the same page and no manifest; a
distribution that needs it adds a tab with its panel and a block in its place, with a module that runs in the page; the layout hides the
Quick test block and the editor goes on without it; the versions tab (the trail of what was published) cannot be hidden."""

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
from openartifact.ui.regions import agent_editor as regions
from openartifact_core import (
    Distribution,
    DistributionContext,
    PageComponent,
    contribute_assets,
    page_modules,
)
from openartifact_core.regions import region_slots
from tests.golden_support import without_build

ROOT = Path(__file__).parent.parent
JS = ROOT / "openartifact" / "static" / "js"
BLOCK = re.compile(r'<script type="application/json" id="page-modules">(.*?)</script>', re.S)
URL = "/agents/x"

TEMPLATES = {
    "extra/tab.html": (
        '<button type="button" class="task-tab" role="tab" id="ag-tab-extra" data-tab="extra" '
        'aria-controls="ag-panel-extra" aria-selected="false">Extra</button>'
    ),
    "extra/panel.html": (
        '<section class="ag-panel" role="tabpanel" id="ag-panel-extra" '
        'aria-labelledby="ag-tab-extra" hidden>extra</section>'
    ),
    "extra/block.html": '<section class="ag-card glass" data-extra-block>extra</section>',
}


def extra(tmp_path: Path) -> Distribution:
    for name, text in TEMPLATES.items():
        path = tmp_path / "templates" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def register(ctx: DistributionContext) -> None:
        contribute_assets(ctx, templates=tmp_path / "templates")
        ctx.contribute(
            regions.TABS_SLOT,
            "extra",
            PageComponent(
                "extra/tab.html",
                module="/static/extra/agent-tab.js",
                config={"panel": "extra/panel.html"},
            ),
            order=350,
        )
        ctx.contribute(
            regions.SECTIONS_SLOT,
            "extra",
            PageComponent("extra/block.html", module="/static/extra/agent-block.js"),
            order=250,
        )

    return Distribution("extra", "0.1", register, needs=("openartifact",))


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


def keys(slot: str) -> list[str]:
    return [c.key for c in build_core().contributions(slot)]


def test_the_built_in_parts_are_the_ones_the_page_had_in_hundreds() -> None:
    core = build_core()
    assert [(c.key, c.order, c.adapt) for c in core.contributions(regions.TABS_SLOT)] == [
        ("prompts", 100, "ordered"),
        ("inputs", 200, "ordered"),
        ("limits", 300, "ordered"),
        ("versions", 400, "locked"),
    ]
    assert [(c.key, c.order, c.adapt) for c in core.contributions(regions.SECTIONS_SLOT)] == [
        ("status", 100, "ordered"),
        ("options", 200, "ordered"),
        ("quick-test", 300, "hidable"),
    ]
    assert region_slots(core, regions.PAGE) == [regions.TABS_SLOT, regions.SECTIONS_SLOT]


def test_distribution_0_alone_has_no_manifest_on_the_page(client: TestClient) -> None:
    assert page_modules(build_core(), regions.PAGE) == {}
    assert 'id="page-modules"' not in client.get(URL).text


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed to read the JS side")
def test_the_built_in_keys_of_the_js_slots_are_those_of_the_servers_regions() -> None:
    script = (
        "import * as m from './agents/editor-slots.js';"
        "console.log(JSON.stringify({tabs: [m.TABS_SLOT, m.BUILTIN_TABS],"
        "sections: [m.SECTIONS_SLOT, m.BUILTIN_SECTIONS]}));"
    )
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=JS,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(done.stdout) == {
        "tabs": [regions.TABS_SLOT, keys(regions.TABS_SLOT)],
        "sections": [regions.SECTIONS_SLOT, keys(regions.SECTIONS_SLOT)],
    }


def test_a_foreign_tab_and_block_are_in_their_place_and_in_the_manifest(
    start: Callable[..., TestClient], tmp_path: Path
) -> None:
    page = start(extra(tmp_path)).get(URL).text
    tabs = [page.index(f'data-tab="{key}"') for key in ("limits", "extra", "versions")]
    assert tabs == sorted(tabs)
    panels = [page.index(f'id="ag-panel-{key}"') for key in ("limits", "extra", "versions")]
    assert panels == sorted(panels)
    side = [
        page.index(marker)
        for marker in ("ag-status", "data-options", "data-extra-block", "data-quick-test")
    ]
    assert side == sorted(side)  # status 100, options 200, extra 250, quick test 300
    manifest = json.loads(without_build(BLOCK.search(page).group(1)))  # type: ignore[union-attr]
    slots = manifest["slots"]
    assert [e["module"] for e in slots[regions.TABS_SLOT]["entries"]] == [
        "/static/extra/agent-tab.js"
    ]
    assert slots[regions.TABS_SLOT]["order"] == ["prompts", "inputs", "limits", "extra", "versions"]
    assert slots[regions.SECTIONS_SLOT]["order"] == ["status", "options", "extra", "quick-test"]


def test_the_layout_hides_the_quick_test_block_and_not_the_versions_tab(
    start: Callable[..., TestClient],
) -> None:
    client = start(
        layout=f"hide:\n  {regions.SECTIONS_SLOT}: [quick-test]\n  {regions.TABS_SLOT}: [versions]\n"
    )
    page = client.get(URL).text
    assert "data-quick-test" not in page and "data-preview-values" not in page
    assert "ag-status" in page and "data-options" in page  # the rest of the page is as it was
    assert 'id="ag-panel-versions"' in page and 'data-tab="versions"' in page  # locked: not hidable
    refused = [
        r for r in client.get("/api/startup-findings").json() if r["code"] == "layout_hide_refused"
    ]
    assert [r["subject"] for r in refused] == [f"{regions.TABS_SLOT} versions"]


def test_the_prompt_fields_of_the_editor_take_what_the_schema_takes(client: TestClient) -> None:
    """The user prompt and the system prompt of an agent hold as many characters as the schema allows: a field of the page that stops
    short cuts a pasted prompt without a word (the editor had 20,000 where the schema has 100,000). Since ADR-178 addendum 4 a prompt is a
    content text: no ``maxlength`` at all (it would cut a paste), the browser counts it against the content length the page carries."""
    from openartifact.agents.schemas import PROMPT_MAX_CHARS

    page = client.get(URL).text
    for field in ("ag-user", "ag-system"):
        tag = re.search(rf'<textarea[^>]*id="{field}"[^>]*>', page)
        assert tag is not None, field
        assert "data-content-text" in tag.group(0) and "maxlength" not in tag.group(0), tag.group(0)
    assert f'id="size-limits">{{"content_max_chars": {PROMPT_MAX_CHARS}}}</script>' in page
