"""The extension points of the board (ADR-131, addendum 27): the toolbar above the lanes, the board's options menu, the parts and the buttons
of a card, the tools of a lane and the windows of the page.

``toolbar`` and ``windows`` are page regions the server draws (``regions/board/``); the other four are client slots (a part is a module and the
template draws nothing, addendum 24): the page script plans each slot once and calls the planned functions per card, per lane or per click, so
that a card costs no import. The built-in parts of the client slots are pinned against ``static/js/tasks/board-parts.js`` by a test.
"""

from __future__ import annotations

from openartifact_core import DistributionContext, PageComponent, declare_region

#: The page id the route passes (``page_id``).
PAGE = "board"
#: The script that runs the parts of the four client slots (a built-in part is this module: nothing is drawn by the server).
PAGE_SCRIPT = "/static/js/tasks/board-parts.js"
TOOLBAR_SLOT = "openartifact.board.toolbar"
MENU_SLOT = "openartifact.board.menu"
CARD_PARTS_SLOT = "openartifact.board.card-parts"
CARD_ACTIONS_SLOT = "openartifact.board.card-actions"
LANE_TOOLS_SLOT = "openartifact.board.lane-tools"
WINDOWS_SLOT = "openartifact.board.windows"

#: The built-in parts of the toolbar: key, order, adapt level. ``regions/board/toolbar_<key>.html`` draws the element. The search stays: the
#: board's script reads it; the menu button stays: it holds the board's settings.
TOOLBAR = (("search", 100, "ordered"), ("add-lane", 200, "hidable"), ("menu", 300, "ordered"))
#: The built-in items of the options menu: key, order, adapt level.
MENU = (
    ("fields", 100, "hidable"),
    ("reorder-lanes", 200, "hidable"),
    ("archive", 300, "hidable"),
    ("settings", 400, "ordered"),
)
#: What a card is made of besides its title and body: the chips (state, labels, question) and the marks of the card rules.
CARD_PARTS = (("chips", 100, "hidable"), ("marks", 200, "hidable"))
#: The buttons of a card that the board draws: the bin.
CARD_ACTIONS = (("delete", 100, "hidable"),)
#: The items of a lane's menu: rename, settings and delete (what the header does not show directly is added by the board).
LANE_TOOLS = (("rename", 100, "hidable"), ("settings", 200, "ordered"), ("delete", 300, "hidable"))
#: The windows of the page: key, order, adapt level. ``regions/board/window_<key>.html`` draws them. They are the dialogs the script opens; it
#: builds one only when its element is there, so the ``hidable`` one (the fields) may go with its menu item.
WINDOWS = (
    ("add-lane", 100, "ordered"),
    ("card-rules", 200, "ordered"),
    ("delete-lane", 300, "ordered"),
    ("delete-task", 400, "ordered"),
    ("delete-execution", 500, "ordered"),
    ("delete-comment", 600, "ordered"),
    ("rename-upload", 700, "ordered"),
    ("delete-upload", 800, "ordered"),
    ("answers", 900, "ordered"),
    ("fields", 1000, "hidable"),
    ("watch", 1100, "ordered"),
)


def _module_slot(
    ctx: DistributionContext,
    slot: str,
    description: str,
    contract: str,
    parts: tuple[tuple[str, int, str], ...],
) -> None:
    declare_region(ctx, slot, PAGE, description, contract)
    for key, order, adapt in parts:
        ctx.contribute(slot, key, PageComponent("", module=PAGE_SCRIPT), order=order, adapt=adapt)


def contribute(ctx: DistributionContext) -> None:
    declare_region(
        ctx,
        TOOLBAR_SLOT,
        PAGE,
        "the strip above the lanes of the board",
        'a component\'s template draws one element of <div class="action-row action-row--slim"> after the one before it (the search '
        "box is [data-board-search-box], the button of a new lane [data-add-lane], the options menu [data-board-menu]); a module's "
        "default export (ctx, config) runs once when the page loads; ctx is {board, toolbar, t, request}",
    )
    for key, order, adapt in TOOLBAR:
        ctx.contribute(
            TOOLBAR_SLOT,
            key,
            PageComponent(f"regions/board/toolbar_{key.replace('-', '_')}.html"),
            order=order,
            adapt=adapt,
        )
    _module_slot(
        ctx,
        MENU_SLOT,
        "the items of the board's options menu",
        "a part is a module (no template) whose default export (ctx, config) returns a function () => {label, icon?, onSelect()} | "
        "{...}[] | null, called each time the menu opens; the items stand in the order of the slot; ctx is {board, t, request}",
        MENU,
    )
    _module_slot(
        ctx,
        CARD_PARTS_SLOT,
        "what a card of the board shows besides its title and body",
        "a part is a module (no template) whose default export (ctx, config) runs once per page and returns a function (task, card) => "
        "chip | chip[] | null with chip = {text, tone?, title?}, called each time a card is drawn and, when the board reads the list again or applies a frame of "
        "events, for every card that was drawn before (so it must be cheap: no import, no request); a card is drawn again when its chips differ "
        "(text, tone, hex or title) from the ones it was drawn with; a chip is drawn after the card's own chips; ctx is {board, t, request}",
        CARD_PARTS,
    )
    _module_slot(
        ctx,
        CARD_ACTIONS_SLOT,
        "the buttons of a card of the board",
        "a part is a module (no template) whose default export (ctx, config) runs once per page and returns a function (task) => "
        "{icon, label, run(task)} | null, called each time a card is drawn and, when the board reads the list again or applies a frame of events, for "
        "every card that was drawn before; a card is drawn again when its icon or label differ from the ones it was drawn with (not the run function); "
        "the button stands before the card's own bin; ctx is {board, t, request}",
        CARD_ACTIONS,
    )
    _module_slot(
        ctx,
        LANE_TOOLS_SLOT,
        "the items of the menu of a lane",
        "a part is a module (no template) whose default export (ctx, config) returns a function (lane) => {label, icon?, onSelect()} | "
        "null, called each time a lane's menu opens, with lane = {id, title}; the items stand in the order of the slot "
        "(Rename, Settings and Delete are its built-in parts); ctx is {board, t, request}",
        LANE_TOOLS,
    )
    declare_region(
        ctx,
        WINDOWS_SLOT,
        PAGE,
        "the windows of the board page",
        "a component's template draws one window (a <dialog> by the shared modal macros) that the page script opens by its id; the "
        "windows of the artifact dialog are not part of this region",
    )
    for key, order, adapt in WINDOWS:
        ctx.contribute(
            WINDOWS_SLOT,
            key,
            PageComponent(f"regions/board/window_{key.replace('-', '_')}.html"),
            order=order,
            adapt=adapt,
        )
