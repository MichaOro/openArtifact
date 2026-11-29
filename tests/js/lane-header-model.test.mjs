/* What the header of a lane shows (tasks/lane-header-model.js, card #213, ADR-115). */
import assert from "node:assert/strict";
import { test } from "node:test";

import { ELEMENTS, configured, resolve, saveBody } from "../../openartifact/static/js/tasks/lane-header-model.js";

const ALL = { count: true, sort: true, add: true, collapse: true };

test("the configurable elements are the count, the sort mark, Add and the collapse arrow, in this order; the context menu is not among them", () => {
  assert.deepEqual(ELEMENTS, ["count", "sort", "add", "collapse"]);
});

test("a lane's own choice wins over the board's default, and what nobody turned off is shown", () => {
  assert.deepEqual(resolve({}, {}), ALL);
  assert.deepEqual(resolve({}, { count: false }), { ...ALL, count: false }, "it follows the default");
  assert.deepEqual(resolve({ count: true }, { count: false }), ALL, "its own choice wins");
  assert.deepEqual(resolve({ add: false, count: null }, { count: false }), { ...ALL, add: false, count: false }, "null: no choice of its own");
});

test("only the configured elements exist; the sort mark also needs a sorted lane", () => {
  assert.deepEqual(configured({ shown: ALL, sorted: true, collapsed: false }), ["count", "sort", "add", "collapse"]);
  assert.deepEqual(configured({ shown: ALL, sorted: false, collapsed: false }), ["count", "add", "collapse"]);
  assert.deepEqual(configured({ shown: { ...ALL, count: false, collapse: false }, sorted: false, collapsed: false }), ["add"]);
  assert.deepEqual(configured({ shown: { count: false, sort: false, add: false, collapse: false }, sorted: true, collapsed: false }), []);
});

test("a collapsed lane always has its expand arrow, even when the element was switched off afterwards, and nothing else", () => {
  assert.deepEqual(configured({ shown: { ...ALL, collapse: false }, sorted: true, collapsed: true }), ["collapse"]);
  assert.deepEqual(configured({ shown: ALL, sorted: true, collapsed: true }), ["collapse"]);
});

const config = {
  default: { ...ALL },
  lanes: [
    { id: "a", name: "A", count: null, sort: null, add: false, collapse: null },
    { id: "b", name: "B", count: null, sort: null, add: null, collapse: null },
  ],
};

test("a change of the board's default keeps every lane's own choices and sends only the lanes that have one", () => {
  assert.deepEqual(saveBody(config, null, { count: false }), { default: { ...ALL, count: false }, lanes: [{ lane: "a", add: false }] });
});

test("a change of a lane sets one choice, and null takes it back; a lane with no choice left is not sent", () => {
  assert.deepEqual(saveBody(config, "b", { collapse: false }).lanes, [{ lane: "a", add: false }, { lane: "b", collapse: false }]);
  assert.deepEqual(saveBody(config, "a", { add: null }), { default: ALL, lanes: [] });
});
