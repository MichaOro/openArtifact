/* The tool picker without the DOM (components/tool-picker-model.js, card 286): the group switch is derived from the single tools. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { groupNames, groupState, noneOn, toggleGroup, toggleTool } from "../../openartifact/static/js/components/tool-picker-model.js";

const TOOLS = [
  { name: "r1", kind: "read" },
  { name: "r2", kind: "read" },
  { name: "r3", kind: "read" },
  { name: "w1", kind: "write" },
  { name: "w2", kind: "write" },
];

test("the groups hold the names of their kind in the server's order", () => {
  assert.deepEqual(groupNames(TOOLS, "read"), ["r1", "r2", "r3"]);
  assert.deepEqual(groupNames(TOOLS, "write"), ["w1", "w2"]);
});

test("the group switch is on only when every tool of the group is on; a partial choice counts as off", () => {
  assert.deepEqual(groupState(TOOLS, [], "read"), { on: false, partial: false, count: 0, total: 3 });
  assert.deepEqual(groupState(TOOLS, ["r1", "r2"], "read"), { on: false, partial: true, count: 2, total: 3 });
  assert.equal(groupState(TOOLS, ["r1", "r2", "r3"], "read").on, true);
  assert.equal(groupState(TOOLS, ["w1", "w2"], "read").on, false, "the other group does not count");
  assert.equal(groupState([], [], "read").on, false, "an empty group is never on");
});

test("group on, one tool off: the switch is off; all single tools on again: it is on by itself", () => {
  let chosen = toggleGroup(TOOLS, [], "read");
  assert.deepEqual(chosen, ["r1", "r2", "r3"]);
  assert.equal(groupState(TOOLS, chosen, "read").on, true);
  chosen = toggleTool(TOOLS, chosen, "r2", false);
  assert.deepEqual(chosen, ["r1", "r3"]);
  assert.equal(groupState(TOOLS, chosen, "read").on, false);
  chosen = toggleTool(TOOLS, chosen, "r2", true);
  assert.equal(groupState(TOOLS, chosen, "read").on, true);
});

test("a click on the switch while it is off (also from a partial choice) switches all of the group on; while on, all off", () => {
  const partial = ["r1"];
  assert.deepEqual(toggleGroup(TOOLS, partial, "read"), ["r1", "r2", "r3"]);
  assert.deepEqual(toggleGroup(TOOLS, ["r1", "r2", "r3"], "read"), []);
});

test("the two groups do not touch each other", () => {
  const both = toggleGroup(TOOLS, toggleGroup(TOOLS, [], "read"), "write");
  assert.deepEqual(both, ["r1", "r2", "r3", "w1", "w2"]);
  assert.deepEqual(toggleGroup(TOOLS, both, "write"), ["r1", "r2", "r3"]);
  assert.deepEqual(toggleGroup(TOOLS, both, "read"), ["w1", "w2"]);
  // a bulk choice, then a single exception: the other group is as it was
  const chosen = toggleTool(TOOLS, toggleGroup(TOOLS, ["w2"], "read"), "r1", false);
  assert.deepEqual(chosen, ["r2", "r3", "w2"]);
});

test("a single tool is added and removed in the server's order, and none on is reported", () => {
  assert.deepEqual(toggleTool(TOOLS, ["w1"], "r3", true), ["r3", "w1"]);
  assert.equal(noneOn(TOOLS, []), true);
  assert.equal(noneOn(TOOLS, ["w2"]), false);
  assert.equal(noneOn(TOOLS, ["gone_tool"]), true, "a name that is no tool does not count");
});
