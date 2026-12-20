/* What reaches the board from the live stream (static/js/tasks/board-feed.js, ADR-190 5.8): a burst of events is ONE change of the board per frame. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { BoardFeed } from "../../openartifact/static/js/tasks/board-feed.js";

function fake(options = {}) {
  const env = { frames: [], changes: [] };
  const feed = new BoardFeed((change) => env.changes.push(change), {
    frame: (callback) => env.frames.push(callback),
    cancelFrame() {},
    hidden: () => false,
    ...options,
  });
  return { env, feed, runFrame: () => env.frames.shift()() };
}

test("100 task.updated events of one frame are one change (one refresh of the board)", () => {
  const { env, feed, runFrame } = fake();
  for (let i = 0; i < 100; i += 1) feed.upsert({ id: "c1", title: `title ${i}` });
  assert.equal(env.frames.length, 1);
  runFrame();
  assert.equal(env.changes.length, 1, "the board applies ONE change, so it arranges itself once");
  assert.deepEqual(env.changes[0], { upserts: [{ id: "c1", title: "title 99" }], removes: [], reload: false });
});

test("100 events for 100 cards are still one change, carrying all of them", () => {
  const { env, feed, runFrame } = fake();
  for (let i = 0; i < 100; i += 1) feed.upsert({ id: `c${i}`, n: i });
  runFrame();
  assert.equal(env.changes.length, 1);
  assert.equal(env.changes[0].upserts.length, 100);
});

test("tombstones: updated then deleted is only a removal; deleted then updated is only an update", () => {
  const { env, feed, runFrame } = fake();
  feed.upsert({ id: "gone" });
  feed.remove("gone");
  feed.remove("back");
  feed.upsert({ id: "back", v: 2 });
  runFrame();
  assert.deepEqual(env.changes[0], { upserts: [{ id: "back", v: 2 }], removes: ["gone"], reload: false });
});

test("a hundred requests to read the list again are one, applied with the rest of the frame", () => {
  const { env, feed, runFrame } = fake();
  for (let i = 0; i < 100; i += 1) feed.reload();
  feed.upsert({ id: "a" });
  runFrame();
  assert.equal(env.changes.length, 1);
  assert.equal(env.changes[0].reload, true);
  assert.deepEqual(env.changes[0].upserts, [{ id: "a" }]);
});

test("settle drops an event that a newer answer of the server has overtaken", () => {
  const { env, feed, runFrame } = fake();
  feed.upsert({ id: "a", v: 1 });
  feed.upsert({ id: "b", v: 1 });
  feed.settle("a");
  assert.equal(feed.has("a"), false);
  runFrame();
  assert.deepEqual(env.changes[0].upserts, [{ id: "b", v: 1 }]);
});

test("a hidden tab flushes by timer", () => {
  const timers = [];
  const { env, feed } = fake({ hidden: () => true, after: (callback) => timers.push(callback) });
  feed.upsert({ id: "a" });
  feed.upsert({ id: "a", v: 2 });
  assert.equal(env.frames.length, 0);
  assert.equal(timers.length, 1);
  timers[0]();
  assert.deepEqual(env.changes[0].upserts, [{ id: "a", v: 2 }]);
});

test("overflow: past the limit the events are dropped and the list is read again instead", () => {
  const { env, feed, runFrame } = fake({ maxPending: 5 });
  for (let i = 0; i < 6; i += 1) feed.upsert({ id: `c${i}` });
  runFrame();
  assert.deepEqual(env.changes, [{ upserts: [], removes: [], reload: true }]);
});

test("catchUp applies the events of a frame at once when one of the card waits, so a change in place comes after them (the question chip)", () => {
  const { env, feed } = fake();
  feed.upsert({ id: "a", open_questions: 0 }); // the task.updated that came before the task.questions event
  feed.upsert({ id: "b", v: 1 });
  feed.catchUp("a");
  assert.deepEqual(env.changes, [{ upserts: [{ id: "a", open_questions: 0 }, { id: "b", v: 1 }], removes: [], reload: false }]);
  assert.equal(feed.has("a"), false, "nothing older is left to draw over the change");
  assert.equal(env.changes.length, 1);
});

test("catchUp does nothing when no event of the card waits", () => {
  const { env, feed } = fake();
  feed.upsert({ id: "b", v: 1 });
  feed.catchUp("a");
  assert.equal(env.changes.length, 0);
  assert.equal(feed.has("b"), true);
});
