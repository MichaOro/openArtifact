/* The kinds are the catalogue of the build plus the overlay of the instance and the person (mergeNodeTypes, node-types.js). */
import assert from "node:assert/strict";
import { test } from "node:test";
import { NODE_TYPES } from "./support.mjs";

const { mergeNodeTypes, loadNodeTypes, typeOf } = await import("../../openartifact/static/js/editor/node-types.js");

const catalogue = () => structuredClone(NODE_TYPES);
const kindOf = (list, kind) => list.find((d) => d.kind === kind);

test("no overlay leaves the catalogue as it is, and the catalogue is not changed by a merge", () => {
  const base = catalogue();
  assert.deepEqual(mergeNodeTypes(base, []), NODE_TYPES);
  mergeNodeTypes(base, [{ kind: "http", unavailable: "off", settings: [], fields: { label: "x" } }]);
  assert.deepEqual(base, NODE_TYPES);
});

test("an unavailable kind and an arranged window come from the overlay", () => {
  const http = kindOf(NODE_TYPES, "http");
  const keys = http.settings.map((s) => s.key);
  const moved = [...keys].reverse().map((key, at) => ({ key, section: at % 2 ? "behaviour" : "definition" }));
  const merged = kindOf(
    mergeNodeTypes(catalogue(), [{ kind: "http", unavailable: "switched off", layout: { sections: ["behaviour", "definition"] }, layout_customised: true, settings: moved }]),
    "http",
  );
  assert.equal(merged.unavailable, "switched off");
  assert.equal(merged.layout_customised, true);
  assert.deepEqual(merged.settings.map((s) => s.key), [...keys].reverse());
  assert.deepEqual(merged.settings.map((s) => s.section), moved.map((m) => m.section));
  assert.deepEqual(merged.settings[0], { ...http.settings.find((s) => s.key === moved[0].key), section: moved[0].section }, "a setting is the catalogue's, in its place");
  assert.equal(kindOf(mergeNodeTypes(catalogue(), []), "http").unavailable, undefined);
});

test("what the limits change is laid over the kind and over the settings it names", () => {
  const sized = NODE_TYPES.find((d) => d.settings.length > 1);
  const [first, second] = sized.settings;
  const merged = kindOf(
    mergeNodeTypes(catalogue(), [{ kind: sized.kind, fields: { label: "Other" }, setting_fields: { [first.key]: { maximum: 7, default: 3 } } }]),
    sized.kind,
  );
  assert.equal(merged.label, "Other");
  assert.deepEqual(merged.settings[0], { ...first, maximum: 7, default: 3 });
  assert.deepEqual(merged.settings[1], second);
});

test("loadNodeTypes reads the catalogue of the build in the page's language and the overlay, not the whole answer", async () => {
  const asked = [];
  const real = globalThis.fetch;
  globalThis.fetch = async (url) => {
    asked.push(String(url));
    const overlay = String(url).endsWith("/api/node-types/overlay");
    return { status: 200, ok: true, json: async () => (overlay ? [{ kind: "http", unavailable: "off" }] : catalogue()) };
  };
  try {
    await loadNodeTypes();
  } finally {
    globalThis.fetch = real;
  }
  assert.equal(asked.length, 2);
  assert.ok(asked.some((u) => /\/catalogue\/node-types\.en\.json$/.test(u)), asked.join());
  assert.ok(asked.includes("/api/node-types/overlay"));
  assert.ok(!asked.includes("/api/node-types"));
  assert.equal(typeOf("http").unavailable, "off");
  assert.equal(typeOf("code").unavailable, undefined);
});
