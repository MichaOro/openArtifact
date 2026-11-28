import assert from "node:assert/strict";
import { test } from "node:test";

const m = await import("../../openartifact/static/js/tasks/question-model.js");

test("a question is open until it is answered, and only an open one on a card that is not archived can be replied to", () => {
  const open = { kind: "question", answered: false };
  const done = { kind: "question", answered: true };
  assert.equal(m.isOpen(open), true);
  assert.equal(m.isOpen(done), false);
  assert.equal(m.isOpen({ kind: "comment" }), false);
  assert.equal(m.isOpen({}), false, "a comment without a kind is a normal comment");
  assert.equal(m.canReply(open), true);
  assert.equal(m.canReply(open, { readOnly: true }), false, "an archived card is read-only");
  assert.equal(m.canReply(done), false);
  assert.equal(m.canReply({ kind: "answer" }), false);
});

test("the tag of a comment names a question, an answered question and an answer", () => {
  assert.equal(m.tagOf({ kind: "question", answered: false }), "question");
  assert.equal(m.tagOf({ kind: "question", answered: true }), "answered");
  assert.equal(m.tagOf({ kind: "answer" }), "answer");
  assert.equal(m.tagOf({ kind: "comment" }), null);
});

test("the answer window sends only when the answer and all three pickers are filled in", () => {
  assert.deepEqual(m.answerPlan({}), { missing: ["text", "pipeline", "stage", "action"], canSend: false }, "it starts empty: nothing is preselected");
  assert.equal(m.answerPlan({ text: "  \n ", pipeline: "p", stage: "s", action: "a" }).canSend, false, "white space is no answer");
  assert.deepEqual(m.answerPlan({ text: "yes", pipeline: "p" }).missing, ["stage", "action"]);
  assert.equal(m.answerPlan({ text: "yes", pipeline: "p", stage: "s", action: "a" }).canSend, true);
});

test("the pickers offer what the chosen level has, and a new choice clears the levels below", () => {
  const chain = [
    { id: "s1", name: "Review", actions: [{ id: "a1", name: "Create" }] },
    { id: "s2", name: "Apply", actions: [{ id: "a2", name: "Apply" }, { id: "a3", name: "Check" }] },
  ];
  const pipelines = [{ id: "p1", name: "Review pipeline" }];
  assert.deepEqual(m.choices({ pipelines }), { pipeline: [{ value: "p1", label: "Review pipeline" }], stage: [], action: [] });
  assert.equal(m.choices({ pipelines, chain, pipeline: "p1" }).stage.length, 2);
  assert.deepEqual(m.choices({ pipelines, chain, pipeline: "p1" }).action, [], "no stage chosen: no actions");
  assert.deepEqual(m.choices({ pipelines, chain, pipeline: "p1", stage: "s2" }).action.map((a) => a.value), ["a2", "a3"]);
  assert.deepEqual(m.afterChange({ pipeline: "p2", stage: "s1", action: "a1" }, "pipeline"), { pipeline: "p2", stage: "", action: "" });
  assert.deepEqual(m.afterChange({ pipeline: "p1", stage: "s2", action: "a2" }, "stage"), { pipeline: "p1", stage: "s2", action: "" });
  assert.deepEqual(m.afterChange({ pipeline: "p1", stage: "s2", action: "a2" }, "action"), { pipeline: "p1", stage: "s2", action: "a2" });
});

test("a card waits for the user while it has an open question", () => {
  assert.equal(m.waitingCount({ open_questions: 0 }), null);
  assert.equal(m.waitingCount({}), null);
  assert.equal(m.waitingCount({ open_questions: 2 }), 2);
});

test("an answer that arrives marks its question as answered, any other comment changes nothing", () => {
  const comments = [{ id: "q1", kind: "question", answered: false }, { id: "q2", kind: "question", answered: false }, { id: "n", kind: "comment" }];
  const after = m.withAnswered(comments, { id: "a1", kind: "answer", answers_id: "q1" });
  assert.deepEqual(after.map((c) => [c.id, c.answered ?? null, c.answer_id ?? null]), [["q1", true, "a1"], ["q2", false, null], ["n", null, null]]);
  assert.equal(m.withAnswered(comments, { id: "x", kind: "comment" }), comments, "a normal comment leaves the list as it is");
  assert.equal(m.withAnswered(comments, { id: "a2", kind: "answer", answers_id: "gone" }).length, 3, "an answer to a question that is not shown changes nothing");
});
