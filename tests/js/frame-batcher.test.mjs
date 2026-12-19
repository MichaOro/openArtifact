/* FrameBatcher (static/js/loading/frame-batcher.js, ADR-190 5.8): key-wise last-write-wins, one flush per frame, tombstones, the timer of a hidden tab, overflow. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { FrameBatcher, TOMBSTONE } from "../../openartifact/static/js/loading/frame-batcher.js";

/** A fake browser: frames and timers are queues the test runs by hand. */
function fake({ hidden = false, ...options } = {}) {
  const env = { hidden, frames: new Map(), timers: new Map(), next: 1, flushes: [], overflows: 0, watchers: new Set() };
  const batcher = new FrameBatcher((entries) => env.flushes.push(new Map(entries)), {
    frame: (callback) => (env.frames.set(env.next, callback), env.next++),
    cancelFrame: (id) => env.frames.delete(id),
    after: (callback, ms) => (env.timers.set(env.next, { callback, ms }), env.next++),
    cancelAfter: (id) => env.timers.delete(id),
    hidden: () => env.hidden,
    watch: (callback) => (env.watchers.add(callback), () => env.watchers.delete(callback)),
    onOverflow: () => {
      env.overflows += 1;
    },
    ...options,
  });
  const runFrame = () => {
    const [[id, callback]] = env.frames;
    env.frames.delete(id);
    callback();
  };
  const runTimer = () => {
    const [[id, { callback }]] = env.timers;
    env.timers.delete(id);
    callback();
  };
  return { env, batcher, runFrame, runTimer };
}

test("a burst of writes to one key is one flush with the last value", () => {
  const { env, batcher, runFrame } = fake();
  for (let i = 0; i < 100; i += 1) batcher.push("card", i);
  assert.equal(env.frames.size, 1, "ONE frame was asked for, not one per write");
  assert.equal(env.flushes.length, 0, "nothing is flushed before the frame");
  runFrame();
  assert.equal(env.flushes.length, 1);
  assert.deepEqual([...env.flushes[0]], [["card", 99]]);
  assert.equal(batcher.pending(), 0);
});

test("keys keep the order of their first write and a key may be an object", () => {
  const { env, batcher, runFrame } = fake();
  const header = {};
  batcher.push("b", 1);
  batcher.push(header, 2);
  batcher.push("b", 3);
  runFrame();
  assert.deepEqual([...env.flushes[0]], [["b", 3], [header, 2]]);
});

test("each frame flushes only what was written since the last flush", () => {
  const { env, batcher, runFrame } = fake();
  batcher.push("a", 1);
  runFrame();
  batcher.push("b", 2);
  assert.equal(env.frames.size, 1, "a write after a flush asks for the next frame");
  runFrame();
  assert.deepEqual(env.flushes.map((entries) => [...entries.keys()]), [["a"], ["b"]]);
});

test("a write made while flushing goes to the next frame", () => {
  const env = { frames: [], flushes: [] };
  const batcher = new FrameBatcher(
    (entries) => {
      env.flushes.push([...entries.keys()]);
      if (entries.has("a")) batcher.push("b", 1);
    },
    { frame: (callback) => env.frames.push(callback), cancelFrame() {}, hidden: () => false },
  );
  batcher.push("a", 1);
  env.frames.shift()();
  assert.equal(env.frames.length, 1);
  env.frames.shift()();
  assert.deepEqual(env.flushes, [["a"], ["b"]]);
});

test("tombstones: written then removed in one frame is only removed; removed then written is only written", () => {
  const { env, batcher, runFrame } = fake();
  batcher.push("gone", { v: 1 });
  batcher.remove("gone");
  batcher.remove("back");
  batcher.push("back", { v: 2 });
  runFrame();
  assert.equal(env.flushes[0].get("gone"), TOMBSTONE);
  assert.deepEqual(env.flushes[0].get("back"), { v: 2 });
  assert.equal(env.flushes[0].size, 2);
});

test("drop forgets one key and flushNow flushes at once and cancels the frame", () => {
  const { env, batcher } = fake();
  batcher.push("a", 1);
  batcher.push("b", 2);
  batcher.drop("a");
  assert.equal(batcher.has("a"), false);
  batcher.flushNow();
  assert.deepEqual([...env.flushes[0].keys()], ["b"]);
  assert.equal(env.frames.size, 0, "the frame that was asked for is cancelled");
  batcher.flushNow();
  assert.equal(env.flushes.length, 1, "nothing waits: no empty flush");
});

test("stop throws the waiting writes and the scheduled flush away", () => {
  const { env, batcher } = fake();
  batcher.push("a", 1);
  batcher.stop();
  assert.equal(env.frames.size, 0);
  assert.equal(batcher.pending(), 0);
  assert.equal(env.flushes.length, 0);
});

test("hidden tab: the flush is a timer, since a hidden tab runs no frames", () => {
  const { env, batcher, runTimer } = fake({ hidden: true });
  for (let i = 0; i < 10; i += 1) batcher.push("a", i);
  assert.equal(env.frames.size, 0, "no animation frame is asked for in a hidden tab");
  assert.equal(env.timers.size, 1, "one timer, however many writes");
  assert.equal([...env.timers.values()][0].ms, 250);
  runTimer();
  assert.deepEqual([...env.flushes[0]], [["a", 9]]);
});

test("a tab that hides after the frame was asked for moves the flush to the timer", () => {
  const { env, batcher, runTimer } = fake();
  batcher.push("a", 1);
  assert.equal(env.frames.size, 1);
  env.hidden = true;
  batcher.push("b", 2);
  assert.equal(env.frames.size, 0, "the frame is cancelled");
  assert.equal(env.timers.size, 1);
  runTimer();
  assert.deepEqual([...env.flushes[0].keys()], ["a", "b"]);
});

test("a tab that hides while a frame waits and no further write comes still flushes by the timer", () => {
  const { env, batcher, runTimer } = fake();
  batcher.push("a", 1);
  assert.equal(env.frames.size, 1);
  env.hidden = true;
  for (const watcher of [...env.watchers]) watcher(); // visibilitychange
  assert.equal(env.frames.size, 0, "the frame is cancelled: a hidden tab would never run it");
  assert.equal(env.timers.size, 1);
  runTimer();
  assert.deepEqual([...env.flushes[0]], [["a", 1]]);
  assert.equal(env.watchers.size, 0, "nobody listens once the flush ran");
});

test("a frame that ran, a stop and a flushNow leave no listener behind", () => {
  const { env, batcher, runFrame } = fake();
  batcher.push("a", 1);
  runFrame();
  assert.equal(env.watchers.size, 0);
  batcher.push("b", 1);
  batcher.stop();
  assert.equal(env.watchers.size, 0);
  batcher.push("c", 1);
  batcher.flushNow();
  assert.equal(env.watchers.size, 0);
});

test("overflow: more keys than the limit in one frame are dropped and the owner is told once", () => {
  const { env, batcher } = fake({ maxPending: 3 });
  for (let i = 0; i < 3; i += 1) batcher.push(`k${i}`, i);
  assert.equal(env.overflows, 0);
  batcher.push("k3", 3);
  assert.equal(env.overflows, 1);
  assert.equal(batcher.pending(), 0, "the burst is dropped");
  assert.equal(env.frames.size, 0, "and nothing is flushed for it");
  assert.equal(env.flushes.length, 0);
});
