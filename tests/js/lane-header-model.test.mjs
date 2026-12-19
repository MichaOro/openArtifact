/* What the header of a lane shows and when it folds its elements into one popup (tasks/lane-header-model.js, card #213, ADR-115). */
import assert from "node:assert/strict";
import { test } from "node:test";

import { ELEMENTS, configured, fitMode, renderedState, reservedTitle, resolve, saveBody } from "../../openartifact/static/js/tasks/lane-header-model.js";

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

test("the title keeps its first four characters and the ellipsis", () => {
  assert.equal(reservedTitle("Must have"), "Must…");
  assert.equal(reservedTitle("MUST HAVE"), "MUST…");
  assert.equal(reservedTitle("Next"), "Next", "four characters are whole");
  assert.equal(reservedTitle("Do"), "Do");
  assert.equal(reservedTitle("Fünfte Lane"), "Fünf…", "characters, not bytes");
});

test("only the configured elements exist; the sort mark also needs a sorted lane", () => {
  assert.deepEqual(configured({ shown: ALL, sorted: true, collapsed: false }), ["count", "sort", "add", "collapse"]);
  assert.deepEqual(configured({ shown: ALL, sorted: false, collapsed: false }), ["count", "add", "collapse"]);
  assert.deepEqual(configured({ shown: { ...ALL, count: false, collapse: false }, sorted: false, collapsed: false }), ["add"]);
  assert.deepEqual(configured({ shown: { count: false, sort: false, add: false, collapse: false }, sorted: true, collapsed: false }), []);
});

test("a collapsed lane always has its expand arrow and its count, even when the elements were switched off, and nothing else", () => {
  assert.deepEqual(configured({ shown: { ...ALL, collapse: false, count: false }, sorted: true, collapsed: true }), ["count", "collapse"]);
  assert.deepEqual(configured({ shown: ALL, sorted: true, collapsed: true }), ["count", "collapse"]);
});

const room = { title: 60, elements: [28, 32, 32], fold: 32, menu: 32, gap: 8 };

test("with room for the reserved title, the menu and every element they are all buttons of their own", () => {
  assert.equal(fitMode({ ...room, available: 60 + 28 + 32 + 32 + 32 + 4 * 8 }), "inline");
  assert.equal(fitMode({ ...room, available: 400 }), "inline");
});

test("one pixel short and ALL of them go into the one popup, not the last one", () => {
  assert.equal(fitMode({ ...room, available: 60 + 28 + 32 + 32 + 32 + 4 * 8 - 1 }), "fold");
});

test("the title is never made smaller than its reserve to show icons: the fold icon, the menu and the reserve decide", () => {
  assert.equal(fitMode({ ...room, available: 60 + 32 + 32 + 2 * 8 }), "fold");
  assert.equal(fitMode({ ...room, available: 60 + 32 + 32 + 2 * 8 - 1 }), "bare", "not even the fold icon fits: the context menu carries it");
});

test("a header with no configured element has nothing to fold", () => {
  assert.equal(fitMode({ ...room, elements: [], available: 10 }), "inline");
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

test("the header starts from what the server drew: the listed elements, the sorted mark and the collapsed class", () => {
  assert.deepEqual(renderedState("count add", true, false), { shown: { count: true, sort: false, add: true, collapse: false }, sorted: true, collapsed: false });
  assert.deepEqual(renderedState("", false, true).shown, { count: false, sort: false, add: false, collapse: false }, "an empty list: all switched off");
  assert.deepEqual(renderedState(undefined, false, false).shown, { count: true, sort: true, add: true, collapse: true }, "no attribute (the empty template): all");
});
