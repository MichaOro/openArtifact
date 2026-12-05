/* The client slot (ADR-131, addendum 20): built-ins and foreign modules in order, a failing module skipped, the version. */
import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { afterEach, beforeEach, test } from "node:test";

const { UI_API_VERSION, planSlot, readManifest, runSlot } = await import("../../openartifact/static/js/registry.js");
const SLOT = "openartifact.settings.tabs";
const dir = mkdtempSync(join(tmpdir(), "registry-"));

/** A module file; `body` is its source. Returns its URL. */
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

const manifest = (entries, order) => ({ api: UI_API_VERSION, slots: { [SLOT]: { entries, hidden: [], replaced: {}, order } } });

test("without a manifest only the built-ins run, in their order, with the facade", async () => {
  const calls = [];
  const builtins = { a: (ctx) => calls.push(["a", ctx.key, ctx.uiApi, ctx.shared]), b: () => calls.push(["b"]) };
  const results = await runSlot(SLOT, { builtins, ctx: { shared: 1 }, manifest: null });
  assert.deepEqual(calls, [["a", "a", UI_API_VERSION, 1], ["b"]]);
  assert.deepEqual(results.map((r) => [r.key, r.foreign, r.failed]), [["a", false, false], ["b", false, false]]);
});

test("a foreign module sits where the manifest's order puts it, and gets ctx and its config", async () => {
  const calls = [];
  globalThis.__calls = calls;
  const url = module("extra", "export default (ctx, config) => { globalThis.__calls.push(['extra', ctx.key, ctx.uiApi, config]); return 'done'; };");
  const builtins = { a: () => calls.push("a"), b: () => calls.push("b") };
  const results = await runSlot(SLOT, { builtins, manifest: manifest([{ key: "extra", module: url, config: { n: 2 }, order: 150 }], ["a", "extra", "b"]) });
  assert.deepEqual(calls, ["a", ["extra", "extra", UI_API_VERSION, { n: 2 }], "b"]);
  assert.equal(results[1].value, "done");
  assert.equal(results[1].foreign, true);
});

test("a manifest for another slot changes nothing", async () => {
  const calls = [];
  const other = { api: UI_API_VERSION, slots: { "openartifact.other": { entries: [{ key: "x", module: "file:///none.mjs", config: {}, order: 1 }], order: ["x"] } } };
  await runSlot(SLOT, { builtins: { a: () => calls.push("a") }, manifest: other });
  assert.deepEqual(calls, ["a"]);
  assert.deepEqual(logged, []);
});

test("a module that does not load, throws or has no default is logged and skipped; the others still run", async () => {
  globalThis.__calls = [];
  const good = module("good", "export default () => { globalThis.__calls.push('good'); };");
  const bad = module("bad", "export default () => { throw new Error('boom'); };");
  const none = module("none", "export const x = 1;");
  const entries = [
    { key: "missing", module: pathToFileURL(join(dir, "nowhere.mjs")).href, config: {}, order: 1 },
    { key: "bad", module: bad, config: {}, order: 2 },
    { key: "none", module: none, config: {}, order: 3 },
    { key: "good", module: good, config: {}, order: 4 },
  ];
  const builtins = { a: () => globalThis.__calls.push("a") };
  const results = await runSlot(SLOT, { builtins, manifest: manifest(entries, ["a", "missing", "bad", "none", "good"]) });
  assert.deepEqual(globalThis.__calls, ["a", "good"]);
  assert.deepEqual(results.map((r) => [r.key, r.failed]), [["a", false], ["missing", true], ["bad", true], ["none", true], ["good", false]]);
  assert.equal(logged.length, 3);
  assert.ok(logged.every(([message]) => message.includes(`${SLOT}/`) && message.includes("was skipped")));
});

test("a built-in that throws is not hidden: it is the page's own bug", async () => {
  await assert.rejects(runSlot(SLOT, { builtins: { a: () => { throw new Error("own"); } }, manifest: null }), /own/);
});

test("planSlot: parts the order does not name follow, built-ins first", () => {
  const f = () => {};
  const plan = planSlot({ a: f, b: f }, { entries: [{ key: "x", module: "m" }], order: ["b"] });
  assert.deepEqual(plan.map((p) => p.key), ["b", "a", "x"]);
  assert.deepEqual(planSlot({ a: f }, undefined).map((p) => p.key), ["a"]);
});

test("the manifest of the page is its data block; a broken one is none", () => {
  const doc = (text) => ({ getElementById: (id) => (id === "page-modules" ? { textContent: text } : null) });
  assert.deepEqual(readManifest(doc('{"api":1,"slots":{}}')), { api: 1, slots: {} });
  assert.equal(readManifest({ getElementById: () => null }), null);
  assert.equal(readManifest(doc("{not json")), null);
  assert.equal(logged.length, 1);
});

test("the version is a whole number the server's manifest carries", () => {
  assert.equal(Number.isInteger(UI_API_VERSION), true);
  assert.equal(UI_API_VERSION, 1);
});
