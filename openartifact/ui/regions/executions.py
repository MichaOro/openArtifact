"""The page regions of the executions list and of the flow of one execution (ADR-131, addendum 21): its summary tiles, filters, columns and
row actions, and the registers of the flow's panel. Each region is also a client slot (``static/js/registry.js``): the markup of a part
is drawn by the server, what it shows and does by the module of the part."""

from __future__ import annotations

from openartifact_core import DistributionContext, PageComponent, declare_region

#: The page ids the routes pass (``page_id``).
PAGE = "executions"
FLOW_PAGE = "execution-flow"
SUMMARY_SLOT = "openartifact.executions.summary"
FILTERS_SLOT = "openartifact.executions.filters"
COLUMNS_SLOT = "openartifact.executions.columns"
ROW_ACTIONS_SLOT = "openartifact.executions.row-actions"
PANELS_SLOT = "openartifact.execution-flow.panels"

#: The built-in parts: key, order. ``regions/executions/<area>/<key>.html`` draws the part.
SUMMARY = (("running", 100), ("failed_24h", 200), ("done_24h", 300), ("total", 400))
#: A filter's ``config['place']`` is ``bar`` (beside the search fields) or, by default, ``panel`` (behind the filter icon).
FILTERS = (
    ("search", 100, "bar"),
    ("pipeline", 200, "bar"),
    ("status", 300, "panel"),
    ("started_by", 400, "panel"),
    ("kind", 500, "panel"),
    ("ended", 600, "panel"),
    ("started", 700, "panel"),
)
#: A column is its header cell (the template) and its cell in the row template (``config['cell']``).
COLUMNS = (
    ("select", 100),
    ("status", 200),
    ("artifact", 300),
    ("number", 400),
    ("pipeline", 500),
    ("time", 600),
    ("duration", 700),
    ("origin", 800),
    ("steps", 900),
    ("note", 1000),
    ("actions", 1100),
)
ROW_ACTIONS = (("stop", 100), ("delete", 200))
#: A panel is a register of the flow's side panel: its tab (the template) and its tab panel (``config['panel']``).
PANELS = (("overview", 100), ("trace", 200), ("context", 300))


def contribute(ctx: DistributionContext) -> None:
    declare_region(
        ctx,
        SUMMARY_SLOT,
        PAGE,
        "the statistic tiles above the list of executions",
        "a component's template draws one button in the strip (class ex-count, data-summary=<key>, an element "
        "with data-summary-value for the number); the page's script fills it and a press applies the filters "
        "its module names",
    )
    for key, order in SUMMARY:
        ctx.contribute(
            SUMMARY_SLOT, key, PageComponent(f"regions/executions/summary/{key}.html"), order=order
        )
    declare_region(
        ctx,
        FILTERS_SLOT,
        PAGE,
        "the filters of the list of executions",
        "a component's template draws a field of the filter form (inputs with name=<query parameter>); "
        "config['place'] is 'bar' (beside the search fields) or, by default, 'panel' (behind the filter icon); "
        "its module names the parameters it owns, the page keeps them in the address and sends them to the list",
    )
    for key, order, place in FILTERS:
        ctx.contribute(
            FILTERS_SLOT,
            key,
            PageComponent(f"regions/executions/filters/{key}.html", config={"place": place}),
            order=order,
        )
    declare_region(
        ctx,
        COLUMNS_SLOT,
        PAGE,
        "the columns of the table of executions",
        "a component's template draws the header cell (th scope=col); config['cell'] names the template of its "
        "cell in the row template (td with data-column=<key>); its module fills the cell of each row",
    )
    for key, order in COLUMNS:
        ctx.contribute(
            COLUMNS_SLOT,
            key,
            PageComponent(
                f"regions/executions/columns/{key}.html",
                config={"cell": f"regions/executions/columns/{key}_cell.html"},
            ),
            order=order,
        )
    declare_region(
        ctx,
        ROW_ACTIONS_SLOT,
        PAGE,
        "the buttons at the end of a row of the table of executions",
        "a component's template draws one button (data-row-action=<key>); its module fills the button of each row "
        "and says what a press does",
    )
    for key, order in ROW_ACTIONS:
        ctx.contribute(
            ROW_ACTIONS_SLOT,
            key,
            PageComponent(f"regions/executions/row-actions/{key}.html"),
            order=order,
        )
    declare_region(
        ctx,
        PANELS_SLOT,
        FLOW_PAGE,
        "the registers of the side panel of the flow of one execution",
        "a component's template draws the tab (an element with role=tab, data-tab=<key>, "
        "aria-controls=ef-tabpanel-<key>) and config['panel'] names the template of its panel (a div with "
        "role=tabpanel, id=ef-tabpanel-<key>, class ef-tabpanel, hidden); the address #<key> opens it",
    )
    for key, order in PANELS:
        ctx.contribute(
            PANELS_SLOT,
            key,
            PageComponent(
                f"regions/execution_flow/{key}.html",
                config={"panel": f"regions/execution_flow/{key}_panel.html"},
            ),
            order=order,
        )
