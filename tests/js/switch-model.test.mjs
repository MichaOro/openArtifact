import assert from "node:assert/strict";
import { test } from "node:test";

const { entryOf, fallbackOf, fallbackSettings, moveEntry, readRules, refusalOf, ruleLabel, withoutEntry } = await import("../../openartifact/static/js/editor/switch-model.js");

const tree = (right) => ({ type: "group", mode: "all", items: [{ type: "condition", value_type: "string", operator: "equals", left: "${var.tier}", right }] });
const entries = () => [entryOf(1, { id: "r1", name: "Gold", conditions: tree("gold") }), entryOf(2, { id: "r2", name: "", conditions: tree("silver") }), entryOf(3, { name: " New ", conditions: tree("x") })];

test("the rules are read from the entries in order, with the id only where the server gave one", () => {
  assert.deepEqual(readRules(entries()), [
    { id: "r1", name: "Gold", conditions: tree("gold") },
    { id: "r2", name: "", conditions: tree("silver") },
    { name: "New", conditions: tree("x") },
  ]);
});

test("an entry moves to another place and keeps its id; a place outside the list leaves the list as it is", () => {
  const list = entries();
  assert.deepEqual(moveEntry(list, 0, 2).map((e) => e.uid), [2, 3, 1]);
  assert.deepEqual(moveEntry(list, 2, 0).map((e) => e.uid), [3, 1, 2]);
  assert.equal(moveEntry(list, 1, 1), list);
  assert.equal(moveEntry(list, 0, 3), list);
  assert.equal(moveEntry(list, -1, 0), list);
  assert.equal(readRules(moveEntry(list, 0, 1))[1].id, "r1");
});

test("a rule is removed, but the last one stays: a Switch needs one", () => {
  const list = entries();
  assert.deepEqual(withoutEntry(list, 1).map((e) => e.uid), [1, 3]);
  const one = [list[0]];
  assert.equal(withoutEntry(one, 0), one);
});

test("a rule is named by its place, and by its name once it has one", () => {
  assert.equal(ruleLabel(2, ""), "2");
  assert.equal(ruleLabel(2, "  "), "2");
  assert.equal(ruleLabel(2, " Gold "), "2: Gold");
});

test("the refusal of the server is found at its rule and row", () => {
  assert.deepEqual(refusalOf("'Rules': Rule 2: items[1]: Value 'x' is not a number"), { rule: 2, path: "items[1]", text: "Value 'x' is not a number" });
  assert.deepEqual(refusalOf("Rule 2 (Gold): items[0]: Value is empty"), { rule: 2, path: "items[0]", text: "Value is empty" });
  assert.deepEqual(refusalOf("'Rules': holds at most 20 rules"), { rule: null, path: "", text: "'Rules': holds at most 20 rules" });
});

test("the fallback is read from the settings and the entries; a rule that is gone makes it None", () => {
  const list = entries();
  assert.deepEqual(fallbackOf({}, list), { fallback: "none", entry: null });
  assert.deepEqual(fallbackOf({ fallback: "else" }, list), { fallback: "else", entry: null });
  assert.deepEqual(fallbackOf({ fallback: "rule", fallback_rule: "r2" }, list), { fallback: "rule", entry: list[1] });
  assert.deepEqual(fallbackOf({ fallback: "rule", fallback_rule: "r9" }, list), { fallback: "none", entry: null });
  assert.deepEqual(fallbackOf({ fallback: "other" }, list), { fallback: "none", entry: null });
});

test("the settings of the fallback are written from the choice; only the choice that needs a value has one", () => {
  const list = entries();
  assert.deepEqual(fallbackSettings({ fallback: "none", entry: null }, " Rest "), { fallback: "none", fallback_rule: null, fallback_name: "Rest" });
  assert.deepEqual(fallbackSettings({ fallback: "else", entry: null }, ""), { fallback: "else", fallback_rule: null, fallback_name: null });
  assert.deepEqual(fallbackSettings({ fallback: "rule", entry: list[1] }, ""), { fallback: "rule", fallback_rule: "r2", fallback_name: null });
  assert.deepEqual(fallbackSettings({ fallback: "rule", entry: list[2] }, "").fallback_rule, null, "a rule not stored yet has no id");
});
