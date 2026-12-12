/* What a management page shows of its entries (ADR-069, ADR-176 addendum 2): a list of the server keeps the server's order and is only
 * split by the tabs (no second search, no second order in the browser); a list of the browser (the archive) searches and orders itself as
 * before; and only the answer of the latest load is drawn. */
import assert from "node:assert/strict";
import { test } from "node:test";

const m = await import("../../openartifact/static/js/components/management-list-model.js");

const ITEMS = [
  { name: "beta", purpose: "pipeline", text: "mail" },
  { name: "Alpha", purpose: "guard", text: "review" },
  { name: "gamma", purpose: "pipeline", text: "review mail" },
];
const TABS = [
  { key: "pipeline", match: (i) => i.purpose === "pipeline" },
  { key: "guard", match: (i) => i.purpose === "guard" },
];
const SORTS = [
  { key: "name", compare: (a, b) => a.name.localeCompare(b.name) },
  { key: "name_desc", compare: (a, b) => b.name.localeCompare(a.name) },
];
const names = (items) => items.map((i) => i.name);

test("a list of the server keeps the server's order and does not search or order again in the browser", () => {
  const config = { serverList: true, sorts: SORTS, search: (i) => i.text };
  assert.deepEqual(names(m.visibleEntries(ITEMS, config, { search: "review", sort: "name" })), ["beta", "Alpha", "gamma"], "the server already searched and ordered");
});

test("a list of the server is still split by the page's tabs, in the server's order", () => {
  const config = { serverList: true, tabs: TABS };
  assert.deepEqual(names(m.visibleEntries(ITEMS, config, { tab: "pipeline" })), ["beta", "gamma"]);
  assert.deepEqual(names(m.visibleEntries(ITEMS, config, { tab: "guard" })), ["Alpha"]);
  assert.deepEqual(names(m.visibleEntries(ITEMS, config, { tab: "gone" })), ["beta", "Alpha", "gamma"], "an unknown tab hides nothing");
});

test("a list of the browser (the archive) searches its text and orders by the chosen order, the first order without a choice", () => {
  const config = { sorts: SORTS, search: (i) => i.text };
  assert.deepEqual(names(m.visibleEntries(ITEMS, config, { search: " REVIEW ", sort: "name_desc" })), ["gamma", "Alpha"]);
  assert.deepEqual(names(m.visibleEntries(ITEMS, config, {})), ["Alpha", "beta", "gamma"]);
});

test("a list of the browser with its own match and rank puts the better hits first and keeps the order inside a rank", () => {
  const config = { sorts: SORTS, matches: (i, q) => i.text.includes(q), rank: (i, q) => (i.text === q ? 0 : 1) };
  assert.deepEqual(names(m.visibleEntries(ITEMS, config, { search: "mail", sort: "name" })), ["beta", "gamma"]);
  assert.deepEqual(names(m.visibleEntries(ITEMS, { ...config, rank: (i) => (i.name === "gamma" ? 0 : 1) }, { search: "mail", sort: "name" })), ["gamma", "beta"]);
});

test("only the answer of the latest load is current: an older answer that comes later is not drawn", async () => {
  const latest = m.latestOnly();
  let release;
  const slow = latest(() => new Promise((resolve) => (release = resolve)));
  const fast = await latest(async () => ["new"]);
  release(["old"]);
  assert.deepEqual(fast, { current: true, value: ["new"] });
  assert.deepEqual(await slow, { current: false }, "the old answer came after the new request: it is not drawn");
});

test("an older load that fails is stale and says nothing; the latest one that fails says why", async () => {
  const latest = m.latestOnly();
  let fail;
  const old = latest(() => new Promise((_, reject) => (fail = reject)));
  const now = latest(async () => "fine");
  fail(new Error("network"));
  assert.deepEqual(await old, { current: false });
  assert.deepEqual(await now, { current: true, value: "fine" });
  await assert.rejects(latest(async () => Promise.reject(new Error("server down"))), /server down/);
});

test("a remembered order applies only when the address names none and the page still offers it", () => {
  const sorts = ["name", "name_desc", "changed"];
  assert.equal(m.rememberedSort(sorts, "", "changed"), "changed");
  assert.equal(m.rememberedSort(sorts, "?tag=a&q=x", "name_desc"), "name_desc");
  assert.equal(m.rememberedSort(sorts, "?sort=name", "changed"), null, "the address wins when it names an order");
  assert.equal(m.rememberedSort(sorts, "?sort=", "changed"), null, "an address that names the parameter names an order (the page's default)");
  assert.equal(m.rememberedSort(sorts, "", "used"), null, "an order this page does not offer is not taken");
  assert.equal(m.rememberedSort(sorts, "", undefined), null);
  assert.equal(m.rememberedSort(sorts, "", ""), null);
});

test("a list whose names in the address have a prefix looks for its own order there (the archive, ADR-180)", () => {
  const sorts = ["archived", "title"];
  assert.equal(m.rememberedSort(sorts, "?sort=title", "title", "archive.sort"), "title", "the board's names are not the archive's");
  assert.equal(m.rememberedSort(sorts, "?archive.sort=archived", "title", "archive.sort"), null);
});
