"""The slots of the list pages (pipelines, actions, guards, agents): the tabs of the detail panel, the columns of a row and the buttons of a row
(ADR-131, addendum 25). The four pages are one component (``static/js/components/management-page.js``, ADR-069) and the server draws only its
frame, so these are client slots with a server declaration, like the providers' row actions: a part is a module (its template draws nothing).

One slot for the four lists, not one per list: a part names the lists it is for in ``config["lists"]`` (``pipelines``, ``actions``, ``guards``,
``agents``; none given: all of them). The built-in parts are keyed ``<list>.<name>`` so that a layout and the registry can tell them apart.
"""

from __future__ import annotations

from openartifact_core import DistributionContext, PageComponent, declare_region

#: The page id the four routes pass (``page_id``); the pages are one component.
PAGE = "lists"
#: The script of the four pages' component that runs the parts (a built-in part is this module: nothing is drawn by the server).
PAGE_SCRIPT = "/static/js/components/list-parts.js"
TABS_SLOT = "openartifact.lists.tabs"
COLUMNS_SLOT = "openartifact.lists.columns"
ROW_ACTIONS_SLOT = "openartifact.lists.row-actions"
LISTS = ("pipelines", "actions", "guards", "agents")

#: The built-in tabs of the detail panel by list, in the order of the panel: name -> level. The Changes tab is the audit trail and the
#: Versions tab the trail of what was published: both ``locked``.
_GRAPH_TABS = (
    ("overview", "ordered"),
    ("graph", "hidable"),
    ("versions", "locked"),
    ("changes", "locked"),
    ("usage", "hidable"),
)
TABS = {
    "pipelines": _GRAPH_TABS,
    "actions": _GRAPH_TABS,
    "guards": (
        ("overview", "ordered"),
        ("usage", "hidable"),
        ("versions", "locked"),
        ("changes", "locked"),
        ("preview", "hidable"),
    ),
    "agents": (
        ("overview", "ordered"),
        ("usage", "hidable"),
        ("versions", "locked"),
        ("changes", "locked"),
    ),
}
#: The built-in columns: the facts a card (and a row) shows on its line of facts, besides its chips and its date.
COLUMNS = {
    "pipelines": ("nodes",),
    "actions": ("nodes",),
    "guards": ("used",),
    "agents": ("engine", "use"),
}
#: The built-in buttons of a row: every list has the pencil (open in its editor) and the bin (delete).
ROW_ACTIONS = ("edit", "delete")


def keyed(list_id: str, name: str) -> str:
    """The key of a built-in part: ``<list>.<name>``."""
    return f"{list_id}.{name}"


def contribute(ctx: DistributionContext) -> None:
    declare_region(
        ctx,
        TABS_SLOT,
        PAGE,
        "the tabs of the detail panel of the list pages (pipelines, actions, guards, agents)",
        "a part is a module (no template: nothing is drawn by the server) for the lists named in "
        "config['lists'] (none: all); its default export (ctx, config) returns a function (entry) => {label, render(body, "
        "entry), disabled?} | null, called each time the panel is drawn for an entry; ctx is {t, request, list, reload}; the "
        "tabs stand in the order of the slot, built-in keys are <list>.<name>",
    )
    declare_region(
        ctx,
        COLUMNS_SLOT,
        PAGE,
        "the facts on the card and the row of an entry of the list pages",
        "a part is a module (no template) for the lists named in config['lists'] (none: all); its default export "
        "(ctx, config) returns a function (entry) => string | Node | null, whose answer is added to the line of facts of the "
        "entry in the order of the slot; ctx is {t, request, list, reload}",
    )
    declare_region(
        ctx,
        ROW_ACTIONS_SLOT,
        PAGE,
        "the buttons on the card and the row of an entry of the list pages",
        "a part is a module (no template) for the lists named in config['lists'] (none: all); its default export "
        "(ctx, config) returns a function (entry) => {icon, label, run(entry)} | null; the button stands after the pencil and "
        "the bin; ctx is {t, request, list, reload}",
    )
    for list_id in LISTS:
        for number, (name, level) in enumerate(TABS[list_id], start=1):
            ctx.contribute(
                TABS_SLOT,
                keyed(list_id, name),
                PageComponent("", module=PAGE_SCRIPT),
                order=number * 100,
                adapt=level,
            )
        for number, name in enumerate(COLUMNS[list_id], start=1):
            ctx.contribute(
                COLUMNS_SLOT,
                keyed(list_id, name),
                PageComponent("", module=PAGE_SCRIPT),
                order=number * 100,
                adapt="ordered",
            )
        for number, name in enumerate(ROW_ACTIONS, start=1):
            ctx.contribute(
                ROW_ACTIONS_SLOT,
                keyed(list_id, name),
                PageComponent("", module=PAGE_SCRIPT),
                order=number * 100,
                adapt="ordered",
            )
