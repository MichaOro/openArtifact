/* The condition tree of an If node as the editor reads it (editor/conditions-model.js, card #450): the pure helpers of the card's caption and of the
 * provisional field of the setting. What is valid is the server's to say (tests/test_if_node.py); the editor only reads. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { readFileSync } from "node:fs";

const { DEFAULT_TREE, conditionsOf, countConditions, depthOf, firstCondition, readTree, treeText } = await import("../../openartifact/static/js/editor/conditions-model.js");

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

test("the text of a tree is indented JSON that reads back as the same tree; no tree is the default", () => {
  const tree = group("any", condition("${var.n}", ">", "3", "number"));
  assert.deepEqual(JSON.parse(treeText(tree)), tree);
  assert.match(treeText(tree), /\n {2}"mode": "any"/);
  assert.deepEqual(JSON.parse(treeText(null)), DEFAULT_TREE);
});

test("a text is read as a tree, or the reason it is not one yet (the server judges the rest)", () => {
  const tree = group("all", condition("a"));
  assert.deepEqual(readTree(JSON.stringify(tree)), { tree });
  assert.ok("error" in readTree("{ not json"));
  assert.deepEqual(readTree("[1]"), { error: "not an object" });
  assert.deepEqual(readTree("null"), { error: "not an object" });
  assert.deepEqual(readTree('{"type": "condition"}'), { error: "the top level must be a group" });
  assert.ok("tree" in readTree('{"type": "group", "mode": "nonsense", "items": []}'), "the mode and the items are the server's to judge");
});
