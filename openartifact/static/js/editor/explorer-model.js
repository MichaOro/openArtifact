/* Where the mapping explorer is and how wide it is, without a DOM: docked beside the editor (with a splitter), floating as a window inside the page, or a
 * sheet over the editor on a narrow screen. The moves are those of the assistant's window (assistant/dock-model.js: the same clamp, drag and arrow steps).
 *
 * NOTHING here is stored: not the place, not the width, not the mode, not the last choice. The explorer belongs to the view: it is closed and docked
 * whenever the view is entered, which is why this module has no storage at all (tests/js/explorer-model.test.mjs reads the sources to say so). */
import { FLOAT_MIN_WIDTH, STEP, STEP_BIG, canFloat, clampPos, defaultPos, dragPos, keyPos } from "../assistant/dock-model.js";

export { canFloat, clampPos, defaultPos, dragPos, keyPos };

/** The width the docked explorer has when it opens, in px. */
export const DEFAULT_WIDTH = 340;
export const MIN_WIDTH = 240;
/** The most the explorer takes of the room of the editor, so the canvas always keeps its larger part. */
export const MAX_SHARE = 0.6;
/** The size of the floating window, in px: the width, and how much of the height it takes at most. */
export const FLOAT_WIDTH = 360;
export const FLOAT_HEIGHT = 560;

/** How the explorer is shown at this width of the window: `sheet` below the line the assistant uses too (no docking, no floating), else the mode the user chose. */
export function modeFor(width, chosen) {
  if (!canFloat(width)) return "sheet";
  return chosen === "floating" ? "floating" : "docked";
}

/** The docked width kept between the minimum and the share of `room` (the width of the editor's main area); a value that is no number is the default. */
export function clampWidth(width, room) {
  const most = Math.max(MIN_WIDTH, Math.floor((Number.isFinite(room) ? room : 0) * MAX_SHARE));
  const wanted = typeof width === "number" && !Number.isNaN(width) ? width : DEFAULT_WIDTH; // infinity is "as wide as it may be"
  return Math.round(Math.min(Math.max(wanted, MIN_WIDTH), most));
}

/** The width after the splitter was dragged: `start` the width when it was grabbed, `from` and `to` the pointer then and now (to the left makes it wider: the explorer is on the right). */
export function widthAfterDrag(start, from, to, room) {
  return clampWidth(start + (from - to), room);
}

/** The width after an arrow key on the splitter (Left wider, Right narrower; 16 px, Shift 64 px), or null for any other key. */
export function widthAfterKey(width, key, shift, room) {
  const step = shift ? STEP_BIG : STEP;
  const delta = { ArrowLeft: step, ArrowRight: -step }[key];
  if (delta === undefined && key !== "Home" && key !== "End") return null;
  if (key === "Home") return clampWidth(MIN_WIDTH, room);
  if (key === "End") return clampWidth(Infinity, room);
  return clampWidth(width + delta, room);
}

/** The first place of the floating window: where the docked explorer was (`rect`, its box), else the top right of the viewport, kept inside. */
export function firstFloatPos(rect, size, viewport) {
  if (rect && rect.width > 0) return defaultPos({ left: rect.left, top: rect.top }, size, viewport);
  return clampPos({ x: viewport.width - size.width - 16, y: 72 }, size, viewport);
}

/** The size of the floating window in this viewport: the fixed width and as much of the height as fits, never larger than the viewport. */
export function floatSize(viewport) {
  return { width: Math.min(FLOAT_WIDTH, viewport.width), height: Math.min(FLOAT_HEIGHT, Math.max(0, viewport.height - 32)) };
}

/** The topmost modal window of a list of the windows that were opened modally, in the order they were opened (its open ones only), or null. */
export function topModal(opened) {
  return opened.length ? opened[opened.length - 1] : null;
}

/** The order of the open modal windows after a change: those that stay keep their place, those that are new come last (in document order), those that closed are gone. */
export function modalOrder(previous, nowOpen) {
  const open = new Set(nowOpen);
  return [...previous.filter((d) => open.has(d)), ...nowOpen.filter((d) => !previous.includes(d))];
}

export { FLOAT_MIN_WIDTH };
