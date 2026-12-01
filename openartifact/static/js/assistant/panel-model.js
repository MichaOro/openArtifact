/* The state of the assistant panel (card #273), pure: whether it is open (remembered for the tab, not for the browser) and whether the
 * assistant has what it needs to answer. No DOM here; `panel.js` draws, a test calls these with a stand-in for the storage. */

/** The name in `sessionStorage` (tab-bound). `assistant/early.js` reads the same one through `keys.assistantOpen` of theme.js. */
export const OPEN_KEY = "oa.assistant.open";

/** Whether the panel was left open in this tab; false when nothing is stored or the storage is not there. */
export function readOpen(storage) {
  try {
    return storage?.getItem(OPEN_KEY) === "1";
  } catch {
    return false;
  }
}

/**
 * The box of the panel on a phone while the on-screen keyboard is up (card #276). `visual` is `window.visualViewport` (`height`,
 * `offsetTop`), `layoutHeight` the height of the layout viewport (`window.innerHeight`). Returns `{ height, top }` in pixels when the
 * visible area is smaller than the layout one by a real amount (the keyboard), else null: the CSS then keeps `100dvh`. A browser
 * without `visualViewport` (null) gives null.
 */
export function visibleBox(visual, layoutHeight) {
  if (!visual || !(visual.height > 0) || !(layoutHeight > 0)) return null;
  if (layoutHeight - visual.height < 80) return null; // the toolbar of the browser moves by less than a keyboard
  return { height: Math.round(visual.height), top: Math.max(0, Math.round(visual.offsetTop ?? 0)) };
}

/** Remember the state for this tab; a storage that refuses the write is no error (the panel still works, it just is not remembered). */
export function writeOpen(storage, open) {
  try {
    storage?.setItem(OPEN_KEY, open ? "1" : "0");
  } catch {
    /* storage unavailable */
  }
}

/**
 * Whether the notice "no provider and model yet" shows. `options` is the answer of `GET /api/settings/assistant/options`: its `current`
 * is what the saved setting resolves to now (a provider and a model, or the reasons it cannot be used). An answer that was not read
 * (null) decides nothing: the panel stays quiet rather than telling the user something it does not know.
 */
export function notConfigured(options) {
  const current = options?.current;
  if (!current) return false;
  return !current.provider_id || !current.model || (current.problems ?? []).length > 0;
}
