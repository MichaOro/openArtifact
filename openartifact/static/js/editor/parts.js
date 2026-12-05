/* The parts of the graph editor, built-in and from other distributions (ADR-131, addendum 26): runs the six client slots (registry.js `runSlot`)
 * and turns what each part gave back into the lists the editor reads. The built-in parts are the editor's own code; here they are only keys, so
 * the order of the slot, what the layout hides and the parts of other distributions are decided in one place. A part of another distribution
 * is called inside a guard: what it throws is logged and the part is skipped for that call. */
import { runSlot } from "../registry.js";
import { BUILTINS, CANVAS_MENU_SLOT, INSPECTOR_PANELS_SLOT, NODE_WINDOW_TABS_SLOT, TABS_SLOT, TOOLBAR_SLOT, WINDOWS_SLOT } from "./slots.js";

/** Call `fn` for a part of another distribution; a throw is logged and gives `fallback`. */
function guarded(slot, key, fn, fallback) {
  return (...args) => {
    try {
      return fn(...args);
    } catch (problem) {
      console.error(`page-modules: ${slot}/${key} failed`, problem);
      return fallback;
    }
  };
}

/** The part a module gave back, with every function it has wrapped (`applies` that throws says no). */
function wrap(slot, key, value) {
  const part = value && typeof value === "object" ? value : {};
  const out = { ...part };
  for (const name of Object.keys(part)) if (typeof part[name] === "function") out[name] = guarded(slot, key, part[name].bind(part), name === "applies" ? false : undefined);
  if (typeof part.applies !== "function") out.applies = () => true;
  return out;
}

const noParts = (keys) => Object.fromEntries(keys.map((key) => [key, () => ({})]));

/** The parts of an editor that runs the built-in parts alone (no manifest): what every page has without another distribution. */
export function builtinParts() {
  const lists = Object.fromEntries(Object.entries(BUILTINS).map(([slot, keys]) => [slot, keys.map((key) => ({ key, foreign: false, part: {} }))]));
  return partsOf(lists);
}

function partsOf(lists) {
  return {
    lists,
    /** Whether the built-in part `key` of `slot` runs (it is not hidden by the layout). */
    shows: (slot, key) => (lists[slot] ?? []).some((each) => each.key === key && !each.foreign),
    /** The parts of `slot` in order, built-in ones as `{key, foreign: false}`. */
    of: (slot) => lists[slot] ?? [],
    tabs: lists[TABS_SLOT] ?? [],
    panels: lists[INSPECTOR_PANELS_SLOT] ?? [],
    windowTabs: lists[NODE_WINDOW_TABS_SLOT] ?? [],
    menu: lists[CANVAS_MENU_SLOT] ?? [],
  };
}

/**
 * Run the slots of the page.
 * @param {{t: Function, request: Function, root: HTMLElement, kind: string, id: string, graph: () => object|null, manifest?: object|null}} deps the facade of the slots
 * @returns {Promise<object>} the lists the editor reads (`tabs`, `panels`, `windowTabs`, `menu`, `shows(slot, key)`, `of(slot)`)
 */
export async function loadEditorParts({ t, request, root, kind, id, graph, manifest }) {
  const ctx = { t, request, root, kind, id, graph };
  const bar = root.querySelector(".ge-bar");
  const options = (slot, more = {}) => ({ builtins: noParts(BUILTINS[slot]), ctx: { ...ctx, ...more }, manifest });
  const lists = {};
  for (const slot of Object.keys(BUILTINS)) {
    const results = await runSlot(slot, options(slot, slot === TOOLBAR_SLOT ? { bar } : {}));
    lists[slot] = results.filter((result) => !result.failed).map(({ key, foreign, value }) => ({ key, foreign, part: foreign ? wrap(slot, key, value) : {} }));
  }
  // a part of the toolbar or of the windows binds its own element and gives nothing back
  for (const slot of [TOOLBAR_SLOT, WINDOWS_SLOT]) lists[slot] = lists[slot].map((each) => ({ ...each, part: {} }));
  return partsOf(lists);
}
