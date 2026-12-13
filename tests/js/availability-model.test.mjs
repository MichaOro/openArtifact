/* Whether a value of a node is there for the node that reads it (editor/availability-model.js): the rule, case by case, over plain nodes and edges. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { AVAILABLE, CONDITIONAL, LATER, UNKNOWN, availabilityAt } from "../../openartifact/static/js/editor/availability-model.js";

const JS = "../../openartifact/static/js/editor/";
const { buildTree, withAvailability, rootOfNode } = await import(`${JS}mapping-model.js`);
const { candidatesFor } = await import(`${JS}reference-completion.js`);

/** `"t:trigger a:http"` gives the nodes; `["t.out>a.in", ...]` gives the edges (source.port>target.port). */
function graph(nodeText, edgeTexts) {
  const nodes = nodeText.split(" ").map((text) => {
    const [id, kind] = text.split(":");
    return { id, kind, name: id };
  });
  const edges = edgeTexts.map((text, i) => {
    const [from, to] = text.split(">");
    const [source_id, source_port] = from.split(".");
    const [target_id, target_port] = to.split(".");
    return { id: `e${i}`, source_id, source_port, target_id, target_port };
  });
  return { nodes, edges };
}
const stateOf = (found, id) => found?.get(id);

test("on a straight line every node before the reader is available", () => {
  const { nodes, edges } = graph("t:trigger a:http b:http c:http", ["t.out>a.in", "a.pass>b.in", "b.pass>c.in"]);
  const found = availabilityAt(nodes, edges, "c");
  assert.equal(stateOf(found, "a"), AVAILABLE);
  assert.equal(stateOf(found, "b"), AVAILABLE);
  assert.equal(stateOf(found, "t"), AVAILABLE);
  assert.equal(found.has("c"), false, "a node does not read itself");
});

test("a node after the reader is later", () => {
  const { nodes, edges } = graph("t:trigger a:http b:http c:http", ["t.out>a.in", "a.pass>b.in", "b.pass>c.in"]);
  const found = availabilityAt(nodes, edges, "a");
  assert.equal(stateOf(found, "b"), LATER);
  assert.equal(stateOf(found, "c"), LATER);
  assert.equal(stateOf(found, "t"), AVAILABLE);
});

test("behind one branch of an If a value is conditional where the branches meet, and the If itself is available", () => {
  const { nodes, edges } = graph("t:trigger f:if a:http b:http j:http", ["t.out>f.in", "f.pass>a.in", "f.not_pass>b.in", "a.pass>j.in", "b.pass>j.in"]);
  const found = availabilityAt(nodes, edges, "j");
  assert.equal(stateOf(found, "f"), AVAILABLE);
  assert.equal(stateOf(found, "a"), CONDITIONAL);
  assert.equal(stateOf(found, "b"), CONDITIONAL);
});

test("a node in the other branch of an If is later: it would not be there", () => {
  const { nodes, edges } = graph("t:trigger f:if a:http b:http", ["t.out>f.in", "f.pass>a.in", "f.not_pass>b.in"]);
  const found = availabilityAt(nodes, edges, "a");
  assert.equal(stateOf(found, "f"), AVAILABLE);
  assert.equal(stateOf(found, "b"), LATER);
});

test("a node that lies before a branch is available after the branches meet (it is on every path)", () => {
  const { nodes, edges } = graph("t:trigger a:http f:if x:http y:http j:http", ["t.out>a.in", "a.pass>f.in", "f.pass>x.in", "f.not_pass>y.in", "x.pass>j.in", "y.pass>j.in"]);
  const found = availabilityAt(nodes, edges, "j");
  assert.equal(stateOf(found, "a"), AVAILABLE);
  assert.equal(stateOf(found, "f"), AVAILABLE);
});

test("a branch that has only one way on does not make the node before it conditional", () => {
  const { nodes, edges } = graph("t:trigger a:http b:http", ["t.out>a.in", "a.pass>b.in"]);
  assert.equal(stateOf(availabilityAt(nodes, edges, "b"), "a"), AVAILABLE, "the error output of a is not connected: b is reached through a only");
});

test("behind an error line: the handler sees the node that failed, the node after the join sees the handler as conditional", () => {
  const { nodes, edges } = graph("t:trigger a:http b:http h:http j:http", ["t.out>a.in", "a.pass>b.in", "a.error>h.in", "b.pass>j.in", "h.pass>j.in"]);
  const atHandler = availabilityAt(nodes, edges, "h");
  assert.equal(stateOf(atHandler, "a"), AVAILABLE);
  assert.equal(stateOf(atHandler, "b"), LATER);
  const atJoin = availabilityAt(nodes, edges, "j");
  assert.equal(stateOf(atJoin, "a"), AVAILABLE);
  assert.equal(stateOf(atJoin, "b"), CONDITIONAL);
  assert.equal(stateOf(atJoin, "h"), CONDITIONAL);
});

const LOOP = "t:trigger l:for_each x:http y:http z:http";
const LOOP_EDGES = ["t.out>l.in", "l.each>x.in", "x.pass>y.in", "y.pass>l.next", "l.done>z.in"];

test("in the branch of a loop an earlier node of the branch is available and a later one is not there yet", () => {
  const { nodes, edges } = graph(LOOP, LOOP_EDGES);
  const atY = availabilityAt(nodes, edges, "y");
  assert.equal(stateOf(atY, "x"), AVAILABLE);
  assert.equal(stateOf(atY, "l"), AVAILABLE);
  const atX = availabilityAt(nodes, edges, "x");
  assert.equal(stateOf(atX, "y"), LATER, "the line back to Next is not a way in front of x");
  assert.equal(stateOf(atX, "l"), AVAILABLE);
});

test("after a loop the nodes of its branch are conditional (it may have run for no item)", () => {
  const { nodes, edges } = graph(LOOP, LOOP_EDGES);
  const atZ = availabilityAt(nodes, edges, "z");
  assert.equal(stateOf(atZ, "l"), AVAILABLE);
  assert.equal(stateOf(atZ, "x"), CONDITIONAL);
  assert.equal(stateOf(atZ, "y"), CONDITIONAL);
});

test("a loop inside a loop: the inner branch is conditional after the inner loop, still inside the outer branch", () => {
  const { nodes, edges } = graph("t:trigger o:for_each i:repeat p:http q:http r:http", ["t.out>o.in", "o.each>i.in", "i.round>p.in", "p.pass>i.next", "i.limit>q.in", "q.pass>r.in", "r.pass>o.next"]);
  const atQ = availabilityAt(nodes, edges, "q");
  assert.equal(stateOf(atQ, "p"), CONDITIONAL);
  assert.equal(stateOf(atQ, "i"), AVAILABLE);
  assert.equal(stateOf(atQ, "o"), AVAILABLE);
});

test("a line that leads back in a cycle (not Next) makes the node after the reader conditional, not later", () => {
  const { nodes, edges } = graph("t:trigger a:http b:http", ["t.out>a.in", "a.pass>b.in", "b.error>a.in"]);
  const found = availabilityAt(nodes, edges, "a");
  assert.equal(stateOf(found, "b"), CONDITIONAL, "b is in front of a on the way round, but not on every way");
});

test("a node with no connection to the flow is unknown, and so is every node when the reader is not on the flow", () => {
  const lonely = graph("t:trigger a:http b:http c:http", ["t.out>a.in", "a.pass>b.in"]);
  assert.equal(stateOf(availabilityAt(lonely.nodes, lonely.edges, "b"), "c"), UNKNOWN);
  const found = availabilityAt(lonely.nodes, lonely.edges, "c");
  assert.deepEqual([...found.values()].sort(), [UNKNOWN, UNKNOWN, UNKNOWN]);
});

test("a node that feeds the reader but is not reached from the trigger is unknown", () => {
  const { nodes, edges } = graph("t:trigger a:http s:http", ["t.out>a.in", "s.pass>a.in"]);
  assert.equal(stateOf(availabilityAt(nodes, edges, "a"), "s"), UNKNOWN);
});

test("without a trigger the graph does not decide anything", () => {
  const { nodes, edges } = graph("a:http b:http", ["a.pass>b.in"]);
  const found = availabilityAt(nodes, edges, "b");
  assert.equal(stateOf(found, "a"), UNKNOWN);
});

test("no judgement at all for a reader that is not in the graph, or for a graph with stages", () => {
  const { nodes, edges } = graph("t:trigger a:http", ["t.out>a.in"]);
  assert.equal(availabilityAt(nodes, edges, "nobody"), null);
  assert.equal(availabilityAt(nodes, edges, null), null);
  const staged = graph("t:trigger s:stage a:action", ["t.out>s.in"]);
  assert.equal(availabilityAt(staged.nodes, staged.edges, "a"), null, "a pipeline has its own way of going from stage to stage: it is not judged here");
});

test("a Map and a Set of nodes and edges are read as lists", () => {
  const { nodes, edges } = graph("t:trigger a:http b:http", ["t.out>a.in", "a.pass>b.in"]);
  const found = availabilityAt(new Map(nodes.map((n) => [n.id, n])).values(), new Set(edges), "b");
  assert.equal(stateOf(found, "a"), AVAILABLE);
});

// ── the tree gets the state ────────────────────────────────────────────

const kinds = (kind) => (kind === "http" ? { kind, label: "HTTP", produces_result: true, result_data: ["status"], values: [] } : { kind, label: kind });

test("the tree: a node's row and the values below it carry the state, the general sources and the reader's own row do not", () => {
  const { nodes, edges } = graph("t:trigger a:http b:http c:http", ["t.out>a.in", "a.pass>b.in", "b.pass>c.in"]);
  const roots = buildTree(candidatesFor(nodes, { kinds }));
  const marked = withAvailability(roots, availabilityAt(nodes, edges, "b"));
  const a = rootOfNode(marked, "a");
  const c = rootOfNode(marked, "c");
  assert.equal(a.availability, AVAILABLE);
  assert.equal(c.availability, LATER);
  const walk = (entry) => [entry, ...entry.children.flatMap(walk)];
  assert.ok(walk(a).every((e) => e.availability === AVAILABLE), "every value below the node says the same");
  assert.equal(rootOfNode(marked, "b").availability, undefined, "the reader does not read itself");
  assert.ok(marked.filter((r) => r.kind === "general").every((r) => r.availability === undefined));
});

test("the tree: no states (nothing selected, or a graph that is not judged) leaves the tree as it is", () => {
  const { nodes } = graph("t:trigger a:http", ["t.out>a.in"]);
  const roots = buildTree(candidatesFor(nodes, { kinds }));
  assert.equal(withAvailability(roots, null), roots);
});

test("the state does not change what a click puts in a field: the reference of a value is the same with and without it", () => {
  const { nodes, edges } = graph("t:trigger a:http b:http", ["t.out>a.in", "a.pass>b.in"]);
  const roots = buildTree(candidatesFor(nodes, { kinds }));
  const marked = withAvailability(roots, availabilityAt(nodes, edges, "b"));
  const refs = (list) => list.flatMap(function walk(e) { return [e.reference, ...e.children.flatMap(walk)]; }).filter(Boolean);
  assert.deepEqual(refs(marked), refs(roots));
});
