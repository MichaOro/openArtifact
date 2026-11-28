/* What stands at the right edge of a dialog's header, from the close button to the left: a variant of the flexible icon list (icon-list.js),
 * with the same rule as the status bar and the icons of a node card: every entry has a fixed place in the order, only an active entry is drawn,
 * the drawn ones sit next to each other with no gap, anchored at the right edge. Left to right: the artifact number (quiet text, looked up and
 * not read), the button that leads back to where the card was asked for from ("Back to board"), the close button. Without the origin button the
 * number stands directly beside the close button; with it, the number stands beside the origin button. */
import { IconList } from "./icon-list.js";
import { defineVariant } from "./icon-list-model.js";

/** The places of the entries in a dialog's header, left to right. */
export const HEADER_ORDER = { number: 10, origin: 20, close: 30 };

/** What the header of a dialog allows. */
export const HEADER_TOOLS = defineVariant({
  name: "dialog header",
  allow: Object.keys(HEADER_ORDER),
  order: HEADER_ORDER,
  attrs: { key: "headerTool", order: "headerOrder" },
});

const SELECTORS = { number: "[data-modal-number]", origin: "[data-modal-origin]", close: "[data-modal-close]" };

/**
 * The icon list of a dialog's header (the dialogs made with `origin` or `subtitle`, see templates/components/modal.html), or null when the
 * dialog has none. The entries that exist in the header are placed in it; they are shown while they are not `hidden`.
 * @param {HTMLElement} dialog
 * @returns {IconList|null}
 */
export function headerTools(dialog) {
  const row = dialog.querySelector("[data-modal-tools]");
  if (!row) return null;
  const list = new IconList(row, HEADER_TOOLS);
  for (const [key, selector] of Object.entries(SELECTORS)) {
    const element = row.querySelector(selector);
    if (element) list.add({ key, element, visible: !element.hidden });
  }
  return list;
}
