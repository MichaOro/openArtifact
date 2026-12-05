"""The layout file arranges only the slots declared arrangeable: the slots of the user interface. An entry of the file (an order or a
hide) for any other slot is not applied and is a startup finding; the order number a distribution gives at ``contribute`` keeps
ordering every slot."""

from __future__ import annotations

from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.distribution import build_core
from openartifact_core import (
    Distribution,
    DistributionContext,
    Registry,
    format_tree,
    load,
    new_registry,
)
from openartifact_core.regions import REGION_META

FINDINGS = "/api/startup-findings"
NOT_ARRANGEABLE = "the slot is not arrangeable"

#: Every slot of distribution 0 the layout file may arrange (order and hide). A slot that is not in this list is not arrangeable;
#: adding one is a decision (it has to be a slot of the user interface whose order is presentational only).
ARRANGEABLE = [
    # the shell regions of the core
    "shell.region.navigation",
    "shell.region.header",
    "shell.region.panels",
    "shell.region.windows",
    # the navigation and the slots below its entries
    "openartifact.nav",
    "openartifact.nav/board",
    "openartifact.nav/pipeline",
    "openartifact.nav/executions",
    "openartifact.nav/settings",
    "openartifact.nav/pipeline/actions",
    "openartifact.nav/pipeline/guards",
    "openartifact.nav/pipeline/agents",
    "openartifact.nav/settings/providers",
    "openartifact.nav/settings/credentials",
    "openartifact.nav/settings/personal",
    # the rail of the artifact dialog
    "openartifact.artifact-dialog.rail.fields",
    "openartifact.artifact-dialog.rail.custom",
    "openartifact.artifact-dialog.rail.actions",
    # the page regions (declare_region), the header tools and the global shell modules among them
    "openartifact.shell.header-tools",
    "openartifact.shell.modules",
    "openartifact.settings.tabs",
    "openartifact.settings.sections",
    "openartifact.providers.sections",
    "openartifact.providers.row-actions",
    "openartifact.credentials.sections",
    "openartifact.executions.summary",
    "openartifact.executions.filters",
    "openartifact.executions.columns",
    "openartifact.executions.row-actions",
    "openartifact.execution-flow.panels",
    "openartifact.editor.toolbar",
    "openartifact.editor.windows",
    "openartifact.editor.tabs",
    "openartifact.editor.inspector-panels",
    "openartifact.editor.node-window-tabs",
    "openartifact.editor.canvas-menu",
    "openartifact.lists.tabs",
    "openartifact.lists.columns",
    "openartifact.lists.row-actions",
    "openartifact.agent-editor.tabs",
    "openartifact.agent-editor.sections",
    "openartifact.board.toolbar",
    "openartifact.board.menu",
    "openartifact.board.card-parts",
    "openartifact.board.card-actions",
    "openartifact.board.lane-tools",
    "openartifact.board.windows",
    "openartifact.artifact-dialog.tabs",
    "openartifact.artifact-dialog.sections",
    "openartifact.artifact-dialog.footer",
    "openartifact.card-rules.tabs",
    "openartifact.artifact-fields.field-types",
    "openartifact.system.sections",
]


def order_of(core: Registry, slot: str) -> list[str]:
    return [c.key for c in core.contributions(slot)]


# ── the registry ─────────────────────────────────────────────────────────────────────────────────────────────


def test_the_arrangeable_slots_of_distribution_0_are_this_list() -> None:
    core = build_core()
    assert sorted(s.name for s in core.slots() if s.arrangeable) == sorted(ARRANGEABLE)
    # every page region is arrangeable; nothing else is unless it is in the list
    regions = {s.name for s in core.slots() if REGION_META in s.meta}
    assert regions <= set(ARRANGEABLE)


@pytest.mark.parametrize(
    ("slot", "listed"),
    [
        ("http.middleware", ["audit-trail", "access-gate"]),
        ("app.services", ["engine"]),
        ("lifecycle.steps", ["recover"]),
    ],
)
def test_an_order_for_a_slot_that_is_not_arrangeable_is_not_applied_and_recorded(
    slot: str, listed: list[str]
) -> None:
    plain = order_of(build_core(), slot)
    assert plain[: len(listed)] != listed  # the layout would change the order
    core = build_core(layout={slot: listed})
    assert order_of(core, slot) == plain
    assert [(r.slot, r.key, r.section) for r in core.hide_refused] == [(slot, "", "order")]
    assert NOT_ARRANGEABLE in core.hide_refused[0].reason
    assert core.layout_ignored == []
    text = format_tree(core.describe(adaptation=True))
    assert "layout orders not applied" in text and f"  {slot}: {NOT_ARRANGEABLE}" in text
    assert "layout orders not applied: 1" in core.summary()


def test_a_hide_for_a_slot_that_is_not_arrangeable_is_not_applied_even_for_a_hidable_key() -> None:
    def register(ctx: DistributionContext) -> None:
        ctx.declare_additive("plain.list", description="a list that is not arrangeable")
        ctx.contribute("plain.list", "a", 1, order=10, adapt="hidable")
        ctx.contribute("plain.list", "b", 2, order=20, adapt="hidable")

    registry = new_registry()
    load(
        registry,
        [Distribution("plain", "1", register)],
        layout={"plain.list": ["b"]},
        hide={"plain.list": ["a"], "http.middleware": ["audit-trail"]},
    )
    assert order_of(registry, "plain.list") == ["a", "b"]
    assert registry.hidden("plain.list") == []
    assert {(r.slot, r.key, r.section) for r in registry.hide_refused} == {
        ("plain.list", "a", "hide"),
        ("http.middleware", "audit-trail", "hide"),
        ("plain.list", "", "order"),
    }
    assert all(NOT_ARRANGEABLE in r.reason for r in registry.hide_refused)


def test_a_slot_declared_arrangeable_is_arranged_and_its_nested_slots_too() -> None:
    def register(ctx: DistributionContext) -> None:
        ctx.declare_additive("ui.list", description="a list", arrangeable=True)
        ctx.contribute("ui.list", "a", 1, order=10, adapt="hidable")
        ctx.contribute("ui.list", "b", 2, order=20)
        ctx.contribute("ui.list", "c", 3, order=30)
        ctx.declare_nested("ui.list", "b")
        ctx.contribute("ui.list/b", "x", 1, order=10)
        ctx.contribute("ui.list/b", "y", 2, order=20)

    registry = new_registry()
    load(
        registry,
        [Distribution("ui", "1", register)],
        layout={"ui.list": ["c"], "ui.list/b": ["y"]},
        hide={"ui.list": ["a"]},
    )
    assert order_of(registry, "ui.list") == ["c", "b"]
    assert order_of(registry, "ui.list/b") == ["y", "x"]
    assert registry.hide_refused == []
    text = format_tree(registry.describe(adaptation=True))
    assert "ui.list  [additive, owner ui]  [arrangeable]" in text
    assert "arrangeable" not in str(registry.describe())  # the JSON schema keeps its shape


def test_the_order_number_still_orders_a_slot_that_is_not_arrangeable() -> None:
    def register(ctx: DistributionContext) -> None:
        ctx.declare_additive("plain.list")
        ctx.contribute("plain.list", "late", 1, order=20)
        ctx.contribute("plain.list", "early", 2, order=10)

    registry = new_registry()
    load(registry, [Distribution("plain", "1", register)])
    assert order_of(registry, "plain.list") == ["early", "late"]
    assert registry.hide_refused == []


# ── the application: a layout file that orders slots that are not arrangeable ─────────────────────────────────


@pytest.fixture
def start(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Generator[Callable[[str], TestClient], None, None]:
    def make(layout: str) -> TestClient:
        monkeypatch.setattr("openartifact.distribution.discover", lambda group: [])
        monkeypatch.chdir(migrated_settings.data_dir)
        path = tmp_path / "layout.yaml"
        path.write_text(layout)
        client = TestClient(_create_app(migrated_settings.model_copy(update={"layout": str(path)})))
        client.__enter__()
        started.append(client)
        return client

    started: list[TestClient] = []
    yield make
    for client in reversed(started):
        client.__exit__(None, None, None)


def refused_rows(client: TestClient) -> list[dict[str, Any]]:
    response = client.get(FINDINGS)
    assert response.status_code == 200, response.text
    return [r for r in response.json() if r["code"] == "layout_hide_refused"]


@pytest.mark.parametrize(
    ("slot", "listed"),
    [
        ("http.middleware", ["audit-trail", "access-gate"]),
        ("app.services", ["engine"]),
        ("lifecycle.steps", ["recover"]),
    ],
    ids=["middleware", "services", "lifecycle"],
)
def test_a_layout_file_that_orders_a_slot_that_is_not_arrangeable_leaves_the_order_and_the_app_starts_with_a_finding(
    start: Callable[[str], TestClient], slot: str, listed: list[str]
) -> None:
    plain = start("")
    assert refused_rows(plain) == []  # an empty layout file: nothing to report
    client = start(f"{slot}: [{', '.join(listed)}]\n")
    assert client.get("/").status_code == 200
    core = client.app.state.core  # type: ignore[attr-defined]
    assert order_of(core, slot) == order_of(plain.app.state.core, slot)  # type: ignore[attr-defined]
    stack = [m.cls for m in client.app.user_middleware]  # type: ignore[attr-defined]
    assert stack == [m.cls for m in plain.app.user_middleware]  # type: ignore[attr-defined]
    rows = refused_rows(client)
    assert [(r["subject"], r["severity"]) for r in rows] == [(slot, "warning")]
    assert rows[0]["message"] == (
        f"The layout file orders {slot}, which is not applied: {NOT_ARRANGEABLE}; "
        "the layout file arranges only the slots of the user interface"
    )
