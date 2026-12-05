"""The page region of the personal settings: its tabs (ADR-131, addendum 18)."""

from __future__ import annotations

from openartifact_core import DistributionContext, PageComponent, declare_region

#: The page id the route passes (``page_id``) and the region of its tabs.
PAGE = "settings.personal"
TABS_SLOT = "openartifact.settings.tabs"
#: The region of the blocks inside a tab (ADR-131, addendum 23): a component names its tab in ``config["tab"]``.
SECTIONS_SLOT = "openartifact.settings.sections"
#: The built-in tabs: key, order. ``regions/settings/<key>.html`` draws the tab, ``<key>_panel.html`` its panel.
TABS = (
    ("general", 100),
    ("storage", 200),
    ("execution", 300),
    ("runtimes", 400),
    ("assistant", 500),
)
#: The built-in sections: key, tab, order. ``regions/settings/sections/<key>.html`` draws the block; the form sections of a tab come from
#: the forms slot, not from here.
SECTIONS = (
    ("storage-database", "storage", 100),
    ("handbook", "assistant", 200),
)


def contribute(ctx: DistributionContext) -> None:
    declare_region(
        ctx,
        TABS_SLOT,
        PAGE,
        "the tabs of the personal settings",
        "a component's template draws the tab button (an element with role=tab, data-tab=<name>, "
        "aria-controls=st-panel-<name>) and config['panel'] names the template of its panel (a section "
        "with role=tabpanel, id=st-panel-<name>, class st-panel, hidden unless it is the first); "
        "the page's script (components/tabs.js) switches them",
    )
    for key, order in TABS:
        # the general tab holds what every installation needs; the others are a matter of the user interface only
        ctx.contribute(
            TABS_SLOT,
            key,
            PageComponent(
                f"regions/settings/{key}.html",
                config={"panel": f"regions/settings/{key}_panel.html"},
            ),
            order=order,
            adapt="ordered" if key == "general" else "hidable",
        )
    declare_region(
        ctx,
        SECTIONS_SLOT,
        PAGE,
        "the blocks inside a tab of the personal settings (a custom panel next to the form of the tab)",
        "a component's template draws one block (any element) and config['tab'] names the tab it belongs to (general, storage, "
        "execution, runtimes, assistant or the key of a tab another distribution added); it is drawn at the end of that tab's "
        "panel, in the order of the slot; a component without a tab is not drawn; a module gets the facade of the tab slot",
    )
    for key, tab, order in SECTIONS:
        # the panels' scripts find their block by a data attribute and do nothing when it is not there (personal-panels.js)
        ctx.contribute(
            SECTIONS_SLOT,
            key,
            PageComponent(f"regions/settings/sections/{key}.html", config={"tab": tab}),
            order=order,
            adapt="hidable",
        )
