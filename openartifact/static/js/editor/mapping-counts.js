/* The counters on the cards of the Mapping tab (ADR-181 addendum 1): how many lines come to a card ("← 2") and how many leave it ("3 →"). A flexible icon list like the others (components/icon-list.js,
 * one rule: fixed order, only an entry that is active is there, no gap, anchored at the right edge and growing to the left, `.ge-node__counts` in editor.css): "gets" has its place left of "gives", a
 * card that gets nothing shows only "gives" at the right edge, a card with no line has no list at all. The counter is a picture with its words as its name (the arrow and the number are read as
 * "gets values from 2 nodes"); it takes the pointer as the card does, so a click on it selects the card. Only the Mapping tab has them. */
import { IconList } from "../components/icon-list.js";
import { defineVariant } from "../components/icon-list-model.js";
import { tn } from "../i18n.js";

/** The places of the counters, left to right. */
export const COUNT_ORDER = { gets: 10, gives: 20 };

/** What the corner of a card allows for the counters. */
export const MAPPING_COUNTS = defineVariant({
  name: "mapping counts",
  allow: Object.keys(COUNT_ORDER),
  order: COUNT_ORDER,
  inactive: "detach",
  attrs: { key: "countKey", order: "countOrder" },
});

const states = new WeakMap(); // card -> {list, row, shown}: what a card has now, so that a card that is moved is not drawn again for it

/** The text of a counter: the arrow on the side the data comes from or goes to, and the number. */
export const countText = (key, count) => (key === "gets" ? `← ${count}` : `${count} →`);

/**
 * Show the counters of a card, change them, or take them away.
 * @param {HTMLElement} card the element of the node
 * @param {{gets: number, gives: number}|null} counts how many lines come to the card and leave it; null (or nought of both) takes the counters off
 */
export function syncCounts(card, counts) {
  const wanted = { gets: counts?.gets ?? 0, gives: counts?.gives ?? 0 };
  let state = states.get(card);
  if (!state) {
    if (!wanted.gets && !wanted.gives) return;
    state = { list: new IconList(null, MAPPING_COUNTS), row: null, shown: "" };
    states.set(card, state);
  }
  const key = `${wanted.gets}/${wanted.gives}`;
  if (state.shown === key && state.row?.isConnected === Boolean(wanted.gets || wanted.gives)) return;
  state.shown = key;
  if (!wanted.gets && !wanted.gives) {
    state.row?.remove();
    state.row = null;
    for (const name of Object.keys(COUNT_ORDER)) state.list.remove(name);
    return;
  }
  if (!state.row?.isConnected) {
    state.row = card.querySelector(":scope > .ge-node__counts") ?? Object.assign(document.createElement("div"), { className: "ge-node__counts" });
    state.list.row = state.row;
    card.append(state.row);
  }
  for (const name of Object.keys(COUNT_ORDER)) {
    if (!wanted[name]) {
      state.list.remove(name);
      continue;
    }
    const element = state.list.element(name) ?? Object.assign(document.createElement("span"), { className: `ge-count ge-count--${name}` });
    element.setAttribute("role", "img");
    element.textContent = countText(name, wanted[name]);
    state.list.add({ key: name, element, label: tn(`editor.mapping_focus.${name}`, wanted[name]), visible: true });
  }
}
