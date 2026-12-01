/* The lists in the data of a step (card #237), without a DOM: which fields of `data` are lists and how each item reads in the step's
 * detail. A list is a JSON array under a name in `data` (ADR-120); tasks/history-step.js draws it as a folded, numbered list. Tests: tests/js/list-model.test.mjs. */

/** The most characters of one item the step shows; the whole item stays in the raw data block. */
export const ITEM_PREVIEW = 200;
/** The most items one list shows; the rest is in the raw data block (a list may have a thousand). */
export const ITEMS_SHOWN = 200;

/** One item as a line: a text as it is, anything else as compact JSON; cut at `ITEM_PREVIEW` characters with an ellipsis. */
export function itemText(item) {
  const text = typeof item === "string" ? item : JSON.stringify(item) ?? String(item);
  return text.length > ITEM_PREVIEW ? `${text.slice(0, ITEM_PREVIEW)}…` : text;
}

/**
 * The fields of `data` that are lists with at least one item, in the order of the data.
 * @param {object|null|undefined} data the `data` of a step
 * @returns {{name: string, count: number, items: string[], hidden: number}[]} `items`: the lines shown (at most `ITEMS_SHOWN`), `hidden`: how many more there are
 */
export function listFields(data) {
  if (!data || typeof data !== "object" || Array.isArray(data)) return [];
  return Object.entries(data)
    .filter(([, value]) => Array.isArray(value) && value.length > 0)
    .map(([name, value]) => ({ name, count: value.length, items: value.slice(0, ITEMS_SHOWN).map(itemText), hidden: Math.max(0, value.length - ITEMS_SHOWN) }));
}
