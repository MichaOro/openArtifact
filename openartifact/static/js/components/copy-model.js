/* The pure rules of the copy button (components/copy-button.js), kept apart so they are tested without a browser. */

/** A text shorter than this, on one line, is quicker to select than to copy with a button: no button. */
export const MIN_LENGTH = 80;

/**
 * Whether a text gets a copy button: it is not empty, and it has more than one line or at least `minLength` characters (`always` for a block that
 * is never short, such as a prompt field the user fills). Short single lines (a name, a number) do not.
 * @param {string} text @param {{minLength?: number, always?: boolean}} [options]
 */
export function shouldOffer(text, { minLength = MIN_LENGTH, always = false } = {}) {
  const value = typeof text === "string" ? text : "";
  if (!value.trim()) return false;
  const trimmed = value.trim(); // the newline a command ends its output with does not make a second line
  return always || trimmed.includes("\n") || trimmed.length >= minLength;
}

/** The text a block holds as the page has it: the current value of a field, else the whole text content (never what is merely visible). */
export function blockText(block) {
  if (typeof block?.value === "string") return block.value;
  return block?.textContent ?? "";
}

/** The slack in pixels before a text counts as scrolling: a border or a rounded height is no scrollbar. */
export const SCROLL_TOLERANCE = 2;

/**
 * Whether a box scrolls: its content is higher than the room it has (ADR-096).
 * @param {number} scrollHeight @param {number} clientHeight @param {number} [tolerance]
 */
export function isScrollable(scrollHeight, clientHeight, tolerance = SCROLL_TOLERANCE) {
  return scrollHeight - clientHeight > tolerance;
}

/**
 * Whether a block that sits in a box that scrolls is cut off by it: it starts within the box's room (`top` from the content's start, whatever the scroll
 * position) and ends beyond it. A short block above the fold is whole, and so is one that starts below it: that box scrolls for other reasons.
 * @param {number} top @param {number} height @param {number} room the visible height of the box @param {number} [tolerance]
 */
export function runsPast(top, height, room, tolerance = SCROLL_TOLERANCE) {
  return top < room - tolerance && isScrollable(top + height, room, tolerance);
}

/**
 * Whether the expand control is offered next to the copy button: the copy button is there, the text has a scrollbar in its room, and this is
 * not the expanded view itself (`expand: false`: there the text is already shown as large as the window allows).
 * @param {{copyShown: boolean, scrolls: boolean, expand?: boolean}} state
 */
export function shouldExpand({ copyShown, scrolls, expand = true }) {
  return Boolean(expand && copyShown && scrolls);
}
