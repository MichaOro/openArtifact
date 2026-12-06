/* The draft of a card that is being created (static/js/tasks/create-draft-model.js): what the rail's entries collect before the card exists and what the
 * one create request carries. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { createPayload, draftCard, emptyDraft, NEW_CARD, parentChoicesFor, parentTitleOf, withFields, withParent, withPinned, withTarget } from "../../openartifact/static/js/tasks/create-draft-model.js";

const cards = [
  { id: "a", number: 1, title: "Alpha" },
  { id: "b", number: 2, title: "Beta" },
];

test("a new draft holds nothing, and a request made from it adds nothing to the title, body and lane", () => {
  assert.deepEqual(createPayload(emptyDraft()), {});
});

test("the parent, the target, the fields and the pin go into the one request as the API names them", () => {
  let draft = withParent(emptyDraft(), "b");
  draft = withTarget(draft, { pipeline: "p1", stage: "s1", action: "a1" });
  draft = withFields(draft, { repository: "https://github.com/a/b", count: 3 });
  draft = withPinned(draft, true);
  assert.deepEqual(createPayload(draft), {
    parent_id: "b",
    pipeline_id: "p1",
    stage_id: "s1",
    action_id: "a1",
    fields: { repository: "https://github.com/a/b", count: 3 },
    pinned: true,
  });
});

test("a value that was cleared or never chosen is not sent: no parent, no pipeline, an empty field, an unpinned card", () => {
  let draft = withParent(emptyDraft(), "b");
  draft = withParent(draft, null);
  draft = withFields(draft, { note: "x" });
  draft = withFields(draft, { note: null });
  draft = withPinned(withPinned(draft, true), false);
  assert.deepEqual(createPayload(draft), {});
});

test("a pipeline without a stage or an action sends the pipeline alone: the server takes the first ones", () => {
  const draft = withTarget(emptyDraft(), { pipeline: "p1", stage: null, action: null });
  assert.deepEqual(createPayload(draft), { pipeline_id: "p1" });
});

test("a stage or an action without a pipeline is not sent", () => {
  const draft = withTarget(emptyDraft(), { pipeline: null, stage: "s1", action: "a1" });
  assert.deepEqual(createPayload(draft), {});
});

test("a change makes a new draft and leaves the old one as it was", () => {
  const first = emptyDraft();
  const second = withFields(first, { a: "1" });
  assert.deepEqual(first.fields, {});
  assert.deepEqual(second.fields, { a: "1" });
  assert.notEqual(emptyDraft().fields, emptyDraft().fields, "two drafts never share their fields");
});

test("the rails read the draft as a card with a name of its own, the fields and the pin", () => {
  const draft = withPinned(withFields(emptyDraft(), { a: "1" }), true);
  assert.deepEqual(draftCard(draft), { id: NEW_CARD, fields: { a: "1" }, pinned: true });
});

test("the parent list is the one of a saved card without a self and without descendants: No parent first, every card, the chosen one marked", () => {
  const choices = parentChoicesFor({ cards, draft: withParent(emptyDraft(), "b"), noParentLabel: "No parent" });
  assert.deepEqual(choices.map((c) => [c.label, c.selected]), [["No parent", false], ["Alpha", false], ["Beta", true]]);
  assert.equal(parentChoicesFor({ cards, draft: emptyDraft(), noParentLabel: "No parent" })[0].selected, true);
});

test("the title of the chosen parent is read from the cards, and none is none", () => {
  assert.equal(parentTitleOf(cards, withParent(emptyDraft(), "a")), "Alpha");
  assert.equal(parentTitleOf(cards, emptyDraft()), null);
  assert.equal(parentTitleOf(cards, withParent(emptyDraft(), "gone")), null, "a parent that left the board is no longer one");
});
