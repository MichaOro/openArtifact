import assert from "node:assert/strict";
import { test } from "node:test";

const p = await import("../../openartifact/static/js/tasks/pin-model.js");

const pin = (id, position = 0) => ({ id, pinned: true, position });
const free = (id, position = 0) => ({ id, pinned: false, position });
const lane = [pin("a", 0), pin("b", 1), free("c", 0), free("d", 1)];

test("an unpinned card dragged over the pinned block gets no place inside it: it lands below the last pin", () => {
  for (const wanted of [0, 1, 2]) {
    assert.deepEqual(p.dropPlan({ items: lane, dragged: free("x"), wanted, sameLane: false, sorted: false }), { index: 2 }, `wanted ${wanted}`);
  }
  assert.deepEqual(p.dropPlan({ items: lane, dragged: free("x"), wanted: 3, sameLane: false, sorted: false }), { index: 3 }, "between the unpinned cards: as asked");
  assert.deepEqual(p.dropPlan({ items: lane, dragged: free("x"), wanted: 4, sameLane: true, sorted: false }), { index: 4 });
});

test("a pinned card is placed only inside the pinned block of its own lane; over the unpinned part the drop is refused", () => {
  const others = [pin("b", 1), free("c"), free("d")];
  assert.deepEqual(p.dropPlan({ items: others, dragged: pin("a"), wanted: 0, sameLane: true, sorted: false }), { index: 0 });
  assert.deepEqual(p.dropPlan({ items: others, dragged: pin("a"), wanted: 1, sameLane: true, sorted: false }), { index: 1 }, "behind the last pin");
  assert.deepEqual(p.dropPlan({ items: others, dragged: pin("a"), wanted: 2, sameLane: true, sorted: false }), { refuse: true, reason: "pinned" });
  assert.deepEqual(p.dropPlan({ items: others, dragged: pin("a"), wanted: 3, sameLane: true, sorted: true }), { refuse: true, reason: "pinned" }, "also in a sorted lane");
});

test("a pinned card dragged into another lane joins that lane's pinned block at most at its end, never among the unpinned cards", () => {
  assert.deepEqual(p.dropPlan({ items: lane, dragged: pin("x"), wanted: 3, sameLane: false, sorted: false }), { index: 2 });
  assert.deepEqual(p.dropPlan({ items: lane, dragged: pin("x"), wanted: 4, sameLane: false, sorted: true }), { index: 2 }, "a sorted lane does not order the pins");
  assert.deepEqual(p.dropPlan({ items: lane, dragged: pin("x"), wanted: 1, sameLane: false, sorted: false }), { index: 1 }, "between two pins: as asked");
  assert.deepEqual(p.dropPlan({ items: [free("c")], dragged: pin("x"), wanted: 1, sameLane: false, sorted: false }), { index: 0 }, "a lane without pins: the top");
});

test("in a sorted lane an unpinned card is refused inside it and placed by the rule when it comes from another lane", () => {
  assert.deepEqual(p.dropPlan({ items: lane, dragged: free("x"), wanted: 3, sameLane: true, sorted: true }), { refuse: true, reason: "sorted" });
  assert.deepEqual(p.dropPlan({ items: lane, dragged: free("x"), wanted: 0, sameLane: false, sorted: true }), { byRule: true });
});

test("a card moved into a lane lands at the end of the pins when it is pinned and at the top of the unpinned part when it is not", () => {
  assert.equal(p.landingPosition(lane, true), 2);
  assert.equal(p.landingPosition(lane, false), -1);
  assert.equal(p.landingPosition([free("c", 4)], true), 0, "no pins yet");
  assert.equal(p.landingPosition([], false), 0);
});

test("the sort key between two neighbours ignores a neighbour of the other block", () => {
  assert.equal(p.positionBetween(pin("a", 1), pin("b", 3), true), 2);
  assert.equal(p.positionBetween(pin("b", 3), free("c", 0), true), 4, "the last pin: after the previous pin only");
  assert.equal(p.positionBetween(pin("b", 3), free("c", 7), false), 6, "the first unpinned card: before the next unpinned one");
  assert.equal(p.positionBetween(pin("b", 3), null, false), 0, "the only unpinned card");
});

test("the rail's pin entry is pressed and says Unpin while the card is pinned, and is not pressed and says Pin otherwise (card #209)", () => {
  assert.deepEqual(p.pinView({ pinned: true }), { pressed: true, key: "nav.unpin" });
  assert.deepEqual(p.pinView({ pinned: false }), { pressed: false, key: "nav.pin" });
  assert.deepEqual(p.pinView({}), { pressed: false, key: "nav.pin" });
  assert.deepEqual(p.pinView(null), { pressed: false, key: "nav.pin" }, "a card that is being created is not pinned");
});
