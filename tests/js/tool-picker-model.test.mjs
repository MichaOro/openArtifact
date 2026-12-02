/* The tool picker without the DOM (components/tool-picker-model.js, cards 286 and 292): the tools in a tree of provider and access; every
 * switch (provider, access) is DERIVED from the single tools, never stored. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { AREA_ORDER, noneOn, scopeNames, scopeState, toggleScope, toggleTool, toolTree } from "../../openartifact/static/js/components/tool-picker-model.js";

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

/* The level of the area: OpenArtifact's tools sit in areas inside an access, a provider without areas has none. */
const AREAS = [
  { name: "c1", kind: "read", provider: "openartifact", area: "cards" },
  { name: "c2", kind: "read", provider: "openartifact", area: "cards" },
  { name: "p1", kind: "read", provider: "openartifact", area: "pipelines" },
  { name: "h1", kind: "read", provider: "openartifact", area: "handbook" },
  { name: "cw", kind: "write", provider: "openartifact", area: "cards" },
  { name: "pw", kind: "write", provider: "openartifact", area: "pipelines" },
  { name: "g1", kind: "read", provider: "github" },
  { name: "g2", kind: "read", provider: "github" },
];
const CARDS_READ = { provider: "openartifact", kind: "read", area: "cards" };
const PIPE_READ = { provider: "openartifact", kind: "read", area: "pipelines" };
const OAR = { provider: "openartifact", kind: "read" };
const OAA = { provider: "openartifact" };

test("the tree puts the areas between access and tool, in the fixed order; an area without a tool in an access is left out", () => {
  const shuffled = [AREAS[3], AREAS[2], AREAS[1], AREAS[0], AREAS[4], AREAS[5], AREAS[6], AREAS[7]];
  const tree = toolTree(shuffled);
  const read = tree[0].access[0];
  assert.deepEqual(read.areas.map((a) => [a.area, a.names]), [["cards", ["c2", "c1"]], ["pipelines", ["p1"]], ["handbook", ["h1"]]]);
  assert.deepEqual(read.loose, []);
  const write = tree[0].access[1];
  assert.deepEqual(write.areas.map((a) => a.area), ["cards", "pipelines"], "no empty handbook group in Write");
  assert.deepEqual(AREA_ORDER, ["cards", "pipelines", "agents", "guards", "handbook"]);
});

test("an area with one tool stays a group; a provider without areas has the tools directly under the access", () => {
  const tree = toolTree(AREAS);
  assert.deepEqual(tree[0].access[0].areas.find((a) => a.area === "handbook").names, ["h1"]);
  const direct = tree[1].access[0];
  assert.deepEqual(direct.areas, []);
  assert.deepEqual(direct.loose, ["g1", "g2"]);
});

test("an unknown area is shown after the known ones, in the order it first appears", () => {
  const tree = toolTree([
    { name: "x", kind: "read", provider: "openartifact", area: "zeta" },
    { name: "y", kind: "read", provider: "openartifact", area: "cards" },
    { name: "z", kind: "read", provider: "openartifact", area: "alpha" },
  ]);
  assert.deepEqual(tree[0].access[0].areas.map((a) => a.area), ["cards", "zeta", "alpha"]);
});

test("an area scope holds only the names of its area, access and provider", () => {
  assert.deepEqual(scopeNames(AREAS, CARDS_READ), ["c1", "c2"]);
  assert.deepEqual(scopeNames(AREAS, { provider: "openartifact", kind: "write", area: "cards" }), ["cw"]);
  assert.deepEqual(scopeNames(AREAS, OAR), ["c1", "c2", "p1", "h1"]);
});

test("the area switch is on only when all its tools are on; one off turns area, access and provider off at once", () => {
  assert.equal(scopeState(AREAS, ["c1"], CARDS_READ).on, false);
  assert.equal(scopeState(AREAS, ["c1"], CARDS_READ).partial, true);
  assert.deepEqual(scopeState(AREAS, ["c1", "c2"], CARDS_READ), { on: true, partial: false, count: 2, total: 2 });
  assert.equal(scopeState(AREAS, ["c1", "c2"], OAR).on, false, "the access is not on while another area is off");
  let chosen = toggleScope(AREAS, [], OAA);
  assert.equal(scopeState(AREAS, chosen, CARDS_READ).on, true);
  assert.equal(scopeState(AREAS, chosen, OAR).on, true);
  assert.equal(scopeState(AREAS, chosen, OAA).on, true);
  chosen = toggleTool(AREAS, chosen, "p1", false);
  assert.equal(scopeState(AREAS, chosen, PIPE_READ).on, false, "an area of one tool is off with it");
  assert.equal(scopeState(AREAS, chosen, OAR).on, false);
  assert.equal(scopeState(AREAS, chosen, OAA).on, false);
  assert.equal(scopeState(AREAS, chosen, CARDS_READ).on, true, "a sibling area is untouched");
  assert.equal(scopeState(AREAS, chosen, { provider: "openartifact", kind: "write", area: "pipelines" }).on, true, "the same area in the other access is untouched");
  chosen = toggleTool(AREAS, chosen, "p1", true);
  assert.equal(scopeState(AREAS, chosen, OAA).on, true, "on again, all of them are on by themselves");
});

test("a click on an area switch switches its tools on (also from a partial choice) or off and touches nothing else", () => {
  assert.deepEqual(toggleScope(AREAS, ["c1", "g1"], CARDS_READ), ["c1", "c2", "g1"]);
  assert.deepEqual(toggleScope(AREAS, ["c1", "c2", "cw"], CARDS_READ), ["cw"]);
  assert.deepEqual(toggleScope(AREAS, ["p1"], { provider: "openartifact", kind: "read", area: "handbook" }), ["p1", "h1"]);
});

test("a provider without areas still derives its switches from the single tools", () => {
  assert.equal(scopeState(AREAS, ["g1", "g2"], { provider: "github" }).on, true);
  assert.equal(scopeState(AREAS, ["g1"], { provider: "github", kind: "read" }).on, false);
});
