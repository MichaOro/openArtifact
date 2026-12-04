"""What the example adds to the executions page and to the flow of one execution (ADR-131, addendum 21): a summary tile, a filter, a
column, a row action and a register of the flow's panel. Each is a template (the markup) and a client module (what it shows and does)."""

from __future__ import annotations

from openartifact.extension import (
    EXECUTION_FLOW_PANELS_SLOT,
    EXECUTIONS_COLUMNS_SLOT,
    EXECUTIONS_FILTERS_SLOT,
    EXECUTIONS_ROW_ACTIONS_SLOT,
    EXECUTIONS_SUMMARY_SLOT,
)
from openartifact_core import DistributionContext, PageComponent


def contribute(ctx: DistributionContext) -> None:
    # the order numbers of distribution 0 are in hundreds: 250 sits between its second and third part
    ctx.contribute(
        EXECUTIONS_SUMMARY_SLOT,
        "notes",
        PageComponent("notes/executions/tile.html", module="/static/notes/executions-tile.js"),
        order=250,
    )
    ctx.contribute(
        EXECUTIONS_FILTERS_SLOT,
        "notes",
        PageComponent(
            "notes/executions/filter.html",
            module="/static/notes/executions-filter.js",
            config={"place": "panel"},
        ),
        order=450,
    )
    ctx.contribute(
        EXECUTIONS_COLUMNS_SLOT,
        "notes",
        PageComponent(
            "notes/executions/column.html",
            module="/static/notes/executions-column.js",
            config={"cell": "notes/executions/cell.html"},
        ),
        order=1050,  # before the buttons at the end of the row
    )
    ctx.contribute(
        EXECUTIONS_ROW_ACTIONS_SLOT,
        "note",
        PageComponent("notes/executions/action.html", module="/static/notes/executions-action.js"),
        order=150,
    )
    ctx.contribute(
        EXECUTION_FLOW_PANELS_SLOT,
        "notes",
        PageComponent(
            "notes/executions/flow_tab.html",
            module="/static/notes/flow-panel.js",
            config={"panel": "notes/executions/flow_panel.html"},
        ),
        order=250,
    )
