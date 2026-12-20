/* The writes flushDirty waits for (persist-policy.js): whoever sent them, and those that begin while it waits. In a file of its own: the registry of the writes is the module's. */
import assert from "node:assert/strict";
import test from "node:test";

import { flushDirty, trackSave } from "../../openartifact/static/js/editor/persist-policy.js";

const later = () => new Promise((resolve) => setTimeout(resolve, 10));

test("a write that begins while flushing waits is waited for too: nothing is on its way when the flush settles", async () => {
  let first = () => {};
  let second = () => {};
  trackSave(new Promise((resolve) => (first = resolve)));
  let settled = false;
  const flushed = flushDirty().then(() => (settled = true));
  await later();
  trackSave(new Promise((resolve) => (second = resolve))); // a control that saves at once, clicked while the flush waits
  first(null);
  await later();
  assert.equal(settled, false, "the first is answered, the second is not");
  second(null);
  await flushed;
  assert.equal(settled, true);
});

test("a write that was refused is not an error of the flush and is not waited for again", async () => {
  const refused = trackSave(Promise.reject(new Error("refused")));
  await assert.rejects(refused);
  const result = await flushDirty();
  assert.deepEqual(result.map((each) => each.status), []); // it is out of the registry once settled
  let settled = false;
  await flushDirty().then(() => (settled = true));
  assert.equal(settled, true);
});

test("a write that is answered leaves the registry before the one who waited for it goes on", async () => {
  let answer = () => {};
  const write = trackSave(new Promise((resolve) => (answer = resolve)));
  const seen = [];
  const flushed = flushDirty().then(() => seen.push("flushed"));
  write.then(() => seen.push("written"));
  answer(null);
  await flushed;
  assert.deepEqual(seen, ["written", "flushed"]);
  const again = await flushDirty();
  assert.equal(again.length, 0);
});
