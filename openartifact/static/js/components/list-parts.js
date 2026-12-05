/* The parts other distributions add to the list pages (ADR-131, addendum 25): `loadListParts(list, ctx)` runs the modules the page's manifest names
 * for this list in the three slots of components/list-slots.js and gives their results in the order of the slots; the three functions
 * below put them next to what the page draws itself. A page whose manifest names nothing for its list gets `null` and does what it always did.
 * A module that does not load, answers wrongly or throws for one entry is logged and left out; the page is never broken by it. */
import { readManifest, runSlot } from "../registry.js";
import { BUILTIN_COLUMNS, BUILTIN_ROW_ACTIONS, BUILTIN_TABS, COLUMNS_SLOT, ROW_ACTIONS_SLOT, TABS_SLOT } from "./list-slots.js";

const SLOTS = { tabs: TABS_SLOT, columns: COLUMNS_SLOT, rowActions: ROW_ACTIONS_SLOT };
const BUILTINS = { tabs: BUILTIN_TABS, columns: BUILTIN_COLUMNS, rowActions: BUILTIN_ROW_ACTIONS };

const isFor = (list) => (entry) => !Array.isArray(entry.config?.lists) || entry.config.lists.includes(list);

/** The manifest reduced to the entries for `list`, or null when there are no parts and no hidden part for it in any of the three slots. */
export function manifestFor(manifest, list) {
  const slots = {};
  for (const slot of Object.values(SLOTS)) {
    const found = manifest?.slots?.[slot];
    const entries = (found?.entries ?? []).filter(isFor(list));
    if (entries.length || found?.hidden?.length) slots[slot] = { ...found, entries }; // a hidden built-in part is a reason to run the slot too
  }
  return Object.keys(slots).length ? { api: manifest.api, slots } : null;
}

/** The results of the modules of the slots of `list` in the order of each slot (`runSlot`: built-in parts have no value), or null. */
export async function loadListParts(list, ctx, { manifest = readManifest() } = {}) {
  const own = manifestFor(manifest, list);
  if (!own) return null;
  const parts = {};
  for (const [name, slot] of Object.entries(SLOTS)) {
    const keys = (BUILTINS[name][list] ?? []).map((each) => `${list}.${each}`);
    parts[name] = own.slots[slot] ? await runSlot(slot, { builtins: Object.fromEntries(keys.map((key) => [key, () => undefined])), ctx: { ...ctx, list }, manifest: own }) : null;
  }
  return parts;
}

/** What one part gives for one entry; a part that throws gives nothing (and is logged). */
function answer(part, entry) {
  try {
    return typeof part.value === "function" ? part.value(entry) : null;
  } catch (problem) {
    console.error(`page-modules: ${part.key} failed for an entry`, problem);
    return null;
  }
}

/** The tabs of the panel for one entry: the page's own (`builtin`: `[{key, ...}]`, by the name without the list) and the parts', in the order of
 * the slot; without parts, the page's own as they are. */
export function tabsOf(list, results, builtin, entry) {
  if (!results) return builtin;
  const tabs = [];
  for (const part of results) {
    if (!part.foreign) {
      const own = builtin.find((tab) => `${list}.${tab.key}` === part.key);
      if (own) tabs.push(own);
      continue;
    }
    const made = answer(part, entry);
    if (made && typeof made.render === "function" && typeof made.label === "string") tabs.push({ key: part.key, label: made.label, disabled: made.disabled === true, render: made.render });
  }
  return tabs;
}

/** The nodes the columns add to the facts line of one entry, in the order of the slot. */
export function columnsOf(results, entry) {
  return (results ?? [])
    .filter((part) => part.foreign)
    .map((part) => answer(part, entry))
    .filter((value) => value !== null && value !== undefined && value !== "")
    .map((value) => {
      if (typeof value === "object" && typeof value.nodeType === "number") return value;
      const span = document.createElement("span");
      span.textContent = String(value);
      return span;
    });
}

/** The extra buttons of one entry: `{key, icon, label, run}` in the order of the slot. */
export function rowActionsOf(results, entry) {
  return (results ?? [])
    .filter((part) => part.foreign)
    .map((part) => ({ part, made: answer(part, entry) }))
    .filter(({ made }) => made && typeof made.icon === "string" && typeof made.label === "string" && typeof made.run === "function")
    .map(({ part, made }) => ({
      key: part.key,
      icon: made.icon,
      label: made.label,
      run: (item) => {
        try {
          return made.run(item);
        } catch (problem) {
          console.error(`page-modules: ${part.key} failed`, problem);
          return undefined;
        }
      },
    }));
}
