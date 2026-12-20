/* The loader of the lazy chunks (registry.js): a chunk is imported once, by a dynamic `import()`, and every caller shares the one promise.
 * A failed load clears the promise, so a later call tries again (a retry through a query string would make a second module instance, so it
 * is never used). Nothing loads on idle: a chunk starts when it is needed or on intent at a control (`watchIntent`). */
import { CHUNKS } from "./registry.js";
import { t } from "../i18n.js";

/** The stylesheet `file` of static/css, once: a chunk's own styles load with it (they are not on the page before). It is found by the URL the
 * loader itself came from, so it carries the same build. Resolves when the sheet applies; a failure removes the link, so a retry asks again. */
const sheets = new Map();
function sheet(file) {
  let promise = sheets.get(file);
  if (!promise) {
    const href = new URL(`../../css/${file}`, import.meta.url).href;
    promise = new Promise((resolve, reject) => {
      const link = Object.assign(document.createElement("link"), { rel: "stylesheet", href });
      link.addEventListener("load", () => resolve(), { once: true });
      link.addEventListener(
        "error",
        () => {
          link.remove();
          sheets.delete(file);
          reject(new Error(`stylesheet failed: ${file}`));
        },
        { once: true },
      );
      document.head.append(link);
    });
    sheets.set(file, promise);
  }
  return promise;
}

/** @type {Map<string, Promise<object>>} */
const pending = new Map();
const done = new Set();

/** Load the chunk `name` once; resolves with its module. A rejection removes the promise, so the next call starts again. */
export function load(name) {
  const chunk = CHUNKS[name];
  if (!chunk) return Promise.reject(new Error(`unknown chunk: ${name}`));
  let promise = pending.get(name);
  if (!promise) {
    promise = Promise.all([chunk.load(), ...(chunk.css ?? []).map(sheet)]).then(([module]) => module).then(
      (module) => {
        done.add(name);
        return module;
      },
      (error) => {
        pending.delete(name);
        throw error;
      },
    );
    pending.set(name, promise);
  }
  return promise;
}

/** "idle", "loading" or "loaded". */
export function state(name) {
  if (done.has(name)) return "loaded";
  return pending.has(name) ? "loading" : "idle";
}

/** The same as `load`, and a failure shows the alert of the page with a button that tries again (`onLoaded` runs after the retry as well).
 * Resolves with the module, or null when it failed. */
export async function loadWithAlert(name, onLoaded) {
  try {
    const module = await load(name);
    onLoaded?.(module);
    return module;
  } catch (error) {
    console.error(error);
    const root = document.querySelector("[data-alert]");
    const text = root?.querySelector("[data-alert-text]");
    const button = root?.querySelector("[data-alert-retry]");
    if (!root || !text || !button) return null;
    text.textContent = t("loading.chunk_failed");
    button.hidden = false;
    root.hidden = false;
    button.addEventListener(
      "click",
      (event) => {
        event.stopImmediatePropagation(); // the button does this instead of what the page's Retry does
        root.hidden = true;
        void loadWithAlert(name, onLoaded);
      },
      { once: true, capture: true },
    );
    return null;
  }
}

/** Start the chunk early when the user shows interest in `element`: the pointer rests on it for `dwell` ms, it takes the focus, or a
 * pointer is pressed on it. Never on idle. A failure here is silent: the real use asks again and shows the alert. */
export function watchIntent(element, name, { dwell = 100 } = {}) {
  if (!element) return;
  let timer = 0;
  const start = () => {
    window.clearTimeout(timer);
    if (state(name) === "idle") load(name).catch(() => {});
  };
  element.addEventListener("pointerenter", () => {
    window.clearTimeout(timer);
    timer = window.setTimeout(start, dwell);
  });
  element.addEventListener("pointerleave", () => window.clearTimeout(timer));
  element.addEventListener("focusin", start);
  element.addEventListener("pointerdown", start);
}
