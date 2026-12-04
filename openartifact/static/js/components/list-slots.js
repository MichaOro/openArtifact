/* The slots of the four list pages (pipelines, actions, guards, agents; ADR-131, addendum 25), in the order of the server's regions
 * (openartifact/ui/regions/lists.py). No DOM here, so a test can read the lists: tests/test_list_slots.py compares them with the server's
 * keys. The built-in parts have no module of their own: the page draws them (the panel's tabs, the facts of a card, the pencil and the bin),
 * they only stand in the order of the slot. A built-in key is `<list>.<name>`.
 *
 * One slot for the four lists: a part names the lists it is for in `config.lists` (none: every list). The facade `ctx` of a module is
 * `{t, request, list, reload}`; what a module returns:
 *   tabs         (entry) => {label, render(body, entry), disabled?} | null      one tab of the detail panel, null: not for this entry
 *   columns      (entry) => string | Node | null                                 added to the line of facts of the entry
 *   row-actions  (entry) => {icon, label, run(entry)} | null                     a button after the pencil and the bin */
export const TABS_SLOT = "openartifact.lists.tabs";
export const COLUMNS_SLOT = "openartifact.lists.columns";
export const ROW_ACTIONS_SLOT = "openartifact.lists.row-actions";
export const LISTS = ["pipelines", "actions", "guards", "agents"];
const GRAPH_TABS = ["overview", "graph", "versions", "changes", "usage"];
export const BUILTIN_TABS = {
  pipelines: GRAPH_TABS,
  actions: GRAPH_TABS,
  guards: ["overview", "usage", "versions", "changes", "preview"],
  agents: ["overview", "usage", "versions", "changes"],
};
export const BUILTIN_COLUMNS = { pipelines: ["nodes"], actions: ["nodes"], guards: ["used"], agents: ["engine", "use"] };
export const BUILTIN_ROW_ACTIONS = Object.fromEntries(LISTS.map((list) => [list, ["edit", "delete"]]));
