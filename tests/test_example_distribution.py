"""The example distribution ``examples/notes-distribution`` (ADR-131, addendum 13): loaded from its source
path (no installation), it adds a navigation entry between Pipeline and Executions, a route, and a translated label; the registry
shows it as the owner; a layout file moves the entry. The example is not part of the wheel, the image or the default install."""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openartifact import database, i18n
from openartifact.agents.board_toolbox import board_tools
from openartifact.agents.tool_slot import ToolEnv
from openartifact.app import _create_app
from openartifact.assistant.config import allowed_tools, write_tools
from openartifact.assistant.registry import provider_of
from openartifact.config import Settings
from openartifact.distribution import DISTRIBUTION, build_core, read_layout_of
from openartifact.web.navigation import build_registry
from openartifact_core import Distribution, Registry, format_tree
from tests.golden_support import without_build

EXAMPLE = Path(__file__).parent.parent / "examples" / "notes-distribution"


@pytest.fixture
def notes(monkeypatch: pytest.MonkeyPatch) -> Generator[Distribution, None, None]:
    """The example, imported from its source directory for this test only."""
    monkeypatch.syspath_prepend(str(EXAMPLE))
    sys.modules.pop("openartifact_notes_example", None)
    module = __import__("openartifact_notes_example")
    yield module.distribution
    sys.modules.pop("openartifact_notes_example", None)
    i18n.reload()


PAGES = {"board", "pipeline", "notes", "executions", "settings"}


def sidebar(core: Registry) -> list[str]:
    """The pages of the sidebar in order (the dividers and the panel entries are left out)."""
    return [i.key for i in build_registry(core).build_sidebar() if i.key in PAGES]


def test_the_entry_sits_between_pipeline_and_executions(notes: Distribution) -> None:
    assert sidebar(build_core([notes])) == ["board", "pipeline", "notes", "executions", "settings"]
    assert sidebar(build_core()) == ["board", "pipeline", "executions", "settings"]


def test_the_route_answers_and_the_label_is_german(
    notes: Distribution,
    migrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [notes, DISTRIBUTION])
    app = _create_app(migrated_settings)
    with TestClient(app) as client:
        assert client.get("/notes").json() == {"notes": []}
    assert i18n.t("nav.notes.label", "de") == "Notizen"
    assert i18n.t("nav.notes.label", "en") == "Notes"


def test_the_tool_is_there_for_the_assistant_the_agents_and_mcp(
    notes: Distribution,
    migrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``list_notes`` is a read tool of the slot ``openartifact.agent-tools`` (ADR-131, addendum 16): it is on the allow-list of the assistant
    (as a read tool of the provider ``notes``), offered by a node of agents, and listed and answered by the MCP server."""
    token = "example-token-" + "x" * 30
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"}
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [notes, DISTRIBUTION])
    settings = migrated_settings.model_copy(update={"api_token": token, "secret_key": "k" * 40})
    app = _create_app(settings)
    assert "list_notes" in allowed_tools()
    assert "list_notes" not in write_tools()
    assert provider_of("list_notes") == "notes"
    node = {"node_id": "n", "config": {"tools_mode": "selected", "tool_names": "list_notes"}}
    tools, _ = board_tools(
        node,
        app.state.assistant_board("x"),
        prefix="p",
        label="l",
        env=ToolEnv("agents", "x", database.new_session),
    )
    assert [(t.name, t.writes) for t in tools] == [("list_notes", False)]
    with TestClient(app, headers=headers) as client:
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        listed = client.post("/mcp", json=body).json()["result"]["tools"]
        assert listed[-1]["name"] == "list_notes"
        call = {"name": "list_notes", "arguments": {"limit": 5}}
        body = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": call}
        assert client.post("/mcp", json=body).json()["result"]["structuredContent"] == {"notes": []}


def test_the_registry_tree_names_the_owner(notes: Distribution) -> None:
    tree = format_tree(build_core([notes]).describe())
    assert "from notes" in tree
    assert "list_notes  order 10000" in tree  # the tool, in the slot of distribution 0


def test_the_layout_file_of_the_example_puts_the_entry_first(notes: Distribution) -> None:
    layout = read_layout_of(str(EXAMPLE / "layout.yaml"))
    assert layout == {"openartifact.nav": ["notes", "board"]}
    assert sidebar(build_core([notes], layout=layout)) == [
        "notes",
        "board",
        "pipeline",
        "executions",
        "settings",
    ]


def readme_slots(text: str, known: set[str]) -> tuple[set[str], list[int]]:
    """The slot ids the section *What it shows* of the README names in backticks, and the numbers it gives in "fills N slots"."""
    section = text.split("## What it shows", 1)[1].split("\n## ", 1)[0]
    named = {token for token in re.findall(r"`([^`]+)`", section) if token in known}
    return named, [int(n) for n in re.findall(r"fills (\d+) slots", section)]


def test_the_readme_names_exactly_the_slots_the_example_fills_and_their_number(
    notes: Distribution,
) -> None:
    core = build_core([notes])
    known = {slot.name for slot in core.slots()}
    filled = {
        slot.name
        for slot in core.slots()
        if slot.kind == "additive"
        and any(c.distribution == "notes" for c in core.contributions(slot.name))
    }
    named, numbers = readme_slots((EXAMPLE / "README.md").read_text(encoding="utf-8"), known)
    assert sorted(filled - named) == [], "slots the example fills that its README does not name"
    assert sorted(named - filled) == [], "slots its README names that the example does not fill"
    assert numbers == [len(filled)], (
        f"the README says it fills {numbers} slots; it fills {len(filled)}"
    )


def test_the_example_is_no_part_of_the_wheel_or_the_image() -> None:
    root = EXAMPLE.parent.parent
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    assert (
        "examples" not in pyproject.split("[tool.hatch.build.targets.wheel]")[1].split("[tool")[0]
    )
    ignore = (root / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert "*" in ignore and not any("examples" in line for line in ignore)


def test_the_example_adds_a_tab_with_its_panel_to_the_personal_settings(
    notes: Distribution,
    migrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The page region ``openartifact.settings.tabs`` (ADR-131, add. 18): the tab sits at 250, its words come in two languages."""
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [notes, DISTRIBUTION])
    tabs = re.compile(r'role="tab" id="st-tab-(\w+)"')
    with TestClient(_create_app(migrated_settings)) as client:
        page = client.get("/settings/personal").text
        assert tabs.findall(page) == [
            "general",
            "storage",
            "notes",
            "execution",
            "runtimes",
            "assistant",
        ]
        assert "The notes of this installation live here." in page
        de = client.get("/settings/personal", headers={"Accept-Language": "de"}).text
        assert "Hier liegen die Notizen dieser Installation." in de
    plain = build_core()
    assert "notes" not in [c.key for c in plain.contributions("openartifact.settings.tabs")]


def test_the_example_tab_has_a_client_module_the_page_is_told_to_run(
    notes: Distribution,
    migrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The tab's ``module`` (ADR-131, add. 20): the page carries the manifest of the slot, the module is served under /static/ and the
    words of its line are in both languages; a page of distribution 0 alone has no manifest."""
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [notes, DISTRIBUTION])
    with TestClient(_create_app(migrated_settings)) as client:
        page = client.get("/settings/personal").text
        block = re.search(r'<script type="application/json" id="page-modules">(.*?)</script>', page)
        assert block is not None
        found = json.loads(without_build(block.group(1)))
        (entry,) = found["slots"]["openartifact.settings.tabs"]["entries"]
        assert (entry["key"], entry["module"], entry["config"]["count"]) == (
            "notes",
            "/static/notes/settings-tab.js",
            0,
        )
        served = client.get(entry["module"])
        assert served.status_code == 200 and "export default" in served.text
        assert "data-notes-line" in page
        assert i18n.t("notes.settings.line", "de", count=0) == "Notizen in dieser Installation: 0"
        assert i18n.t("notes.settings.line", "en", count=0) == "Notes in this installation: 0"
        # the board carries the module that runs on every page (add. 24) and the example's parts of its own: two of add. 27, two of add. 29
        board = re.search(
            r'<script type="application/json" id="page-modules">(.*?)</script>',
            client.get("/").text,
        )
        assert board is not None
        assert sorted(json.loads(board.group(1))["slots"]) == [
            "openartifact.artifact-dialog.tabs",
            "openartifact.artifact-fields.field-types",
            "openartifact.board.card-parts",
            "openartifact.board.menu",
            "openartifact.shell.modules",
        ]


def test_the_example_adds_a_module_that_runs_on_every_page(
    notes: Distribution,
    migrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The slot ``openartifact.shell.modules`` (ADR-131, add. 24): a part that is only a module, after the assistant, on every page."""
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [notes, DISTRIBUTION])
    with TestClient(_create_app(migrated_settings)) as client:
        for path in ("/", "/pipelines", "/settings/personal"):
            block = re.search(
                r'<script type="application/json" id="page-modules">(.*?)</script>',
                client.get(path).text,
            )
            assert block is not None, path
            slot = json.loads(without_build(block.group(1)))["slots"]["openartifact.shell.modules"]
            assert [e["module"] for e in slot["entries"]] == ["/static/notes/everywhere.js"]
            assert slot["order"] == [
                "stop-banner",
                "system-overlay",
                "notifications",
                "assistant",
                "notes",
            ]
        assert "dataset.notesSeen" in client.get("/static/notes/everywhere.js").text


def test_the_command_of_the_example_is_listed_and_run(
    notes: Distribution,
    migrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``openartifact notes-count`` is a command of the slot ``cli.commands`` (ADR-131, addendum 22)."""
    from openartifact import cli

    monkeypatch.setattr(cli, "get_settings", lambda: migrated_settings)
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [notes, DISTRIBUTION])
    monkeypatch.setattr(sys, "argv", ["openartifact", "notes-count"])
    with pytest.raises(SystemExit) as stopped:
        cli.main()
    assert stopped.value.code == 0
    assert capsys.readouterr().out == "0\n"
    monkeypatch.setattr(sys, "argv", ["openartifact", "help"])
    with pytest.raises(SystemExit):
        cli.main()
    assert "  notes-count  print the number of notes\n" in capsys.readouterr().out


def test_the_example_adds_five_parts_to_the_executions_page_and_the_flow(
    notes: Distribution,
    migrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A tile, a filter, a column, a row action and a register of the flow's panel (ADR-131, add. 21): each in its place, each with a
    module that is served, their words in both languages; distribution 0 alone has none of them."""
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [notes, DISTRIBUTION])
    block = re.compile(r'<script type="application/json" id="page-modules">(.*?)</script>', re.S)
    with TestClient(_create_app(migrated_settings)) as client:
        page = client.get("/executions").text
        found = block.search(page)
        assert found is not None
        slots = json.loads(found.group(1))["slots"]
        assert {slot: [e["key"] for e in s["entries"]] for slot, s in slots.items()} == {
            "openartifact.executions.summary": ["notes"],
            "openartifact.executions.filters": ["notes"],
            "openartifact.executions.columns": ["notes"],
            "openartifact.executions.row-actions": ["note"],
            "openartifact.shell.modules": ["notes"],  # on every page (add. 24)
        }
        for s in slots.values():
            module = s["entries"][0]["module"]
            assert "export default" in client.get(module).text, module
        assert page.index('data-summary="failed_24h"') < page.index('data-summary="notes"')
        assert 'data-row-action="note"' in page and 'data-column="notes"' in page
        flow = block.search(client.get("/artifacts/x/executions/x").text)
        assert flow is not None
        panels = json.loads(flow.group(1))["slots"]["openartifact.execution-flow.panels"]
        assert panels["order"] == ["overview", "trace", "notes", "context"]
        de = client.get("/executions", headers={"Accept-Language": "de"}).text
        assert "Fertig, mit Notizen" in de
    plain = build_core()
    assert "notes" not in [c.key for c in plain.contributions("openartifact.executions.columns")]


def test_the_example_adds_blocks_to_three_pages_and_a_page_to_the_handbook(
    notes: Distribution,
    migrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The slots of add. 23: a block in the Assistant tab, one on the providers page, one on the credentials page, one handbook page."""
    from openartifact.handbook.documents import documents_of

    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [notes, DISTRIBUTION])
    with TestClient(_create_app(migrated_settings)) as client:
        personal = client.get("/settings/personal").text
        assistant = personal[personal.index('id="st-panel-assistant"') :]
        assert "data-notes-block" in assistant.split("data-form-error")[0]
        assert "data-notes-block" not in personal[: personal.index('id="st-panel-assistant"')]
        for path in ("/settings/providers", "/settings/credentials"):
            assert client.get(path).text.count("data-notes-block") == 1
        de = client.get("/settings/providers", headers={"Accept-Language": "de"}).text
        assert "Ein Block, den die Notizen-Distribution" in de
        assert [p.id for p in documents_of(client.app.state.core)] == ["notes-overview"]  # type: ignore[attr-defined]


def test_the_example_adds_a_column_to_the_agents_list_and_a_check_to_the_findings(
    notes: Distribution,
    migrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The slots of add. 25: a column on the list of agents (for that list only) and a check whose finding carries its distribution."""
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [notes, DISTRIBUTION])
    monkeypatch.chdir(migrated_settings.data_dir)
    with TestClient(_create_app(migrated_settings)) as client:
        entry = {
            "key": "notes",
            "module": "/static/notes/agent-column.js",
            "config": {"lists": ["agents"]},
            "order": 150,
        }
        for path in (
            "/agents",
            "/pipelines",
        ):  # the manifest of the list pages: the page narrows it to its list
            page = client.get(path).text
            block = re.search(r'id="page-modules">(.*?)</script>', page, re.S)
            assert block is not None
            slot = json.loads(without_build(block.group(1)))["slots"]["openartifact.lists.columns"]
            assert slot["entries"] == [entry]
            wanted = ("agents.engine", "notes", "agents.use")
            assert [k for k in slot["order"] if k in wanted] == list(wanted)
        assert client.get("/static/notes/agent-column.js").status_code == 200
        found = [
            f for f in client.get("/api/startup-findings").json() if f["code"].startswith("notes:")
        ]
        assert [(f["code"], f["severity"], f["subject"]) for f in found] == [
            ("notes:folder_missing", "notice", "notes")
        ]
        assert found[0]["message"].startswith(
            "The distribution notes reports: The folder for notes"
        )
    plain = build_core()
    assert "notes" not in [c.key for c in plain.contributions("openartifact.lists.columns")]
    assert "notes-folder" not in [
        c.key for c in plain.contributions("openartifact.system.findings")
    ]


def test_the_example_adds_a_chip_to_the_cards_and_an_item_to_the_boards_menu(
    notes: Distribution,
    migrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The slots of add. 27: parts that are only modules; the board plans them once, the page carries them in its manifest, only the board."""
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [notes, DISTRIBUTION])
    with TestClient(_create_app(migrated_settings)) as client:
        page = client.get("/").text
        block = re.search(r'id="page-modules">(.*?)</script>', page, re.S)
        assert block is not None
        slots = json.loads(without_build(block.group(1)))["slots"]
        (chip,) = slots["openartifact.board.card-parts"]["entries"]
        (item,) = slots["openartifact.board.menu"]["entries"]
        assert (chip["key"], chip["module"], chip["order"]) == (
            "notes",
            "/static/notes/card-chip.js",
            300,
        )
        assert (item["module"], item["order"]) == ("/static/notes/board-menu.js", 350)
        assert slots["openartifact.board.card-parts"]["order"] == ["chips", "marks", "notes"]
        assert slots["openartifact.board.menu"]["order"] == [
            "fields",
            "reorder-lanes",
            "archive",
            "notes",
            "settings",
        ]
        for module in (chip["module"], item["module"]):
            assert "export default" in client.get(module).text
        assert i18n.t("notes.board.chip", "de") == "Notizen"
        assert i18n.t("notes.board.menu_done", "en") == "The notes menu item was chosen."
        assert (
            "openartifact.board" not in client.get("/executions").text
        )  # the parts belong to the board only
    plain = build_core()
    assert "notes" not in [c.key for c in plain.contributions("openartifact.board.card-parts")]


def test_the_example_adds_a_tab_to_the_artifact_dialog_and_a_field_type(
    notes: Distribution,
    migrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The slots of add. 29: a tab (the template draws the button and the panel, a module fills it) and a field type (a module only), on the board only."""
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [notes, DISTRIBUTION])
    with TestClient(_create_app(migrated_settings)) as client:
        page = client.get("/").text
        # the tab button stands in the tab list after History, its panel after the History panel and before the footer
        assert (
            page.index('id="artifact-tab-history"')
            < page.index('id="artifact-tab-notes"')
            < page.index('id="artifact-panel-details"')
            < page.index('id="artifact-panel-history"')
            < page.index('id="artifact-panel-notes"')
            < page.index('<footer class="modal__footer">')
        )
        block = re.search(r'id="page-modules">(.*?)</script>', page, re.S)
        assert block is not None
        slots = json.loads(without_build(block.group(1)))["slots"]
        (tab,) = slots["openartifact.artifact-dialog.tabs"]["entries"]
        (kind,) = slots["openartifact.artifact-fields.field-types"]["entries"]
        assert (tab["key"], tab["module"], tab["order"]) == (
            "notes",
            "/static/notes/dialog-tab.js",
            400,
        )
        assert (kind["key"], kind["module"]) == ("notes-percent", "/static/notes/field-type.js")
        assert slots["openartifact.artifact-dialog.tabs"]["order"] == [
            "details",
            "comments",
            "history",
            "notes",
        ]
        for module in (tab["module"], kind["module"]):
            assert "export default" in client.get(module).text
        assert i18n.t("notes.dialog.tab", "de") == "Notizen"
        assert i18n.t("notes.field.percent", "en") == "Percent (0 to 100)"
        assert "artifact-tab-notes" not in client.get("/executions").text  # the board only
    assert "notes" not in [
        c.key for c in build_core().contributions("openartifact.artifact-dialog.tabs")
    ]


def test_the_example_adds_a_toolbar_button_and_a_panel_to_the_graph_editor(
    notes: Distribution,
    migrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A button in the toolbar and a block in the settings window of a node (ADR-131, add. 26): the button in its place, both modules served,
    their words in both languages; distribution 0 alone has neither."""
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [notes, DISTRIBUTION])
    block = re.compile(r'<script type="application/json" id="page-modules">(.*?)</script>', re.S)
    with TestClient(_create_app(migrated_settings)) as client:
        page = client.get("/pipelines/x").text
        found = block.search(page)
        assert found is not None
        slots = json.loads(found.group(1))["slots"]
        assert {slot: [e["key"] for e in s["entries"]] for slot, s in slots.items()} == {
            "openartifact.editor.toolbar": ["notes"],
            "openartifact.editor.inspector-panels": ["notes"],
            "openartifact.shell.modules": ["notes"],  # on every page (add. 24)
        }
        assert slots["openartifact.editor.inspector-panels"]["order"] == [
            "title",
            "settings",
            "notes",
            "guards",
        ]
        for s in slots.values():
            assert "export default" in client.get(s["entries"][0]["module"]).text or "function" in (
                client.get(s["entries"][0]["module"]).text
            )
        assert (
            page.index("data-publication")
            < page.index("data-notes-tool")
            < page.index("ge-bar__spacer")
        )
        assert ">Notes</button>" in page
        de = client.get("/pipelines/x", headers={"Accept-Language": "de"}).text
        assert ">Notizen</button>" in de
        assert i18n.t("notes.editor.panel", "de", name="A") == "Notizen zu A: keine"
    plain = build_core()
    assert "notes" not in [c.key for c in plain.contributions("openartifact.editor.toolbar")]
