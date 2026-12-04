/* The parts of the graph editor (ADR-131, addendum 26): built-ins alone, the parts of other distributions in the order of the manifest with the facade,
 * what the layout hides, a failing part skipped, and the registers of the node window. */
import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { afterEach, beforeEach, test } from "node:test";

const JS = "../../openartifact/static/js/editor/";
const { builtinParts, loadEditorParts } = await import(`${JS}parts.js`);
const slots = await import(`${JS}slots.js`);
const { registersOf, registerNodeWindow } = await import(`${JS}node-window-model.js`);
const { UI_API_VERSION } = await import("../../openartifact/static/js/registry.js");
const dir = mkdtempSync(join(tmpdir(), "editor-parts-"));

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
});
afterEach(() => {
  console.error = realError;
});

const bar = { name: "the bar" };
const root = { querySelector: (selector) => (selector === ".ge-bar" ? bar : null) };
const deps = (manifest) => ({ t: (key) => key, request: async () => ({}), root, kind: "pipeline", id: "p1", graph: () => ({ id: "p1" }), manifest });
const entry = (entries, hidden, order) => ({ entries, hidden, replaced: {}, order });
const manifestOf = (slotEntries) => ({ api: UI_API_VERSION, slots: slotEntries });
const keys = (list) => list.map((each) => each.key);

test("built-ins alone: every slot lists the built-in keys in order and nothing is foreign", async () => {
  const parts = await loadEditorParts(deps(null));
  for (const [slot, expected] of Object.entries(slots.BUILTINS)) {
    assert.deepEqual(keys(parts.of(slot)), expected, slot);
    assert.ok(parts.of(slot).every((each) => !each.foreign), slot);
  }
  assert.deepEqual(keys(builtinParts().of(slots.TABS_SLOT)), slots.BUILTIN_TABS);
  assert.equal(parts.shows(slots.TABS_SLOT, "mock"), true);
});

test("a part of another distribution sits where the manifest puts it and gets the facade", async () => {
  const seen = [];
  globalThis.__seen = seen;
  const toolbar = module("toolbar", "export default (ctx, config) => { globalThis.__seen.push([ctx.key, ctx.uiApi, ctx.bar.name, ctx.kind, ctx.id, ctx.graph().id, typeof ctx.t, typeof ctx.request, config]); return { ignored: true }; };");
  const tab = module("tab", "export default () => ({ label: 'Extra', applies: (node) => node.kind === 'code', render: (node) => ({ text: node.kind }) });");
  const panel = module("panel", "export default () => ({ render: () => ({ text: 'panel' }) });");
  const window = module("window", "export default () => ({ label: 'Notes', build: () => ({ element: 1 }) });");
  const menu = module("menu", "export default () => ({ label: 'Extra', onSelect: (node, targets) => globalThis.__seen.push(['select', node.id, targets.length]) });");
  const order = (slot, key, at) => [...slots.BUILTINS[slot].slice(0, at), key, ...slots.BUILTINS[slot].slice(at)];
  const parts = await loadEditorParts(
    deps(
      manifestOf({
        [slots.TOOLBAR_SLOT]: entry([{ key: "extra", module: toolbar, config: { a: 1 }, order: 350 }], [], order(slots.TOOLBAR_SLOT, "extra", 3)),
        [slots.TABS_SLOT]: entry([{ key: "extra", module: tab, config: {}, order: 250 }], [], order(slots.TABS_SLOT, "extra", 2)),
        [slots.INSPECTOR_PANELS_SLOT]: entry([{ key: "extra", module: panel, config: {}, order: 350 }], [], [...slots.BUILTIN_INSPECTOR_PANELS, "extra"]),
        [slots.NODE_WINDOW_TABS_SLOT]: entry([{ key: "extra", module: window, config: {}, order: 250 }], [], [...slots.BUILTIN_NODE_WINDOW_TABS, "extra"]),
        [slots.CANVAS_MENU_SLOT]: entry([{ key: "extra", module: menu, config: {}, order: 650 }], [], order(slots.CANVAS_MENU_SLOT, "extra", 6)),
      }),
    ),
  );
  assert.deepEqual(seen[0], ["extra", UI_API_VERSION, "the bar", "pipeline", "p1", "p1", "function", "function", { a: 1 }]);
  assert.deepEqual(keys(parts.of(slots.TOOLBAR_SLOT)).slice(2, 5), ["publication", "extra", "spacer"]);
  assert.deepEqual(keys(parts.tabs), ["settings", "dry-run", "extra", "mock", "observe"]);
  assert.deepEqual(keys(parts.panels), [...slots.BUILTIN_INSPECTOR_PANELS, "extra"]);
  assert.deepEqual(keys(parts.menu).slice(5, 8), ["duplicate", "extra", "guard"]);
  // the toolbar's part gave nothing back that the editor reads; a part of a list is guarded
  assert.deepEqual(parts.of(slots.TOOLBAR_SLOT)[3].part, {});
  const tabPart = parts.tabs[2].part;
  assert.equal(tabPart.applies({ kind: "code" }), true);
  assert.equal(tabPart.applies({ kind: "if" }), false);
  assert.deepEqual(tabPart.render({ kind: "code" }), { text: "code" });
  parts.menu[6].part.onSelect({ id: "n1" }, [1, 2]);
  assert.deepEqual(seen.at(-1), ["select", "n1", 2]);
  assert.equal(parts.panels[3].part.applies({}), true, "a part without applies applies to every node");
});

test("a part that is hidden is not in the list, a built-in that is not hidden still is", async () => {
  const parts = await loadEditorParts(deps(manifestOf({ [slots.TABS_SLOT]: entry([], ["mock", "observe"], slots.BUILTIN_TABS) })));
  assert.deepEqual(keys(parts.tabs), ["settings", "dry-run"]);
  assert.equal(parts.shows(slots.TABS_SLOT, "mock"), false);
  assert.equal(parts.shows(slots.TABS_SLOT, "dry-run"), true);
  assert.equal(parts.shows(slots.CANVAS_MENU_SLOT, "copy"), true);
});

test("a part that cannot load is logged and left out; a function that throws gives no tab and no panel", async () => {
  const broken = module("broken", "export default () => { throw new Error('no'); };");
  const throwing = module("throwing", "export default () => ({ label: 'x', applies: () => { throw new Error('applies'); }, render: () => { throw new Error('render'); } });");
  const parts = await loadEditorParts(
    deps(
      manifestOf({
        [slots.TABS_SLOT]: entry(
          [
            { key: "broken", module: broken, config: {}, order: 250 },
            { key: "missing", module: pathToFileURL(join(dir, "nope.mjs")).href, config: {}, order: 260 },
            { key: "throwing", module: throwing, config: {}, order: 270 },
          ],
          [],
          [...slots.BUILTIN_TABS, "broken", "missing", "throwing"],
        ),
      }),
    ),
  );
  assert.deepEqual(keys(parts.tabs), [...slots.BUILTIN_TABS, "throwing"]);
  assert.equal(logged.length >= 2, true);
  assert.equal(parts.tabs.at(-1).part.applies({}), false, "a throwing applies says no");
  assert.equal(parts.tabs.at(-1).part.render({}), undefined);
});

test("the registers of the node window: the kind's own, then Settings, then the ones that apply", async () => {
  registerNodeWindow({ kind: "demo", main: { key: "demo-main", label: () => "Demo", build: () => ({}) } });
  const spec = { main: { key: "demo-main", label: () => "Demo" } };
  assert.deepEqual(registersOf(spec).map((r) => r.key), ["demo-main", "settings"]);
  const foreign = (key, applies) => ({ key, foreign: true, part: { label: key, applies } });
  const list = [{ key: "main", foreign: false }, foreign("early", () => true), { key: "settings", foreign: false }, foreign("no", () => false), foreign("settings", () => true), foreign("demo-main", () => true), foreign("late", () => true)];
  assert.deepEqual(registersOf(spec, list, {}, {}).map((r) => r.key), ["demo-main", "early", "settings", "late"]);
  assert.deepEqual(registersOf(spec, builtinParts().windowTabs).map((r) => r.key), ["demo-main", "settings"], "the built-in list is the two registers");
  assert.deepEqual(registersOf(spec, [{ key: "main", foreign: false }]).map((r) => r.key), ["demo-main"], "Settings hidden: only the kind's own");
});
