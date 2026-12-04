"""What the example adds to the graph editor (ADR-131, addendum 26): a button in its toolbar and a block in the settings window of a node. The button is
a template (the markup) and a client module (what a press does); the block is a client module only."""

from __future__ import annotations

from openartifact_core import DistributionContext, PageComponent

TOOLBAR_SLOT = "openartifact.editor.toolbar"
INSPECTOR_PANELS_SLOT = "openartifact.editor.inspector-panels"


def contribute(ctx: DistributionContext) -> None:
    # the toolbar of distribution 0 is in hundreds: 350 sits between the mark of the publication (300) and the spacer (500)
    ctx.contribute(
        TOOLBAR_SLOT,
        "notes",
        PageComponent("notes/editor/tool.html", module="/static/notes/editor-tool.js"),
        order=350,
    )
    # 250: after the settings (200), before the guards that watch the node (300)
    ctx.contribute(
        INSPECTOR_PANELS_SLOT,
        "notes",
        PageComponent("", module="/static/notes/editor-panel.js"),
        order=250,
    )
