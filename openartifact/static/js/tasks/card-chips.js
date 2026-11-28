/* The chips of a board card (ADR-097, ADR-098) without the page: the status chip and the label chips are ONE collection, sorted by their text, cut
 * after a few with a "+k" for the rest. Only a status value whose "Show on card" is on and only the labels whose "Show on card" is on take part; the
 * computed marks of the card rules (ADR-071) are not part of it, they stay separate after it (`card-marks.js`).
 *
 * A chip is `{kind: "state" | "label", id, text, tone}`. */
import { chipState } from "./state-model.js";
import { visible as visibleLabels } from "./label-model.js";

/** How many chips a board card draws before it says "+k". */
export const MAX_CHIPS = 3;

/** The chips a card could show, unsorted: its status value (when that has "Show on card" on) and its labels (those that have it on). */
export function collect(task, states, labels) {
  const found = [];
  const state = chipState(states, task);
  if (state) found.push({ kind: "state", id: state.id, text: state.name, tone: state.tone, ...(state.hex ? { hex: state.hex } : {}) });
  for (const label of visibleLabels(task, labels)) found.push({ kind: "label", id: label.id, text: label.name, tone: label.tone, ...(label.hex ? { hex: label.hex } : {}) });
  return found;
}

/** The chips in alphabetical order of their text: case and accents ignored, numbers by value, in the order of `locale` (the page's language when the
 * caller passes it). Two chips with the same text keep a stable order: the status first, then by id. */
export function sorted(chips, locale = undefined) {
  const compare = new Intl.Collator(locale, { sensitivity: "base", numeric: true }).compare;
  return [...chips].sort((a, b) => compare(a.text, b.text) || (a.kind === b.kind ? 0 : a.kind === "state" ? -1 : 1) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
}

/** What the card draws: the first `max` chips of the sorted collection, how many more there are, and which ones those are (the hover text of "+k"). */
export function cardChips(task, states, labels, { max = MAX_CHIPS, locale = undefined } = {}) {
  const all = sorted(collect(task, states, labels), locale);
  return { shown: all.slice(0, max), more: Math.max(all.length - max, 0), rest: all.slice(max) };
}
