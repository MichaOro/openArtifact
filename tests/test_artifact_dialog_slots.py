"""The extension points of the artifact dialog, the card rules and the artifact fields (ADR-131, addendum 29): distribution 0 alone gives the same
board with its dialogs and no manifest; the tabs, the blocks of the Details and the footer are regions the server draws; a tab is drawn twice (the
button and the panel); a distribution that needs it adds a tab or a footer element; the layout hides hidable parts and not the locked or ordered
ones (the History tab is locked); the keys of the client slots are those of the server's regions."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.distribution import build_core
from openartifact.ui.regions import artifact_dialog as dialog
from openartifact_core import Distribution, DistributionContext, PageComponent, page_modules
from openartifact_core.regions import region_slots
from tests.golden_support import without_build

ROOT = Path(__file__).parent.parent
JS = ROOT / "openartifact" / "static" / "js" / "tasks"
BLOCK = re.compile(r'<script type="application/json" id="page-modules">(.*?)</script>', re.S)
SLOTS = (
    dialog.DIALOG_TABS_SLOT,
    dialog.DIALOG_SECTIONS_SLOT,
    dialog.DIALOG_FOOTER_SLOT,
    dialog.RULES_TABS_SLOT,
    dialog.FIELD_TYPES_SLOT,
)


def extra() -> Distribution:
    def register(ctx: DistributionContext) -> None:
        ctx.contribute(
            dialog.DIALOG_FOOTER_SLOT,
            "extra",
            PageComponent("regions/artifact_dialog/footer_close.html"),
            order=250,
        )
        ctx.contribute(
            dialog.DIALOG_SECTIONS_SLOT,
            "extra",
            PageComponent(
                "regions/artifact_dialog/sections/body.html", module="/static/extra/s.js"
            ),
            order=350,
        )
        ctx.contribute(
            dialog.FIELD_TYPES_SLOT,
            "extra",
            PageComponent("", module="/static/extra/type.js"),
            order=100,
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


def manifest(client: TestClient) -> dict[str, Any]:
    found = BLOCK.search(client.get("/").text)
    assert found, "the board has no manifest"
    return json.loads(without_build(found.group(1)))["slots"]  # type: ignore[no-any-return]


def test_the_five_slots_are_regions_of_the_board_with_their_built_in_parts_in_hundreds() -> None:
    core = build_core()
    assert set(SLOTS) <= set(region_slots(core, dialog.PAGE))
    assert keys(dialog.DIALOG_TABS_SLOT) == ["details", "comments", "history"]
    assert keys(dialog.DIALOG_SECTIONS_SLOT) == ["title", "labels", "body", "warning"]
    assert keys(dialog.DIALOG_FOOTER_SLOT) == ["start", "close", "edit", "comments-send"]
    assert keys(dialog.RULES_TABS_SLOT) == ["rules", "states", "labels", "sorting", "header"]
    assert keys(dialog.FIELD_TYPES_SLOT) == []  # additive only: the built-in types are not parts
    for slot in SLOTS:
        assert all(c.order % 100 == 0 for c in core.contributions(slot)), slot


def test_the_history_is_locked_and_the_levels_are_the_documented_ones() -> None:
    core = build_core()
    levels = {(slot, c.key): c.adapt for slot in SLOTS for c in core.contributions(slot)}
    assert {k for k, level in levels.items() if level == "locked"} == {
        (dialog.DIALOG_TABS_SLOT, "history")
    }
    assert levels[(dialog.DIALOG_TABS_SLOT, "comments")] == "ordered"
    assert {k for k, level in levels.items() if level == "hidable"} == {
        (dialog.DIALOG_SECTIONS_SLOT, "labels"),
        (dialog.DIALOG_SECTIONS_SLOT, "warning"),
        (dialog.RULES_TABS_SLOT, "states"),
        (dialog.RULES_TABS_SLOT, "labels"),
        (dialog.RULES_TABS_SLOT, "sorting"),
        (dialog.RULES_TABS_SLOT, "header"),
    }


def test_distribution_0_alone_has_no_manifest_on_the_board(client: TestClient) -> None:
    assert page_modules(build_core(), dialog.PAGE) == {}
    assert 'id="page-modules"' not in client.get("/").text


def test_each_tab_is_drawn_twice_the_button_and_its_panel(client: TestClient) -> None:
    html = client.get("/").text
    for name in ("details", "comments", "history"):
        assert html.count(f'id="artifact-tab-{name}"') == 1
        assert html.count(f'id="artifact-panel-{name}"') == 1
        assert html.index(f'id="artifact-tab-{name}"') < html.index(f'id="artifact-panel-{name}"')
    for name in ("rules", "states", "labels", "sorting", "header"):
        assert html.count(f'id="cr-tab-{name}"') == 1
        assert html.count(f'id="cr-panel-{name}"') == 1
    # the buttons stand in the tab list before the first panel, as they did
    assert html.index('id="artifact-tab-history"') < html.index('id="artifact-panel-details"')


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed to read the JS side")
def test_the_built_in_keys_of_the_js_slots_are_those_of_the_servers_regions() -> None:
    script = (
        "import * as m from './dialog-parts.js';"
        "console.log(JSON.stringify({tabs: [m.DIALOG_TABS_SLOT, m.BUILTIN_DIALOG_TABS],"
        "sections: [m.DIALOG_SECTIONS_SLOT, m.BUILTIN_DIALOG_SECTIONS],"
        "footer: m.DIALOG_FOOTER_SLOT, rules: m.RULES_TABS_SLOT}));"
    )
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=JS,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(done.stdout) == {
        "tabs": [dialog.DIALOG_TABS_SLOT, keys(dialog.DIALOG_TABS_SLOT)],
        "sections": [dialog.DIALOG_SECTIONS_SLOT, keys(dialog.DIALOG_SECTIONS_SLOT)],
        "footer": dialog.DIALOG_FOOTER_SLOT,
        "rules": dialog.RULES_TABS_SLOT,
    }


def test_a_foreign_footer_element_and_block_are_drawn_and_the_module_is_in_the_manifest(
    start: Callable[..., TestClient],
) -> None:
    client = start(extra())
    html = client.get("/").text
    alone = start().get("/").text
    # the foreign element (here the Close button again) stands between Close (200) and Edit (300): one more than with distribution 0 alone
    assert html.count("data-modal-close") == alone.count("data-modal-close") + 1
    footer = html[html.index('<footer class="modal__footer">') :]
    assert footer.index("data-modal-close") < footer.index("data-view-edit")
    assert html.count("data-view-body") == 2
    slots = manifest(client)
    assert set(slots) == {dialog.DIALOG_SECTIONS_SLOT, dialog.FIELD_TYPES_SLOT}
    (part,) = slots[dialog.DIALOG_SECTIONS_SLOT]["entries"]
    assert (part["key"], part["module"]) == ("extra", "/static/extra/s.js")
    assert slots[dialog.DIALOG_SECTIONS_SLOT]["order"] == [
        "title",
        "labels",
        "body",
        "extra",
        "warning",
    ]
    assert [e["key"] for e in slots[dialog.FIELD_TYPES_SLOT]["entries"]] == ["extra"]


def test_the_layout_hides_hidable_parts_and_the_history_stays(
    start: Callable[..., TestClient],
) -> None:
    client = start(
        hide=(
            f"hide:\n  {dialog.DIALOG_SECTIONS_SLOT}: [labels, warning, body]\n"
            f"  {dialog.RULES_TABS_SLOT}: [states, header, rules]\n"
            f"  {dialog.DIALOG_TABS_SLOT}: [history, comments]\n"
        )
    )
    html = client.get("/").text
    assert "data-view-labels" not in html and "data-view-warning" not in html
    assert "data-view-body" in html  # ordered: it stays
    assert 'id="cr-tab-states"' not in html and 'id="cr-panel-header"' not in html
    assert 'id="cr-tab-rules"' in html and 'id="cr-tab-sorting"' in html
    assert 'id="artifact-tab-history"' in html and 'id="artifact-tab-comments"' in html
    slots = manifest(client)
    assert slots[dialog.DIALOG_SECTIONS_SLOT]["hidden"] == ["labels", "warning"]
    assert slots[dialog.RULES_TABS_SLOT]["hidden"] == ["states", "header"]
    assert dialog.DIALOG_TABS_SLOT not in slots  # nothing of it was hidden
    refused = sorted(
        r["subject"]
        for r in client.get("/api/startup-findings").json()
        if r["code"] == "layout_hide_refused"
    )
    assert refused == sorted(
        [
            f"{dialog.DIALOG_SECTIONS_SLOT} body",
            f"{dialog.RULES_TABS_SLOT} rules",
            f"{dialog.DIALOG_TABS_SLOT} history",
            f"{dialog.DIALOG_TABS_SLOT} comments",
        ]
    )


def test_the_page_script_plans_the_dialog_slots_once_and_the_dialog_does_not_import() -> None:
    main = (JS / "main.js").read_text()
    assert main.count("planDialog(") == 1 and "planFieldTypes(" in main
    for name in ("artifact-dialog.js", "dialog-parts.js"):
        # no dynamic import (the JSDoc type `{import("...")}` is no call): a card costs no import
        assert not re.search(r"(^|[^{\w])import\(", (JS / name).read_text()), name
