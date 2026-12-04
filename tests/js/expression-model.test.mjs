/* The tree of typed conditions a rule builder edits when its schema has an `expression` (components/expression-model.js, card #451): conditions
 * `{type, value_type, operator, left, right}` in groups `{type, mode, items}`, the shape the server takes (engine/conditions.py). Pure edits: every
 * one returns a new tree. What is valid stays the server's to say; these rules are only what the dialog needs to keep a tree editable. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { readFileSync } from "node:fs";

const M = await import("../../openartifact/static/js/components/expression-model.js");

/** The types and operators as the server describes them: the live answer recorded for the editor tests. */
const description = JSON.parse(readFileSync(new URL("./../fixtures/node-types.json", import.meta.url), "utf8"));
const setting = description.find((d) => d.kind === "if").settings.find((s) => s.key === "conditions");
const SPEC = {
  types: Object.entries(setting.value_types).map(([key, operators]) => ({ key, label: key, operators: operators.map((o) => ({ key: o.name, label: o.label, unary: o.unary })) })),
  maxDepth: setting.limits.max_depth,
  maxConditions: setting.limits.max_conditions,
};

const condition = (left, operator = "equals", right = "", value_type = "string") => ({ type: "condition", value_type, operator, left, right });
const group = (mode, ...items) => ({ type: "group", mode, items });

test("a new condition is an empty string condition with the first operator of the type", () => {
  assert.deepEqual(M.newCondition(SPEC), condition("", "equals", "", "string"));
  assert.deepEqual(M.newCondition(SPEC, "number"), condition("", "=", "", "number"));
  assert.deepEqual(M.newCondition(SPEC, "datetime"), condition("", "is equal to", "", "datetime"));
});

test("a new group holds one condition, so it is never empty (the server refuses a group without one)", () => {
  assert.deepEqual(M.newGroup(SPEC), group("any", condition("", "equals")));
  assert.deepEqual(M.newGroup(SPEC, "all").mode, "all");
});

test("changing the type keeps an operator that the new type has, else takes the first one", () => {
  const empty = condition("${var.a}", "is empty", "", "string");
  assert.equal(M.withType(SPEC, empty, "number").operator, "is empty", "is empty exists for every type");
  const equals = condition("${var.a}", "equals", "5", "string");
  const number = M.withType(SPEC, equals, "number");
  assert.deepEqual([number.value_type, number.operator], ["number", "="], "equals is no number operator: the first one is taken");
  assert.equal(number.left, "${var.a}", "the texts stay");
  assert.equal(number.right, "5");
  assert.equal(M.withType(SPEC, condition("x", "is true", "", "boolean"), "string").operator, "equals");
  assert.equal(M.withType(SPEC, equals, "string"), equals, "the same type is the same condition");
});

test("changing the operator keeps the texts, also when the operator needs no right value", () => {
  const equals = condition("${var.a}", "equals", "high");
  assert.deepEqual(M.withOperator(equals, "is empty"), condition("${var.a}", "is empty", "high"));
  assert.equal(M.isUnary(SPEC, M.withOperator(equals, "is empty")), true);
  assert.equal(M.isUnary(SPEC, equals), false);
  assert.equal(M.isUnary(SPEC, condition("x", "is true", "", "boolean")), true);
  assert.equal(M.isUnary(SPEC, condition("x", "is false", "", "boolean")), true);
  assert.equal(M.isUnary(SPEC, condition("x", "is not empty", "", "datetime")), true);
  assert.equal(M.isUnary(SPEC, condition("x", "is before", "", "datetime")), false);
});

test("an item is added to the group at a path, the original tree is not changed", () => {
  const root = group("all", condition("a"));
  const next = M.addItem(root, [], M.newCondition(SPEC));
  assert.equal(root.items.length, 1);
  assert.equal(M.countConditions(next), 2);
  const nested = M.addItem(next, [], M.newGroup(SPEC));
  const deeper = M.addItem(nested, [2], M.newCondition(SPEC, "boolean"));
  assert.equal(M.countConditions(deeper), 4);
  assert.equal(deeper.items[2].items[1].value_type, "boolean");
});

test("removing a condition leaves the others; the last condition of the tree cannot be removed", () => {
  const two = group("all", condition("a"), condition("b"));
  assert.equal(M.canRemove(two, [0]), true);
  assert.deepEqual(M.removeItem(two, [0]), group("all", condition("b")));
  const one = group("all", condition("a"));
  assert.equal(M.canRemove(one, [0]), false);
  assert.equal(M.canRemove(group("all", group("any", condition("a"))), [0]), false, "the only condition, in a group");
  assert.equal(M.canRemove(group("all", group("any", condition("a"))), [0, 0]), false);
  assert.equal(M.canRemove(group("all", condition("x"), group("any", condition("a"))), [1]), true, "a group goes with its conditions while others are left");
});

test("a group that loses its last condition goes with it, so no group is left empty", () => {
  const tree = group("all", condition("x"), group("any", condition("a")), group("any", condition("b"), condition("c")));
  assert.deepEqual(M.removeItem(tree, [1, 0]), group("all", condition("x"), group("any", condition("b"), condition("c"))));
  assert.deepEqual(M.removeItem(tree, [2, 0]), group("all", condition("x"), group("any", condition("a")), group("any", condition("c"))));
  const deep = group("all", condition("x"), group("any", group("all", condition("a"))));
  assert.deepEqual(M.removeItem(deep, [1, 0, 0]), group("all", condition("x")), "the empty groups above are pruned as well");
});

test("a group is added at any depth up to the server's limit; the interface only asks from depth 4", () => {
  assert.equal(M.canNest([], SPEC.maxDepth), true);
  assert.equal(M.canNest(new Array(8).fill(0), SPEC.maxDepth), true, "a group at depth 10 is the last the server takes");
  assert.equal(M.canNest(new Array(9).fill(0), SPEC.maxDepth), false);
  // the root is depth 1; a group added to the root is depth 2, one added inside that is depth 3, and the next is depth 4
  assert.equal(M.newGroupDepth([]), 2);
  assert.equal(M.newGroupDepth([1]), 3);
  assert.equal(M.newGroupDepth([1, 0]), 4);
  assert.equal(M.asksBeforeNesting([], 4), false);
  assert.equal(M.asksBeforeNesting([1], 4), false);
  assert.equal(M.asksBeforeNesting([1, 0], 4), true, "the first group of depth 4 asks");
  assert.equal(M.asksBeforeNesting([1, 0, 0, 0], 4), true, "and every one below it");
});

test("the number of conditions and the groups are counted for the limit and the summary", () => {
  const tree = group("all", condition("a"), group("any", condition("b"), group("all", condition("c"))));
  assert.equal(M.countConditions(tree), 3);
  assert.equal(M.depthOf(tree), 3);
});

test("a string condition is the reason for the case switch to be active; none, and it has nothing to apply to", () => {
  assert.equal(M.hasType(group("all", condition("a", "=", "1", "number"), group("any", condition("b"))), "string"), true, "a string condition in a nested group counts");
  assert.equal(M.hasType(group("all", condition("a", "=", "1", "number"), condition("b", "is true", "", "boolean")), "string"), false);
});

test("the path of an item is the server's: items[2].items[0]; the root is empty", () => {
  assert.equal(M.pathKey([]), "");
  assert.equal(M.pathKey([2, 0]), "items[2].items[0]");
  assert.deepEqual(M.pathOf("items[2].items[0]"), [2, 0]);
  assert.deepEqual(M.pathOf(""), []);
  assert.equal(M.pathOf("nonsense"), null);
});

test("a message of the server names its place; the text after it is the problem", () => {
  assert.deepEqual(M.problemOf("'Conditions': items[1].items[0]: operator 'x' does not belong to type 'string'; allowed: equals"), { path: "items[1].items[0]", text: "operator 'x' does not belong to type 'string'; allowed: equals" });
  assert.deepEqual(M.problemOf("the conditions are not valid: items[2]: 'value_type' must be one of string"), { path: "items[2]", text: "'value_type' must be one of string" });
  assert.deepEqual(M.problemOf("items[0]: ${secret:NAME} cannot be used in a condition"), { path: "items[0]", text: "${secret:NAME} cannot be used in a condition" });
  assert.deepEqual(M.problemOf("'Conditions': tree: the group has no condition"), { path: "", text: "the group has no condition" });
  assert.deepEqual(M.problemOf("something else entirely"), { path: "", text: "something else entirely" }, "no place: it belongs to the dialog");
});

test("the problems of a tree are the ones the schema's check finds, by path", () => {
  const spec = { ...SPEC, problem: (c) => (c.left.trim() === "" ? { level: "warning", text: "empty" } : null) };
  const tree = group("all", condition("a"), group("any", condition(" "), condition("c"), condition("")));
  assert.deepEqual([...M.problemsOf(spec, tree)], [
    ["items[1].items[0]", { level: "warning", text: "empty" }],
    ["items[1].items[2]", { level: "warning", text: "empty" }],
  ]);
  assert.equal(M.problemsOf(SPEC, tree).size, 0, "a schema without a check finds none");
});
