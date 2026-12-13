/* What a card says of its waiting for its children (static/js/tasks/wait-model.js, ADR-182). */
import assert from "node:assert/strict";
import { test } from "node:test";

import { childrenWaiting, waitingLabels } from "../../openartifact/static/js/tasks/wait-model.js";

test("a card that does not wait says nothing, whatever its children are", () => {
  assert.equal(childrenWaiting(undefined), null);
  assert.equal(childrenWaiting({}), null);
  assert.equal(childrenWaiting({ waiting_for_children: false, children_done: 1, children_total: 2 }), null);
});

test("a card that waits says how far its children are and whether a wake is kept for it", () => {
  assert.deepEqual(childrenWaiting({ waiting_for_children: true, children_done: 1, children_total: 3, wake_remembered: false }), { done: 1, total: 3, remembered: false });
  assert.deepEqual(childrenWaiting({ waiting_for_children: true, children_done: 0, children_total: 0, wake_remembered: true }), { done: 0, total: 0, remembered: true });
  assert.deepEqual(childrenWaiting({ waiting_for_children: true }), { done: 0, total: 0, remembered: false }, "a card read without a progress counts none");
});

test("the label of the card window is one calm chip for a card that waits and none for another", () => {
  const say = ({ done, total, remembered }) => `${done}/${total}${remembered ? " woken" : ""}`;
  assert.deepEqual(waitingLabels({ waiting_for_children: true, children_done: 1, children_total: 3 }, say), [{ text: "1/3", tone: "blue" }]);
  assert.deepEqual(waitingLabels({ waiting_for_children: true, children_done: 1, children_total: 3, wake_remembered: true }, say), [{ text: "1/3 woken", tone: "blue" }]);
  assert.deepEqual(waitingLabels({ waiting_for_children: false }, say), []);
  assert.deepEqual(waitingLabels(null, say), []);
});
