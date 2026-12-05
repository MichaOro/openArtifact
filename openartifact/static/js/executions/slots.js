/* The slots of the executions page (ADR-131, addendum 21). No DOM here, so a test can read the lists: tests/test_executions_slots.py
 * compares the built-in keys with the server's regions (openartifact/ui/regions/executions.py), and the factories that build the
 * built-in parts refuse to run when their keys are not exactly these.
 *
 * The facade `ctx` of every slot of this page (registry.js adds `key`, the key of the part, and `uiApi`, UI_API_VERSION):
 *   t(key, params)      the translation of a text (i18n.js)
 *   request(url, opts)  a call of the API (http.js): JSON in, JSON out, rejects with an error that has `status` and `detail`
 * and per slot:
 *   columns      -    the module returns { fill(cell, execution) }: `cell` is the td of the part in a row (td[data-column=<key>]),
 *                     `execution` the row's summary (id, number, status, started_at, ..., task {id, number, title}); called
 *                     again whenever the row changes.
 *   filters      -    the module returns { params: [name...], mayInclude?(execution, values) }: the query parameters it owns
 *                     (the names of its inputs); `values` is { name: [string...] }; mayInclude says false only when an
 *                     execution that an event brings surely does not match.
 *   row-actions  reload()  read the list again;
 *                     the module returns { fill(button, execution), run(execution) }: `button` is the element with
 *                     data-row-action=<key>; a press that is not on a disabled button calls run.
 *   summary      -    the module returns { filters?: {status, range, ...}, value?(summary) }: the filters a press applies
 *                     (the fields of Filters) and the number the tile shows (default: summary[<key>]).
 * A part that returns nothing is drawn by its template alone. */
export const SUMMARY_SLOT = "openartifact.executions.summary";
export const FILTERS_SLOT = "openartifact.executions.filters";
export const COLUMNS_SLOT = "openartifact.executions.columns";
export const ROW_ACTIONS_SLOT = "openartifact.executions.row-actions";

export const BUILTIN_SUMMARY = ["running", "failed_24h", "done_24h", "total"];
export const BUILTIN_FILTERS = ["search", "pipeline", "status", "started_by", "kind", "ended", "started"];
export const BUILTIN_COLUMNS = ["select", "status", "artifact", "number", "pipeline", "time", "duration", "origin", "steps", "note", "actions"];
export const BUILTIN_ROW_ACTIONS = ["stop", "delete"];

/** Refuse a set of factories that is not the built-in set (the server's region has these keys, in this order). */
export function assertBuiltins(slot, factories, expected) {
  const keys = Object.keys(factories);
  if (keys.join() !== expected.join()) throw new Error(`${slot}: the factories (${keys}) are not the built-in parts (${expected})`);
  return factories;
}
