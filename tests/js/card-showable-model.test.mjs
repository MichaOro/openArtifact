/* Which objects the card dialog may show (tasks/card-showable-model.js): a card has an id, a lane and a title; anything else is no card. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { canShowCard } from "../../openartifact/static/js/tasks/card-showable-model.js";

const CARD = { id: "c1", lane_id: "l1", title: "A card", number: 3 };

test("a card with an id, a lane and a title may be shown", () => {
  assert.equal(canShowCard(CARD), true);
  assert.equal(canShowCard({ ...CARD, body: null, preview: "first words" }), true);
});

test("nothing, or an object that is no card, is not shown", () => {
  for (const object of [null, undefined, {}, [], "card", 7, { task_id: "x", execution_id: "y" }]) {
    assert.equal(canShowCard(object), false, JSON.stringify(object));
  }
});

test("a card without an id, a lane or a title is not shown", () => {
  assert.equal(canShowCard({ ...CARD, id: undefined }), false);
  assert.equal(canShowCard({ ...CARD, id: "" }), false);
  assert.equal(canShowCard({ ...CARD, lane_id: undefined }), false);
  assert.equal(canShowCard({ ...CARD, lane_id: null }), false);
  assert.equal(canShowCard({ ...CARD, title: undefined }), false);
  assert.equal(canShowCard({ ...CARD, title: "" }), false);
  assert.equal(canShowCard({ ...CARD, title: "   " }), false);
});

test("an archived card has no lane any more: the lane it was archived from stands for it, and the title and id are still needed", () => {
  const archived = { id: "c2", lane_id: null, archived_from_lane_id: "l1", archived_from_lane: "Backlog", title: "Old" };
  assert.equal(canShowCard(archived, { archived: true }), true);
  assert.equal(canShowCard({ ...archived, title: "" }, { archived: true }), false);
  assert.equal(canShowCard({ ...archived, id: undefined }, { archived: true }), false);
  assert.equal(canShowCard(archived), false, "a card of the board needs its lane");
});
