import assert from "node:assert/strict";
import { test } from "node:test";

const { INLINE_LIMIT, clean, lastFailure, runFailure, said, shown, stepReason, visitFailures } = await import("../../openartifact/static/js/execution/failure-model.js");
const { FlowModel } = await import("../../openartifact/static/js/execution/visit-model.js");

const entry = (id, state, extra = {}) => ({ position: 0, id, state, step: null, children: [], ...extra });
const none = { inside: () => "", note: "", last: -1 };

test("a text of up to 100 characters is shown whole, a longer one needs the link", () => {
  assert.equal(INLINE_LIMIT, 100);
  assert.deepEqual(shown("Connection refused"), { full: "Connection refused", long: false });
  assert.equal(shown("x".repeat(100)).long, false, "100 characters are still direct");
  assert.equal(shown("x".repeat(101)).long, true);
  const very = "y".repeat(5000);
  assert.deepEqual(shown(very), { full: very, long: true }, "the whole text is kept for the overlay, never cut");
  assert.deepEqual(shown("  padded \n"), { full: "padded", long: false }, "the spaces around it do not count");
});

test("no error: nothing is shown and nothing is made up", () => {
  assert.deepEqual(shown(null), { full: "", long: false });
  assert.deepEqual(shown(undefined), { full: "", long: false });
  assert.equal(clean(42), "");
  assert.equal(stepReason(null), "");
  assert.equal(stepReason({ outcome: "fail", reason: "   " }), "");
});

test("a failed step says why by its reason, else by the last round of an agent that has an error", () => {
  assert.equal(stepReason({ reason: " Connection refused " }), "Connection refused");
  const rounds = { detail: { turns: [{ error: "first" }, { error: null }, { error: "the model refused" }, { error: "" }] } };
  assert.equal(stepReason(rounds), "the model refused");
  assert.equal(stepReason({ reason: "the step's own", ...rounds }), "the step's own", "the reason of the step wins");
  assert.equal(stepReason({ detail: { turns: "x" } }), "", "a detail without rounds says nothing");
});

test("only a node that failed or was stopped carries a text; a node that passed carries none", () => {
  const ok = entry("ok", "pass", { step: { outcome: "pass", reason: "Note: all fine" } });
  const bad = entry("bad", "fail", { step: { outcome: "fail", reason: "exit code 2" } });
  const failures = visitFailures([ok, bad], { ...none, note: "the note", last: 1 });
  assert.deepEqual([...failures], [["bad", { text: "exit code 2", state: "fail" }]]);
  assert.equal(failures.has("ok"), false, "a pass shows nothing, even with a note of its own");
});

test("a stopped run gives the node it was stopped in the note of the run", () => {
  const stop = entry("stop", "stopped", { position: 2 });
  assert.deepEqual([...visitFailures([entry("a", "pass"), stop], { ...none, note: "Stopped by the user", last: 2 })], [["stop", { text: "Stopped by the user", state: "stopped" }]]);
  assert.equal(visitFailures([stop], { ...none, note: "", last: 2 }).size, 0, "no note, no text");
});

test("an Output that only passes a failure on does not repeat the note of the node that says why", () => {
  const broken = entry("broken", "fail", { step: { reason: "Field 'n' is no number" } });
  const output = entry("out", "fail", { position: 1 });
  const failures = visitFailures([broken, output], { ...none, note: "\"Prepare\" failed: Field 'n' is no number", last: 1 });
  assert.deepEqual([...failures.keys()], ["broken"]);
});

test("several nodes that failed each have their own text, and the last one is where the visit ended", () => {
  const a = entry("a", "fail", { step: { reason: "first failure" } });
  const b = entry("b", "fail", { step: { reason: "second failure" }, position: 1 });
  const failures = visitFailures([a, b], { ...none, last: 1 });
  assert.equal(failures.get("a").text, "first failure");
  assert.equal(failures.get("b").text, "second failure");
  assert.equal(lastFailure(failures), "second failure");
  assert.equal(lastFailure(new Map()), "");
});

test("a node that runs an action shows what failed inside it, the note is only for where the run ended and nothing else says why", () => {
  const placed = entry("placed", "fail", { children: [{}], position: 3 });
  assert.equal(visitFailures([placed], { inside: () => "inner reason", note: "the note", last: 3 }).get("placed").text, "inner reason");
  assert.equal(visitFailures([placed], { inside: () => "", note: "the note", last: 3 }).get("placed").text, "the note");
  assert.equal(visitFailures([placed], { inside: () => "", note: "the note", last: 9 }).has("placed"), false, "a node the run did not end in has no reason");
});

test("the top of the page: the note of a failed or stopped run, else where it ended, and nothing for a run that is fine", () => {
  assert.deepEqual(runFailure({ status: "failed", note: ' "Greet" failed: bad input ' }, "inner"), { state: "failed", text: '"Greet" failed: bad input' });
  assert.deepEqual(runFailure({ status: "failed", note: null }, "inner"), { state: "failed", text: "inner" });
  assert.deepEqual(runFailure({ status: "stopped", note: "Stopped" }, ""), { state: "stopped", text: "Stopped" });
  assert.equal(runFailure({ status: "done", note: "ignored" }, "x"), null);
  assert.equal(runFailure({ status: "running", note: null }, "x"), null);
});

const graph = { id: "d", kind: "action", name: "Compile", nodes: [{ id: "n1", kind: "code", name: "build" }, { id: "out", kind: "output", name: "Output" }] };
const root = { id: "p", kind: "pipeline", name: "Release", nodes: [{ id: "trig", kind: "trigger", name: "T" }, { id: "a1", kind: "action", name: "Action", definition_name: "Compile", stage_id: null }] };
const visit = (fields) => ({ index: 0, parent: null, graph_id: "p", entered_via: null, outcome: "fail", nodes: [], edges: [], skipped_nodes: [], first_seq: null, last_seq: null, ...fields });

test("the flow of a failed run gives the failing node of the action its reason and the action node what failed in it", () => {
  const flow = {
    execution: { id: "e", status: "failed", note: '"Compile" failed: output \'x\': too long' },
    graphs: { p: root, d: graph },
    visits: [
      visit({ index: 0, nodes: ["trig", "a1"] }),
      visit({ index: 1, parent: 0, graph_id: "d", entered_via: { node_id: "a1" }, nodes: ["n1", "out"], first_seq: 1, last_seq: 2 }),
    ],
    steps: [
      { seq: 1, node_id: "n1", outcome: "pass", reason: null },
      { seq: 2, node_id: "out", outcome: "fail", reason: "output 'x': 'x' is longer than 100000 characters" },
    ],
  };
  const model = new FlowModel(flow);
  const inner = model.describe(model.visit(1)).errors;
  assert.deepEqual([...inner.keys()], ["out"], "the node that passed shows nothing");
  assert.equal(inner.get("out").text, "output 'x': 'x' is longer than 100000 characters");
  const outer = model.describe(model.visit(0)).errors;
  assert.equal(outer.get("a1").text, inner.get("out").text, "the action node says what failed inside it");
  assert.equal(model.runFailure().text, flow.execution.note, "the top says the note of the run");
});

test("a step that carries no reason uses the note of the run for the node it ended in, a run that is fine has no errors", () => {
  const bare = { execution: { id: "e", status: "failed", note: "input 'who' is required" }, graphs: { p: root, d: graph }, visits: [visit({ index: 0, nodes: ["trig", "a1"] })], steps: [] };
  const model = new FlowModel(bare);
  assert.equal(model.describe(model.visit(0)).errors.get("a1").text, "input 'who' is required");
  const fine = new FlowModel({ ...bare, execution: { id: "e", status: "done", note: null }, visits: [visit({ index: 0, outcome: "pass", nodes: ["trig", "a1"] })] });
  assert.equal(fine.describe(fine.visit(0)).errors.size, 0);
  assert.equal(fine.runFailure(), null);
});

test("the name of a failed node says the exit code once: the reason that only repeats it is left out, a reason that explains it replaces the fact", () => {
  const exit = "exit code 1";
  assert.deepEqual(said("Exit code 1", 1, exit), [exit], "the reason is nothing but the exit code");
  assert.deepEqual(said("exit code 1.", 1, exit), [exit], "case and a full stop do not make it a new fact");
  assert.deepEqual(said("Exit code 137 (memory limit of 512 MiB exceeded?)", 137, "exit code 137"), ["Exit code 137 (memory limit of 512 MiB exceeded?)"], "the reason says the code and more");
  assert.deepEqual(said("Exit code 10", 1, exit), ["Exit code 10", exit], "10 is not 1: the numbers decide, not a prefix");
  assert.deepEqual(said("Connection refused", 1, exit), ["Connection refused", exit], "another reason and the code are two facts");
  assert.deepEqual(said("Exit code 1", 1, "Exit-Code 1"), ["Exit-Code 1"], "in another language the fact is the translated one");
  assert.deepEqual(said("Connection refused", null, null), ["Connection refused"]);
  assert.deepEqual(said(null, 2, "exit code 2"), ["exit code 2"]);
  assert.deepEqual(said(null, null, null), []);
});
