"""The core (ADR-131): slots, the loading of distributions in dependency order, and what is refused. Distributions here are
made for the test; none of them is the application's."""

from __future__ import annotations

import itertools
import logging
from collections.abc import Callable

import pytest

from openartifact.navmodel import NavigationError, NavigationRegistry, NavLinkEntry
from openartifact_core import (
    CORE_API_VERSION,
    Distribution,
    DistributionContext,
    Registry,
    RegistryError,
    accepts_core,
    load,
    new_registry,
)
from openartifact_core.shell import REGIONS, region_slot

PANELS = region_slot("panels")
NAV = "nav.main"  # the slot of a test distribution called ``nav``


def dist(
    name: str,
    register: Callable[[DistributionContext], None] | None = None,
    *,
    needs: tuple[str, ...] = (),
    core: str = ">=1.0,<2",
    version: str = "1.0",
) -> Distribution:
    return Distribution(name, version, register or (lambda ctx: None), core=core, needs=needs)


def loaded(registry: Registry) -> list[str]:
    return [d.name for d in registry.loaded]


def refused(registry: Registry) -> dict[str, str]:
    return {r.name: r.reason for r in registry.refused}


# ── the version of the contract ──────────────────────────────────────


@pytest.mark.parametrize(
    ("requirement", "version", "expected"),
    [
        (">=1.0,<2", "1.0", True),
        (">=1.0,<2", "1.9", True),
        (">=1.0,<2", "2.0", False),
        (">=1.1", "1.0", False),
        ("==1", "1.0", True),
        ("", "7.3", True),
        ("!=1.0", "1.0", False),
        (">0.9", "1.0", True),
        ("<=1.0", "1.0", True),
    ],
)
def test_a_core_range(requirement: str, version: str, expected: bool) -> None:
    assert accepts_core(requirement, version) is expected


def test_the_contract_is_at_1_1_and_the_default_range_still_accepts_it() -> None:
    """Since 1.0 the core gained slots (services, commands, MCP, events) and the argument ``adapt``: additions, so the minor number
    rose once. A distribution that keeps the default range is still loaded."""
    assert CORE_API_VERSION == "1.1"
    default = Distribution("x", "1", lambda ctx: None).core
    assert default == ">=1.0,<2"
    assert accepts_core(default, CORE_API_VERSION)


def test_a_range_that_cannot_be_read_is_an_error() -> None:
    with pytest.raises(ValueError, match="not a version range"):
        accepts_core("about 1")
    with pytest.raises(ValueError, match="not a version"):
        accepts_core(">=one")


# ── additive slots ───────────────────────────────────────────────────


def test_an_additive_slot_orders_by_order_then_by_arrival_and_records_who_made_it() -> None:
    registry = new_registry()

    def a(ctx: DistributionContext) -> None:
        ctx.contribute(PANELS, "late", "x", order=20)
        ctx.contribute(PANELS, "tie-1", "x", order=10)

    def b(ctx: DistributionContext) -> None:
        ctx.contribute(PANELS, "tie-2", "x", order=10)
        ctx.contribute(PANELS, "first", "x", order=1)

    load(registry, [dist("a", a), dist("b", b)])
    got = [(c.key, c.distribution) for c in registry.contributions(PANELS)]
    assert got == [("first", "b"), ("tie-1", "a"), ("tie-2", "b"), ("late", "a")]


def test_a_duplicate_key_is_refused_and_names_the_first_maker(
    caplog: pytest.LogCaptureFixture,
) -> None:
    registry = new_registry()
    registry.contribute(PANELS, "k", 1, distribution="a")
    with pytest.raises(
        RegistryError, match=r"key 'k' is in the slot 'shell.region.panels' already.*'a'"
    ):
        registry.contribute(PANELS, "k", 2, distribution="b")


def test_a_distribution_that_makes_a_duplicate_is_refused_whole_and_the_first_stays() -> None:
    registry = new_registry()

    def first(ctx: DistributionContext) -> None:
        ctx.contribute(PANELS, "k", 1)

    def second(ctx: DistributionContext) -> None:
        ctx.contribute(PANELS, "mine", 2)
        ctx.contribute(PANELS, "k", 3)  # taken

    load(registry, [dist("a", first), dist("b", second)])
    assert loaded(registry) == ["a"]
    assert "already" in refused(registry)["b"]
    assert [c.key for c in registry.contributions(PANELS)] == ["k"]


def test_a_slot_has_to_exist_and_to_be_of_the_kind() -> None:
    registry = new_registry()
    with pytest.raises(RegistryError, match="does not exist"):
        registry.contribute("nowhere", "k", 1, distribution="a")
    registry.declare_replaceable("one", owner="a")
    with pytest.raises(RegistryError, match="is replaceable, not additive"):
        registry.contribute("one", "k", 1, distribution="a")
    with pytest.raises(RegistryError, match="is additive, not replaceable"):
        registry.replace(PANELS, 1, distribution="a")
    with pytest.raises(RegistryError, match="declared already"):
        registry.declare_additive(PANELS, owner="a")


def test_a_distribution_declares_a_slot_of_its_own_and_others_fill_it() -> None:
    registry = new_registry()
    load(
        registry,
        [
            dist("owner", lambda c: c.declare_additive("owner.list", description="a list")),
            dist("filler", lambda c: c.contribute("owner.list", "x", 1), needs=("owner",)),
        ],
    )
    slot = next(s for s in registry.slots() if s.name == "owner.list")
    assert (slot.owner, slot.kind) == ("owner", "additive")
    assert [(c.key, c.distribution) for c in registry.contributions("owner.list")] == [
        ("x", "filler")
    ]


# ── replaceable slots ────────────────────────────────────────────────


def test_a_replaceable_slot_gives_the_default_until_it_is_replaced() -> None:
    registry = new_registry()
    registry.declare_replaceable("brand", owner="core", default="plain")
    provider = registry.provider("brand")
    assert provider is not None
    assert (provider.value, provider.distribution) == ("plain", "core")
    load(registry, [dist("a", lambda c: c.replace("brand", "fancy"))])
    provider = registry.provider("brand")
    assert provider is not None
    assert (provider.value, provider.distribution) == ("fancy", "a")


def test_a_replaceable_slot_without_a_default_has_no_provider() -> None:
    registry = new_registry()
    registry.declare_replaceable("brand", owner="core")
    assert registry.provider("brand") is None


def test_two_replacers_are_refused_clearly_and_the_second_leaves_nothing() -> None:
    registry = new_registry()
    registry.declare_replaceable("brand", owner="core", default="plain")
    load(
        registry,
        [
            dist("a", lambda c: c.replace("brand", "one")),
            dist("b", lambda c: c.replace("brand", "two")),
        ],
    )
    assert loaded(registry) == ["a"]
    assert "replaced already by 'a'" in refused(registry)["b"]
    provider = registry.provider("brand")
    assert provider is not None
    assert provider.value == "one"


# ── loading ──────────────────────────────────────────────────────────


def test_dependencies_load_first_and_the_rest_by_name() -> None:
    registry = new_registry()
    load(
        registry,
        [
            dist("c", needs=("b",)),
            dist("a"),
            dist("b", needs=("a",)),
            dist("d"),
        ],
    )
    assert loaded(registry) == ["a", "b", "c", "d"]


def test_the_load_order_is_by_name_inside_the_dependencies() -> None:
    registry = new_registry()
    load(registry, [dist(n) for n in ["m", "z", "a", "q"]])
    assert loaded(registry) == ["a", "m", "q", "z"]


def test_a_missing_dependency_refuses_it_and_what_needs_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    registry = new_registry()
    with caplog.at_level(logging.WARNING, logger="openartifact_core"):
        load(registry, [dist("a", needs=("ghost",)), dist("b", needs=("a",)), dist("c")])
    assert loaded(registry) == ["c"]
    assert "needs ghost, which is not installed" in refused(registry)["a"]
    assert "needs a, which was refused" in refused(registry)["b"]
    assert any("ghost" in r.getMessage() for r in caplog.records)


def test_a_cycle_is_refused_and_does_not_stop_the_others() -> None:
    registry = new_registry()
    load(
        registry,
        [
            dist("a", needs=("b",)),
            dist("b", needs=("c",)),
            dist("c", needs=("a",)),
            dist("d", needs=("a",)),
            dist("free"),
        ],
    )
    assert loaded(registry) == ["free"]
    reasons = refused(registry)
    assert "a cycle of needs: a -> b -> c -> a" in reasons["a"]
    assert "a cycle of needs" in reasons["b"]
    assert "a cycle of needs" in reasons["c"]
    assert "needs a, which was refused" in reasons["d"]


def test_a_distribution_that_needs_itself_is_a_cycle() -> None:
    registry = new_registry()
    load(registry, [dist("a", needs=("a",))])
    assert "a cycle of needs: a -> a" in refused(registry)["a"]


def test_an_incompatible_core_is_refused() -> None:
    registry = new_registry()
    load(registry, [dist("old", core=">=0.1,<1"), dist("new", core=">=9")])
    assert loaded(registry) == []
    assert f"this is core {CORE_API_VERSION}" in refused(registry)["old"]
    assert "'>=9'" in refused(registry)["new"]
    registry2 = new_registry()
    load(registry2, [dist("a", core=">=2")], core_version="2.1")
    assert loaded(registry2) == ["a"]


def test_an_unreadable_core_range_is_refused() -> None:
    registry = new_registry()
    load(registry, [dist("a", core="whatever")])
    assert "its core range cannot be read" in refused(registry)["a"]


def test_a_failing_register_is_rolled_back_and_the_others_stay(
    caplog: pytest.LogCaptureFixture,
) -> None:
    registry = new_registry()
    registry.declare_replaceable("brand", owner="core", default="plain")

    def good(ctx: DistributionContext) -> None:
        ctx.contribute(PANELS, "good", 1)

    def bad(ctx: DistributionContext) -> None:
        ctx.declare_additive("bad.list")
        ctx.contribute(PANELS, "bad", 2)
        ctx.replace("brand", "bad")
        raise RuntimeError("boom")

    def later(ctx: DistributionContext) -> None:
        ctx.contribute(PANELS, "later", 3)
        ctx.replace("brand", "later")  # possible, because bad's replacement was taken back

    with caplog.at_level(logging.WARNING, logger="openartifact_core"):
        load(registry, [dist("good", good), dist("bad", bad), dist("later", later)])
    assert loaded(registry) == ["good", "later"]
    assert "RuntimeError: boom" in refused(registry)["bad"]
    assert [c.key for c in registry.contributions(PANELS)] == ["good", "later"]
    assert not registry.has_slot("bad.list")
    provider = registry.provider("brand")
    assert provider is not None
    assert provider.value == "later"
    assert any("boom" in r.getMessage() for r in caplog.records)


def test_what_needs_a_failed_distribution_is_refused() -> None:
    registry = new_registry()

    def bad(ctx: DistributionContext) -> None:
        raise RuntimeError("no")

    load(registry, [dist("bad", bad), dist("on-top", needs=("bad",))])
    assert loaded(registry) == []
    assert "needs bad, which was refused" in refused(registry)["on-top"]


def test_a_name_taken_twice_or_reserved_is_refused() -> None:
    registry = new_registry()
    load(registry, [dist("a"), dist("a"), dist("core"), dist("b", needs=("a",))])
    assert loaded(registry) == ["a", "b"]
    assert "called 'a' already" in refused(registry)["a"]
    assert "not allowed" in refused(registry)["core"]


# ── the core alone ───────────────────────────────────────────────────


def test_the_core_alone_has_an_empty_navigation_and_no_component() -> None:
    registry = new_registry()
    load(registry, [])
    navigation = NavigationRegistry()
    navigation.fill(registry, NAV)  # a slot nobody declared
    assert navigation.build("root", {"path": "/"}) == []
    assert navigation.active_key("/") == ""
    assert [registry.contributions(region_slot(r)) for r in REGIONS] == [[] for _ in REGIONS]
    assert registry.loaded == [] and registry.refused == []
    # the regions of the shell, the three slots of the assets (ADR-131, addendum 3), the routers (addendum 5), the lifecycle steps (addendum 6), the migration chains (addendum 8), the global stylesheets and scripts of the shell (addendum 9) and the HTTP stack and the background tasks (addendum 10) and the MCP server host (addendum 28) and the event catalogue (addendum 30)
    assert [s.name for s in registry.slots()] == [
        *(region_slot(r) for r in REGIONS),
        "assets.locales",
        "assets.templates",
        "assets.static",
        "http.routers",
        "http.middleware",
        "http.error_handlers",
        "http.routes",
        "lifecycle.steps",
        "lifecycle.tasks",
        "db.migrations",
        "settings.env",
        "app.services",
        "cli.commands",
        "mcp.tools",
        "mcp.instructions",
        "mcp.gate",
        "events.types",
        "shell.styles",
        "shell.scripts",
    ]
    assert all(s.owner == "core" for s in registry.slots())


def test_the_navigation_comes_from_a_slot_and_the_slots_below_its_contributions() -> None:
    registry = new_registry()

    def register(ctx: DistributionContext) -> None:
        ctx.declare_additive("nav.main")
        ctx.contribute("nav.main", "b", NavLinkEntry("b", "i", "/b"), order=20)
        ctx.contribute("nav.main", "a", NavLinkEntry("a", "i", "/a"), order=10)
        ctx.declare_nested("nav.main", "a")
        ctx.contribute("nav.main/a", "a1", NavLinkEntry("a1", "i", "/a/1"))

    load(registry, [dist("nav", register)])
    navigation = NavigationRegistry()
    navigation.fill(registry, "nav.main")
    sidebar = navigation.build("root")
    assert [i.key for i in sidebar] == ["a", "b"]
    assert [c.key for c in sidebar[0].children] == ["a1"]  # type: ignore[union-attr]
    assert navigation.active_key("/a/1/deep") == "a1"


def test_a_contribution_to_the_navigation_that_is_no_entry_names_its_distribution() -> None:
    """ADR-131, addendum 15 (owner's decision): it is no longer left out with a warning; `fill` raises and the host refuses the distribution."""
    registry = new_registry()

    def register(ctx: DistributionContext) -> None:
        ctx.declare_additive("nav.main")
        ctx.contribute("nav.main", "a", NavLinkEntry("a", "i", "/a"), order=10)
        ctx.contribute("nav.main", "junk", "no entry")

    load(registry, [dist("nav", register)])
    with pytest.raises(
        NavigationError,
        match=r"the contribution 'junk' of 'nav' to 'nav\.main' is no navigation entry",
    ):
        NavigationRegistry().fill(registry, "nav.main")


# ── placement, ownership and nested slots ────────────────────────────


def owner_of_a_list() -> Distribution:
    def register(ctx: DistributionContext) -> None:
        ctx.declare_additive("owner.list", arrangeable=True)  # the layout tests below arrange it
        for key, order in (("one", 10), ("two", 20), ("three", 30)):
            ctx.contribute("owner.list", key, key, order=order)
            ctx.declare_nested("owner.list", key)

    return dist("owner", register)


def keys(registry: Registry, slot: str) -> list[str]:
    return [c.key for c in registry.contributions(slot)]


def contributes(*pairs: tuple[str, int]) -> Callable[[DistributionContext], None]:
    def register(ctx: DistributionContext) -> None:
        for key, order in pairs:
            ctx.contribute("owner.list", key, key, order=order)

    return register


def two_with_the_same_number() -> list[Distribution]:
    return [
        owner_of_a_list(),
        dist("zeta", contributes(("zz", 5), ("aa", 5), ("low", -1)), needs=("owner",)),
        dist("beta", contributes(("mm", 5), ("late", 99)), needs=("owner",)),
    ]


def test_the_order_is_number_then_distribution_then_key() -> None:
    registry = new_registry()
    load(registry, two_with_the_same_number())
    got = [(c.key, c.distribution) for c in registry.contributions("owner.list")]
    assert got == [
        ("low", "zeta"),
        ("mm", "beta"),  # the number 5 three times: beta before zeta, then the key
        ("aa", "zeta"),
        ("zz", "zeta"),
        ("one", "owner"),
        ("two", "owner"),
        ("three", "owner"),
        ("late", "beta"),
    ]
    sources = {
        c["key"]: c["source"]
        for s in registry.describe()["slots"]
        if s["name"] == "owner.list"
        for c in s["contributions"]
    }
    assert sources["mm"] == sources["aa"] == sources["zz"] == "tie-break"
    assert sources["low"] == sources["one"] == sources["late"] == "number"


def test_every_order_of_discovery_gives_the_same_result() -> None:
    results = set()
    for order in itertools.permutations(two_with_the_same_number()):
        registry = new_registry()
        load(registry, list(order))
        results.add(
            (
                tuple(d.name for d in registry.loaded),
                tuple((c.key, c.distribution) for c in registry.contributions("owner.list")),
            )
        )
    assert len(results) == 1
    ((names, _),) = results
    assert names == ("owner", "beta", "zeta")  # dependencies first, otherwise by name


def test_the_layout_comes_first_and_names_that_are_not_there_are_ignored(
    caplog: pytest.LogCaptureFixture,
) -> None:
    registry = new_registry()
    layout = {
        "owner.list": ["three", "no-such-key", "aa", "three"],
        "no.such.slot": ["x"],
    }
    with caplog.at_level(logging.INFO, logger="openartifact_core"):
        load(registry, two_with_the_same_number(), layout=layout)
    assert keys(registry, "owner.list")[:2] == ["three", "aa"]
    assert keys(registry, "owner.list")[2:] == ["low", "mm", "zz", "one", "two", "late"]
    described = registry.describe()
    sources = {
        c["key"]: c["source"]
        for s in described["slots"]
        if s["name"] == "owner.list"
        for c in s["contributions"]
    }
    assert sources["three"] == sources["aa"] == "layout"
    assert described["layout_ignored"] == [
        {"slot": "no.such.slot", "key": ""},
        {"slot": "owner.list", "key": "no-such-key"},
    ]
    messages = " ".join(r.getMessage() for r in caplog.records if r.levelno == logging.INFO)
    assert "'no-such-key' in 'owner.list', which is not there: ignored" in messages
    assert "'no.such.slot', which does not exist: ignored" in messages
    assert registry.refused == []


def test_without_a_layout_nothing_is_ignored_and_the_registry_is_frozen_once() -> None:
    registry = new_registry()
    load(registry, two_with_the_same_number())
    assert registry.frozen and registry.describe()["layout_ignored"] == []
    with pytest.raises(RegistryError, match="is frozen"):
        registry.contribute("owner.list", "late-comer", 1, distribution="owner")
    with pytest.raises(RegistryError, match="is frozen"):
        registry.declare_additive("owner.more", owner="owner")


def a_group(name: str, number: int, members: tuple[tuple[str, int], ...]) -> Distribution:
    def register(ctx: DistributionContext) -> None:
        ctx.declare_group("owner.list", "bundle", order=number)
        for key, inner in members:
            ctx.contribute("owner.list", key, key, order=inner, group="bundle")

    return dist(name, register, needs=("owner",))


def test_a_group_stays_together_against_a_single_entry_with_its_number_in_every_discovery_order() -> (
    None
):
    parts = [
        owner_of_a_list(),  # one 10, two 20, three 30
        a_group("grouped", 20, (("red", 2), ("blue", 1), ("another", 2))),
        dist("single", contributes(("between", 20), ("also", 20)), needs=("owner",)),
    ]
    seen = set()
    for order in itertools.permutations(parts):
        registry = new_registry()
        load(registry, list(order))
        seen.add(tuple(keys(registry, "owner.list")))
    assert len(seen) == 1
    (result,) = seen
    # grouped < owner < single by distribution name: the group first, then "two", then the singles; never split
    assert result == ("one", "blue", "another", "red", "two", "also", "between", "three")


def test_a_layout_may_name_a_group_like_an_entry_and_its_members_are_not_listable() -> None:
    registry = new_registry()
    load(
        registry,
        [owner_of_a_list(), a_group("grouped", 20, (("red", 1), ("blue", 2)))],
        layout={"owner.list": ["bundle", "red", "three"]},
    )
    assert keys(registry, "owner.list") == ["red", "blue", "three", "one", "two"]
    described = registry.describe()
    slot_ = next(s for s in described["slots"] if s["name"] == "owner.list")
    assert [(g["key"], g["source"]) for g in slot_["groups"]] == [("bundle", "layout")]
    assert {c["key"]: c["source"] for c in slot_["contributions"]}["red"] == "group"
    assert described["layout_ignored"] == []


def test_a_group_is_its_makers_and_keys_are_unique_with_the_groups() -> None:
    registry = new_registry()
    load(
        registry,
        [
            owner_of_a_list(),
            dist(
                "thief",
                lambda c: c.contribute("owner.list", "x", 1, group="bundle"),
                needs=("owner",),
            ),
            dist("same", lambda c: c.declare_group("owner.list", "one"), needs=("owner",)),
        ],
    )
    assert "has no group 'bundle'" in refused(registry)["thief"]
    assert "key 'one' is in the slot 'owner.list' already" in refused(registry)["same"]


def test_a_duplicate_key_is_refused_on_the_later_distribution_whatever_the_discovery_order() -> (
    None
):
    first = dist("aaa", lambda c: c.declare_additive("aaa.list"))
    one = dist("bbb", lambda c: c.contribute("aaa.list", "dup", 1), needs=("aaa",))
    two = dist("ccc", lambda c: c.contribute("aaa.list", "dup", 2), needs=("aaa",))
    results = set()
    for order in itertools.permutations([first, one, two]):
        registry = new_registry()
        load(registry, list(order))
        results.add((tuple(loaded(registry)), tuple(sorted(refused(registry)))))
    assert results == {(("aaa", "bbb"), ("ccc",))}


def test_whoever_fills_a_slot_of_another_distribution_has_to_need_it() -> None:
    registry = new_registry()
    load(
        registry,
        [
            owner_of_a_list(),
            dist(
                "rude", lambda c: c.contribute("owner.list", "x", 1)
            ),  # does not say it needs owner
            dist("polite", lambda c: c.contribute("owner.list", "y", 1), needs=("owner",)),
            dist("middle", needs=("owner",)),
            dist(
                "far", lambda c: c.contribute("owner.list", "z", 1), needs=("middle",)
            ),  # through another
        ],
    )
    assert loaded(registry) == ["owner", "middle", "far", "polite"]
    assert (
        "fills the slot 'owner.list' of 'owner' without needing 'owner'"
        in refused(registry)["rude"]
    )
    assert {"y", "z"} <= set(keys(registry, "owner.list"))
    assert "x" not in keys(registry, "owner.list")


def test_the_slots_of_the_core_are_free_to_every_distribution() -> None:
    registry = new_registry()
    load(registry, [dist("anyone", lambda c: c.contribute(PANELS, "k", 1))])
    assert loaded(registry) == ["anyone"]


def test_a_slot_id_starts_with_its_owner_and_a_nested_slot_needs_a_contribution_of_its_own() -> (
    None
):
    registry = new_registry()
    load(registry, [dist("a", lambda c: c.declare_additive("other.list"))])
    assert "has to be named a.<name>" in refused(registry)["a"]
    registry = new_registry()
    load(
        registry,
        [
            owner_of_a_list(),
            dist("b", lambda c: c.declare_nested("owner.list", "one"), needs=("owner",)),
        ],
    )
    assert "has no contribution 'one'" in refused(registry)["b"]
    assert registry.has_slot("owner.list/one")  # the owner's own, untouched


def test_the_slot_below_a_contribution_is_filled_by_anyone_who_needs_its_owner() -> None:
    registry = new_registry()
    load(
        registry,
        [
            owner_of_a_list(),
            dist("sub", lambda c: c.contribute("owner.list/two", "child", 1), needs=("owner",)),
        ],
    )
    assert keys(registry, "owner.list/two") == ["child"]
    assert registry.contributions("owner.list/two")[0].distribution == "sub"
    slot = next(s for s in registry.slots() if s.name == "owner.list/two")
    assert slot.owner == "owner"


# ── the contributions are described as data ──────────────────────────


def test_describe_lists_slots_distributions_and_refusals() -> None:
    registry = new_registry()
    load(
        registry,
        [
            dist("a", lambda c: c.contribute(PANELS, "p", 1, order=3), version="2.5"),
            dist("b", needs=("ghost",)),
        ],
    )
    described = registry.describe()
    assert described["core_api_version"] == CORE_API_VERSION
    assert described["distributions"] == [{"name": "a", "version": "2.5", "needs": []}]
    assert [r["name"] for r in described["refused"]] == ["b"]
    panels = next(s for s in described["slots"] if s["name"] == PANELS)
    assert panels["owner"] == "core"
    assert panels["contributions"] == [
        {
            "key": "p",
            "distribution": "a",
            "order": 3,
            "position": 0,
            "source": "number",
            "group": "",
            "value": "int",
        }
    ]
    line = registry.summary()
    assert "a 2.5" in line and "shell.region.panels(1)" in line and "refused: b" in line
