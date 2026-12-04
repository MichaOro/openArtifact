/* What the Conditions dialog of an If node is made from (editor/conditions-schema.js, card #451): the types and operators come from the server's
 * description of the setting, only their words and the hint under a row are the interface's. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { readFileSync } from "node:fs";

const S = await import("../../openartifact/static/js/editor/conditions-schema.js");
const M = await import("../../openartifact/static/js/components/expression-model.js");

const description = JSON.parse(readFileSync(new URL("./../fixtures/node-types.json", import.meta.url), "utf8"));
const setting = description.find((d) => d.kind === "if").settings.find((s) => s.key === "conditions");

const condition = (left, operator = "equals", right = "", value_type = "string") => ({ type: "condition", value_type, operator, left, right });
const group = (mode, ...items) => ({ type: "group", mode, items });

test("the types are the server's, in its order, with the names a person reads", () => {
  const spec = S.expressionSpec(setting);
  assert.deepEqual(spec.types.map((t) => t.key), Object.keys(setting.value_types));
  assert.deepEqual(spec.types.map((t) => t.label), ["String", "Number", "Boolean", "Date & Time", "Array", "Object"]);
});

test("the operators of a type are the server's list; a unary operator is marked from the server's flag", () => {
  const spec = S.expressionSpec(setting);
  for (const type of spec.types) {
    assert.deepEqual(type.operators.map((o) => o.key), setting.value_types[type.key].map((o) => o.name), `the operators of ${type.key}`);
    assert.deepEqual(type.operators.map((o) => o.unary), setting.value_types[type.key].map((o) => o.unary));
  }
  const boolean = spec.types.find((t) => t.key === "boolean");
  assert.deepEqual(boolean.operators.map((o) => [o.key, o.unary]), [["is true", true], ["is false", true], ["is empty", true], ["is not empty", true]]);
});

test("the limits of the setting are the limits of the builder", () => {
  const spec = S.expressionSpec(setting);
  assert.equal(spec.maxDepth, 10);
  assert.equal(spec.maxConditions, 200);
  assert.equal(spec.confirmDepth, 4, "from depth 4 the interface asks before it adds a group");
});

test("a type or an operator the language file does not know is shown as the server names it", () => {
  const spec = S.expressionSpec({ ...setting, value_types: { table: [{ name: "contains item", label: "contains item", unary: false }] } });
  assert.equal(spec.types[0].label, "table");
  assert.equal(spec.types[0].operators[0].label, "contains item");
});

test("the number and the date rows say how their texts are read; the date offers ${now}", () => {
  const spec = S.expressionSpec(setting);
  const byKey = Object.fromEntries(spec.types.map((t) => [t.key, t]));
  assert.match(byKey.number.hint, /number/i);
  assert.match(byKey.datetime.hint, /ISO 8601/);
  assert.equal(byKey.datetime.insert, "${now}");
  assert.equal(byKey.string.hint ?? "", "");
  assert.equal(byKey.string.insert ?? "", "");
});

test("array and object are in the server's list, so the dialog shows them without a list of its own", () => {
  const spec = S.expressionSpec(setting);
  const byKey = Object.fromEntries(spec.types.map((t) => [t.key, t]));
  assert.deepEqual(byKey.array.operators.map((o) => o.key), ["contains", "not contains", "length equals", "length greater than", "length less than", "is empty", "is not empty"]);
  assert.deepEqual(byKey.object.operators.map((o) => o.key), ["has key", "does not have key", "is empty", "is not empty"]);
  assert.deepEqual(byKey.array.operators.map((o) => o.label), ["contains", "not contains", "length equals", "length greater than", "length less than", "is empty", "is not empty"]);
  assert.equal(byKey.object.operators.find((o) => o.key === "has key").unary, false, "has key takes the path as the value to compare with");
  assert.equal(byKey.object.operators.find((o) => o.key === "is empty").unary, true);
});

test("the array and the object row say that the value is JSON text and how the value to compare with is read", () => {
  const spec = S.expressionSpec(setting);
  const byKey = Object.fromEntries(spec.types.map((t) => [t.key, t]));
  assert.match(byKey.array.hint, /JSON/);
  assert.match(byKey.array.hint, /text/i);
  assert.match(byKey.object.hint, /JSON/);
  assert.match(byKey.object.hint, /a\.b/);
  assert.equal(byKey.array.insert ?? "", "", "only a date offers ${now}");
});

test("changing a condition to array or object offers the operators of that type", () => {
  const spec = S.expressionSpec(setting);
  const toArray = M.withType(spec, condition("${node.Fetch.data.items}", "equals", "x"), "array");
  assert.deepEqual([toArray.value_type, toArray.operator], ["array", "contains"], "equals is no array operator: the first one is taken");
  assert.equal(M.withType(spec, condition("${var.a}", "is not empty", "", "string"), "object").operator, "is not empty");
  const toObject = M.withType(spec, condition("${var.a}", "contains", "x"), "object");
  assert.deepEqual([toObject.value_type, toObject.operator], ["object", "has key"]);
  assert.equal(M.isUnary(spec, M.newCondition(spec, "array")), false, "the first array operator, contains, has a value to compare with");
  assert.equal(M.isUnary(spec, M.withOperator(M.newCondition(spec, "array"), "is empty")), true);
  assert.equal(S.summaryOf(group("all", condition("${var.list}", "length greater than", "2", "array"))).text, "${var.list} length greater than 2");
  assert.equal(S.summaryOf(group("all", condition("${var.doc}", "is not empty", "", "object"), condition("${var.doc}", "has key", "a.b", "object"))).text, "${var.doc} is not empty (+1)");
});

test("an empty value is a warning on its row, the same words in every row", () => {
  const spec = S.expressionSpec(setting);
  assert.equal(spec.problem(condition("${var.a}")), null);
  const problem = spec.problem(condition("   "));
  assert.equal(problem.level, "warning");
  assert.match(problem.text, /empty/);
  assert.equal(M.problemsOf(spec, group("all", condition("a"), condition(""))).size, 1);
});

test("the footer counts the rows that have a problem, errors before warnings", () => {
  assert.equal(S.footerText(new Map()), "");
  assert.equal(S.footerText(new Map([["items[0]", { level: "warning", text: "x" }]])), "1 condition has a warning");
  assert.equal(S.footerText(new Map([["items[0]", { level: "warning", text: "x" }], ["items[1]", { level: "warning", text: "x" }]])), "2 conditions have a warning");
  assert.equal(S.footerText(new Map([["items[0]", { level: "error", text: "x" }]])), "1 condition has an error");
  assert.equal(S.footerText(new Map([["items[0]", { level: "error", text: "x" }], ["items[1]", { level: "warning", text: "x" }]])), "Problems: 1 with an error, 1 with a warning");
  assert.equal(S.footerText(new Map([["", { level: "error", text: "tree" }]])), "The conditions are not valid", "a problem of the tree has no row to count");
});

test("the summary of the setting is the first condition and a count, the words of the card", () => {
  const tree = group("all", condition("priority", "equals", "high"), group("any", condition("a", "contains", "b"), condition("5", ">", "3", "number")));
  assert.equal(S.summaryOf(tree).text, "priority equals high (+2)");
  assert.equal(S.summaryOf(tree).detail, "3 conditions, all of them must hold");
  assert.equal(S.summaryOf(group("any", condition("a"), condition("b"))).detail, "2 conditions, one of them must hold");
  assert.equal(S.summaryOf(group("all", condition("a"))).detail, "1 condition");
  assert.equal(S.summaryOf(group("all", condition(""))).text, "no condition yet");
});

test("the settings the dialog holds are listed once: the inspector leaves them out", () => {
  assert.deepEqual(S.dialogSettings("conditions"), ["case_sensitive"]);
  assert.deepEqual(S.dialogSettings("text"), []);
});
