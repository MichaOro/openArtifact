/* The plan of the board's client slots (ADR-131, addendum 27): made once, built-ins and foreign parts in order, a hidden built-in left out, the menu items of
 * a plan and what a foreign part that throws does. */
import assert from "node:assert/strict";
import { test } from "node:test";

const parts = await import("../../openartifact/static/js/tasks/board-parts.js");
const { planParts, shows, foreignFns, menuItems } = parts;

const manifest = (entry) => ({ api: 1, slots: { [parts.CARD_PARTS_SLOT]: entry } });

test("the slots and their built-in parts are the server's", () => {
  assert.deepEqual(
    [parts.TOOLBAR_SLOT, parts.MENU_SLOT, parts.CARD_PARTS_SLOT, parts.CARD_ACTIONS_SLOT, parts.LANE_TOOLS_SLOT],
    ["openartifact.board.toolbar", "openartifact.board.menu", "openartifact.board.card-parts", "openartifact.board.card-actions", "openartifact.board.lane-tools"],
  );
  assert.deepEqual(parts.BUILTIN_TOOLBAR, ["search", "add-lane", "menu"]);
  assert.deepEqual(parts.BUILTIN_MENU, ["fields", "reorder-lanes", "archive", "settings"]);
  assert.deepEqual(parts.BUILTIN_CARD_PARTS, ["chips", "marks"]);
  assert.deepEqual(parts.BUILTIN_CARD_ACTIONS, ["delete"]);
  assert.deepEqual(parts.BUILTIN_LANE_TOOLS, ["rename", "settings", "delete"]);
});

test("without a manifest the plan is the built-in parts and nothing is imported", async () => {
  const plan = await planParts(parts.CARD_PARTS_SLOT, parts.BUILTIN_CARD_PARTS, {}, null);
  assert.deepEqual(plan, [
    { key: "chips", foreign: false, fn: null },
    { key: "marks", foreign: false, fn: null },
  ]);
  assert.equal(shows(plan, "chips"), true);
  assert.deepEqual(foreignFns(plan), []);
});

test("a hidden built-in is not in the plan, and a page without a plan shows everything", async () => {
  const plan = await planParts(parts.CARD_PARTS_SLOT, parts.BUILTIN_CARD_PARTS, {}, manifest({ entries: [], hidden: ["chips"], replaced: {}, order: ["chips", "marks"] }));
  assert.equal(shows(plan, "chips"), false);
  assert.equal(shows(plan, "marks"), true);
  assert.equal(shows(null, "chips"), true);
});

test("a foreign module is imported once and its function is what the board calls per card", async () => {
  const module = "data:text/javascript,export default (ctx, config) => (task) => ({ text: task.id + config.word + ctx.key });";
  const plan = await planParts(parts.CARD_PARTS_SLOT, parts.BUILTIN_CARD_PARTS, {}, manifest({ entries: [{ key: "extra", module, config: { word: "-" }, order: 900 }], hidden: [], replaced: {}, order: ["chips", "marks", "extra"] }));
  assert.deepEqual(plan.map((part) => [part.key, part.foreign]), [["chips", false], ["marks", false], ["extra", true]]);
  const [fn] = foreignFns(plan);
  assert.deepEqual(fn({ id: "7" }), { text: "7-extra" });
});

test("a module that cannot be loaded is left out of the plan", async () => {
  const original = console.error;
  console.error = () => {};
  try {
    const plan = await planParts(parts.CARD_PARTS_SLOT, parts.BUILTIN_CARD_PARTS, {}, manifest({ entries: [{ key: "broken", module: "data:text/javascript,throw new Error('no')", config: {}, order: 900 }], hidden: [], replaced: {}, order: [] }));
    assert.deepEqual(plan.map((part) => part.key), ["chips", "marks"]);
  } finally {
    console.error = original;
  }
});

test("a menu takes the built-in items and the foreign ones in the order of the plan; a part that throws gives none", () => {
  const plan = [
    { key: "a", foreign: false, fn: null },
    { key: "x", foreign: true, fn: (arg) => ({ label: `x ${arg}`, onSelect() {} }) },
    { key: "hidden-by-null", foreign: false, fn: null },
    { key: "y", foreign: true, fn: () => { throw new Error("boom"); } },
    { key: "z", foreign: true, fn: () => [{ label: "z1", onSelect() {} }, { label: "no handler" }, null] },
  ];
  const own = { a: () => ({ label: "a", onSelect() {} }), "hidden-by-null": () => null };
  const original = console.error;
  console.error = () => {};
  try {
    assert.deepEqual(menuItems("slot", plan, own, 1).map((item) => item.label), ["a", "x 1", "z1"]);
  } finally {
    console.error = original;
  }
  assert.deepEqual(menuItems("slot", null, own).map((item) => item.label), ["a"]);
});
