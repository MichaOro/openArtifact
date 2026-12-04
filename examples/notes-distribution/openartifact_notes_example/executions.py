"""What the example adds to the executions page and to the flow of one execution (ADR-131, addendum 21): a summary tile, a filter, a
column, a row action and a register of the flow's panel. Each is a template (the markup) and a client module (what it shows and does)."""

from __future__ import annotations

from openartifact_core import DistributionContext, PageComponent

SUMMARY_SLOT = "openartifact.executions.summary"
FILTERS_SLOT = "openartifact.executions.filters"
COLUMNS_SLOT = "openartifact.executions.columns"
ROW_ACTIONS_SLOT = "openartifact.executions.row-actions"
FLOW_PANELS_SLOT = "openartifact.execution-flow.panels"


def contribute(ctx: DistributionContext) -> None:
    # the order numbers of distribution 0 are in hundreds: 250 sits between its second and third part
    ctx.contribute(
        SUMMARY_SLOT,
        "notes",
        PageComponent("notes/executions/tile.html", module="/static/notes/executions-tile.js"),
        order=250,
    )
    ctx.contribute(
        FILTERS_SLOT,
        "notes",
        PageComponent(
            "notes/executions/filter.html",
            module="/static/notes/executions-filter.js",
            config={"place": "panel"},
        ),
        order=450,
    )
    ctx.contribute(
        COLUMNS_SLOT,
        "notes",
        PageComponent(
            "notes/executions/column.html",
            module="/static/notes/executions-column.js",
            config={"cell": "notes/executions/cell.html"},
        ),
        order=1050,  # before the buttons at the end of the row
    )
    ctx.contribute(
        ROW_ACTIONS_SLOT,
        "note",
        PageComponent("notes/executions/action.html", module="/static/notes/executions-action.js"),
        order=150,
    )
    ctx.contribute(
        FLOW_PANELS_SLOT,
        "notes",
        PageComponent(
            "notes/executions/flow_tab.html",
            module="/static/notes/flow-panel.js",
            config={"panel": "notes/executions/flow_panel.html"},
        ),
        order=250,
    )
