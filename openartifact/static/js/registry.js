/* The client side of a slot (ADR-131, addendum 20): `runSlot(slot, { builtins, ctx })` runs the built-in parts of a page region (the
 * factories the page imports itself) and the modules other distributions put into the same region.
 *
 * The server lists the foreign modules in `<script type="application/json" id="page-modules">`, a data block (the strict CSP leaves it
 * alone), and only when a page has any: `{ api, slots: { <slot>: { entries: [{key, module, config, order}], hidden: [key],
 * replaced: {key: module}, order: [key...] } } }`. Without it a page runs its built-ins and nothing else.
 *
 * A module is an ES module (under /static/) with `export default (ctx, config) => disposable | void`. `ctx` is the facade the page
 * documents for its slot plus `key` (the key of the part) and `uiApi` (UI_API_VERSION). A module that cannot be loaded or throws is
 * logged and skipped; it never breaks the page. A built-in that throws is the page's own bug and is not caught.
 *
 * `hidden` lists the parts the layout file hides: a built-in listed there is not run. `replaced` is part of the format and read by nobody
 * yet (it comes with the replacing of parts). */

/** The version of the facade modules get; the server puts the same number into the manifest (openartifact/ui/modules.py). */
export const UI_API_VERSION = 1;

/** The manifest of the page: the parsed data block, or `null` when there is none (or it is broken). */
export function readManifest(doc = typeof document === "undefined" ? null : document) {
  const block = doc?.getElementById?.("page-modules");
  if (!block) return null;
  try {
    return JSON.parse(block.textContent);
  } catch (problem) {
    console.error("page-modules: the manifest cannot be read", problem);
    return null;
  }
}

/** The parts of a slot in the order they run: the manifest's `order` first, then what it does not name (built-ins, then entries). */
export function planSlot(builtins, entry) {
  const foreign = new Map((entry?.entries ?? []).map((each) => [each.key, each]));
  const hidden = new Set(entry?.hidden ?? []);
  const keys = [];
  const add = (key) => hidden.has(key) || keys.includes(key) || keys.push(key);
  for (const key of entry?.order ?? []) if (key in builtins || foreign.has(key)) add(key);
  Object.keys(builtins).forEach(add);
  foreign.forEach((_, key) => add(key));
  return keys.map((key) => (key in builtins ? { key, factory: builtins[key] } : { key, ...foreign.get(key) }));
}

/**
 * Run the parts of `slot` in order.
 * @param {string} slot the id of the slot (`openartifact.settings.tabs`)
 * @param {{builtins?: Object<string, Function>, ctx?: object, manifest?: object|null}} options `builtins`: factory by key, called as
 *   `factory(ctx)`; `manifest`: the parsed manifest (by default the page's own)
 * @returns {Promise<Array<{key: string, foreign: boolean, value: *, failed: boolean}>>} what each part gave back, in order
 */
export async function runSlot(slot, { builtins = {}, ctx = {}, manifest = readManifest() } = {}) {
  const entry = manifest?.slots?.[slot];
  const results = [];
  for (const part of planSlot(builtins, entry)) {
    const facade = { ...ctx, key: part.key, uiApi: UI_API_VERSION };
    if (part.factory) {
      results.push({ key: part.key, foreign: false, value: await part.factory(facade), failed: false });
      continue;
    }
    try {
      const loaded = await import(part.module);
      if (typeof loaded.default !== "function") throw new TypeError("the module has no default export that is a function");
      results.push({ key: part.key, foreign: true, value: await loaded.default(facade, part.config ?? {}), failed: false });
    } catch (problem) {
      console.error(`page-modules: ${slot}/${part.key} (${part.module}) was skipped`, problem);
      results.push({ key: part.key, foreign: true, value: undefined, failed: true });
    }
  }
  return results;
}
