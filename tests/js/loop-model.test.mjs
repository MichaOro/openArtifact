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
