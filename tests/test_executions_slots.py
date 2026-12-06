"""The slots of the executions page and of the flow of one execution (ADR-131, addendum 21): distribution 0 alone gives the same
pages and no manifest; a distribution that needs it adds a column, a filter, a row action, a summary tile and a register of the flow
panel, and each shows up in its place and in the manifest of the page; the built-in keys of the client slots are the server's."""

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
from openartifact.ui.modules import UI_API_VERSION, manifest
from openartifact.ui.regions import executions as regions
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
FLOW_URL = "/artifacts/x/executions/x"
SLOTS = (
    regions.SUMMARY_SLOT,
    regions.FILTERS_SLOT,
    regions.COLUMNS_SLOT,
    regions.ROW_ACTIONS_SLOT,
)

TEMPLATES = {
    "extra/tile.html": (
        '        <button type="button" class="ex-count glass" data-summary="extra">'
        "<span data-summary-value>-</span></button>"
    ),
    "extra/filter.html": (
        '<fieldset class="ex-group" data-extra-filter><input type="checkbox" name="region" value="n">'
        "</fieldset>"
    ),
    "extra/column.html": '                    <th scope="col">Extra</th>',
    "extra/cell.html": '        <td class="ex-row__extra" data-column="extra"></td>',
    "extra/action.html": '<button type="button" data-row-action="extra"></button>',
    "extra/tab.html": (
        '<button type="button" role="tab" id="ef-tab-extra" data-tab="extra" '
        'aria-controls="ef-tabpanel-extra" aria-selected="false">Extra</button>'
    ),
    "extra/panel.html": (
        '<div role="tabpanel" id="ef-tabpanel-extra" class="ef-tabpanel" hidden>extra</div>'
    ),
}


def extra(tmp_path: Path, *, modules: bool = True) -> Distribution:
    """A distribution that adds one part to every slot of the two pages; its templates are written here."""
    for name, text in TEMPLATES.items():
        path = tmp_path / "templates" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def module(name: str) -> str:
        return f"/static/extra/{name}.js" if modules else ""

    def register(ctx: DistributionContext) -> None:
        contribute_assets(ctx, templates=tmp_path / "templates")
        ctx.contribute(
            regions.SUMMARY_SLOT,
            "extra",
            PageComponent("extra/tile.html", module=module("tile")),
            order=250,
        )
        ctx.contribute(
            regions.FILTERS_SLOT,
            "extra",
            PageComponent("extra/filter.html", module=module("filter"), config={"place": "panel"}),
            order=450,
        )
        ctx.contribute(
            regions.COLUMNS_SLOT,
            "extra",
            PageComponent(
                "extra/column.html", module=module("column"), config={"cell": "extra/cell.html"}
            ),
            order=550,
        )
        ctx.contribute(
            regions.ROW_ACTIONS_SLOT,
            "extra",
            PageComponent("extra/action.html", module=module("action")),
            order=150,
        )
        ctx.contribute(
            regions.PANELS_SLOT,
            "extra",
            PageComponent(
                "extra/tab.html", module=module("panel"), config={"panel": "extra/panel.html"}
            ),
            order=250,
        )

    return Distribution("extra", "0.1", register, needs=("openartifact",))


@pytest.fixture
def start(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> Generator[Callable[..., TestClient], None, None]:
    def make(*found: Distribution) -> TestClient:
        monkeypatch.setattr("openartifact.distribution.discover", lambda group: list(found))
        monkeypatch.chdir(migrated_settings.data_dir)
        client = TestClient(_create_app(migrated_settings))
        client.__enter__()
        started.append(client)
        return client

    started: list[TestClient] = []
    yield make
    for client in reversed(started):
        client.__exit__(None, None, None)


def keys(core_slot: str) -> list[str]:
    return [c.key for c in build_core().contributions(core_slot)]


def positions(text: str, *needles: str) -> list[int]:
    """Where each needle first occurs; a missing one fails the test by name."""
    found = []
    for needle in needles:
        assert needle in text, needle
        found.append(text.index(needle))
    return found


# ── distribution 0 alone ─────────────────────────────────────────────────────────────────────────────────────


def test_the_built_in_parts_are_the_ones_the_page_had_in_hundreds() -> None:
    core = build_core()
    assert keys(regions.SUMMARY_SLOT) == ["running", "failed_24h", "done_24h", "total"]
    assert keys(regions.FILTERS_SLOT) == [
        "search",
        "pipeline",
        "status",
        "started_by",
        "kind",
        "ended",
        "started",
    ]
    assert len(keys(regions.COLUMNS_SLOT)) == 11
    assert keys(regions.ROW_ACTIONS_SLOT) == ["stop", "delete"]
    assert keys(regions.PANELS_SLOT) == ["overview", "trace", "context"]
    for slot in (*SLOTS, regions.PANELS_SLOT):
        orders = [c.order for c in core.contributions(slot)]
        assert orders == sorted(orders)
        assert all(order % 100 == 0 for order in orders), slot


def test_distribution_0_alone_has_no_manifest_on_either_page(client: TestClient) -> None:
    core = build_core()
    assert page_modules(core, regions.PAGE) == {}
    assert manifest(core, regions.FLOW_PAGE) is None
    for path in ("/executions", FLOW_URL):
        assert 'id="page-modules"' not in client.get(path).text


def test_the_regions_are_declared_for_their_pages() -> None:
    core = build_core()
    assert region_slots(core, regions.PAGE) == [
        regions.SUMMARY_SLOT,
        regions.FILTERS_SLOT,
        regions.COLUMNS_SLOT,
        regions.ROW_ACTIONS_SLOT,
    ]
    assert region_slots(core, regions.FLOW_PAGE) == [regions.PANELS_SLOT]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed to read the JS side")
def test_the_built_in_keys_of_the_js_slots_are_those_of_the_servers_regions() -> None:
    """Parity: ``slots.js`` / ``flow-slots.js`` (the factories refuse any other set) == the built-in contributions of the regions."""
    script = (
        "import * as a from './executions/slots.js';"
        "import * as b from './execution/flow-slots.js';"
        "console.log(JSON.stringify({"
        "summary: [a.SUMMARY_SLOT, a.BUILTIN_SUMMARY], filters: [a.FILTERS_SLOT, a.BUILTIN_FILTERS],"
        "columns: [a.COLUMNS_SLOT, a.BUILTIN_COLUMNS], actions: [a.ROW_ACTIONS_SLOT, a.BUILTIN_ROW_ACTIONS],"
        "panels: [b.PANELS_SLOT, b.BUILTIN_PANELS] }));"
    )
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=JS,
        capture_output=True,
        text=True,
        check=True,
    )
    js = json.loads(done.stdout)
    server = {
        "summary": regions.SUMMARY_SLOT,
        "filters": regions.FILTERS_SLOT,
        "columns": regions.COLUMNS_SLOT,
        "actions": regions.ROW_ACTIONS_SLOT,
        "panels": regions.PANELS_SLOT,
    }
    assert js == {name: [slot, keys(slot)] for name, slot in server.items()}


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed to read the JS side")
def test_the_js_facade_version_is_the_servers() -> None:
    assert re.search(
        rf"export const UI_API_VERSION = {UI_API_VERSION};", (JS / "registry.js").read_text()
    )


# ── a distribution that adds parts ───────────────────────────────────────────────────────────────────────────


def test_a_foreign_part_appears_in_its_place_on_the_executions_page(
    start: Callable[..., TestClient], tmp_path: Path
) -> None:
    page = start(extra(tmp_path)).get("/executions").text
    tiles = positions(
        page,
        'data-summary="failed_24h"',
        'data-summary="extra"',
        'data-summary="done_24h"',
    )
    assert tiles == sorted(tiles)
    filters = positions(
        page, 'name="status"', 'name="started_by"', "data-extra-filter", 'name="dry_run"'
    )
    assert filters == sorted(filters)  # 300, 400, 450, 500
    head = page[page.index("<thead") : page.index("</thead>")]
    assert head.count('<th scope="col"') == 12
    assert head.index(">Extra</th>") > head.index("ex-select") and head.index(
        "Extra"
    ) < head.rindex("<th")
    row = page[page.index('<template id="ex-row-template">') :]
    cells = re.findall(r'<td class="(ex-row__\w+)"', row)
    assert cells.index("ex-row__extra") == cells.index("ex-row__pipeline") + 1
    assert 'data-column="extra"' in row
    actions = positions(row, "history-row__stop", 'data-row-action="extra"', "history-row__delete")
    assert actions == sorted(actions)


def test_a_foreign_part_appears_in_its_place_on_the_flow_page(
    start: Callable[..., TestClient], tmp_path: Path
) -> None:
    page = start(extra(tmp_path)).get(FLOW_URL).text
    tabs = positions(
        page, 'data-tab="overview"', 'data-tab="trace"', 'data-tab="extra"', 'data-tab="context"'
    )
    assert tabs == sorted(tabs)
    panels = positions(
        page, 'id="ef-tabpanel-overview"', 'id="ef-tabpanel-trace"', 'id="ef-tabpanel-extra"'
    )
    assert panels == sorted(panels)


def test_the_manifest_of_each_page_lists_the_parts_with_modules_and_the_whole_order(
    start: Callable[..., TestClient], tmp_path: Path
) -> None:
    client = start(extra(tmp_path))
    found = BLOCK.search(client.get("/executions").text)
    assert found is not None
    slots = json.loads(without_build(found.group(1)))["slots"]
    assert set(slots) == set(SLOTS)
    assert slots[regions.COLUMNS_SLOT]["entries"] == [
        {
            "key": "extra",
            "module": "/static/extra/column.js",
            "config": {"cell": "extra/cell.html"},
            "order": 550,
        }
    ]
    assert slots[regions.COLUMNS_SLOT]["order"][5:7] == ["extra", "time"]
    assert slots[regions.ROW_ACTIONS_SLOT]["order"] == ["stop", "extra", "delete"]
    assert slots[regions.SUMMARY_SLOT]["order"] == [
        "running",
        "failed_24h",
        "extra",
        "done_24h",
        "total",
    ]
    assert slots[regions.FILTERS_SLOT]["order"].index("extra") == 4
    flow = BLOCK.search(client.get(FLOW_URL).text)
    assert flow is not None
    assert json.loads(flow.group(1))["slots"][regions.PANELS_SLOT]["order"] == [
        "overview",
        "trace",
        "extra",
        "context",
    ]
    # the manifest of a page is for that page only
    assert 'id="page-modules"' not in client.get("/pipelines").text


def test_parts_without_a_module_are_drawn_but_make_no_manifest(
    start: Callable[..., TestClient], tmp_path: Path
) -> None:
    client = start(extra(tmp_path, modules=False))
    page = client.get("/executions").text
    assert 'data-summary="extra"' in page and 'id="page-modules"' not in page
    assert 'id="page-modules"' not in client.get(FLOW_URL).text


def test_the_registry_listing_shows_the_regions_with_their_contracts() -> None:
    described = {s.name: s.description for s in build_core().slots()}
    for slot in (*SLOTS, regions.PANELS_SLOT):
        assert "page region of" in described[slot] and "contract:" in described[slot]
