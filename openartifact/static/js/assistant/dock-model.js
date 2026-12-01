/* The dock state of the assistant panel (card 277), pure: docked next to the navigation (the default) or a floating window inside the
 * application, and where the window lies. No DOM here; `dock.js` draws, a test calls these with a stand-in for the storage.
 *
 * Both values live in `sessionStorage` (this tab only, the browser forgets them with the session). The assistant itself never reads them.
 * `assistant/early.js` reads the same two names (through `keys.assistantDock` and `keys.assistantPos` of theme.js) before first paint. */

export const DOCK_KEY = "oa.assistant.dock";
export const POS_KEY = "oa.assistant.pos";
/** The width from which the panel can float; below it the phone layout (card 276) is the whole screen. The line of assistant.css. */
export const FLOAT_MIN_WIDTH = 640;
export const STEP = 16;
export const STEP_BIG = 64;

/** "floating" or "docked"; anything else, or no storage, is the default: docked. */
export function readDock(storage) {
  try {
    return storage?.getItem(DOCK_KEY) === "floating" ? "floating" : "docked";
  } catch {
    return "docked";
  }
}

export function writeDock(storage, dock) {
  try {
    storage?.setItem(DOCK_KEY, dock === "floating" ? "floating" : "docked");
  } catch {
    /* storage unavailable: the window just is not remembered */
  }
}

/** The stored place as `{ x, y }` (numbers), or null when nothing usable is there: not JSON, not an object, a value that is no finite number. */
export function readPos(storage) {
  try {
    const raw = storage?.getItem(POS_KEY);
    if (!raw) return null;
    const value = JSON.parse(raw);
    if (!value || typeof value !== "object") return null;
    const { x, y } = value;
    return typeof x === "number" && typeof y === "number" && Number.isFinite(x) && Number.isFinite(y) ? { x, y } : null;
  } catch {
    return null;
  }
}

export function writePos(storage, pos) {
  try {
    storage?.setItem(POS_KEY, JSON.stringify({ x: Math.round(pos.x), y: Math.round(pos.y) }));
  } catch {
    /* storage unavailable */
  }
}

/**
 * The place of the window, kept FULLY inside the viewport: `pos` is the top left corner, `size` `{ width, height }` of the window,
 * `viewport` `{ width, height }` of the visible area. A window larger than the viewport sits at 0 (its top left corner stays visible).
 * A value that is no number counts as 0. Whole pixels.
 */
export function clampPos(pos, size, viewport) {
  const limit = (value, room) => Math.round(Math.max(0, Math.min(Number.isFinite(value) ? value : 0, room)));
  return {
    x: limit(pos?.x, viewport.width - size.width),
    y: limit(pos?.y, viewport.height - size.height),
  };
}

/** The first place of the window: where the docked panel was (`rect`, its bounding box), so there is no jump, kept inside the viewport. */
export function defaultPos(rect, size, viewport) {
  return clampPos({ x: rect?.left ?? 0, y: rect?.top ?? 0 }, size, viewport);
}

/** The place after a drag: `start` the window's corner when it was grabbed, `from` and `to` the pointer then and now. Not clamped. */
export function dragPos(start, from, to) {
  return { x: start.x + (to.x - from.x), y: start.y + (to.y - from.y) };
}

/** The place after an arrow key on the handle (16 px, Shift 64 px), or null for any other key. Not clamped. */
export function keyPos(pos, key, shift) {
  const step = shift ? STEP_BIG : STEP;
  const move = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[key];
  return move ? { x: pos.x + move[0], y: pos.y + move[1] } : null;
}

/** Whether the window can float at this width (below it the full-screen layout applies in any case). */
export function canFloat(width) {
  return width >= FLOAT_MIN_WIDTH;
}
