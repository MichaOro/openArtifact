"""The page regions of the graph editor (ADR-131, addendum 26): the toolbar above the canvas, the windows (dialogs) the page carries, and four
client slots (tabs, inspector panels, node window tabs and the menu of a node) that the editor draws in the browser.

The editor is one page for pipelines and actions (page id ``editor``; the routes pass it). The server draws the toolbar and the windows; for the
four others it only declares the region and the built-in keys (module-only parts), so that the order, the layout's ``hide`` and the manifest of
the page work the same way. ``static/js/editor/slots.js`` lists the same keys; ``tests/test_editor_slots.py`` compares both."""

from __future__ import annotations

from openartifact_core import DistributionContext, PageComponent, declare_region

#: The page id the routes pass (``page_id``).
PAGE = "editor"
TOOLBAR_SLOT = "openartifact.editor.toolbar"
WINDOWS_SLOT = "openartifact.editor.windows"
TABS_SLOT = "openartifact.editor.tabs"
INSPECTOR_PANELS_SLOT = "openartifact.editor.inspector-panels"
NODE_WINDOW_TABS_SLOT = "openartifact.editor.node-window-tabs"
CANVAS_MENU_SLOT = "openartifact.editor.canvas-menu"
#: The module that stands for the built-in parts of the client slots (the editor's own code); the manifest lists the parts of other distributions only.
BUILTIN_MODULE = "/static/js/editor/parts.js"

#: The built-in parts of the toolbar: key, order, adapt level. ``regions/editor/toolbar/<template>.html`` draws the element. The spacer
#: pushes what follows to the right edge: a part before it stands at the left, a part after it beside the zoom buttons. The mark of the
#: publication state is where the Versions of the draft are reached (the audit trail of what was published), so it is locked.
TOOLBAR = (
    ("all", "all", 100, "hidable"),
    ("back", "back", 200, "hidable"),
    ("publication", "publication", 300, "locked"),
    ("spacer", "spacer", 500, "ordered"),
    ("zoom-out", "zoom_out", 600, "hidable"),
    ("zoom-label", "zoom_label", 700, "hidable"),
    ("zoom-in", "zoom_in", 800, "hidable"),
    ("zoom-fit", "zoom_fit", 900, "hidable"),
)
#: The windows of the page: key, order. Each is a ``<dialog>`` (or the template of a row) that the page's script finds by its id; none can be
#: hidden or replaced, because the editor cannot work without them. ``regions/editor/windows/<template>.html`` draws them.
WINDOWS = (
    ("settings", "settings", 100),
    ("new", "new", 200),
    ("guard", "guard", 300),
    ("credential", "credential", 400),
    ("node-window", "node_window", 500),
    ("guard-attach", "guard_attach", 600),
    ("confirm", "confirm", 700),
    ("history-rows", "history_rows", 800),
    ("guard-inputs", "guard_inputs", 900),
)
#: The built-in parts of the client slots: key, order, adapt level. A part is code of the editor (a register, a block, an entry of a menu).
#: ``tabs``: the registers of the settings window of a node; ``settings`` is the first one (Inputs for the Trigger), ``dry-run`` is the Trigger's,
#: ``mock`` that of the nodes that leave a result, ``observe`` is the observe mode (the eye in the corner of the canvas and its part of the Dry run).
TABS = (
    ("settings", 100, "ordered"),
    ("dry-run", 200, "hidable"),
    ("mock", 300, "hidable"),
    ("observe", 400, "hidable"),
)
#: ``inspector-panels``: the blocks of that window: its title, the settings of the kind, the guards that watch the node. Other parts come between.
INSPECTOR_PANELS = (
    ("title", 100, "locked"),
    ("settings", 200, "locked"),
    ("guards", 300, "ordered"),
)
#: ``node-window-tabs``: the registers of the node window; ``main`` is the kind's own (the Conditions of an If node), ``settings`` the second.
NODE_WINDOW_TABS = (("main", 100, "locked"), ("settings", 200, "locked"))
#: ``canvas-menu``: the entries of the menu of a node (right click, the "..." of its bar). Edit, Settings and Delete stay; the others may be hidden.
CANVAS_MENU = (
    ("edit", 100, "ordered"),
    ("settings", 200, "ordered"),
    ("rename", 300, "hidable"),
    ("copy", 400, "hidable"),
    ("cut", 500, "hidable"),
    ("duplicate", 600, "hidable"),
    ("guard", 700, "hidable"),
    ("delete", 800, "ordered"),
)


def _client_slot(
    ctx: DistributionContext,
    slot: str,
    description: str,
    contract: str,
    parts: tuple[tuple[str, int, str], ...],
) -> None:
    declare_region(ctx, slot, PAGE, description, contract)
    for key, order, adapt in parts:
        ctx.contribute(
            slot, key, PageComponent("", module=BUILTIN_MODULE), order=order, adapt=adapt
        )


def contribute(ctx: DistributionContext) -> None:
    declare_region(
        ctx,
        TOOLBAR_SLOT,
        PAGE,
        "the bar above the canvas of the graph editor",
        'a component\'s template draws one element (a button, a link or a mark) inside <div class="ge-bar">, '
        "after the one before it; the part spacer pushes what follows it to the right edge; its module gets "
        "the facade {t, request, root, bar, kind, id, graph()} where bar is the toolbar element",
    )
    for key, template, order, adapt in TOOLBAR:
        ctx.contribute(
            TOOLBAR_SLOT,
            key,
            PageComponent(f"regions/editor/toolbar/{template}.html"),
            order=order,
            adapt=adapt,
        )
    declare_region(
        ctx,
        WINDOWS_SLOT,
        PAGE,
        "the windows (dialogs) the graph editor page carries",
        "a component's template draws one <dialog> (the modal macro) that has an id the part's module finds with "
        "document.getElementById; the built-in windows are locked: the editor needs each of them",
    )
    for key, template, order in WINDOWS:
        ctx.contribute(
            WINDOWS_SLOT,
            key,
            PageComponent(f"regions/editor/windows/{template}.html"),
            order=order,
            adapt="locked",
        )
    _client_slot(
        ctx,
        TABS_SLOT,
        "the registers (tabs) of the settings window of a node",
        "a part is a module only (the editor draws the register): its default export (ctx, config) returns "
        "{label, applies?(node, type), render(node) -> HTMLElement}; it follows the built-in registers in the order of the slot",
        TABS,
    )
    _client_slot(
        ctx,
        INSPECTOR_PANELS_SLOT,
        "the blocks of the settings window of a node",
        "a part is a module only: its default export (ctx, config) returns {applies?(node, type), render(node) -> HTMLElement | null}; "
        "a part that stands before 'guards' in the slot is drawn after the settings, one after it below the guards",
        INSPECTOR_PANELS,
    )
    _client_slot(
        ctx,
        NODE_WINDOW_TABS_SLOT,
        "the registers of the node window of the kinds that have one",
        "a part is a module only: its default export (ctx, config) returns {label, applies?(node, type), "
        "build({node, type, editor, source, confirm, status}) -> {element, focus?(), dirty?(), save?()}}; Done saves it after the kind's own register",
        NODE_WINDOW_TABS,
    )
    _client_slot(
        ctx,
        CANVAS_MENU_SLOT,
        "the entries of the menu of a node on the canvas",
        "a part is a module only: its default export (ctx, config) returns {label, icon?, shortcut?, danger?, applies?(node, targets), "
        "disabledReason?(node, targets), onSelect(node, targets)}; targets are the selected nodes",
        CANVAS_MENU,
    )
