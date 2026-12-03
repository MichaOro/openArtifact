/* The condition tree of an If node as the editor reads it (editor/conditions-model.js, card #450): the pure helpers of the card's caption and of the
 * summary of the setting (card #451). What is valid is the server's to say (tests/test_if_node.py); the editor only reads. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { readFileSync } from "node:fs";

const { DEFAULT_TREE, conditionsOf, countConditions, depthOf, firstCondition } = await import("../../openartifact/static/js/editor/conditions-model.js");

const condition = (left, operator = "equals", right = "", value_type = "string") => ({ type: "condition", value_type, operator, left, right });
const group = (mode, ...items) => ({ type: "group", mode, items });

/** The description of the setting as the server gives it: the live answer recorded for the editor tests. */
const description = JSON.parse(readFileSync(new URL("./../fixtures/node-types.json", import.meta.url), "utf8"));
const setting = description.find((d) => d.kind === "if").settings.find((s) => s.key === "conditions");

test("the default tree of the editor is the default of the setting", () => {
  assert.deepEqual(DEFAULT_TREE, setting.default);
  assert.equal(setting.type, "conditions");
  assert.equal(countConditions(DEFAULT_TREE), 1);
  assert.equal(firstCondition(DEFAULT_TREE).left, "");
});

test("the conditions of a tree come in reading order, depth first", () => {
  const tree = group("all", condition("a"), group("any", condition("b"), group("all", condition("c"))), condition("d"));
  assert.deepEqual(conditionsOf(tree).map((c) => c.left), ["a", "b", "c", "d"]);
  assert.equal(firstCondition(tree).left, "a");
  assert.equal(countConditions(tree), 4);
});

test("anything that is no group or condition is skipped, not thrown at", () => {
  assert.deepEqual(conditionsOf(null), []);
  assert.deepEqual(conditionsOf("text"), []);
  assert.deepEqual(conditionsOf({ type: "group", items: "no list" }), []);
  assert.deepEqual(conditionsOf(group("all", null, 3, { type: "other" }, condition("x"))).map((c) => c.left), ["x"]);
  assert.equal(firstCondition(group("all")), null);
});

test("the depth is the number of nested groups; a lone group is 1", () => {
  assert.equal(depthOf(group("all", condition("a"))), 1);
  assert.equal(depthOf(group("all", group("any", group("all", condition("a"))), condition("b"))), 3);
  assert.equal(depthOf(null), 0);
});

test("the tree is no longer an input as text: the module only reads it (the dialog edits it, components/expression-model.js)", async () => {
  const module = await import("../../openartifact/static/js/editor/conditions-model.js");
  assert.deepEqual(Object.keys(module).sort(), ["DEFAULT_TREE", "conditionsOf", "countConditions", "depthOf", "firstCondition"]);
});
