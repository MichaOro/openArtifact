/* flushDirty and the saves already on their way (persist-policy.js). In a file of its own: the registry of the saves is the module's, and a save of another test that is never answered would hold it. */
import assert from "node:assert/strict";
import test from "node:test";

import { flushDirty, trackSave } from "../../openartifact/static/js/editor/persist-policy.js";

test("flushing waits for a save that is already on its way, not only for the ones it starts", async () => {
  let answer = () => {};
  trackSave(new Promise((resolve) => (answer = resolve))); // a field left a moment ago: its request has no answer yet
  let settled = false;
  const flushed = flushDirty().then(() => (settled = true));
  await new Promise((resolve) => setTimeout(resolve, 10));
  assert.equal(settled, false, "the answer is not there yet");
  answer(null);
  await flushed;
  assert.equal(settled, true);
});
