/* The tool picker without the DOM (components/tool-picker-model.js, cards 286 and 292): the tools in a tree of provider and access; every
 * switch (provider, access) is DERIVED from the single tools, never stored. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { noneOn, scopeNames, scopeState, toggleScope, toggleTool, toolTree } from "../../openartifact/static/js/components/tool-picker-model.js";

const TOOLS = [
  { name: "r1", kind: "read", provider: "openartifact" },
  { name: "r2", kind: "read", provider: "openartifact" },
  { name: "w1", kind: "write", provider: "openartifact" },
  { name: "w2", kind: "write", provider: "openartifact" },
  { name: "g1", kind: "read", provider: "github" },
  { name: "g2", kind: "read", provider: "github" },
];
const OA = { provider: "openartifact" };
const OA_READ = { provider: "openartifact", kind: "read" };
const OA_WRITE = { provider: "openartifact", kind: "write" };
const GH = { provider: "github" };

test("the tree is provider, then access, in the server's order; a missing access or provider is left out", () => {
  const tree = toolTree(TOOLS);
  assert.deepEqual(tree.map((p) => p.provider), ["openartifact", "github"]);
  assert.deepEqual(tree[0].access.map((a) => [a.kind, a.names]), [["read", ["r1", "r2"]], ["write", ["w1", "w2"]]]);
  assert.deepEqual(tree[1].access.map((a) => [a.kind, a.names]), [["read", ["g1", "g2"]]], "GitHub has no write tool: no empty group");
  assert.deepEqual(toolTree([]), []);
  assert.equal(toolTree([{ name: "x", kind: "read" }])[0].provider, "openartifact", "a tool without a provider is OpenArtifact's");
});

test("a scope holds the names of its provider and access", () => {
  assert.deepEqual(scopeNames(TOOLS, OA), ["r1", "r2", "w1", "w2"]);
  assert.deepEqual(scopeNames(TOOLS, OA_READ), ["r1", "r2"]);
  assert.deepEqual(scopeNames(TOOLS, GH), ["g1", "g2"]);
  assert.deepEqual(scopeNames(TOOLS, { kind: "read" }), ["r1", "r2", "g1", "g2"]);
});

test("a switch is on only when every tool below it is on; a partial choice counts as off", () => {
  assert.deepEqual(scopeState(TOOLS, [], OA), { on: false, partial: false, count: 0, total: 4 });
  assert.deepEqual(scopeState(TOOLS, ["r1", "r2"], OA), { on: false, partial: true, count: 2, total: 4 });
  assert.equal(scopeState(TOOLS, ["r1", "r2"], OA_READ).on, true, "the access level is on while the provider is not");
  assert.equal(scopeState(TOOLS, ["r1", "r2", "w1", "w2"], OA).on, true);
  assert.equal(scopeState(TOOLS, ["g1", "g2"], OA).on, false, "another provider does not count");
  assert.equal(scopeState([], [], OA).on, false, "an empty scope is never on");
});

test("one tool off turns the access switch and the provider switch off at once; on again, both are on by themselves", () => {
  let chosen = toggleScope(TOOLS, [], OA);
  assert.deepEqual(chosen, ["r1", "r2", "w1", "w2"]);
  chosen = toggleTool(TOOLS, chosen, "w2", false);
  assert.equal(scopeState(TOOLS, chosen, OA_WRITE).on, false);
  assert.equal(scopeState(TOOLS, chosen, OA).on, false);
  assert.equal(scopeState(TOOLS, chosen, OA_READ).on, true, "the sibling access is untouched");
  chosen = toggleTool(TOOLS, chosen, "w2", true);
  assert.equal(scopeState(TOOLS, chosen, OA_WRITE).on, true);
  assert.equal(scopeState(TOOLS, chosen, OA).on, true);
});

test("a click on a switch while off (also from a partial choice) switches all below it on; while on, all off", () => {
  assert.deepEqual(toggleScope(TOOLS, ["r1"], OA_READ), ["r1", "r2"]);
  assert.deepEqual(toggleScope(TOOLS, ["r1"], OA), ["r1", "r2", "w1", "w2"]);
  assert.deepEqual(toggleScope(TOOLS, ["r1", "r2", "w1", "w2"], OA), []);
  assert.deepEqual(toggleScope(TOOLS, ["r1", "r2"], OA_READ), []);
});

test("a provider switch does not touch another provider; an access switch does not touch its sibling", () => {
  const both = toggleScope(TOOLS, toggleScope(TOOLS, [], OA), GH);
  assert.deepEqual(both, ["r1", "r2", "w1", "w2", "g1", "g2"]);
  assert.deepEqual(toggleScope(TOOLS, both, GH), ["r1", "r2", "w1", "w2"]);
  assert.deepEqual(toggleScope(TOOLS, both, OA_WRITE), ["r1", "r2", "g1", "g2"]);
  // a bulk choice, then a single exception: the rest is as it was
  assert.deepEqual(toggleTool(TOOLS, toggleScope(TOOLS, ["w2"], OA_READ), "r1", false), ["r2", "w2"]);
});

test("a single tool is added and removed in the server's order, and none on is reported", () => {
  assert.deepEqual(toggleTool(TOOLS, ["w1"], "g1", true), ["w1", "g1"]);
  assert.equal(noneOn(TOOLS, []), true);
  assert.equal(noneOn(TOOLS, ["w2"]), false);
  assert.equal(noneOn(TOOLS, ["gone_tool"]), true, "a name that is no tool does not count");
});
