/* The parts other distributions add to the list pages (ADR-131, addendum 25): the manifest reduced to one list, the tabs, the facts and the
 * buttons in the order of the slots, a part for another list left alone, and every kind of failure isolated. */
import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { afterEach, beforeEach, test } from "node:test";

const JS = "../../openartifact/static/js/";
const { columnsOf, loadListParts, manifestFor, rowActionsOf, tabsOf } = await import(`${JS}components/list-parts.js`);
const slots = await import(`${JS}components/list-slots.js`);
const { UI_API_VERSION } = await import(`${JS}registry.js`);
const dir = mkdtempSync(join(tmpdir(), "list-parts-"));

function module(name, body) {
  const path = join(dir, `${name}.mjs`);
  writeFileSync(path, body);
  return pathToFileURL(path).href;
}

const realError = console.error;
let logged;
beforeEach(() => {
  logged = [];
  console.error = (...args) => logged.push(args);
  globalThis.document = { createElement: () => ({ textContent: "", nodeType: 1 }) };
});
afterEach(() => {
  console.error = realError;
  delete globalThis.document;
});

const entry = (key, module, config, order) => ({ key, module, config, order });
const slot = (entries, order) => ({ entries, hidden: [], replaced: {}, order });
const manifest = (parts) => ({ api: UI_API_VERSION, slots: parts });
const ctx = { t: (key) => key, request: async () => ({}), reload: () => {} };

test("the built-in keys are the ones of every list, each with the pencil and the bin", () => {
  assert.deepEqual(slots.LISTS, ["pipelines", "actions", "guards", "agents"]);
  for (const list of slots.LISTS) {
    assert.ok(slots.BUILTIN_TABS[list].includes("changes"), list);
    assert.deepEqual(slots.BUILTIN_ROW_ACTIONS[list], ["edit", "delete"]);
  }
});

test("without a manifest, or one that names nothing for the list, there are no parts and the page does what it always did", async () => {
  assert.equal(manifestFor(null, "agents"), null);
  const other = manifest({ [slots.TABS_SLOT]: slot([entry("t", "x.js", { lists: ["guards"] }, 600)], []) });
  assert.equal(manifestFor(other, "agents"), null);
  assert.equal(await loadListParts("agents", ctx, { manifest: other }), null);
  const builtin = [{ key: "overview" }];
  assert.equal(tabsOf("agents", null, builtin, {}), builtin);
  assert.deepEqual(columnsOf(null, {}), []);
  assert.deepEqual(rowActionsOf(null, {}), []);
});

test("a part without lists is for every list; one with lists only for those", () => {
  const mixed = manifest({
    [slots.COLUMNS_SLOT]: slot([entry("all", "a.js", {}, 300), entry("some", "b.js", { lists: ["agents", "guards"] }, 400)], []),
  });
  const keys = (list) => manifestFor(mixed, list)?.slots[slots.COLUMNS_SLOT].entries.map((e) => e.key);
  assert.deepEqual(keys("pipelines"), ["all"]);
  assert.deepEqual(keys("agents"), ["all", "some"]);
  assert.deepEqual(keys("guards"), ["all", "some"]);
});

test("tabs: a foreign tab stands where the slot puts it, gets the facade and may be left out for an entry", async () => {
  globalThis.__seen = [];
  const tab = module("tab", "export default (ctx, config) => { globalThis.__seen.push([ctx.key, ctx.list, ctx.uiApi, typeof ctx.t, typeof ctx.request, typeof ctx.reload, config]); return (item) => item.big ? { label: `Big ${item.name}`, render: (body, e) => body.push(e.name), disabled: item.off === true } : null; };");
  const built = ["overview", "usage", "versions", "changes"].map((name) => `agents.${name}`);
  const found = manifest({ [slots.TABS_SLOT]: slot([entry("extra", tab, { lists: ["agents"], flag: 1 }, 250)], [built[0], built[1], "extra", built[2], built[3]]) });
  const parts = await loadListParts("agents", ctx, { manifest: found });
  const builtin = ["overview", "usage", "versions", "changes"].map((key) => ({ key, label: key }));
  const keysFor = (item) => tabsOf("agents", parts.tabs, builtin, item).map((t) => t.key);
  assert.deepEqual(keysFor({ big: true, name: "a" }), ["overview", "usage", "extra", "versions", "changes"]);
  assert.deepEqual(keysFor({ big: false }), ["overview", "usage", "versions", "changes"]);
  const made = tabsOf("agents", parts.tabs, builtin, { big: true, name: "a", off: true }).find((t) => t.key === "extra");
  assert.equal(made.label, "Big a");
  assert.equal(made.disabled, true);
  const body = [];
  made.render(body, { name: "a" });
  assert.deepEqual(body, ["a"]);
  assert.deepEqual(globalThis.__seen[0], ["extra", "agents", UI_API_VERSION, "function", "function", "function", { lists: ["agents"], flag: 1 }]);
});

test("columns and row actions: values in the order of the slot, strings become nodes", async () => {
  const column = module("column", "export default () => (item) => item.n > 1 ? `${item.n} runs` : null;");
  const action = module("action", "export default () => (item) => ({ icon: 'play', label: `Run ${item.name}`, run: (e) => `ran ${e.name}` });");
  const found = manifest({
    [slots.COLUMNS_SLOT]: slot([entry("runs", column, {}, 150)], ["pipelines.nodes", "runs"]),
    [slots.ROW_ACTIONS_SLOT]: slot([entry("go", action, {}, 300)], ["pipelines.edit", "pipelines.delete", "go"]),
  });
  const parts = await loadListParts("pipelines", ctx, { manifest: found });
  assert.deepEqual(columnsOf(parts.columns, { n: 3 }).map((n) => n.textContent), ["3 runs"]);
  assert.deepEqual(columnsOf(parts.columns, { n: 1 }), []);
  const [button] = rowActionsOf(parts.rowActions, { name: "p" });
  assert.deepEqual([button.key, button.icon, button.label], ["go", "play", "Run p"]);
  assert.equal(button.run({ name: "p" }), "ran p");
});

test("a part that cannot be loaded, has no function, throws or answers wrongly is logged and skipped, never breaking the others", async () => {
  const good = module("good", "export default () => () => 'fine';");
  const noFunction = module("none", "export default 5;");
  const loadsBad = module("loads-bad", "export default () => { throw new Error('at load'); };");
  const asksBad = module("asks-bad", "export default () => () => { throw new Error('per entry'); };");
  const wrong = module("wrong", "export default () => () => ({ icon: 1 });");
  const found = manifest({
    [slots.COLUMNS_SLOT]: slot(
      [entry("missing", join(dir, "nope.mjs"), {}, 110), entry("none", noFunction, {}, 120), entry("loads", loadsBad, {}, 130), entry("asks", asksBad, {}, 140), entry("good", good, {}, 150)],
      [],
    ),
    [slots.ROW_ACTIONS_SLOT]: slot([entry("wrong", wrong, {}, 110)], []),
  });
  const parts = await loadListParts("guards", ctx, { manifest: found });
  assert.deepEqual(columnsOf(parts.columns, {}).map((n) => n.textContent), ["fine"]);
  assert.deepEqual(rowActionsOf(parts.rowActions, {}), []);
  assert.ok(logged.length >= 4);
});
