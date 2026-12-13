/* The icons in the top right corner of a card of the board (ADR-149 addendum 1, the addendum of ADR-108), without the DOM: ONE flexible icon list
 * (components/icon-list.js) with the rule of every such list: a fixed order, only the active icons, no gap, anchored at the right edge and
 * growing to the left. Left to right: the buttons that other parts give the card (`openartifact.board.card-actions`, ADR-131 addendum 27, one
 * entry that holds them all), the watch icon of a card the acting person watches, the pin of a pinned card, the bin. The bin is drawn only while
 * the card is hovered or holds the focus (and always on a device without hover), so at rest the pin is the right-most icon and with the mouse
 * over the card the watch icon and the pin move one place to the left (the owner's order a). tests/js/card-icon-row-model.test.mjs. */
import { defineVariant, shownKeys } from "../components/icon-list-model.js";

/** The places of the icons, left to right. */
export const BOARD_CARD_ORDER = { actions: 10, watch: 20, pin: 30, delete: 40 };

/** What the corner of a board card allows. */
export const BOARD_CARD_ICONS = defineVariant({
  name: "board card",
  allow: Object.keys(BOARD_CARD_ORDER),
  order: BOARD_CARD_ORDER,
  attrs: { key: "boardIcon" },
});

/**
 * The entries of a card's row: which of them are active for this card.
 * @param {{watched?: boolean|null, pinned?: boolean, del?: boolean, actions?: number}} state `watched` and `pinned` of the card, `del` whether
 *   the layout draws the bin, `actions` how many buttons other parts gave the card
 * @returns {{key: string, order: number, visible: boolean}[]}
 */
export function rowEntries({ watched = false, pinned = false, del = true, actions = 0 } = {}) {
  return [
    { key: "actions", order: BOARD_CARD_ORDER.actions, visible: actions > 0 },
    { key: "watch", order: BOARD_CARD_ORDER.watch, visible: Boolean(watched) },
    { key: "pin", order: BOARD_CARD_ORDER.pin, visible: Boolean(pinned) },
    { key: "delete", order: BOARD_CARD_ORDER.delete, visible: Boolean(del) },
  ];
}

/**
 * The icons that are drawn, left to right: at rest without the bin, with the mouse over the card (`hover`, also the focus in the card or a
 * device without hover) with it at the right end.
 * @param {Parameters<typeof rowEntries>[0]} state
 * @param {{hover?: boolean}} [options]
 * @returns {string[]}
 */
export function shownIcons(state, { hover = false } = {}) {
  return shownKeys(rowEntries(state)).filter((key) => hover || key !== "delete");
}

/**
 * How many icon places the row takes at most (the bin drawn, every button of the other parts counted): the room the card keeps for the row,
 * so the text beside it does not move when the bin appears.
 * @param {Parameters<typeof rowEntries>[0]} state
 * @returns {number}
 */
export function rowSlots(state) {
  return shownIcons(state, { hover: true }).reduce((sum, key) => sum + (key === "actions" ? state.actions : 1), 0);
}
