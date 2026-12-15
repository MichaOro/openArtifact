/* Placement of a popover next to its anchor: clamped to the window, flipped upwards when there is
 * no room below. Shared by the pickers. */

const MARGIN = 8;

/**
 * @param {HTMLElement} el the visible popover
 * @param {(size: {width: number, height: number}) => {left: number, top: number, flipTop: number}} anchor
 *   where it would like to be, and where to go instead if it does not fit below
 */
export function placePopover(el, anchor) {
  const size = el.getBoundingClientRect();
  const { left, top, flipTop } = anchor(size);
  const y = top + size.height > window.innerHeight - MARGIN ? Math.max(MARGIN, flipTop) : top;
  const x = Math.min(Math.max(MARGIN, left), window.innerWidth - size.width - MARGIN);
  el.style.left = `${x}px`;
  el.style.top = `${y}px`;
}

/**
 * Where a popover that sits at a point goes so that all of it is inside the window: shifted up and left as far as it needs,
 * and, when it is taller than the window even at the top, with its height capped (the caller lets its list scroll).
 * Pure: the numbers in, the numbers out.
 * @param {{x: number, y: number}} point where it would like its top left corner
 * @param {{width: number, height: number}} size its natural size
 * @param {{width: number, height: number}} view the window
 * @param {number} [margin] the gap kept to the edges
 * @returns {{left: number, top: number, maxHeight: number}}
 */
export function fitInView({ x, y }, size, view, margin = MARGIN) {
  const maxHeight = Math.max(0, view.height - 2 * margin);
  const height = Math.min(size.height, maxHeight);
  const top = Math.max(margin, Math.min(y, view.height - margin - height));
  const left = Math.max(margin, Math.min(x, view.width - margin - size.width));
  return { left, top, maxHeight };
}

/** Put a popover at a point, fully inside the window (see fitInView); call again whenever its height changes. */
export function placeInView(el, point) {
  el.style.maxHeight = "";
  const size = el.getBoundingClientRect();
  const { left, top, maxHeight } = fitInView(point, size, { width: window.innerWidth, height: window.innerHeight });
  el.style.maxHeight = `${maxHeight}px`;
  el.style.left = `${left}px`;
  el.style.top = `${top}px`;
}
