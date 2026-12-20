"""Adapt levels (ADR-131, addendum 19): a contribution says how far the installation may change it, and the layout file's ``hide``
section hides what its maker allows. Hiding is UI only; locked keys are listed here so that a change of the list is a decision."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.distribution import DISTRIBUTION, NAV_SLOT, build_core
from openartifact.ui.regions.agent_editor import SECTIONS_SLOT as AGENT_SECTIONS
from openartifact.ui.regions.agent_editor import TABS_SLOT as AGENT_TABS
from openartifact.ui.regions.credentials import SECTIONS_SLOT as CREDENTIALS_SECTIONS
from openartifact.ui.regions.editor import TOOLBAR_SLOT as EDITOR_TOOLBAR
from openartifact.ui.regions.editor import WINDOWS
from openartifact.ui.regions.editor import WINDOWS_SLOT as EDITOR_WINDOWS
from openartifact.ui.regions.lists import TABS_SLOT as LIST_TABS
from openartifact.ui.regions.settings import SECTIONS_SLOT as SETTINGS_SECTIONS
from openartifact.ui.regions.settings import TABS_SLOT
from openartifact.ui.regions.system import FINDINGS_SLOT as SYSTEM_FINDINGS
from openartifact.ui.regions.system import SECTIONS_SLOT as SYSTEM_SECTIONS
from openartifact_core import (
    ADAPT_LEVELS,
    Distribution,
    DistributionContext,
    Registry,
    format_tree,
    load,
    new_registry,
    read_layout,
    read_layout_file,
)

CANVAS_MENU = "openartifact.editor.canvas-menu"
EDITOR_WINDOW_KEYS = [key for key, _template, _order in WINDOWS]
LIST = "owner.list"
FINDINGS = "/api/startup-findings"
TABS = re.compile(r'<button type="button" class="task-tab" role="tab" id="st-tab-(\w+)"')
PANELS = re.compile(r'<section role="tabpanel" id="st-panel-(\w+)"')


def owner() -> Distribution:
    return Distribution(
        "owner",
        "1.0",
        lambda ctx: ctx.declare_additive(LIST, description="a list", arrangeable=True),
    )


def maker(**levels: str) -> Distribution:
    """A distribution that fills the list with one key per name, at the level the name maps to."""

    def register(ctx: DistributionContext) -> None:
        for number, (key, level) in enumerate(levels.items(), start=1):
            ctx.contribute(LIST, key, key, order=number * 10, adapt=level)

    return Distribution("maker", "1.0", register, needs=("owner",))


def every_level() -> Distribution:
    return maker(a_locked="locked", b_ordered="ordered", c_hidable="hidable", d_repl="replaceable")


def keys(registry: Registry, slot: str = LIST) -> list[str]:
    return [c.key for c in registry.contributions(slot)]


# ── the levels ───────────────────────────────────────────────────────────────────────────────────────────────


def test_a_distribution_contributes_with_each_level_and_ordered_is_the_default() -> None:
    registry = new_registry()
    load(registry, [owner(), every_level()])
    assert registry.refused == []
    levels = {c.key: c.adapt for c in registry.contributions(LIST)}
    assert levels == {
        "a_locked": "locked",
        "b_ordered": "ordered",
        "c_hidable": "hidable",
        "d_repl": "replaceable",
    }
    assert set(levels.values()) == set(ADAPT_LEVELS)

    plain = new_registry()
    load(
        plain,
        [owner(), Distribution("p", "1", lambda c: c.contribute(LIST, "x", 1), needs=("owner",))],
    )
    assert plain.contributions(LIST)[0].adapt == "ordered"


def test_an_unknown_level_refuses_the_distribution_with_a_sentence() -> None:
    registry = new_registry()
    load(registry, [owner(), maker(x="invisible")])
    assert [r.name for r in registry.refused] == ["maker"]
    assert "adapt level 'invisible'" in registry.refused[0].reason
    assert keys(registry) == []


# ── hide ─────────────────────────────────────────────────────────────────────────────────────────────────────


def test_hidable_and_replaceable_keys_leave_the_list_every_reader_gets() -> None:
    registry = new_registry()
    load(registry, [owner(), every_level()], hide={LIST: ["c_hidable", "d_repl"]})
    assert keys(registry) == ["a_locked", "b_ordered"]
    assert [c.key for c in registry.hidden(LIST)] == ["c_hidable", "d_repl"]
    assert registry.hide_refused == []
    described = registry.describe(adaptation=True)
    assert [(h["key"], h["adapt"]) for h in described["hidden"]] == [
        ("c_hidable", "hidable"),
        ("d_repl", "replaceable"),
    ]
    text = format_tree(described)
    assert "hidden by the layout (user interface only" in text
    assert "owner.list c_hidable  from maker  [hidable]" in text
    assert "hidden by the layout: 2" in registry.summary()


@pytest.mark.parametrize(
    ("slot", "key", "reason"),
    [
        (LIST, "a_locked", "marked it locked"),
        (LIST, "b_ordered", "marked it ordered"),
        (LIST, "no-such-key", "no such key"),
        ("no.such.slot", "x", "no such slot"),
    ],
    ids=[
        "locked",
        "ordered",
        "unknown-key",
        "unknown-slot",
    ],
)
def test_what_cannot_be_hidden_stays_and_is_recorded_with_its_reason(
    slot: str, key: str, reason: str, caplog: pytest.LogCaptureFixture
) -> None:
    registry = new_registry()
    with caplog.at_level(logging.WARNING, logger="openartifact_core"):
        load(registry, [DISTRIBUTION, owner(), every_level()], hide={slot: [key]})
    assert keys(registry) == ["a_locked", "b_ordered", "c_hidable", "d_repl"]
    assert registry.hidden(LIST) == []
    assert [(h.slot, h.key) for h in registry.hide_refused] == [(slot, key)]
    assert reason in registry.hide_refused[0].reason
    assert registry.refused == []  # not a refusal of a distribution
    assert f"hides {key!r} in {slot!r}: not applied" in caplog.text


def test_a_locked_member_of_a_group_cannot_be_moved_across_its_group_by_the_layout_order() -> None:
    def register(ctx: DistributionContext) -> None:
        ctx.declare_group(LIST, "bundle", order=50)
        ctx.contribute(LIST, "red", 1, order=1, group="bundle", adapt="locked")
        ctx.contribute(LIST, "blue", 2, order=2, group="bundle", adapt="locked")

    registry = new_registry()
    load(
        registry,
        [owner(), Distribution("grouped", "1", register, needs=("owner",)), maker(x="ordered")],
        layout={LIST: ["blue", "x"]},  # a member is not listable: only the group moves as a whole
    )
    assert keys(registry) == ["x", "red", "blue"]
    registry2 = new_registry()
    load(
        registry2,
        [owner(), Distribution("grouped", "1", register, needs=("owner",)), maker(x="ordered")],
        layout={LIST: ["bundle", "x"]},
    )
    assert keys(registry2) == ["red", "blue", "x"]  # the group moves, together and in its own order


def test_without_hide_nothing_changes() -> None:
    registry = new_registry()
    load(registry, [owner(), every_level()])
    assert registry.hidden(LIST) == [] and registry.hide_refused == []
    assert "hidden by the layout" not in registry.summary()
    assert "adapt" not in registry.describe()["slots"][-1]["contributions"][0]
    assert "hidden" not in registry.describe()


# ── the layout file ──────────────────────────────────────────────────────────────────────────────────────────


def test_the_layout_file_reads_the_hide_section_and_read_layout_stays_the_order(
    tmp_path: Path,
) -> None:
    path = tmp_path / "layout.yaml"
    path.write_text("a.b: [x, y]\nhide:\n  c.d: [z]\n")
    assert read_layout_file(path).order == {"a.b": ["x", "y"]}
    assert read_layout_file(path).hide == {"c.d": ["z"]}
    assert read_layout(path) == {"a.b": ["x", "y"]}
    path.write_text("a.b: [x]\n")
    assert read_layout_file(path).hide == {}


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("hide: [a]\n", "'hide' has to be a mapping"),
        ("hide:\n  s: nope\n", "'s' has to be a list of keys"),
        ("hide:\n  s: [1]\n", "keys of 's' have to be text"),
    ],
)
def test_a_wrong_hide_section_is_a_sentence(tmp_path: Path, text: str, match: str) -> None:
    path = tmp_path / "layout.yaml"
    path.write_text(text)
    with pytest.raises(ValueError, match=match):
        read_layout_file(path)


# ── distribution 0: the locked keys are a decision ───────────────────────────────────────────────────────────


def locked_keys(core: Registry) -> list[tuple[str, str]]:
    return sorted(
        (slot.name, c.key)
        for slot in core.slots()
        if slot.kind == "additive"
        for c in core.contributions(slot.name)
        if c.adapt == "locked"
    )


#: Everything of distribution 0 that is ``locked`` and the reason. Not contributions today, so not here: the STOP banner (markup of base.html) and the Changes/History tabs of the other pages (the artifact dialog,
#: the editors). Changing this list is a decision: say why in the ADR.
LOCKED = [
    ("shell.region.navigation", "main-navigation"),  # holds the way to the settings
    ("shell.region.header", "page-header"),  # holds the sign-out
    ("shell.region.windows", "system"),  # the system's report and the start findings
    ("openartifact.shell.header-tools", "signout"),  # the way out of a session
    ("openartifact.shell.modules", "stop-banner"),  # the STOP banner (ADR-076)
    ("openartifact.shell.modules", "system-overlay"),  # the system window with the start findings
    ("openartifact.nav", "settings"),
    ("openartifact.nav/settings", "credentials"),
    ("http.routers", "secrets"),
    ("http.routers", "credentials"),
    ("http.routers", "sessions"),
    ("http.routers", "session-check"),  # a page asks it whether its session has ended (ADR-194)
    ("http.routers", "security-events"),
    ("http.routers", "startup-findings"),
    ("http.routers", "system"),
    ("app.services", "security_log"),
    ("app.services", "startup_findings"),
    ("app.services", "secret_store"),
    ("app.services", "credentials"),
    ("app.services", "oidc"),
    ("app.services", "sessions"),
    (
        "mcp.gate",
        "api-token",
    ),  # the API token in front of the MCP server: the core serves nothing without a gate (addendum 28)
    (CREDENTIALS_SECTIONS, "credentials"),
    (
        EDITOR_TOOLBAR,
        "publication",
    ),  # the mark of the draft's state: where the versions (the trail of what was published) are reached
    *[
        (EDITOR_WINDOWS, key) for key in EDITOR_WINDOW_KEYS
    ],  # the dialogs the editor's script finds by id: it cannot work without one
    # the client slots of the editor: whose settings the window shows, the kind's own register of the node window, and the second one
    ("openartifact.editor.inspector-panels", "title"),
    ("openartifact.editor.inspector-panels", "settings"),
    ("openartifact.editor.node-window-tabs", "main"),
    ("openartifact.editor.node-window-tabs", "settings"),
    # what the system ended and what the start found (addendum 25), and the checks of distribution 0 that make the startup findings
    (SYSTEM_SECTIONS, "executions"),
    (SYSTEM_SECTIONS, "findings"),
    (SYSTEM_FINDINGS, "unknown-settings"),
    (SYSTEM_FINDINGS, "security"),
    (SYSTEM_FINDINGS, "runner-directory"),
    (SYSTEM_FINDINGS, "distributions-refused"),
    (SYSTEM_FINDINGS, "layout-hide"),
    # the trail of what was published and where the agent is used; and, in every list, the trail of versions and the audit trail
    (AGENT_TABS, "versions"),
    (LIST_TABS, "pipelines.versions"),
    (LIST_TABS, "pipelines.changes"),
    (LIST_TABS, "actions.versions"),
    (LIST_TABS, "actions.changes"),
    (LIST_TABS, "guards.versions"),
    (LIST_TABS, "guards.changes"),
    (LIST_TABS, "agents.versions"),
    (LIST_TABS, "agents.changes"),
    # the History tab of the artifact dialog: the executions and the audit trail of the card (addendum 29)
    ("openartifact.artifact-dialog.tabs", "history"),
]
HIDABLE = [
    ("openartifact.nav", "board"),
    ("openartifact.nav", "pipeline"),
    ("openartifact.nav", "executions"),
    ("openartifact.nav", "div-assistant"),
    ("openartifact.nav", "assistant"),
    ("openartifact.nav/pipeline", "actions"),
    ("openartifact.nav/pipeline", "guards"),
    ("openartifact.nav/pipeline", "agents"),
    ("openartifact.nav/settings", "providers"),
    ("openartifact.nav/settings", "personal"),
    ("shell.region.panels", "assistant"),  # the assistant's panel; its user interface only
    ("openartifact.shell.header-tools", "language"),
    ("openartifact.shell.header-tools", "theme"),
    (
        "openartifact.shell.modules",
        "notifications",
    ),  # the boxes at the bottom right; the events and the API stay
    ("openartifact.shell.modules", "assistant"),  # its user interface only, the API stays
    (TABS_SLOT, "storage"),
    (TABS_SLOT, "execution"),
    (TABS_SLOT, "runtimes"),
    (TABS_SLOT, "assistant"),
    (SETTINGS_SECTIONS, "storage-database"),
    (SETTINGS_SECTIONS, "handbook"),
    *[
        (EDITOR_TOOLBAR, key)
        for key in ("all", "back", "zoom-out", "zoom-label", "zoom-in", "zoom-fit")
    ],
    ("openartifact.editor.tabs", "dry-run"),  # the Trigger's Dry run register
    ("openartifact.editor.tabs", "mock"),  # the Mock register, the pencil and the pin of a node
    (
        "openartifact.editor.tabs",
        "observe",
    ),  # the observe mode: the eye in the corner of the canvas and its part of the Dry run
    *[
        (CANVAS_MENU, key) for key in ("rename", "copy", "cut", "duplicate", "guard")
    ],  # the keys of the shortcuts stay
    # the list pages' panels tolerate a tab that is not there (the panel opens the first one that is)
    (LIST_TABS, "pipelines.graph"),
    (LIST_TABS, "pipelines.usage"),
    (LIST_TABS, "actions.graph"),
    (LIST_TABS, "actions.usage"),
    (LIST_TABS, "guards.usage"),
    (LIST_TABS, "guards.preview"),
    (LIST_TABS, "agents.usage"),
    # the editor shows it only while its option is on, so its script does without it
    (AGENT_SECTIONS, "quick-test"),
    # the board (ADR-131, addendum 27): nothing is locked (it shows neither the audit trail nor permissions); what the page script tolerates
    # missing is hidable: the page reads each plan and builds a window only when its element is there
    ("openartifact.board.toolbar", "add-lane"),
    ("openartifact.board.menu", "fields"),
    ("openartifact.board.menu", "reorder-lanes"),
    ("openartifact.board.menu", "archive"),
    ("openartifact.board.card-parts", "chips"),
    ("openartifact.board.card-parts", "marks"),
    (
        "openartifact.board.card-actions",
        "delete",
    ),  # the bin on a card and the Delete key with it; the dialog's own delete is not part of it
    ("openartifact.board.lane-tools", "rename"),
    ("openartifact.board.lane-tools", "delete"),
    ("openartifact.board.windows", "fields"),
    # the artifact dialog and the card rules (ADR-131, addendum 29): the labels and the notes of the last save are drawn only when a card has them, the
    # panes of the card rules draw into an element of their own when their tab is gone; the tabs of the dialog and the rules tab are what the scripts need
    ("openartifact.artifact-dialog.sections", "labels"),
    ("openartifact.artifact-dialog.sections", "warning"),
    ("openartifact.card-rules.tabs", "states"),
    ("openartifact.card-rules.tabs", "labels"),
    ("openartifact.card-rules.tabs", "sorting"),
    ("openartifact.card-rules.tabs", "header"),
]


def at_level(core: Registry, level: str) -> list[tuple[str, str]]:
    return [
        (slot.name, c.key)
        for slot in core.slots()
        if slot.kind == "additive"
        for c in core.contributions(slot.name)
        if c.adapt == level
    ]


def test_the_locked_and_the_hidable_keys_of_distribution_0_are_these_lists() -> None:
    core = build_core()
    assert sorted(at_level(core, "locked")) == sorted(LOCKED)
    assert sorted(at_level(core, "hidable")) == sorted(HIDABLE)
    assert at_level(core, "replaceable") == []


def test_no_layout_can_hide_a_locked_key_of_distribution_0() -> None:
    hide: dict[str, list[str]] = {}
    for slot, key in LOCKED:
        hide.setdefault(slot, []).append(key)
    core = build_core(hide=hide)
    assert sorted(at_level(core, "locked")) == sorted(LOCKED)
    assert len(core.hide_refused) == len(LOCKED)
    assert core.hidden(NAV_SLOT) == []


# ── the page ─────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def start(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Generator[Callable[..., TestClient], None, None]:
    def make(layout: str = "", *found: Distribution) -> TestClient:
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


def findings(client: TestClient) -> list[dict[str, Any]]:
    response = client.get(FINDINGS)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def test_a_hidden_nav_entry_and_a_hidden_personal_settings_tab_are_gone_from_the_page(
    start: Callable[..., TestClient],
) -> None:
    plain = start()
    assert 'href="/executions"' in plain.get("/").text
    assert TABS.findall(plain.get("/settings/personal").text) == [
        "general",
        "storage",
        "execution",
        "runtimes",
        "assistant",
    ]
    assert findings(plain) == []

    client = start(f"hide:\n  {NAV_SLOT}: [executions]\n  {TABS_SLOT}: [storage, assistant]\n")
    assert 'href="/executions"' not in client.get("/").text
    page = client.get("/settings/personal").text
    assert TABS.findall(page) == ["general", "execution", "runtimes"]
    assert PANELS.findall(page) == ["general", "execution", "runtimes"]
    assert findings(client) == []  # applied hides are no finding
    # UI only: the API behind a hidden page is untouched
    assert client.get("/api/settings/storage").status_code == 200
    assert client.get("/executions").status_code == 200


def test_a_hide_of_a_locked_ordered_or_unknown_key_changes_nothing_and_is_a_warning_finding(
    start: Callable[..., TestClient],
) -> None:
    client = start(
        f"hide:\n  {NAV_SLOT}: [settings, nothing-here]\n  {NAV_SLOT}/settings: [credentials]\n"
        f"  {TABS_SLOT}: [general]\n"
    )
    settings_page = client.get("/settings/personal").text
    assert 'href="/settings/credentials"' in settings_page
    assert 'href="/settings/providers"' in settings_page  # the settings entry
    assert TABS.findall(settings_page)[0] == "general"
    rows = [f for f in findings(client) if f["code"] == "layout_hide_refused"]
    assert sorted(r["subject"] for r in rows) == sorted(
        [
            f"{NAV_SLOT} settings",
            f"{NAV_SLOT} nothing-here",
            f"{NAV_SLOT}/settings credentials",
            f"{TABS_SLOT} general",
        ]
    )
    assert {r["severity"] for r in rows} == {"warning"}
    assert "which is not applied" in rows[0]["message"]


def test_a_distribution_with_each_level_is_hidden_as_far_as_it_allows(
    start: Callable[..., TestClient],
) -> None:
    def register(ctx: DistributionContext) -> None:
        from openartifact.navmodel import NavLinkEntry

        for key, level in (
            ("n-locked", "locked"),
            ("n-ordered", "ordered"),
            ("n-hidable", "hidable"),
        ):
            ctx.contribute(
                NAV_SLOT, key, NavLinkEntry(key, "board", f"/{key}"), order=950, adapt=level
            )

    notes = Distribution("notes", "0.1", register, needs=("openartifact",))
    client = start(f"hide:\n  {NAV_SLOT}: [n-locked, n-ordered, n-hidable]\n", notes)
    page = client.get("/").text
    assert 'href="/n-locked"' in page and 'href="/n-ordered"' in page
    assert 'href="/n-hidable"' not in page
    subjects = {f["subject"] for f in findings(client) if f["code"] == "layout_hide_refused"}
    assert subjects == {f"{NAV_SLOT} n-locked", f"{NAV_SLOT} n-ordered"}


def test_the_text_of_the_registry_shows_levels_and_hides() -> None:
    core = build_core(hide={NAV_SLOT: ["executions", "settings"]})
    text = format_tree(core.describe(adaptation=True))
    assert "settings  order 400" in text and "[locked]" in text
    assert "[hidable]" in text
    assert "hidden by the layout" in text and "layout hides not applied" in text
    assert f"{NAV_SLOT} settings: its maker marked it locked" in text
    # the JSON schema (the API's) does not change
    assert "hidden" not in core.describe()
    assert all("adapt" not in c for s in core.describe()["slots"] for c in s["contributions"])
