import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { LOOPS, bodies, bodyOf, loopNamesAt } from "../../openartifact/static/js/editor/loop-model.js";
import { candidatesFor, suggestionsFor } from "../../openartifact/static/js/editor/reference-completion.js";

// The editor's mirror of graph/loops.py `body_of` (card #238): the same cases as tests/test_loop_mirror.py, from one file.
const FIXTURE = JSON.parse(readFileSync(new URL("./fixtures/loop-bodies.json", import.meta.url), "utf8"));
const graphOf = (spec) => ({
  nodes: spec.nodes.map((text) => { const [id, kind] = text.split(":"); return { id, kind, name: id }; }),
  edges: spec.edges.map(([source_id, source_port, target_id, target_port]) => ({ source_id, source_port, target_id, target_port })),
});

test("the table of loop kinds is the server's (graph/loops.py LOOP_KINDS)", () => {
  assert.deepEqual(LOOPS, FIXTURE.kinds);
});

for (const spec of FIXTURE.cases) {
  test(`${spec.name}: the branch and the names a node may read`, () => {
    const { nodes, edges } = graphOf(spec);
    for (const [loopId, ids] of Object.entries(spec.body)) assert.deepEqual([...bodyOf(edges, loopId, "each")].sort(), [...ids].sort(), loopId);
    assert.deepEqual([...bodies(nodes, edges).keys()].sort(), Object.keys(spec.body).sort());
    for (const [nodeId, names] of Object.entries(spec.names_at)) assert.deepEqual(loopNamesAt(nodes, edges, nodeId), names, nodeId);
  });
}

test("a loop node reads the names itself (its Collect), a node outside reads none", () => {
  const { nodes, edges } = graphOf(FIXTURE.cases[0]);
  assert.deepEqual(loopNamesAt(nodes, edges, "loop"), ["item", "index", "count"]);
  assert.deepEqual(loopNamesAt(nodes, edges, "out"), []);
});

test("the suggestions offer loop.item, loop.index and loop.count in a branch and no loop group elsewhere", () => {
  const nodes = [{ id: "a", kind: "http", name: "Get" }];
  const inside = candidatesFor(nodes, { loopNames: ["item", "index", "count"] }).filter((c) => c.head === "loop.");
  assert.deepEqual(inside.map((c) => c.insert), ["loop.item", "loop.index", "loop.count"]);
  assert.ok(inside.every((c) => c.complete && c.detail.length > 0));
  assert.equal(candidatesFor(nodes, {}).some((c) => c.head === "loop."), false);
  const groups = suggestionsFor(candidatesFor(nodes, { loopNames: ["item", "index", "count"] }), "");
  assert.ok(groups.some((g) => g.insert === "loop." && g.icon === "refresh" && !g.complete), "the group is offered first, with the loop icon");
  assert.deepEqual(suggestionsFor(candidatesFor(nodes, { loopNames: ["item", "index", "count"] }), "loop.i").map((c) => c.insert), ["loop.item", "loop.index"]);
});

// A Repeat (card #239): Trigger -> Repeat (round) -> Agent -> If -> (no) -> Fix -> Repeat (next); If (yes) and Repeat (limit) -> Output.
const repeatGraph = graphOf({
  nodes: ["t:trigger", "rep:repeat", "ana:agent", "if:if", "fix:agent", "out:output"],
  edges: [["t", "pass", "rep", "in"], ["rep", "round", "ana", "in"], ["ana", "pass", "if", "in"], ["if", "no", "fix", "in"], ["fix", "pass", "rep", "next"], ["if", "yes", "out", "in"], ["rep", "limit", "out", "in"]],
});

test("a Repeat's branch reads round and max_rounds, the Repeat itself too, a node outside none (the way back and Limit reached do not enlarge the branch wrongly)", () => {
  const { nodes, edges } = repeatGraph;
  for (const id of ["ana", "if", "fix", "rep"]) assert.deepEqual(loopNamesAt(nodes, edges, id), ["round", "max_rounds"], id);
  assert.deepEqual(loopNamesAt(nodes, edges, "t"), []);
  assert.deepEqual([...bodyOf(edges, "rep", LOOPS.repeat.port)].sort(), ["ana", "fix", "if", "out"], "the output node is in the branch through If yes; the server judges what that means");
});

test("the suggestions offer loop.round and loop.max_rounds with their own words, and not loop.item", () => {
  const { nodes, edges } = repeatGraph;
  const names = loopNamesAt(nodes, edges, "fix");
  const found = candidatesFor(nodes, { loopNames: names }).filter((c) => c.head === "loop.");
  assert.deepEqual(found.map((c) => c.insert), ["loop.round", "loop.max_rounds"]);
  assert.deepEqual(found.map((c) => c.detail), ["the round, counting from 1", "the most rounds that run"]);
  assert.notEqual(found[0].detail, found[1].detail);
});
