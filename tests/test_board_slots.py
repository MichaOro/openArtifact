"""The extension points of the board (ADR-131, addendum 27): distribution 0 alone gives the same board and no manifest; the toolbar and the windows
are regions the server draws, the menu, the card parts, the card buttons and the lane tools are client slots; a distribution that needs it adds parts
(a toolbar element, a card chip) that the page carries; the layout hides hidable parts and not the locked or ordered ones; the built-in keys of the
client slots are those of the server's regions."""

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
from openartifact.ui.regions import board
from openartifact_core import Distribution, DistributionContext, PageComponent, page_modules
from openartifact_core.regions import region_slots
from tests.golden_support import without_build

ROOT = Path(__file__).parent.parent
JS = ROOT / "openartifact" / "static" / "js" / "tasks"
BLOCK = re.compile(r'<script type="application/json" id="page-modules">(.*?)</script>', re.S)
SLOTS = (
    board.TOOLBAR_SLOT,
    board.MENU_SLOT,
    board.CARD_PARTS_SLOT,
    board.CARD_ACTIONS_SLOT,
    board.LANE_TOOLS_SLOT,
    board.WINDOWS_SLOT,
)


def extra() -> Distribution:
    def register(ctx: DistributionContext) -> None:
        ctx.contribute(
            board.TOOLBAR_SLOT,
            "extra",
            PageComponent("regions/board/toolbar_add_lane.html", module="/static/extra/toolbar.js"),
            order=250,
        )
        ctx.contribute(
            board.CARD_PARTS_SLOT,
            "extra",
            PageComponent("", module="/static/extra/chip.js", config={"word": "x"}),
            order=300,
        )
        ctx.contribute(
            board.MENU_SLOT, "extra", PageComponent("", module="/static/extra/menu.js"), order=500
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


def manifest(client: TestClient) -> dict[str, dict[str, object]]:
    found = BLOCK.search(client.get("/").text)
    assert found, "the board has no manifest"
    return json.loads(without_build(found.group(1)))["slots"]  # type: ignore[no-any-return]


def test_the_six_slots_are_regions_of_the_board_with_their_built_in_parts_in_hundreds() -> None:
    core = build_core()
    # the dialogs are windows of the same page (addendum 29): its regions follow the board's own, in the order they were declared
    own = [
        slot for slot in region_slots(core, board.PAGE) if slot.startswith("openartifact.board.")
    ]
    assert own == list(SLOTS)
    assert keys(board.TOOLBAR_SLOT) == ["search", "add-lane", "menu"]
    assert keys(board.MENU_SLOT) == ["fields", "reorder-lanes", "archive", "settings"]
    assert keys(board.CARD_PARTS_SLOT) == ["chips", "marks"]
    assert keys(board.CARD_ACTIONS_SLOT) == ["delete"]
    assert keys(board.LANE_TOOLS_SLOT) == ["rename", "settings", "delete"]
    assert keys(board.WINDOWS_SLOT)[0] == "add-lane" and keys(board.WINDOWS_SLOT)[-1] == "fields"
    for slot in SLOTS:
        assert all(c.order % 100 == 0 for c in core.contributions(slot)), slot


def test_nothing_on_the_board_is_locked_and_the_levels_are_the_documented_ones() -> None:
    core = build_core()
    levels = {(slot, c.key): c.adapt for slot in SLOTS for c in core.contributions(slot)}
    assert "locked" not in levels.values()  # the board shows neither audit nor permissions
    hidable = {k for k, level in levels.items() if level == "hidable"}
    assert hidable == {
        (board.TOOLBAR_SLOT, "add-lane"),
        (board.MENU_SLOT, "fields"),
        (board.MENU_SLOT, "reorder-lanes"),
        (board.MENU_SLOT, "archive"),
        (board.CARD_PARTS_SLOT, "chips"),
        (board.CARD_PARTS_SLOT, "marks"),
        (board.CARD_ACTIONS_SLOT, "delete"),
        (board.LANE_TOOLS_SLOT, "rename"),
        (board.LANE_TOOLS_SLOT, "delete"),
        (board.WINDOWS_SLOT, "fields"),
    }


def test_distribution_0_alone_has_no_manifest_on_the_board(client: TestClient) -> None:
    assert page_modules(build_core(), board.PAGE) == {}
    assert 'id="page-modules"' not in client.get("/").text


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed to read the JS side")
def test_the_built_in_keys_of_the_js_slots_are_those_of_the_servers_regions() -> None:
    script = (
        "import * as m from './board-parts.js';"
        "console.log(JSON.stringify({toolbar: [m.TOOLBAR_SLOT, m.BUILTIN_TOOLBAR], menu: [m.MENU_SLOT, m.BUILTIN_MENU],"
        "parts: [m.CARD_PARTS_SLOT, m.BUILTIN_CARD_PARTS], actions: [m.CARD_ACTIONS_SLOT, m.BUILTIN_CARD_ACTIONS],"
        "tools: [m.LANE_TOOLS_SLOT, m.BUILTIN_LANE_TOOLS]}));"
    )
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=JS,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(done.stdout) == {
        "toolbar": [board.TOOLBAR_SLOT, keys(board.TOOLBAR_SLOT)],
        "menu": [board.MENU_SLOT, keys(board.MENU_SLOT)],
        "parts": [board.CARD_PARTS_SLOT, keys(board.CARD_PARTS_SLOT)],
        "actions": [board.CARD_ACTIONS_SLOT, keys(board.CARD_ACTIONS_SLOT)],
        "tools": [board.LANE_TOOLS_SLOT, keys(board.LANE_TOOLS_SLOT)],
    }


def test_a_foreign_element_is_drawn_in_the_toolbar_and_its_module_is_in_the_manifest(
    start: Callable[..., TestClient],
) -> None:
    client = start(extra())
    html = client.get("/").text
    # the foreign part stands between the add-lane button and the menu button, at its number
    assert html.index("data-add-lane") < html.index("data-board-menu")
    assert html.count("data-add-lane") == 2
    slots = manifest(client)
    assert set(slots) == {board.TOOLBAR_SLOT, board.CARD_PARTS_SLOT, board.MENU_SLOT}
    chip = slots[board.CARD_PARTS_SLOT]["entries"][0]  # type: ignore[index]
    assert (chip["key"], chip["module"], chip["config"]) == (
        "extra",
        "/static/extra/chip.js",
        {"word": "x"},
    )
    assert slots[board.TOOLBAR_SLOT]["order"] == ["search", "add-lane", "extra", "menu"]


def test_the_layout_hides_hidable_parts_and_the_page_is_told(
    start: Callable[..., TestClient],
) -> None:
    client = start(
        hide=(
            f"hide:\n  {board.CARD_ACTIONS_SLOT}: [delete]\n  {board.MENU_SLOT}: [archive, settings]\n"
            f"  {board.TOOLBAR_SLOT}: [add-lane]\n  {board.WINDOWS_SLOT}: [fields, add-lane]\n"
        )
    )
    html = client.get("/").text
    assert "data-add-lane" not in html  # a hidden toolbar part is not drawn
    assert 'id="fields-modal"' not in html and 'id="add-lane-modal"' in html
    slots = manifest(client)
    assert slots[board.CARD_ACTIONS_SLOT]["hidden"] == ["delete"]
    assert slots[board.MENU_SLOT]["hidden"] == ["archive"]  # settings is ordered: it stays
    refused = sorted(
        r["subject"]
        for r in client.get("/api/startup-findings").json()
        if r["code"] == "layout_hide_refused"
    )
    assert refused == [f"{board.MENU_SLOT} settings", f"{board.WINDOWS_SLOT} add-lane"]


def test_the_page_script_plans_each_slot_once_and_draws_cards_without_an_import() -> None:
    main = (JS / "main.js").read_text()
    for slot in ("TOOLBAR", "MENU", "CARD_PARTS", "CARD_ACTIONS", "LANE_TOOLS"):
        assert f"planParts({slot}_SLOT" in main
    source = (JS / "board.js").read_text()
    assert "import(" not in source  # a card costs no import: the parts are functions planned before
