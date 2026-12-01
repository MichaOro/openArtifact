import assert from "node:assert/strict";
import { test } from "node:test";

const { FlowModel, loopProgress } = await import("../../openartifact/static/js/execution/visit-model.js");
const { groupByItem, describeGroup } = await import("../../openartifact/static/js/tasks/item-groups.js");

// An action definition "Fetch" with a For Each over two items: Trigger, For Each (each) -> Get -> back to next, then done -> Output (card #238, stage B).
const fetch = {
  id: "d", kind: "action", name: "Fetch",
  nodes: [
    { id: "t", kind: "trigger", name: "Trigger" },
    { id: "loop", kind: "for_each", name: "Each path" },
    { id: "get", kind: "http", name: "Get" },
    { id: "out", kind: "output", name: "Output" },
  ],
};
const each = (index, count, seq) => ({ seq, node_id: "loop", kind: "for_each", port: "each", outcome: "pass", item_index: index, data: { index, count, item_preview: `src/f${index}.py` } });
const step = (seq, node_id, item_index, outcome = "pass") => ({ seq, node_id, kind: "http", port: "pass", outcome, item_index, data: null });
const done = (seq, count) => ({ seq, node_id: "loop", kind: "for_each", port: "done", outcome: "pass", item_index: null, data: { count, collected: count, skipped: 0 } });

function flow(steps, edges, outcome = "pass") {
  const nodes = ["t", ...steps.map((s) => s.node_id), "out"].filter((id, at, all) => id !== "t" || at === 0);
  return {
    execution: { id: "e", status: outcome === "pass" ? "done" : "running" },
    graphs: { d: fetch },
    visits: [{ index: 0, parent: null, graph_id: "d", entered_via: null, outcome, nodes, edges, skipped_nodes: [], first_seq: 1, last_seq: 99 }],
    steps: [{ seq: 0, node_id: "t", kind: "trigger", outcome: "pass", data: null }, ...steps],
  };
}

test("an edge gone along more than once carries its count; an edge of an older flow, none, counts once", () => {
  const model = new FlowModel(flow([each(1, 2, 1), step(2, "get", 1), each(2, 2, 3), step(4, "get", 2), done(5, 2)], [{ id: "e1", count: 1 }, { id: "back", count: 2 }, { id: "old" }]));
  const walk = model.describe(model.root);
  assert.equal(walk.edgeCount.get("back"), 2);
  assert.equal(walk.edgeCount.get("e1"), 1);
  assert.equal(walk.edgeCount.get("old"), 1, "a flow written before the count says once");
  assert.equal(walk.edgeOrder.get("back"), 2, "the order of the edges stays");
});

test("a loop node says how far it got: the item it started while it runs, all of them when it is done", () => {
  const running = new FlowModel(flow([each(1, 8, 1), step(2, "get", 1), each(2, 8, 3), step(3, "get", 2), each(3, 8, 4)], [], "running"));
  assert.deepEqual(running.describe(running.root).states.get("loop").loop, { index: 3, count: 8, done: false });
  const finished = new FlowModel(flow([each(1, 2, 1), step(2, "get", 1), each(2, 2, 3), step(4, "get", 2), done(5, 2)], []));
  assert.deepEqual(finished.describe(finished.root).states.get("loop").loop, { index: 2, count: 2, done: true });
  assert.equal(finished.describe(finished.root).states.get("get").loop, undefined, "only a loop node has progress");
});

test("a step of a loop that says neither the item nor the count shows no progress (it failed before the first item)", () => {
  assert.equal(loopProgress({ port: "fail", data: { reason: "x" } }), null);
  assert.equal(loopProgress({ port: "each", data: { count: 3 } }), null);
  assert.deepEqual(loopProgress({ port: "each", data: { count: 3, index: 1 } }), { index: 1, count: 3, done: false });
  assert.equal(loopProgress(null), null);
});

test("the steps are grouped by the item they ran for; a step outside a loop stands alone and the item that comes round again is a group of its own", () => {
  const steps = [{ seq: 0, node_id: "t", item_index: null }, each(1, 2, 1), step(2, "get", 1), each(2, 2, 3), step(4, "get", 2), done(5, 2), each(1, 2, 6)];
  const groups = groupByItem(steps);
  assert.deepEqual(groups.map((g) => [g.index, g.steps.length]), [[null, 1], [1, 2], [2, 2], [null, 1], [1, 1]]);
  assert.deepEqual(groupByItem([]), []);
});

test("a group says its item, how many there are and a preview from the step that starts it, and whether a step of it failed", () => {
  const [, first, second] = groupByItem([{ seq: 0, node_id: "t" }, each(1, 8, 1), step(2, "get", 1, "fail"), each(2, 8, 3), step(4, "get", 2)]);
  assert.deepEqual(describeGroup(first), { index: 1, count: 8, preview: "src/f1.py", failed: true });
  assert.deepEqual(describeGroup(second), { index: 2, count: 8, preview: "src/f2.py", failed: false });
  assert.deepEqual(describeGroup({ index: 3, steps: [step(9, "get", 3)] }), { index: 3, count: null, preview: null, failed: false }, "without the step that starts it: the number alone");
});

// A Repeat (card #239): the node says the round and the limit that counts; the groups of the history are the rounds.
const roundStep = (seq, round, max = 5, port = "round", extra = {}) => ({ seq, node_id: "loop", kind: "repeat", port, outcome: "pass", round, data: { round, max_rounds: max, metrics: [], ...extra } });
const inRound = (seq, node_id, round, outcome = "pass") => ({ seq, node_id, kind: "agent", port: "pass", outcome, round, item_index: null, data: null });

test("a Repeat says the round it runs and the limit that counts; at the limit it says how many rounds it ran", () => {
  assert.deepEqual(loopProgress(roundStep(1, 3, 5)), { round: 3, maxRounds: 5, done: false });
  assert.deepEqual(loopProgress(roundStep(9, 3, 5, "limit", { stop_reason: "no_progress" })), { round: 3, maxRounds: 5, done: true });
  assert.equal(loopProgress({ port: "fail", data: { reason: "x" } }), null, "a failure before the first round says nothing");
  const running = new FlowModel(flow([roundStep(1, 1), inRound(2, "get", 1), roundStep(3, 2), inRound(4, "get", 2), roundStep(5, 3)], [], "running"));
  assert.deepEqual(running.describe(running.root).states.get("loop").loop, { round: 3, maxRounds: 5, done: false });
});

test("the steps are grouped by round; a step with an item belongs to its item and says its round in its chip; the round that comes round again is a group of its own", () => {
  const steps = [{ seq: 0, node_id: "t" }, roundStep(1, 1), inRound(2, "get", 1), roundStep(3, 2), inRound(4, "get", 2), roundStep(5, 1), { ...each(1, 2, 6), round: 1 }];
  const groups = groupByItem(steps);
  assert.deepEqual(groups.map((g) => [g.kind, g.index, g.steps.length]), [[null, null, 1], ["round", 1, 2], ["round", 2, 2], ["round", 1, 1], ["item", 1, 1]]);
  assert.deepEqual(describeGroup(groups[1]), { index: 1, count: 5, preview: null, failed: false });
  assert.deepEqual(describeGroup(groupByItem([roundStep(1, 2), inRound(2, "get", 2, "fail")])[0]), { index: 2, count: 5, preview: null, failed: true });
  assert.equal(describeGroup(groupByItem([inRound(2, "get", 2)])[0]).count, null, "the step that starts the round is not among the steps");
});
