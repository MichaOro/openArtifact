import assert from "node:assert/strict";
import { test } from "node:test";

const m = await import("../../openartifact/static/js/components/start-target-model.js");

const pipelines = [
  { id: "p1", name: "Review pipeline" },
  { id: "p2", name: "Apply pipeline" },
];
const chain = [
  { id: "s1", name: "Prepare", first_action_id: "a1", actions: [{ id: "a1", name: "Collect" }] },
  { id: "s2", name: "Work", first_action_id: "a2", actions: [{ id: "a2", name: "Edit" }, { id: "a3", name: "Check" }] },
];

test("a window that wants the person to choose starts with nothing chosen", () => {
  assert.deepEqual(m.emptyTarget(), { pipeline: "", stage: "", action: "" });
  assert.equal(m.isComplete(m.emptyTarget()), false);
  assert.deepEqual(m.missing(m.emptyTarget()), ["pipeline", "stage", "action"], "in the order of the rail");
  assert.deepEqual(m.missing({ pipeline: "p1", stage: "s1", action: "" }), ["action"]);
  assert.equal(m.isComplete({ pipeline: "p1", stage: "s1", action: "a1" }), true);
});

test("the lists offer what the chosen level has, and a level whose parent is not chosen offers nothing", () => {
  assert.deepEqual(m.choices({ pipelines }).stage, []);
  assert.deepEqual(m.choices({ pipelines, chain, pipeline: "p1" }).action, [], "no stage chosen: no actions");
  assert.deepEqual(m.choices({ pipelines, chain, pipeline: "p1" }).stage.map((s) => s.value), ["s1", "s2"]);
  assert.deepEqual(m.choices({ pipelines, chain, pipeline: "p1", stage: "s2" }).action, [
    { value: "a2", label: "Edit" },
    { value: "a3", label: "Check" },
  ]);
  assert.equal(m.choices({ pipelines }).pipeline.length, 2);
});

test("a new pipeline clears the stage and the action, a new stage clears the action", () => {
  assert.deepEqual(m.afterChange({ pipeline: "p2", stage: "s1", action: "a1" }, "pipeline"), { pipeline: "p2", stage: "", action: "" });
  assert.deepEqual(m.afterChange({ pipeline: "p1", stage: "s2", action: "a2" }, "stage"), { pipeline: "p1", stage: "s2", action: "" });
  assert.deepEqual(m.afterChange({ pipeline: "p1", stage: "s2", action: "a2" }, "action"), { pipeline: "p1", stage: "s2", action: "a2" });
});

test("without autofill nothing is ever filled in, a chosen level that no longer exists is cleared", () => {
  const opts = { pipelines, chain };
  assert.deepEqual(m.settle({ pipeline: "p1", stage: "", action: "" }, opts), { pipeline: "p1", stage: "", action: "" }, "a pipeline alone stays alone");
  assert.deepEqual(m.settle({ pipeline: "p1", stage: "s2", action: "" }, opts), { pipeline: "p1", stage: "s2", action: "" });
  assert.deepEqual(m.settle({ pipeline: "p1", stage: "s2", action: "a2" }, opts), { pipeline: "p1", stage: "s2", action: "a2" });
  assert.deepEqual(m.settle({ pipeline: "p1", stage: "gone", action: "a2" }, opts), { pipeline: "p1", stage: "", action: "" });
  assert.deepEqual(m.settle({ pipeline: "p1", stage: "s1", action: "a2" }, opts), { pipeline: "p1", stage: "s1", action: "" }, "an action of another stage is cleared");
  assert.deepEqual(m.settle({ pipeline: "gone", stage: "s1", action: "a1" }, opts), { pipeline: "", stage: "", action: "" });
  assert.deepEqual(m.settle({ pipeline: "", stage: "s1", action: "a1" }, opts), { pipeline: "", stage: "", action: "" }, "no pipeline, no stage");
});

test("with autofill a card starts where it stands or at the first stage and action of its pipeline", () => {
  const opts = { pipelines, chain, autofill: true, empty: null };
  assert.deepEqual(m.settle({ pipeline: "p1", stage: null, action: null }, opts), { pipeline: "p1", stage: "s1", action: "a1" });
  assert.deepEqual(m.settle({ pipeline: "p1", stage: "s2", action: null }, opts), { pipeline: "p1", stage: "s2", action: "a2" }, "the first action of the chosen stage");
  assert.deepEqual(m.settle({ pipeline: "p1", stage: "s2", action: "a3" }, opts), { pipeline: "p1", stage: "s2", action: "a3" });
  assert.deepEqual(m.settle({ pipeline: "p1", stage: "gone", action: "a3" }, opts), { pipeline: "p1", stage: "s1", action: "a1" }, "a stage that is gone: the first");
  assert.deepEqual(m.settle({ pipeline: "gone", stage: "s1", action: "a1" }, opts), { pipeline: null, stage: null, action: null }, "the empty value is the caller's");
  assert.deepEqual(m.settle({ pipeline: "p1", stage: null, action: null }, { pipelines, chain: [], autofill: true, empty: null }), { pipeline: "p1", stage: null, action: null }, "a pipeline without stages");
});

test("the entries show the names of what is chosen and a dash where nothing is", () => {
  assert.deepEqual(m.names({ pipeline: "p1", stage: "s2", action: "a3" }, { pipelines, chain }), { pipeline: "Review pipeline", stage: "Work", action: "Check" });
  assert.deepEqual(m.names({ pipeline: "p1", stage: "", action: "" }, { pipelines, chain }), { pipeline: "Review pipeline", stage: "–", action: "–" });
  assert.deepEqual(m.names(m.emptyTarget(), { pipelines, chain }), { pipeline: "–", stage: "–", action: "–" });
  assert.equal(m.names({}, { pipelines, chain, dash: "-" }).pipeline, "-");
});
