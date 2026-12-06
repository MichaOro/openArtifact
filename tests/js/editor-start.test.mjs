/* The start of the graph editor (static/js/editor/start-model.js, api.js): the graph is asked for in the same turn as the node kinds and the
 * agent names, and the editor draws when everything it needs is there. */
import assert from "node:assert/strict";
import { afterEach, test } from "node:test";

import { loadGraph, prefetchGraph } from "../../openartifact/static/js/editor/api.js";
import { startEditor } from "../../openartifact/static/js/editor/start-model.js";

const tick = () => new Promise((resolve) => setImmediate(resolve));

/** A fake request layer: each request is a promise the test settles by hand; `log` holds what was asked and what happened, in order. */
function fake() {
  const log = [];
  const pending = {};
  const ask = (name) => () => {
    log.push(`ask ${name}`);
    return new Promise((resolve, reject) => {
      pending[name] = { resolve, reject };
    });
  };
  const editor = { load: async (options) => log.push(`draw ${JSON.stringify(options)}`) };
  return {
    log,
    pending,
    steps: {
      loadTypes: ask("types"),
      loadNames: ask("names"),
      askGraph: ask("graph"),
      loadParts: async () => {
        log.push("parts");
        return "PARTS";
      },
      build: (parts) => {
        log.push(`build ${parts}`);
        return editor;
      },
    },
  };
}

test("the graph is asked for in the same turn as the node kinds and the agent names", () => {
  const f = fake();
  startEditor(f.steps);
  assert.deepEqual(f.log, ["ask graph", "ask types", "ask names"], "three requests in flight, none behind another one's answer");
});

test("the editor is built and drawn when the kinds and the names are there, however late the graph is", async () => {
  const f = fake();
  const started = startEditor(f.steps);
  f.pending.types.resolve();
  await tick();
  assert.deepEqual(f.log, ["ask graph", "ask types", "ask names"], "the names are missing: nothing is built");
  f.pending.names.resolve();
  await tick();
  assert.deepEqual(f.log.slice(3), ["parts", "build PARTS", 'draw {"fit":true}']);
  f.pending.graph.resolve(); // the drawing itself waits for the graph (editor.load reads it)
  await started;
});

test("a graph that fails does not fail the start: the editor shows it when it loads", async () => {
  const f = fake();
  const started = startEditor(f.steps);
  f.pending.graph.reject(new Error("gone"));
  f.pending.types.resolve();
  f.pending.names.resolve();
  await started;
  assert.ok(f.log.includes('draw {"fit":true}'));
});

test("kinds that fail to load fail the start", async () => {
  const f = fake();
  const started = startEditor(f.steps);
  f.pending.types.reject(new Error("no kinds"));
  f.pending.names.resolve();
  await assert.rejects(started, /no kinds/);
  assert.ok(!f.log.includes("parts"));
});

// ── the request of the graph is shared between the early ask and the editor's first load ──

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});
function serve() {
  const urls = [];
  globalThis.fetch = async (url) => {
    urls.push(url);
    return { status: 200, ok: true, json: async () => ({ graph: { id: "g" }, url }) };
  };
  return urls;
}

test("the graph asked for early is the one the first load reads: one request, not two", async () => {
  const urls = serve();
  prefetchGraph("action", "a1");
  assert.deepEqual(urls, ["/api/actions/a1"], "asked at once");
  const answer = await loadGraph("action", "a1");
  assert.equal(answer.url, "/api/actions/a1");
  assert.equal(urls.length, 1);
});

test("the early graph is read once: a later load asks again, so a refresh shows what the server has now", async () => {
  const urls = serve();
  prefetchGraph("pipeline", "p1");
  await loadGraph("pipeline", "p1");
  await loadGraph("pipeline", "p1");
  assert.deepEqual(urls, ["/api/pipelines/p1", "/api/pipelines/p1"]);
});

test("a load of another graph does not take the early one", async () => {
  const urls = serve();
  prefetchGraph("action", "a1");
  await loadGraph("action", "a2");
  await loadGraph("action", "a1");
  assert.deepEqual(urls, ["/api/actions/a1", "/api/actions/a2"], "the early request of a1 was read by the load of a1");
});

test("an early graph that failed is given to the first load once, a retry asks again", async () => {
  let calls = 0;
  globalThis.fetch = async () => {
    calls += 1;
    return calls === 1 ? { status: 500, ok: false, json: async () => ({}) } : { status: 200, ok: true, json: async () => ({ graph: { id: "g" } }) };
  };
  prefetchGraph("action", "a1");
  await assert.rejects(loadGraph("action", "a1"));
  assert.deepEqual((await loadGraph("action", "a1")).graph, { id: "g" });
  assert.equal(calls, 2);
});
