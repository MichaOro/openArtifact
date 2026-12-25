/* The loader of the lazy chunks (loading/lazy.js): one load per chunk through a shared promise, a later retry after a failure, the alert with
 * its retry, the intent triggers on a control, and the registry (loading/registry.js) in step with the files the server reads. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const root = new URL("../../openartifact/static/js/", import.meta.url);
const { CHUNKS } = await import(new URL("loading/registry.js", root));
const lazy = await import(new URL("loading/lazy.js", root));

/** Replace what a chunk imports with `fn` for a test; returns how many times it ran. */
function stub(name, fn) {
  const calls = { count: 0 };
  CHUNKS[name] = { load: () => { calls.count += 1; return fn(calls.count); } };
  return calls;
}

test("a chunk loads once: every caller shares the promise and the state follows it", async () => {
  const calls = stub("assistant", () => Promise.resolve({ ok: true }));
  assert.equal(lazy.state("assistant"), "idle");
  const first = lazy.load("assistant");
  const second = lazy.load("assistant");
  assert.equal(first, second);
  assert.equal(lazy.state("assistant"), "loading");
  assert.deepEqual(await first, { ok: true });
  assert.equal(lazy.state("assistant"), "loaded");
  await lazy.load("assistant");
  assert.equal(calls.count, 1);
});

test("a name the registry does not know rejects", async () => {
  await assert.rejects(lazy.load("nothing-like-it"), /unknown chunk/);
});

test("a failed load clears the promise: the next call tries again and the state is idle in between", async () => {
  CHUNKS.retry = { load: () => Promise.reject(new Error("offline")) };
  await assert.rejects(lazy.load("retry"), /offline/);
  assert.equal(lazy.state("retry"), "idle");
  let tries = 0;
  CHUNKS.retry = { load: () => { tries += 1; return Promise.resolve({ again: true }); } };
  assert.deepEqual(await lazy.load("retry"), { again: true });
  assert.equal(tries, 1);
  assert.equal(lazy.state("retry"), "loaded");
});

/** A tiny element that records its listeners and fires them. */
function fakeElement() {
  const listeners = {};
  return {
    addEventListener(type, fn) { (listeners[type] ??= []).push(fn); },
    fire(type) { for (const fn of listeners[type] ?? []) fn({}); },
  };
}
const tick = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

test("intent: a pointer that rests for the dwell, a focus and a press start the load; leaving before the dwell does not", async () => {
  globalThis.window ??= globalThis; // the loader uses window.setTimeout
  for (const [type, wait] of [["pointerenter", 30], ["focusin", 0], ["pointerdown", 0]]) {
    const name = `intent-${type}`;
    const calls = stub(name, () => new Promise(() => {}));
    const el = fakeElement();
    lazy.watchIntent(el, name, { dwell: 10 });
    el.fire(type);
    assert.equal(calls.count, type === "pointerenter" ? 0 : 1, `${type} at once`);
    await tick(wait);
    assert.equal(calls.count, 1, type);
    el.fire(type);
    assert.equal(calls.count, 1, `${type} twice loads once`);
  }
  const calls = stub("left-early", () => new Promise(() => {}));
  const el = fakeElement();
  lazy.watchIntent(el, "left-early", { dwell: 20 });
  el.fire("pointerenter");
  el.fire("pointerleave");
  await tick(50);
  assert.equal(calls.count, 0);
});

test("intent: a failed early load is silent and a missing element is ignored", async () => {
  stub("quiet", () => Promise.reject(new Error("offline")));
  const el = fakeElement();
  lazy.watchIntent(el, "quiet");
  el.fire("focusin");
  await tick(5);
  assert.equal(lazy.state("quiet"), "idle");
  assert.doesNotThrow(() => lazy.watchIntent(null, "quiet"));
});

test("loadWithAlert resolves with the module and calls onLoaded; a failure resolves null without an alert on the page", async () => {
  stub("good", () => Promise.resolve({ m: 1 }));
  let seen = null;
  assert.deepEqual(await lazy.loadWithAlert("good", (m) => { seen = m; }), { m: 1 });
  assert.deepEqual(seen, { m: 1 });
  const errors = console.error;
  console.error = () => {};
  globalThis.document = { querySelector: () => null };
  try {
    stub("bad", () => Promise.reject(new Error("offline")));
    assert.equal(await lazy.loadWithAlert("bad"), null);
  } finally {
    console.error = errors;
    delete globalThis.document;
  }
});

test("loadWithAlert shows the alert with a retry button that loads again and hides the alert", async () => {
  const click = [];
  const button = { hidden: true, addEventListener: (type, fn) => click.push(fn) };
  const text = { textContent: "" };
  const alert = { hidden: true, querySelector: (sel) => (sel === "[data-alert-text]" ? text : button) };
  globalThis.document = { querySelector: () => alert };
  const errors = console.error;
  console.error = () => {};
  try {
    stub("flaky", (n) => (n === 1 ? Promise.reject(new Error("offline")) : Promise.resolve({ n })));
    let loaded = null;
    assert.equal(await lazy.loadWithAlert("flaky", (m) => { loaded = m; }), null);
    assert.equal(alert.hidden, false);
    assert.equal(button.hidden, false);
    assert.ok(text.textContent.length > 0);
    let stopped = false;
    click[0]({ stopImmediatePropagation: () => { stopped = true; } });
    assert.ok(stopped, "the page's own Retry does not run");
    assert.equal(alert.hidden, true);
    await tick(5);
    assert.deepEqual(loaded, { n: 2 });
  } finally {
    console.error = errors;
    delete globalThis.document;
  }
});

test("every chunk of the registry names a literal import() of a file that exists, and the file is what the server reads", () => {
  const source = readFileSync(new URL("loading/registry.js", root), "utf8");
  const targets = [...source.matchAll(/import\("([^"]+)"\)/g)].map((m) => m[1]);
  assert.ok(targets.length >= 1);
  assert.equal(targets.length, Object.keys(source.match(/^\s{2}[a-z-]+:\s*\{ load:/gm) ?? []).length, "one import() per chunk");
  for (const target of targets) {
    assert.match(target, /^\.\.\/[a-z-]+\/[a-z-]+\.js$/, "a literal path the module graph reads");
    readFileSync(new URL(target.replace("../", ""), root)); // throws when the file is missing
  }
});
