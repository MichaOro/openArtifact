/* The small answers the server wrote into the first HTML (web/first_data.py) and how static/js/http.js hands them out: the first identical GET of the
 * document gets a block (then the node is gone), everything else goes to the network. */
import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";

const { answeredFromDocument, firstDataOf, request, requestList, resetDocumentData, unlessUnchanged } = await import("../../openartifact/static/js/http.js");

const realFetch = globalThis.fetch;
const realDocument = globalThis.document;
let asked;
let nodes;

function node(url, text) {
  return { url, textContent: text, removed: false, getAttribute: () => url, remove() { this.removed = true; } };
}

/** A document whose server container (`#first-data`) holds `blocks`; `foreign` are scripts of the same kind anywhere else in the document. */
function page(blocks, foreign = {}) {
  nodes = Object.entries(blocks).map(([url, text]) => node(url, text));
  const others = Object.entries(foreign).map(([url, text]) => node(url, text));
  globalThis.document = {
    querySelector: (selector) => (selector === "#first-data" ? { querySelectorAll: (inner) => (inner === "script[data-first-get]" ? nodes : []) } : null),
    querySelectorAll: (selector) => (selector === "script[data-first-get]" ? [...nodes, ...others] : []),
  };
  return others;
}

beforeEach(() => {
  asked = [];
  resetDocumentData();
  globalThis.window = { location: { pathname: "/", assign() {} } };
  globalThis.fetch = async (url, options) => {
    asked.push([url, options?.method ?? "GET"]);
    return { status: 200, ok: true, headers: { get: () => null }, json: async () => ({ from: "network" }) };
  };
});
afterEach(() => {
  globalThis.fetch = realFetch;
  globalThis.document = realDocument;
  delete globalThis.window;
});

test("the first GET of a URL the document carries is answered from it, with no request, and the node is removed", async () => {
  page({ "/api/lanes": '[{"title":"A"}]' });
  assert.deepEqual(await request("/api/lanes"), [{ title: "A" }]);
  assert.deepEqual(asked, []);
  assert.equal(nodes[0].removed, true);
  assert.ok(answeredFromDocument.has("/api/lanes"));
});

test("the second identical GET goes to the network", async () => {
  page({ "/api/lanes": "[]" });
  await request("/api/lanes");
  assert.deepEqual(await request("/api/lanes"), { from: "network" });
  assert.deepEqual(asked, [["/api/lanes", "GET"]]);
});

test("another URL, another query string and a URL with a different query are not the block", async () => {
  page({ "/api/actions?purpose=guard": "[1]" });
  await request("/api/actions");
  await request("/api/actions?purpose=pipeline");
  assert.equal(nodes[0].removed, false);
  assert.deepEqual(await request("/api/actions?purpose=guard"), [1]);
  assert.equal(asked.length, 2);
});

test("a write, a GET with options and a list never take a block", async () => {
  page({ "/api/lanes": "[]" });
  await request("/api/lanes", { method: "POST", body: "{}" });
  await request("/api/lanes", { headers: { "X-A": "1" } });
  await requestList("/api/lanes");
  assert.equal(nodes[0].removed, false);
  assert.equal(asked.length, 3);
});

test("an unreadable block is dropped and the request goes out", async () => {
  page({ "/api/lanes": "{not json" });
  assert.deepEqual(await request("/api/lanes"), { from: "network" });
  assert.equal(nodes[0].removed, true);
  assert.deepEqual(asked, [["/api/lanes", "GET"]]);
});

test("a document without blocks, or without a document at all, goes to the network", async () => {
  page({});
  assert.deepEqual(await request("/api/lanes"), { from: "network" });
  resetDocumentData();
  delete globalThis.document;
  assert.deepEqual(await request("/api/lanes"), { from: "network" });
});

test("firstDataOf takes a block without a request and only once (the board takes its lanes before the stream's open asks again)", async () => {
  page({ "/api/lanes": '["x"]' });
  assert.deepEqual(firstDataOf("/api/lanes"), ["x"]);
  assert.equal(firstDataOf("/api/lanes"), undefined);
  assert.deepEqual(await request("/api/lanes"), { from: "network" });
});

test("a later read that says what the document said is not shown again, once; a changed one is", async () => {
  page({ "/api/lanes": '[{"title":"A"}]', "/api/board/sort": '{"default":1}' });
  await request("/api/lanes");
  await request("/api/board/sort");
  const shown = [];
  const lanes = unlessUnchanged("/api/lanes", (answer) => shown.push(["lanes", answer]));
  const sort = unlessUnchanged("/api/board/sort", (answer) => shown.push(["sort", answer]));
  lanes([{ title: "A" }]);
  sort({ default: 2 });
  assert.deepEqual(shown, [["sort", { default: 2 }]]);
  lanes([{ title: "A" }]); // the same words again, but no longer the document's: a read like any other
  assert.equal(shown.length, 2);
});

test("an answer is shown when the page was not answered from the document", () => {
  page({});
  const shown = [];
  unlessUnchanged("/api/lanes", (answer) => shown.push(answer))([1]);
  assert.deepEqual(shown, [[1]]);
});

test("the order of the keys does not make a read a change (the document writes them sorted)", async () => {
  page({ "/api/board/sort": '{"a":1,"b":{"c":2,"d":3}}' });
  await request("/api/board/sort");
  const shown = [];
  unlessUnchanged("/api/board/sort", (answer) => shown.push(answer))({ b: { d: 3, c: 2 }, a: 1 });
  assert.deepEqual(shown, []);
});

test("a block outside the server's container is no answer of the server: the request goes out and the node stays", async () => {
  const [foreign] = page({ "/api/lanes": '["server"]' }, { "/api/board/sort": '{"injected":true}' });
  assert.deepEqual(await request("/api/board/sort"), { from: "network" });
  assert.equal(foreign.removed, false);
  assert.deepEqual(await request("/api/lanes"), ["server"]);
});

test("a block added to the container after the blocks were collected is not taken", async () => {
  page({ "/api/lanes": '["server"]' });
  assert.deepEqual(firstDataOf("/api/lanes"), ["server"]); // collected now
  nodes.push(node("/api/board/sort", '{"late":true}'));
  assert.equal(firstDataOf("/api/board/sort"), undefined);
});

test("a document without the container holds no block, whatever scripts it has", async () => {
  globalThis.document = { querySelector: () => null, querySelectorAll: () => [node("/api/lanes", '["x"]')] };
  assert.deepEqual(await request("/api/lanes"), { from: "network" });
});
