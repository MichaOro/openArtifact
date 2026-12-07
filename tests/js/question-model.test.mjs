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

test("a yes/no question is told by the server's approval flag and keeps its reply button until it is answered", () => {
  assert.equal(m.isApproval({ kind: "question", approval: true }), true);
  assert.equal(m.isApproval({ kind: "question", approval: false }), false);
  assert.equal(m.isApproval({ kind: "question" }), false, "a free-text question has no flag");
  assert.equal(m.isApproval({ kind: "comment", approval: true }), false, "only a question can be a yes/no question");
  assert.equal(m.canReply({ kind: "question", approval: true, answered: false }), true);
  assert.equal(m.canReply({ kind: "question", approval: true, answered: true }), false);
});

test("the answer to a yes/no question carries the tag of the decision, any other answer the plain one", () => {
  assert.equal(m.tagOf({ kind: "answer", decision: "approved" }), "approved");
  assert.equal(m.tagOf({ kind: "answer", decision: "rejected" }), "rejected");
  assert.equal(m.tagOf({ kind: "answer", decision: null }), "answer");
  assert.equal(m.tagOf({ kind: "answer", decision: "maybe" }), "answer", "an unknown word is no decision");
});

test("the approval window sends the decision of the button and the note only when there is one", () => {
  assert.deepEqual(m.approvalRequest("primary", ""), { decision: "approve" }, "Approve without a note");
  assert.deepEqual(m.approvalRequest("secondary", "  \n"), { decision: "reject" }, "white space is no note");
  assert.deepEqual(m.approvalRequest("secondary", "not now"), { decision: "reject", text: "not now" });
  assert.deepEqual(m.approvalRequest("primary", "ship it"), { decision: "approve", text: "ship it" });
  assert.equal("pipeline" in m.approvalRequest("primary", "x"), false, "no pipeline, stage or action: the run goes on in the pipeline that asked");
});

test("a free-text question that carries on is told by the server's continues flag and is answered with a text alone", () => {
  assert.equal(m.isReply({ kind: "question", continues: true }), true);
  assert.equal(m.isReply({ kind: "question", continues: false }), false);
  assert.equal(m.isReply({ kind: "question" }), false, "a question written before has no flag: it keeps the old window");
  assert.equal(m.isReply({ kind: "comment", continues: true }), false, "only a question can carry on");
  assert.equal(m.isApproval({ kind: "question", continues: true }), false, "it is not a yes/no question");
  assert.equal(m.canReply({ kind: "question", continues: true, answered: false }), true);
  assert.equal(m.canReply({ kind: "question", continues: true, answered: true }), false);
});

test("the reply window needs an answer and nothing else", () => {
  assert.deepEqual(m.replyPlan({ text: "" }), { missing: ["text"], canSend: false });
  assert.deepEqual(m.replyPlan({ text: " \n " }), { missing: ["text"], canSend: false }, "white space is no answer");
  assert.deepEqual(m.replyPlan({ text: "the second way" }), { missing: [], canSend: true });
  assert.deepEqual(m.replyPlan(), { missing: ["text"], canSend: false });
});
