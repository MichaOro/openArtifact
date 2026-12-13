/* The slots of the graph editor (ADR-131, addendum 26). No DOM here, so a test can read the lists: tests/test_editor_slots.py compares the
 * built-in keys with the server's regions (openartifact/ui/regions/editor.py). The page script `editor-main.js` runs the slots (parts.js)
 * before the editor is built, and the editor asks the result.
 *
 * The facade `ctx` of every slot (registry.js adds `key`, the key of the part, and `uiApi`, UI_API_VERSION):
 *   t(key, params)      the translation of a text (i18n.js)
 *   request(url, opts)  a call of the API (http.js): JSON in, JSON out, rejects with an error that has `status` and `detail`
 *   root, kind, id      the element of the editor, "pipeline" | "action", and the id of the graph
 *   graph()             the graph as loaded ({id, name, kind, purpose, ...}), or null while it is loading
 * and, per slot, what the module returns (default export `(ctx, config) => part`):
 *   toolbar        -  nothing: it runs once when the page loads and binds the element its template drew (ctx.bar is the toolbar).
 *   windows        -  nothing: the same, for the dialog its template drew (find it by its id).
 *   tabs           a register of the settings window of a node (the Trigger's Inputs / Dry run, a node's Settings / Mock):
 *                  { label, applies?(node, type), render(node) -> HTMLElement }. It follows the built-in registers in the order of the slot.
 *   inspector-panels  a block of the settings window of a node, before the guards that watch it:
 *                  { applies?(node, type), render(node) -> HTMLElement | null }
 *   node-window-tabs  a register of the node window (a kind with two registers, e.g. the If node):
 *                  { label, applies?(node, type), build({node, type, editor, source, confirm, status}) -> {element, focus?(), dirty?(), save?()} }
 *   canvas-menu    an entry of the menu of a node (right click, the "..." of its bar):
 *                  { applies?(node, targets), label, icon?, shortcut?, disabledReason?(node, targets), danger?, onSelect(node, targets) }
 * A part that fails to load, or whose function throws, is logged and left out; the editor goes on. */
export const TOOLBAR_SLOT = "openartifact.editor.toolbar";
export const TABS_SLOT = "openartifact.editor.tabs";
export const INSPECTOR_PANELS_SLOT = "openartifact.editor.inspector-panels";
export const NODE_WINDOW_TABS_SLOT = "openartifact.editor.node-window-tabs";
export const CANVAS_MENU_SLOT = "openartifact.editor.canvas-menu";
export const WINDOWS_SLOT = "openartifact.editor.windows";

export const BUILTIN_TOOLBAR = ["all", "back", "publication", "spacer", "zoom-out", "zoom-label", "zoom-in", "zoom-fit"];
/** `settings` is the first register of the window (Inputs for the Trigger); `dry-run` and `mock` are the registers of the Trigger and of the nodes that leave a
 * result; `observe` is the observe mode (the eye in the canvas corner and its section in the Dry run register). */
export const BUILTIN_TABS = ["settings", "dry-run", "mock", "observe"];
export const BUILTIN_INSPECTOR_PANELS = ["title", "settings", "guards"];
/** `main` is the kind's own register (the Conditions of the If node), `settings` the second one every kind has. */
export const BUILTIN_NODE_WINDOW_TABS = ["main", "settings"];
export const BUILTIN_CANVAS_MENU = ["edit", "settings", "rename", "copy", "cut", "duplicate", "guard", "delete"];
export const BUILTIN_WINDOWS = ["settings", "new", "guard", "credential", "node-window", "guard-attach", "confirm", "history-rows", "guard-inputs"];

/** Every slot of the page and its built-in keys, in the order of the server's regions. */
export const BUILTINS = {
  [TOOLBAR_SLOT]: BUILTIN_TOOLBAR,
  [TABS_SLOT]: BUILTIN_TABS,
  [INSPECTOR_PANELS_SLOT]: BUILTIN_INSPECTOR_PANELS,
  [NODE_WINDOW_TABS_SLOT]: BUILTIN_NODE_WINDOW_TABS,
  [CANVAS_MENU_SLOT]: BUILTIN_CANVAS_MENU,
  [WINDOWS_SLOT]: BUILTIN_WINDOWS,
};
