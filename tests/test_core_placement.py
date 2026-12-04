"""Other distributions put entries among the entries of the application's main navigation, and below one of them; the order
is the same for the same set of distributions, and a layout of the installation can set it (ADR-131). The distributions here are
made inside the test and are never shipped."""

from __future__ import annotations

import itertools
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.distribution import NAV_SLOT, build_core
from openartifact.navmodel import NavLinkEntry
from openartifact.web.navigation import build_registry
from openartifact_core import Distribution, DistributionContext, Registry, load, new_registry


def adds(
    name: str = "extra",
    *,
    needs: tuple[str, ...] = ("openartifact",),
    order: int = 250,
    key: str = "notes",
    slot: str = NAV_SLOT,
) -> Distribution:
    """A distribution that adds one page to ``slot`` and one below Board."""

    def register(ctx: DistributionContext) -> None:
        ctx.contribute(slot, key, NavLinkEntry(key, "board", f"/{key}"), order=order)
        ctx.contribute(
            f"{NAV_SLOT}/board", f"{key}-sub", NavLinkEntry(f"{key}-sub", "board", f"/{key}-sub")
        )

    return Distribution(name, "0.1", register, needs=needs)


def sidebar_keys(core: Registry) -> list[str]:
    return [i.key for i in build_registry(core).build_sidebar()]


def board_children(core: Registry) -> list[str]:
    return [c.key for c in build_registry(core).build_sidebar()[0].children]  # type: ignore[union-attr]


def test_an_entry_goes_between_board_and_pipeline_and_one_below_board() -> None:
    core = build_core([adds()])  # the number 250 lies between Pipeline (200) and Executions (300)
    assert core.refused == []
    assert sidebar_keys(core) == [
        "board",
        "pipeline",
        "notes",
        "executions",
        "settings",
        "div-assistant",
        "assistant",
    ]
    core = build_core([adds(order=150)])  # between Board (100) and Pipeline (200)
    assert sidebar_keys(core)[:3] == ["board", "notes", "pipeline"]
    assert board_children(core) == ["notes-sub"]
    navigation = build_registry(core)
    assert navigation.active_key("/notes/x") == "notes"
    assert navigation.active_key("/notes-sub") == "notes-sub"
    contributions = {c.key: c for c in core.contributions(NAV_SLOT)}
    assert contributions["notes"].distribution == "extra"
    assert contributions["board"].distribution == "openartifact"


def test_without_the_application_the_distribution_is_refused_and_leaves_nothing() -> None:
    core = new_registry()
    load(core, [adds()])
    assert [r.name for r in core.refused] == ["extra"]
    assert "needs openartifact, which is not installed" in core.refused[0].reason
    assert not core.has_slot(NAV_SLOT) and not core.has_slot(f"{NAV_SLOT}/board")


def test_without_saying_it_needs_the_application_the_distribution_is_refused() -> None:
    core = build_core([adds(needs=())])
    assert [r.name for r in core.refused] == ["extra"]
    # by name "extra" comes before "openartifact": its slot is not there yet, which is what a missing need looks like
    assert "the slot 'openartifact.nav' does not exist" in core.refused[0].reason
    assert "name it in needs" in core.refused[0].reason
    assert sidebar_keys(core) == sidebar_keys(build_core())


def test_a_slot_that_is_not_there_refuses_the_distribution() -> None:
    core = build_core([adds(slot="openartifact.no-such-slot")])
    assert [r.name for r in core.refused] == ["extra"]
    assert "the slot 'openartifact.no-such-slot' does not exist" in core.refused[0].reason
    assert board_children(core) == []  # what it did before the failure is taken back


def test_the_application_alone_keeps_its_own_numbers() -> None:
    core = build_core()
    assert [(c.key, c.order) for c in core.contributions(NAV_SLOT)][:4] == [
        ("board", 100),
        ("pipeline", 200),
        ("executions", 300),
        ("settings", 400),
    ]
    assert not core.layout_ignored


def test_two_distributions_with_the_same_number_give_the_same_menu_in_every_discovery_order() -> (
    None
):
    first, second = (
        adds("alpha", key="from-alpha", order=150),
        adds("omega", key="from-omega", order=150),
    )
    seen = set()
    for order in itertools.permutations([first, second]):
        core = build_core(list(order))
        assert core.refused == []
        seen.add(
            (
                tuple(sidebar_keys(core)),
                tuple(d.name for d in core.loaded),
                tuple(board_children(core)),
            )
        )
    assert len(seen) == 1
    ((keys, names, children),) = seen
    assert keys[:4] == (
        "board",
        "from-alpha",
        "from-omega",
        "pipeline",
    )  # the same number: distribution name decides
    assert names == ("openartifact", "alpha", "omega")
    assert children == ("from-alpha-sub", "from-omega-sub")


def test_the_layout_wins_and_unknown_keys_are_ignored() -> None:
    layout = {
        f"{NAV_SLOT}": ["settings", "no-such-entry", "notes"],
        f"{NAV_SLOT}/board": ["notes-sub"],
        "no.such.slot": ["x"],
    }
    core = build_core([adds(order=990)], layout=layout)
    assert sidebar_keys(core)[:5] == ["settings", "notes", "board", "pipeline", "executions"]
    sources = {
        c["key"]: c["source"]
        for s in core.describe()["slots"]
        if s["name"] == NAV_SLOT
        for c in s["contributions"]
    }
    assert sources["settings"] == sources["notes"] == "layout"
    assert sources["board"] == "number"
    assert {(i["slot"], i["key"]) for i in core.describe()["layout_ignored"]} == {
        (NAV_SLOT, "no-such-entry"),
        ("no.such.slot", ""),
    }


def test_a_layout_file_orders_the_pages_through_the_setting(
    migrated_settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = tmp_path / "layout.yaml"
    file.write_text(f"{NAV_SLOT}: [executions, board]\nnothing.there: [x]\n")
    monkeypatch.setattr("openartifact.distribution.discover", lambda group: [adds(order=150)])
    settings = migrated_settings.model_copy(update={"layout": str(file)})
    with TestClient(_create_app(settings)) as client:
        page = client.get("/").text
        assert (
            page.index('href="/executions"')
            < page.index('href="/"')
            < page.index('href="/pipelines"')
        )
        tree = client.get("/api/system/registry").json()
    nav = next(s for s in tree["slots"] if s["name"] == NAV_SLOT)
    assert [(c["key"], c["source"]) for c in nav["contributions"]][:3] == [
        ("executions", "layout"),
        ("board", "layout"),
        ("notes", "number"),
    ]
    assert tree["layout_ignored"] == [{"slot": "nothing.there", "key": ""}]


def test_a_layout_file_that_cannot_be_read_is_logged_and_ignored(
    migrated_settings: Settings, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    file = tmp_path / "layout.yaml"
    file.write_text("- not\n- a mapping\n")
    settings = migrated_settings.model_copy(update={"layout": str(file)})
    with TestClient(_create_app(settings)) as client:
        assert [
            c["key"]
            for s in client.get("/api/system/registry").json()["slots"]
            if s["name"] == NAV_SLOT
            for c in s["contributions"]
        ][:2] == ["board", "pipeline"]
    assert any("has to be a mapping" in str(r.exc_info[1]) for r in caplog.records if r.exc_info)


def a_group_of_pages(number: int) -> Distribution:
    def register(ctx: DistributionContext) -> None:
        ctx.declare_group(NAV_SLOT, "bundle", order=number)
        for key, inner in (("red", 2), ("blue", 1)):
            ctx.contribute(
                NAV_SLOT,
                key,
                NavLinkEntry(key, "plug", f"/{key}"),
                order=inner,
                group="bundle",
            )

    return Distribution("alpha", "0.1", register, needs=("openartifact",))


def test_a_group_of_pages_stays_together_against_a_single_entry_with_the_same_number() -> None:
    seen = set()
    for order in itertools.permutations(
        [a_group_of_pages(250), adds("omega", key="single", order=250)]
    ):
        core = build_core(list(order))
        assert core.refused == []
        seen.add(tuple(sidebar_keys(core)))
    assert (
        seen
        == {
            (
                "board",
                "pipeline",
                "blue",  # the group (distribution "alpha") before the single entry "single" (distribution "omega")
                "red",
                "single",
                "executions",
                "settings",
                "div-assistant",
                "assistant",
            )
        }
    )
    nav = next(s for s in core.describe()["slots"] if s["name"] == NAV_SLOT)
    assert [(c["key"], c["group"]) for c in nav["contributions"]][2:4] == [
        ("blue", "bundle"),
        ("red", "bundle"),
    ]
    assert [(g["key"], g["source"]) for g in nav["groups"]] == [("bundle", "tie-break")]
