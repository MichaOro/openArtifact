"""The tabs, columns and row buttons of the four list pages (ADR-131, addendum 25): one slot each for pipelines, actions, guards and agents;
distribution 0 alone gives the same pages and no manifest; a distribution that needs it adds parts that the manifest of every list page
carries (the page narrows them to its list by ``config["lists"]``); the Changes and Versions tabs cannot be hidden."""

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
from openartifact.ui.regions import lists
from openartifact_core import Distribution, DistributionContext, PageComponent, page_modules
from openartifact_core.regions import region_slots
from tests.golden_support import without_build

ROOT = Path(__file__).parent.parent
JS = ROOT / "openartifact" / "static" / "js"
BLOCK = re.compile(r'<script type="application/json" id="page-modules">(.*?)</script>', re.S)
PAGES = ("/pipelines", "/actions", "/guards", "/agents")
SLOTS = (lists.TABS_SLOT, lists.COLUMNS_SLOT, lists.ROW_ACTIONS_SLOT)


def extra() -> Distribution:
    def register(ctx: DistributionContext) -> None:
        ctx.contribute(
            lists.TABS_SLOT,
            "extra",
            PageComponent("", module="/static/extra/tab.js", config={"lists": ["agents"]}),
            order=250,
        )
        ctx.contribute(
            lists.COLUMNS_SLOT,
            "extra",
            PageComponent("", module="/static/extra/column.js"),
            order=150,
        )

    return Distribution("extra", "0.1", register, needs=("openartifact",))


@pytest.fixture
def start(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Generator[Callable[..., TestClient], None, None]:
    def make(*found: Distribution, hide: str = "") -> TestClient:
        monkeypatch.setattr("openartifact.distribution.discover", lambda group: list(found))
        monkeypatch.chdir(migrated_settings.data_dir)
        settings = migrated_settings
        if hide:
            path = tmp_path / "layout.yaml"
            path.write_text(hide)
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


def test_the_built_in_parts_of_every_list_are_in_hundreds_and_the_trails_are_locked() -> None:
    core = build_core()
    assert region_slots(core, lists.PAGE) == list(SLOTS)
    tabs = core.contributions(lists.TABS_SLOT)
    assert [c.key for c in tabs if c.key.startswith("guards.")] == [
        "guards.overview",
        "guards.usage",
        "guards.versions",
        "guards.changes",
        "guards.preview",
    ]
    for list_id in lists.LISTS:
        own = [c for c in tabs if c.key.startswith(f"{list_id}.")]
        assert [c.order for c in own] == [100 * n for n in range(1, len(own) + 1)]
        locked = {c.key for c in own if c.adapt == "locked"}
        assert locked == {f"{list_id}.versions", f"{list_id}.changes"}
        hidable = {c.key for c in own if c.adapt == "hidable"}
        assert hidable == {
            f"{list_id}.{n}"
            for n in ("graph", "usage", "preview")
            if f"{list_id}.{n}" in {c.key for c in own}
        }
        assert all(c.adapt == "ordered" for c in own if c.key not in locked | hidable)
    for slot in (lists.COLUMNS_SLOT, lists.ROW_ACTIONS_SLOT):
        assert all(c.order % 100 == 0 and c.adapt == "ordered" for c in core.contributions(slot))
    actions = [c.key for c in core.contributions(lists.ROW_ACTIONS_SLOT)]
    for list_id in lists.LISTS:  # the pencil before the bin, in every list
        assert [k for k in actions if k.startswith(f"{list_id}.")] == [
            f"{list_id}.edit",
            f"{list_id}.delete",
        ]


def test_distribution_0_alone_has_no_manifest_on_any_list_page(client: TestClient) -> None:
    assert page_modules(build_core(), lists.PAGE) == {}
    for path in PAGES:
        assert 'id="page-modules"' not in client.get(path).text, path


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed to read the JS side")
def test_the_built_in_keys_of_the_js_slots_are_those_of_the_servers_regions() -> None:
    script = (
        "import * as m from './components/list-slots.js';"
        "console.log(JSON.stringify({lists: m.LISTS, tabs: [m.TABS_SLOT, m.BUILTIN_TABS],"
        "columns: [m.COLUMNS_SLOT, m.BUILTIN_COLUMNS], actions: [m.ROW_ACTIONS_SLOT, m.BUILTIN_ROW_ACTIONS]}));"
    )
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=JS,
        capture_output=True,
        text=True,
        check=True,
    )
    js = json.loads(done.stdout)

    def by_list(slot: str) -> dict[str, list[str]]:
        return {
            list_id: [k.split(".", 1)[1] for k in keys(slot) if k.startswith(f"{list_id}.")]
            for list_id in lists.LISTS
        }

    assert js == {
        "lists": list(lists.LISTS),
        "tabs": [lists.TABS_SLOT, by_list(lists.TABS_SLOT)],
        "columns": [lists.COLUMNS_SLOT, by_list(lists.COLUMNS_SLOT)],
        "actions": [lists.ROW_ACTIONS_SLOT, by_list(lists.ROW_ACTIONS_SLOT)],
    }


def test_a_foreign_part_is_in_the_manifest_of_every_list_page_with_its_lists(
    start: Callable[..., TestClient],
) -> None:
    client = start(extra())
    for path in PAGES:
        manifest = json.loads(without_build(BLOCK.search(client.get(path).text).group(1)))  # type: ignore[union-attr]
        slots = manifest["slots"]
        assert set(slots) == {lists.TABS_SLOT, lists.COLUMNS_SLOT}, path
        tab = slots[lists.TABS_SLOT]["entries"][0]
        assert (tab["key"], tab["config"], tab["module"]) == (
            "extra",
            {"lists": ["agents"]},
            "/static/extra/tab.js",
        )
        order = slots[lists.TABS_SLOT]["order"]
        assert order.index("agents.usage") < order.index("extra") < order.index("agents.versions")
    assert 'id="page-modules"' not in client.get("/executions").text


def test_the_trails_cannot_be_hidden_and_a_hidden_tab_is_in_the_manifest(
    start: Callable[..., TestClient],
) -> None:
    client = start(
        hide=f"hide:\n  {lists.TABS_SLOT}: [agents.changes, agents.versions, agents.usage]\n"
    )
    refused = sorted(
        r["subject"]
        for r in client.get("/api/startup-findings").json()
        if r["code"] == "layout_hide_refused"
    )
    assert refused == [
        f"{lists.TABS_SLOT} agents.changes",
        f"{lists.TABS_SLOT} agents.versions",
    ]
    # the usage tab is hidable: the page is told (the client skips it); there is no foreign part, the manifest is only that
    manifest = json.loads(BLOCK.search(client.get("/agents").text).group(1))  # type: ignore[union-attr]
    entry = manifest["slots"][lists.TABS_SLOT]
    assert (entry["entries"], entry["hidden"]) == ([], ["agents.usage"])
