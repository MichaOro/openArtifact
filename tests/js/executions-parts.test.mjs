/* The parts of the executions page (ADR-131, addendum 21): built-ins alone, the parts of other distributions in the order of the manifest,
 * a failing part skipped without harm, the extra filters in the address and the query, a foreign summary tile. */
import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { afterEach, beforeEach, test } from "node:test";

const JS = "../../openartifact/static/js/executions/";
const { loadParts } = await import(`${JS}parts.js`);
const { Filters } = await import(`${JS}filters.js`);
const { SummaryStrip } = await import(`${JS}summary.js`);
const slots = await import(`${JS}slots.js`);
const { UI_API_VERSION } = await import("../../openartifact/static/js/registry.js");
const dir = mkdtempSync(join(tmpdir(), "executions-parts-"));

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

const deps = (manifest) => ({ t: (key) => key, request: async () => ({}), reload: () => {}, onDelete: () => {}, onStop: () => {}, manifest });
const entry = (slot, entries, order) => ({ [slot]: { entries, hidden: [], replaced: {}, order } });
const manifestOf = (...slotEntries) => ({ api: UI_API_VERSION, slots: Object.assign({}, ...slotEntries) });

test("built-ins alone: the columns, row actions and tiles of distribution 0, no extra filter", async () => {
  const parts = await loadParts(deps(null));
  assert.deepEqual(parts.columns.map((c) => c.key), slots.BUILTIN_COLUMNS);
  assert.deepEqual(parts.actions.map((a) => [a.key, a.selector]), [["stop", "[data-stop]"], ["delete", "[data-delete]"]]);
  assert.deepEqual(Object.keys(parts.tiles), slots.BUILTIN_SUMMARY);
  assert.deepEqual([parts.params, parts.hooks], [[], []]);
});

test("a part of another distribution sits where the manifest's order puts it and gets the facade", async () => {
  const seen = [];
  globalThis.__seen = seen;
  const column = module("column", "export default (ctx, config) => { globalThis.__seen.push([ctx.key, ctx.uiApi, typeof ctx.t, typeof ctx.request, config]); return { fill: (cell, e) => { cell.text = `${config.prefix}${e.number}`; } }; };");
  const action = module("action", "export default (ctx) => { globalThis.__seen.push(['action', typeof ctx.reload]); return { fill: (b, e) => { b.seen = e.number; }, run: (e) => globalThis.__seen.push(['run', e.number]) }; };");
  const tile = module("tile", "export default () => ({ filters: { status: ['failed'] }, value: (s) => s.total * 2 });");
  const filter = module("filter", "export default () => ({ params: ['region'], mayInclude: (e, values) => e.region === values.region[0] });");
  const parts = await loadParts(
    deps(
      manifestOf(
        entry(slots.COLUMNS_SLOT, [{ key: "extra", module: column, config: { prefix: "#" }, order: 650 }], [...slots.BUILTIN_COLUMNS.slice(0, 5), "extra", ...slots.BUILTIN_COLUMNS.slice(5)]),
        entry(slots.ROW_ACTIONS_SLOT, [{ key: "more", module: action, config: {}, order: 150 }], ["stop", "more", "delete"]),
        entry(slots.SUMMARY_SLOT, [{ key: "twice", module: tile, config: {}, order: 450 }], [...slots.BUILTIN_SUMMARY, "twice"]),
        entry(slots.FILTERS_SLOT, [{ key: "region", module: filter, config: {}, order: 800 }], [...slots.BUILTIN_FILTERS, "region"]),
      ),
    ),
  );
  assert.deepEqual(parts.columns.map((c) => c.key), [...slots.BUILTIN_COLUMNS.slice(0, 5), "extra", ...slots.BUILTIN_COLUMNS.slice(5)]);
  assert.deepEqual(parts.actions.map((a) => a.key), ["stop", "more", "delete"]);
  assert.equal(parts.actions[1].selector, '[data-row-action="more"]');
  assert.deepEqual(Object.keys(parts.tiles), [...slots.BUILTIN_SUMMARY, "twice"]);
  assert.deepEqual(seen[0], ["extra", UI_API_VERSION, "function", "function", { prefix: "#" }]);
  const cell = {};
  parts.columns.find((c) => c.key === "extra").fill(cell, { number: 7 });
  assert.equal(cell.text, "#7");
  const button = {};
  parts.actions[1].fill(button, { number: 3 });
  parts.actions[1].run({ number: 3 });
  assert.equal(button.seen, 3);
  assert.deepEqual(seen.at(-1), ["run", 3]);
  assert.equal(parts.tiles.twice.value({ total: 21 }), 42);
  assert.deepEqual(parts.tiles.twice.filters.status, ["failed"]);
  assert.deepEqual(parts.params, ["region"]);
  assert.equal(parts.hooks[0].mayInclude({ region: "north" }, { region: ["north"] }), true);
});

test("a part that does not load, throws or has no fill is skipped; the built-ins and the other parts are untouched", async () => {
  globalThis.__seen = [];
  const bad = module("bad", "export default () => { throw new Error('boom'); };");
  const loud = module("loud", "export default () => ({ fill: () => { throw new Error('in fill'); }, run: () => { throw new Error('in run'); }, value: () => { throw new Error('in value'); }, params: ['x'], mayInclude: () => { throw new Error('in hook'); } });");
  const quiet = module("quiet", "export default () => {};");
  const missing = pathToFileURL(join(dir, "nowhere.mjs")).href;
  const columns = [{ key: "bad", module: bad, config: {}, order: 1 }, { key: "loud", module: loud, config: {}, order: 2 }, { key: "quiet", module: quiet, config: {}, order: 3 }, { key: "gone", module: missing, config: {}, order: 4 }];
  const parts = await loadParts(
    deps(
      manifestOf(
        entry(slots.COLUMNS_SLOT, columns, [...slots.BUILTIN_COLUMNS, "bad", "loud", "quiet", "gone"]),
        entry(slots.ROW_ACTIONS_SLOT, [columns[1]], ["stop", "delete", "loud"]),
        entry(slots.SUMMARY_SLOT, [columns[1]], [...slots.BUILTIN_SUMMARY, "loud"]),
        entry(slots.FILTERS_SLOT, [columns[1], columns[0]], [...slots.BUILTIN_FILTERS, "loud", "bad"]),
      ),
    ),
  );
  assert.deepEqual(parts.columns.map((c) => c.key), [...slots.BUILTIN_COLUMNS, "loud", "quiet"]); // bad and gone are skipped
  assert.equal(logged.length, 3); // bad and gone in the columns, bad in the filters
  assert.equal(parts.columns.find((c) => c.key === "loud").fill({}, {}), undefined); // the throw is caught
  assert.equal(parts.actions.at(-1).run({}), undefined);
  assert.equal(parts.tiles.loud.value({ loud: 5 }), undefined);
  assert.deepEqual(parts.params, ["x"]);
  assert.equal(parts.hooks[0].mayInclude({}, {}), undefined); // which does not exclude: only false does
  assert.ok(logged.length >= 6);
  assert.ok(logged.every(([message]) => message.includes("page-modules")));
});

test("extra filters live in the address and the query as repeated parameters; a value the page does not know is left alone", () => {
  const filters = Filters.fromSearch("?status=failed&region=north&region=south&other=1", ["region", "tag"]);
  assert.deepEqual(filters.extra, { region: ["north", "south"] });
  assert.equal(filters.toSearch(), "?status=failed&region=north&region=south");
  assert.equal(filters.toQuery({ limit: 5 }).getAll("region").join(), "north,south");
  assert.equal(filters.activeCount, 2);
  assert.deepEqual(filters.with({ pageSize: "9" }).extra, filters.extra);
  assert.equal(new Filters().toSearch(), "");
  assert.equal(Filters.fromSearch("?region=north").toSearch(), ""); // not announced by a slot: ignored
});

test("a tile of another distribution applies its filters, shows its number and is marked when its filters are current", () => {
  const buttons = ["failed_24h", "twice"].map((key) => {
    const value = { textContent: "" };
    return { dataset: { summary: key }, value, pressed: null, click: null, addEventListener(type, h) { if (type === "click") this.click = h; }, querySelector: () => value, setAttribute(n, v) { if (n === "aria-pressed") this.pressed = v; } };
  });
  const tiles = { failed_24h: { filters: new Filters({ status: ["failed"], range: "24h" }), value: (s) => s.failed_24h }, twice: { filters: new Filters({ status: ["stopped"] }), value: (s) => s.total * 2 } };
  const chosen = [];
  const strip = new SummaryStrip({ querySelectorAll: () => buttons }, (f) => chosen.push(f), tiles);
  strip.render({ failed_24h: 1, total: 4 });
  assert.deepEqual(buttons.map((b) => b.value.textContent), ["1", "8"]);
  buttons[1].click();
  assert.deepEqual(chosen[0].status, ["stopped"]);
  strip.setFilters(chosen[0]);
  assert.deepEqual(buttons.map((b) => b.pressed), ["false", "true"]);
});

test("the slot lists are the built-in parts of the page, once each", () => {
  for (const list of [slots.BUILTIN_SUMMARY, slots.BUILTIN_FILTERS, slots.BUILTIN_COLUMNS, slots.BUILTIN_ROW_ACTIONS]) assert.equal(new Set(list).size, list.length);
  assert.equal(slots.COLUMNS_SLOT, "openartifact.executions.columns");
  assert.throws(() => slots.assertBuiltins("s", { a: 1 }, ["a", "b"]), /not the built-in parts/);
});

test("an address with only the names of the built-in filters can be asked for before the parts are loaded", () => {
  assert.equal(Filters.builtinOnly(""), true);
  assert.equal(Filters.builtinOnly("?status=done&started_by=user&range=24h&observed=only&page_size=5"), true);
  assert.equal(Filters.builtinOnly("?status=done&notes=with"), false);
  assert.equal(Filters.builtinOnly("?utm=1"), false);
});
