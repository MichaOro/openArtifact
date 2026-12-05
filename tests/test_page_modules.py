"""The client modules of a page region (ADR-131, addendum 20): the page carries a manifest (a data block, no inline script) only when
a distribution other than the region's owner brought a part with a ``module``; the built-in tabs of the JS slot are those of the
server's region; the version of the facade is the same on both sides."""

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
from openartifact.distribution import DISTRIBUTION, build_core
from openartifact.ui.modules import UI_API_VERSION, manifest
from openartifact.ui.regions.settings import PAGE, TABS_SLOT
from openartifact_core import Distribution, DistributionContext, PageComponent, page_modules

ROOT = Path(__file__).parent.parent
JS = ROOT / "openartifact" / "static" / "js"
BLOCK = re.compile(r'<script type="application/json" id="page-modules">(.*?)</script>', re.S)
SLOT_NAME = "openartifact.settings.tabs"


def extra(
    *,
    module: str = "/static/extra/tab.js",
    config: dict[str, object] | None = None,
    order: int = 250,
) -> Distribution:
    """A distribution whose tab reuses the templates of distribution 0's general tab (the parts are not drawn here, the page is)."""

    def register(ctx: DistributionContext) -> None:
        ctx.contribute(
            TABS_SLOT,
            "extra",
            PageComponent(
                "regions/settings/general.html",
                module=module,
                config={"panel": "regions/settings/general_panel.html", **(config or {})},
            ),
            order=order,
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


# ── the manifest: only on a delta ────────────────────────────────────────────────────────────────────────────


def test_distribution_0_alone_has_no_manifest_on_any_page() -> None:
    core = build_core()
    assert page_modules(core, PAGE) == {}
    assert manifest(core, PAGE) is None
    assert manifest(core, "") is None


def test_a_foreign_part_with_a_module_gives_the_slot_entries_and_the_whole_order() -> None:
    core = build_core([extra(config={"n": 1})])
    assert manifest(core, PAGE) == {
        "api": UI_API_VERSION,
        "slots": {
            SLOT_NAME: {
                "entries": [
                    {
                        "key": "extra",
                        "module": "/static/extra/tab.js",
                        "config": {
                            "panel": "regions/settings/general_panel.html",
                            "n": 1,
                        },
                        "order": 250,
                    }
                ],
                "hidden": [],
                "replaced": {},
                "order": ["general", "storage", "extra", "execution", "runtimes", "assistant"],
            }
        },
    }
    assert manifest(core, "board") is None  # another page


def test_a_foreign_part_without_a_module_is_no_delta() -> None:
    assert manifest(build_core([extra(module="")]), PAGE) is None


def test_a_config_that_is_not_json_refuses_the_distribution_as_a_finding(
    start: Callable[..., TestClient],
) -> None:
    client = start(extra(config={"bad": {1, 2}}))
    refused = client.app.state.core.refused  # type: ignore[attr-defined]
    assert [r.name for r in refused] == ["extra"]
    assert "config is not JSON" in refused[0].reason


# ── the page ─────────────────────────────────────────────────────────────────────────────────────────────────


def test_the_page_carries_the_manifest_as_a_data_block_and_no_inline_script(
    start: Callable[..., TestClient],
) -> None:
    client = start(extra(config={"text": "</script><b>"}))
    page = client.get("/settings/personal").text
    found = BLOCK.search(page)
    assert found is not None
    assert "</script><b>" not in found.group(1)  # nothing can close the block
    assert json.loads(found.group(1))["slots"][SLOT_NAME]["entries"][0]["config"]["text"] == (
        "</script><b>"
    )
    assert page.index('id="i18n"') < page.index('id="page-modules"')
    # the content security policy: every script of the page is a module file or a data block, none is inline code
    for tag in re.findall(r"<script\b([^>]*)>", page, re.IGNORECASE):
        assert 'src="' in tag or 'type="application/json"' in tag, tag
    # only this page has it
    for other in ("/", "/pipelines", "/executions", "/settings/providers"):
        assert 'id="page-modules"' not in client.get(other).text


def test_without_a_foreign_module_the_page_has_no_manifest(
    start: Callable[..., TestClient],
) -> None:
    client = start(DISTRIBUTION)
    assert 'id="page-modules"' not in client.get("/settings/personal").text


# ── the two sides agree ──────────────────────────────────────────────────────────────────────────────────────


def test_the_version_of_the_facade_is_the_same_in_the_manifest_and_in_the_script() -> None:
    source = (JS / "registry.js").read_text()
    assert re.search(rf"export const UI_API_VERSION = {UI_API_VERSION};", source)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed to read the JS side")
def test_the_built_in_tabs_of_the_js_slot_are_those_of_the_servers_region() -> None:
    """Parity: the built-in keys of the JS slot (``personal-tabs.js``; ``panelFactories`` refuses any other set of factories) == the
    built-in contributions of the region."""
    script = (
        "import { BUILTIN_TABS, TABS_SLOT } from './settings/personal-tabs.js';"
        "console.log(JSON.stringify({ slot: TABS_SLOT, keys: BUILTIN_TABS }));"
    )
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=JS,
        capture_output=True,
        text=True,
        check=True,
    )
    js = json.loads(done.stdout)
    server = [c.key for c in build_core().contributions(TABS_SLOT)]
    assert js == {"slot": TABS_SLOT, "keys": server}
