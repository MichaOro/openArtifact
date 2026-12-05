"""The page regions of the agent editor: its tabs and the blocks in its side column (ADR-131, addendum 25)."""

from __future__ import annotations

from openartifact_core import DistributionContext, PageComponent, declare_region

#: The page id the route passes (``page_id``).
PAGE = "agent-editor"
TABS_SLOT = "openartifact.agent-editor.tabs"
SECTIONS_SLOT = "openartifact.agent-editor.sections"
#: The built-in tabs: key, order, level. ``regions/agent_editor/<key>.html`` draws the tab, ``<key>_panel.html`` its panel. The editor's script
#: binds the fields of the first three, so a layout may move but not hide them; the last one shows the versions and where the agent is used
#: (the trail of what was published), it is ``locked``.
TABS = (
    ("prompts", 100, "ordered"),
    ("inputs", 200, "ordered"),
    ("limits", 300, "ordered"),
    ("versions", 400, "locked"),
)
#: The built-in blocks of the side column: key, order, level. ``regions/agent_editor/sections/<key>.html`` draws the block. Quick test is a block
#: the editor shows only while its option is on, so its script does without it.
SECTIONS = (
    ("status", 100, "ordered"),
    ("options", 200, "ordered"),
    ("quick-test", 300, "hidable"),
)


def contribute(ctx: DistributionContext) -> None:
    declare_region(
        ctx,
        TABS_SLOT,
        PAGE,
        "the tabs of the agent editor",
        "a component's template draws the tab button (an element with role=tab, data-tab=<key>, id=ag-tab-<key>, "
        "aria-controls=ag-panel-<key>) and config['panel'] names the template of its panel (a section with "
        "role=tabpanel, id=ag-panel-<key>, class ag-panel, hidden unless it is the first); components/tabs.js switches "
        "them; a module gets the facade {root, agentRef, tabs, t, request, panel(key)}",
    )
    for key, order, level in TABS:
        ctx.contribute(
            TABS_SLOT,
            key,
            PageComponent(
                f"regions/agent_editor/{key}.html",
                config={"panel": f"regions/agent_editor/{key}_panel.html"},
            ),
            order=order,
            adapt=level,
        )
    declare_region(
        ctx,
        SECTIONS_SLOT,
        PAGE,
        "the blocks in the side column of the agent editor",
        "a component's template draws one block (a section with class ag-card glass); the blocks stand one after the "
        "other next to the tabs, in the order of the slot; a module gets the facade of the tab slot",
    )
    for key, order, level in SECTIONS:
        ctx.contribute(
            SECTIONS_SLOT,
            key,
            PageComponent(f"regions/agent_editor/sections/{key}.html"),
            order=order,
            adapt=level,
        )
