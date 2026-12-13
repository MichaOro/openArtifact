"""The slots of the graph editor (ADR-131, addendum 26): distribution 0 alone gives the same editor pages and no manifest; a distribution that needs it
adds a button to the toolbar and a window to the page, the layout hides what is hidable and cannot hide what is locked; the clusters of the "+" menu are
additive across the manifest directories of distributions."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections.abc import Callable, Generator
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.distribution import build_core
from openartifact.graph import kind_slots, manifest
from openartifact.ui.modules import UI_API_VERSION
from openartifact.ui.modules import manifest as page_manifest
from openartifact.ui.regions import editor as regions
from openartifact_core import (
    Distribution,
    DistributionContext,
    PageComponent,
    contribute_assets,
    page_modules,
)
from openartifact_core.regions import region_slots
from tests.golden_support import without_build

BLOCK = re.compile(r'<script type="application/json" id="page-modules">(.*?)</script>', re.S)
ROOT = Path(__file__).parent.parent
JS = ROOT / "openartifact" / "static" / "js" / "editor"
PAGES = ("/pipelines/x", "/actions/x")
CLIENT_SLOTS = (
    regions.TABS_SLOT,
    regions.INSPECTOR_PANELS_SLOT,
    regions.NODE_WINDOW_TABS_SLOT,
    regions.CANVAS_MENU_SLOT,
)
TEMPLATES = {
    "extra/tool.html": '        <button type="button" class="button button--ghost button--sm" data-extra-tool>Extra</button>',
    "extra/window.html": '<dialog id="extra-window" class="modal"></dialog>',
}


def extra(tmp_path: Path, *, modules: bool = True) -> Distribution:
    """A distribution that adds one toolbar button between the publication mark and the spacer, and one window."""
    for name, text in TEMPLATES.items():
        path = tmp_path / "templates" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def register(ctx: DistributionContext) -> None:
        contribute_assets(ctx, templates=tmp_path / "templates")
        ctx.contribute(
            regions.TOOLBAR_SLOT,
            "extra",
            PageComponent("extra/tool.html", module="/static/extra/tool.js" if modules else ""),
            order=350,
        )
        ctx.contribute(regions.WINDOWS_SLOT, "extra", PageComponent("extra/window.html"), order=900)
        if modules:  # a part that is only a module, in each of the four client slots
            for slot, order in (
                (regions.TABS_SLOT, 250),
                (regions.INSPECTOR_PANELS_SLOT, 250),
                (regions.NODE_WINDOW_TABS_SLOT, 150),
                (regions.CANVAS_MENU_SLOT, 650),
            ):
                part = PageComponent("", module="/static/extra/m.js")
                ctx.contribute(slot, "extra", part, order=order)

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


# ── distribution 0 alone ─────────────────────────────────────────────────────────────────────────────────────


def test_the_built_in_parts_are_the_ones_the_page_had_in_hundreds() -> None:
    assert keys(regions.TOOLBAR_SLOT) == [
        "all",
        "back",
        "publication",
        "spacer",
        "zoom-out",
        "zoom-label",
        "zoom-in",
        "zoom-fit",
    ]
    assert keys(regions.WINDOWS_SLOT) == [
        "settings",
        "new",
        "guard",
        "credential",
        "node-window",
        "guard-attach",
        "confirm",
        "history-rows",
        "guard-inputs",
    ]
    core = build_core()
    for slot in (regions.TOOLBAR_SLOT, regions.WINDOWS_SLOT):
        orders = [c.order for c in core.contributions(slot)]
        assert orders == sorted(orders) and all(order % 100 == 0 for order in orders), slot


def test_distribution_0_alone_has_no_manifest_on_the_editor_pages(client: TestClient) -> None:
    core = build_core()
    assert page_modules(core, regions.PAGE) == {}
    assert page_manifest(core, regions.PAGE) is None
    for path in PAGES:
        assert 'id="page-modules"' not in client.get(path).text


def test_the_regions_are_declared_for_the_editor_page() -> None:
    assert region_slots(build_core(), regions.PAGE) == [
        regions.TOOLBAR_SLOT,
        regions.WINDOWS_SLOT,
        *CLIENT_SLOTS,
    ]


def test_the_built_in_parts_of_the_client_slots_are_module_only_and_in_hundreds() -> None:
    assert keys(regions.TABS_SLOT) == ["settings", "dry-run", "mock", "observe"]
    assert keys(regions.INSPECTOR_PANELS_SLOT) == ["title", "settings", "guards"]
    assert keys(regions.NODE_WINDOW_TABS_SLOT) == ["main", "settings"]
    assert keys(regions.CANVAS_MENU_SLOT) == [
        "edit",
        "settings",
        "rename",
        "copy",
        "cut",
        "duplicate",
        "guard",
        "delete",
    ]
    core = build_core()
    for slot in CLIENT_SLOTS:
        for c in core.contributions(slot):
            assert c.value.template == "" and c.value.module == regions.BUILTIN_MODULE, (
                slot,
                c.key,
            )
            assert c.order % 100 == 0
    assert "page region of" in {s.name: s.description for s in core.slots()}[regions.TABS_SLOT]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed to read the JS side")
def test_the_built_in_keys_of_the_js_slots_are_those_of_the_servers_regions() -> None:
    """Parity: ``slots.js`` (what the editor runs by key) == the built-in contributions of the regions."""
    script = "import * as a from './slots.js'; console.log(JSON.stringify(a.BUILTINS));"
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=JS,
        capture_output=True,
        text=True,
        check=True,
    )
    server = (
        regions.TOOLBAR_SLOT,
        regions.TABS_SLOT,
        regions.INSPECTOR_PANELS_SLOT,
        regions.NODE_WINDOW_TABS_SLOT,
        regions.CANVAS_MENU_SLOT,
        regions.WINDOWS_SLOT,
    )
    assert json.loads(done.stdout) == {slot: keys(slot) for slot in server}


def test_the_js_facade_version_is_the_servers() -> None:
    assert re.search(
        rf"export const UI_API_VERSION = {UI_API_VERSION};",
        (ROOT / "openartifact" / "static" / "js" / "registry.js").read_text(),
    )


@pytest.mark.parametrize("path", PAGES)
def test_the_toolbar_and_the_windows_are_drawn_in_their_order(
    client: TestClient, path: str
) -> None:
    page = client.get(path).text
    bar = page[page.index('<div class="ge-bar') : page.index('<div class="ge-main"')]
    marks = [
        'href="/',
        "data-back",
        "data-publication",
        "ge-bar__spacer",
        "data-zoom-out",
        "data-zoom-label",
        "data-zoom-in",
        "data-zoom-fit",
    ]
    found = [bar.index(mark) for mark in marks]
    assert found == sorted(found)
    ids = ["node-modal", "new-modal", "guard-modal", "node-window", "confirm-modal"]
    where = [page.index(f'id="{i}"') for i in ids]
    assert where == sorted(where)


# ── a distribution that adds parts ───────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("path", PAGES)
def test_a_foreign_part_stands_in_its_place_on_the_editor_page(
    start: Callable[..., TestClient], tmp_path: Path, path: str
) -> None:
    page = start(extra(tmp_path)).get(path).text
    bar = page[page.index('<div class="ge-bar') : page.index('<div class="ge-main"')]
    found = [bar.index(m) for m in ("data-publication", "data-extra-tool", "ge-bar__spacer")]
    assert found == sorted(found)
    assert page.index('id="confirm-modal"') < page.index('id="extra-window"')
    assert page.index('id="extra-window"') > page.index(
        "<template"
    )  # the last window, after the row template


def test_the_manifest_lists_the_part_with_a_module_and_the_whole_order(
    start: Callable[..., TestClient], tmp_path: Path
) -> None:
    client = start(extra(tmp_path))
    found = BLOCK.search(client.get("/pipelines/x").text)
    assert found is not None
    slots = json.loads(without_build(found.group(1)))["slots"]
    assert set(slots) == {regions.TOOLBAR_SLOT, *CLIENT_SLOTS}
    assert slots[regions.TABS_SLOT]["order"] == ["settings", "dry-run", "extra", "mock", "observe"]
    assert slots[regions.INSPECTOR_PANELS_SLOT]["order"] == ["title", "settings", "extra", "guards"]
    assert slots[regions.NODE_WINDOW_TABS_SLOT]["order"] == ["main", "extra", "settings"]
    assert slots[regions.CANVAS_MENU_SLOT]["order"][5:8] == ["duplicate", "extra", "guard"]
    entry = slots[regions.TOOLBAR_SLOT]
    assert entry["entries"] == [
        {"key": "extra", "module": "/static/extra/tool.js", "config": {}, "order": 350}
    ]
    assert entry["order"][:5] == ["all", "back", "publication", "extra", "spacer"]
    assert (
        'id="page-modules"' not in client.get("/pipelines").text
    )  # the manifest is the page's own


def test_a_part_without_a_module_is_drawn_but_makes_no_manifest(
    start: Callable[..., TestClient], tmp_path: Path
) -> None:
    client = start(extra(tmp_path, modules=False))
    page = client.get("/actions/x").text
    assert "data-extra-tool" in page and 'id="page-modules"' not in page


# ── hide and locked ──────────────────────────────────────────────────────────────────────────────────────────


def test_the_layout_hides_the_zoom_fit_button_and_the_way_back(
    start: Callable[..., TestClient],
) -> None:
    layout = f"hide:\n  {regions.TOOLBAR_SLOT}: [zoom-fit, back]\n"
    page = start(layout=layout).get("/pipelines/x").text
    assert "data-zoom-fit" not in page and "data-back" not in page
    assert "data-zoom-in" in page and "data-publication" in page


def test_a_locked_toolbar_part_and_a_window_cannot_be_hidden(
    start: Callable[..., TestClient],
) -> None:
    layout = (
        f"hide:\n  {regions.TOOLBAR_SLOT}: [publication, spacer]\n"
        f"  {regions.WINDOWS_SLOT}: [confirm]\n"
    )
    client = start(layout=layout)
    page = client.get("/pipelines/x").text
    assert "data-publication" in page and "ge-bar__spacer" in page and 'id="confirm-modal"' in page
    refused = client.get("/api/startup-findings").text
    assert "publication" in refused and "confirm" in refused


# ── the clusters of the "+" menu ─────────────────────────────────────────────────────────────────────────────


def _note(kind: str, group: str) -> dict[str, object]:
    return {
        "schema": 1,
        "kind": kind,
        "label": kind,
        "behaviour": "flow",
        "scopes": ["action"],
        "menu": {"group": group, "order": 1},
        "ports": {
            "inputs": [{"name": "in", "label": "Input"}],
            "outputs": [{"name": "pass", "label": "On Pass"}],
        },
        "ui": {"icon": "pencil", "caption": {"template": "{text|default:empty}"}},
        "settings": [],
    }


def _directory(root: Path, groups: list[str], *notes: dict[str, object]) -> Path:
    root.mkdir(parents=True)
    for data in notes:
        (root / f"{data['kind']}.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    (root / "_menu.yaml").write_text(yaml.safe_dump({"groups": groups}), encoding="utf-8")
    return root


def _maker(name: str, path: Path) -> Distribution:
    def register(ctx: DistributionContext) -> None:
        ctx.contribute(kind_slots.MANIFESTS_SLOT, name, path, order=500)

    return Distribution(name, "0.1", register, needs=("openartifact",))


def test_the_clusters_of_the_menu_are_additive_across_the_manifest_directories(
    tmp_path: Path,
) -> None:
    shipped = manifest.menu_groups()
    one = _directory(tmp_path / "one", ["Core", "Alpha", "Beta"], _note("alpha_note", "Alpha"))
    two = _directory(
        tmp_path / "two",
        ["Beta", "Gamma"],
        _note("beta_note", "Beta"),
        _note("gamma_note", "Gamma"),
    )
    kinds = kind_slots.kinds_of(build_core([_maker("first", one), _maker("second", two)]))
    index = {k: n.menu["group_index"] for k, n in kinds.node_types.items() if n.menu}
    # the clusters of distribution 0 keep their places; a new one follows, in the order the distributions are loaded; a name two directories
    # list is one cluster
    assert index == {
        "alpha_note": len(shipped),
        "beta_note": len(shipped) + 1,
        "gamma_note": len(shipped) + 2,
    }
    assert manifest.menu_groups() == shipped  # nothing global was written


def test_a_cluster_a_manifest_names_without_listing_it_is_added_last(tmp_path: Path) -> None:
    shipped = manifest.menu_groups()
    one = _directory(tmp_path / "one", [], _note("loose_note", "Loose"))
    kinds = kind_slots.kinds_of(build_core([_maker("first", one)]))
    menu = kinds.node_types["loose_note"].menu
    assert menu is not None and menu["group_index"] == len(shipped)


def test_the_layout_hides_a_tab_and_a_menu_entry_and_the_manifest_says_so(
    start: Callable[..., TestClient],
) -> None:
    """Hide is a delta: the manifest is emitted for it alone, and the client does not run what it lists as hidden."""
    layout = f"hide:\n  {regions.TABS_SLOT}: [mock, observe]\n  {regions.CANVAS_MENU_SLOT}: [copy, cut, duplicate]\n"
    page = start(layout=layout).get("/pipelines/x").text
    found = BLOCK.search(page)
    assert found is not None
    slots = json.loads(found.group(1))["slots"]
    assert slots[regions.TABS_SLOT]["hidden"] == ["mock", "observe"]
    assert slots[regions.TABS_SLOT]["entries"] == []
    assert slots[regions.CANVAS_MENU_SLOT]["hidden"] == ["copy", "cut", "duplicate"]
    assert set(slots) == {regions.TABS_SLOT, regions.CANVAS_MENU_SLOT}


def test_a_locked_register_and_the_title_of_the_window_cannot_be_hidden(
    start: Callable[..., TestClient],
) -> None:
    layout = (
        f"hide:\n  {regions.INSPECTOR_PANELS_SLOT}: [title, settings]\n"
        f"  {regions.NODE_WINDOW_TABS_SLOT}: [main, settings]\n  {regions.CANVAS_MENU_SLOT}: [delete]\n"
    )
    client = start(layout=layout)
    assert 'id="page-modules"' not in client.get("/pipelines/x").text
    refused = client.get("/api/startup-findings").text
    for key in ("title", "main", "delete"):
        assert key in refused
