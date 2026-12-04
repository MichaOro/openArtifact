/* The parts of the executions page, built-in and from other distributions (ADR-131, addendum 21): runs the four client slots
 * (registry.js `runSlot`) and turns what each part gave back into what the page's components use. A part of another distribution
 * is called inside a guard: what it throws is logged and the page goes on as if it had returned nothing. */
import { runSlot } from "../registry.js";
import { columnFactories, rowActionFactories } from "./columns.js";
import { filterFactories, Filters } from "./filters.js";
import { COLUMNS_SLOT, FILTERS_SLOT, ROW_ACTIONS_SLOT, SUMMARY_SLOT } from "./slots.js";
import { tileFactories } from "./summary.js";

/** Call `fn` for a part of another distribution; a throw is logged and gives `undefined`. */
export function guarded(slot, key, fn) {
  return (...args) => {
    try {
      return fn(...args);
    } catch (problem) {
      console.error(`page-modules: ${slot}/${key} failed`, problem);
      return undefined;
    }
  };
}

const usable = (results) => results.filter((result) => !result.failed);
const object = (value) => (value && typeof value === "object" ? value : {});

/**
 * Run the slots of the page.
 * @param {{t: Function, request: Function, reload: () => void, onDelete: Function, onStop: Function}} deps the facade of the slots
 *   (t, request, reload) and what the built-in row actions do
 * @returns {Promise<{columns: object[], actions: object[], tiles: Object<string, object>, params: string[], hooks: object[]}>}
 */
export async function loadParts({ t, request, reload, onDelete, onStop, manifest }) {
  const options = (builtins, ctx) => ({ builtins, ctx, manifest }); // no manifest given: the page's own
  const ctx = { t, request };
  const columns = usable(await runSlot(COLUMNS_SLOT, options(columnFactories(), ctx))).map(({ key, foreign, value }) => {
    const part = object(value);
    return { key, fill: foreign ? guarded(COLUMNS_SLOT, key, (cell, e) => part.fill?.(cell, e)) : part.fill };
  });
  const actions = usable(await runSlot(ROW_ACTIONS_SLOT, options(rowActionFactories({ onDelete, onStop }), { ...ctx, reload }))).map(
    ({ key, foreign, value }) => {
      const part = object(value);
      return foreign
        ? {
            key,
            selector: `[data-row-action="${key}"]`,
            fill: guarded(ROW_ACTIONS_SLOT, key, (button, e) => part.fill?.(button, e)),
            run: guarded(ROW_ACTIONS_SLOT, key, (e) => part.run?.(e)),
          }
        : { key, ...part };
    },
  );
  const tiles = {};
  for (const { key, foreign, value } of usable(await runSlot(SUMMARY_SLOT, options(tileFactories(), ctx)))) {
    const part = object(value);
    tiles[key] = foreign
      ? { filters: new Filters(object(part.filters)), value: guarded(SUMMARY_SLOT, key, (summary) => (part.value ? part.value(summary) : summary[key])) }
      : part;
  }
  const params = [];
  const hooks = [];
  for (const { key, foreign, value } of usable(await runSlot(FILTERS_SLOT, options(filterFactories(), ctx)))) {
    if (!foreign) continue;
    const part = object(value);
    params.push(...(Array.isArray(part.params) ? part.params.map(String) : []));
    if (part.mayInclude) hooks.push({ key, mayInclude: guarded(FILTERS_SLOT, key, (e, values) => part.mayInclude(e, values)) });
  }
  return { columns, actions, tiles, params, hooks };
}
