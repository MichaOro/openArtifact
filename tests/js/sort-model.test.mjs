import assert from "node:assert/strict";
import { test } from "node:test";

const m = await import("../../openartifact/static/js/tasks/sort-model.js");

const defs = { states: [{ id: "open" }, { id: "review" }, { id: "closed" }], labels: [{ id: "bug" }, { id: "idea" }, { id: "docs" }] };
const card = (number, extra = {}) => ({ id: `c${number}`, number, title: `Card ${number}`, position: number, state_id: "open", labels: [], created_at: "2026-11-01T10:00:00Z", updated_at: "2026-11-01T10:00:00Z", lane_since: "2026-11-01T10:00:00Z", ...extra });
const numbers = (cards, criteria) => m.sortedBy(cards, criteria, defs, "en").map((c) => c.number);

test("which rule applies: the lane's own, the board's default while it takes it, or none", () => {
  const own = { mode: "rule", criteria: [{ key: "title" }] };
  const board = { mode: "rule", criteria: [{ key: "number", direction: "desc" }] };
  assert.deepEqual(m.effectiveCriteria(own, board), own.criteria);
  assert.deepEqual(m.effectiveCriteria({ mode: "default" }, board), board.criteria);
  assert.equal(m.effectiveCriteria({ mode: "manual", criteria: own.criteria }, board), null, "manual means the positions, the criteria are only kept");
  assert.equal(m.effectiveCriteria({ mode: "default" }, { mode: "manual", criteria: board.criteria }), null);
  assert.equal(m.effectiveCriteria({ mode: "rule", criteria: [] }, board), null, "a rule without criteria sorts nothing");
  assert.equal(m.effectiveCriteria(null, null), null);
});

test("the title is compared ignoring case and accents, numbers by value", () => {
  const cards = [card(1, { title: "item 10" }), card(2, { title: "Item 2" }), card(3, { title: "élan" }), card(4, { title: "Zebra" })];
  assert.deepEqual(numbers(cards, [{ key: "title", direction: "asc" }]), [3, 2, 1, 4]);
  assert.deepEqual(numbers(cards, [{ key: "title", direction: "desc" }]), [4, 1, 2, 3]);
});

test("the number, ascending and descending", () => {
  const cards = [card(3), card(1), card(2)];
  assert.deepEqual(numbers(cards, [{ key: "number" }]), [1, 2, 3]);
  assert.deepEqual(numbers(cards, [{ key: "number", direction: "desc" }]), [3, 2, 1]);
});

test("the dates: last changed, created and the time in the lane", () => {
  const cards = [
    card(1, { updated_at: "2026-11-03T00:00:00Z", created_at: "2026-11-02T00:00:00Z", lane_since: "2026-11-05T00:00:00Z" }),
    card(2, { updated_at: "2026-11-01T00:00:00Z", created_at: "2026-11-03T00:00:00Z", lane_since: "2026-11-04T00:00:00Z" }),
    card(3, { updated_at: "2026-11-02T00:00:00Z", created_at: "2026-11-01T00:00:00Z", lane_since: "2026-11-06T00:00:00Z" }),
  ];
  assert.deepEqual(numbers(cards, [{ key: "updated", direction: "desc" }]), [1, 3, 2]);
  assert.deepEqual(numbers(cards, [{ key: "created" }]), [3, 1, 2]);
  assert.deepEqual(numbers(cards, [{ key: "in_lane", direction: "desc" }]), [3, 1, 2], "descending: the card that entered its lane last comes first");
  assert.deepEqual(numbers([card(1, { lane_since: null }), card(2)], [{ key: "in_lane" }]), [2, 1], "a card without a value is last");
});

test("the state follows the custom order; a value that is not in it follows in the order of the settings", () => {
  const cards = [card(1, { state_id: "open" }), card(2, { state_id: "closed" }), card(3, { state_id: "review" })];
  assert.deepEqual(numbers(cards, [{ key: "state", order: ["review", "closed"] }]), [3, 2, 1], "open is not listed: it goes last");
  assert.deepEqual(numbers(cards, [{ key: "state", direction: "desc", order: ["review", "closed"] }]), [1, 2, 3]);
  assert.deepEqual(numbers(cards, [{ key: "state" }]), [1, 3, 2], "without an order the settings' order");
  assert.deepEqual(m.rankedIds(["gone", "review"], defs.states), ["review", "open", "closed"], "an id that no longer exists is ignored");
});

test("a card with several labels counts with its first label in the order; a card without a label is last in both directions", () => {
  const cards = [card(1, { labels: [{ id: "docs" }, { id: "idea" }] }), card(2, { labels: [] }), card(3, { labels: [{ id: "bug" }] }), card(4, { labels: [{ id: "idea" }] })];
  const order = ["idea", "docs", "bug"];
  assert.deepEqual(numbers(cards, [{ key: "labels", order }]), [1, 4, 3, 2], "card 1 has idea (first) and docs: idea ties card 4, the position decides");
  assert.deepEqual(numbers(cards, [{ key: "labels", direction: "desc", order }]), [3, 1, 4, 2], "descending reverses the labels but the card without one stays last");
});

test("a tie falls to the next criterion, then to the position, then to the number; the sort is stable", () => {
  const cards = [card(1, { state_id: "open", position: 5 }), card(2, { state_id: "open", position: 1 }), card(3, { state_id: "review", position: 9 })];
  assert.deepEqual(numbers(cards, [{ key: "state" }]), [2, 1, 3], "same state: the position");
  assert.deepEqual(numbers(cards, [{ key: "state" }, { key: "number", direction: "desc" }]), [2, 1, 3], "number descending applies after the state ties");
  const equal = [card(5, { position: 1 }), card(4, { position: 1 })];
  assert.deepEqual(numbers(equal, [{ key: "state" }]), [4, 5], "same position: the number");
});

test("describing a rule", () => {
  const words = { label: (key) => ({ state: "Status", created: "Created" })[key], descending: "descending", then: "then" };
  assert.equal(m.describe([{ key: "state" }, { key: "created", direction: "desc" }], words), "Status, then Created (descending)");
  assert.equal(m.describe([{ key: "state" }], words), "Status");
});

test("the edits of the tab: add, remove, flip, move, order and the body of a save", () => {
  let criteria = [];
  assert.deepEqual(m.available(criteria), m.CRITERIA);
  criteria = m.added(criteria, "state");
  criteria = m.added(criteria, "state");
  assert.deepEqual(criteria, [{ key: "state", direction: "asc", order: [] }], "a criterion can be used once");
  criteria = m.added(criteria, "title");
  assert.deepEqual(criteria[1], { key: "title", direction: "asc" });
  assert.ok(!m.available(criteria).includes("state"));
  criteria = m.flipped(criteria, "title");
  assert.equal(criteria[1].direction, "desc");
  criteria = m.moved(criteria, 1, 0);
  assert.deepEqual(criteria.map((c) => c.key), ["title", "state"]);
  assert.equal(m.moved(criteria, 5, 0), criteria, "an index outside the list changes nothing");
  criteria = m.withOrder(criteria, "state", ["review"]);
  assert.deepEqual(m.fullOrder(criteria[1], defs.states), ["review", "open", "closed"]);
  criteria = m.removed(criteria, "title");
  assert.deepEqual(criteria.map((c) => c.key), ["state"]);
  const body = m.saveBody({ mode: "rule", criteria }, [{ id: "L1", mode: "default", criteria: [] }, { id: "L2", mode: "manual", criteria: [] }, { id: "L3", mode: "rule", criteria }]);
  assert.equal(body.default.mode, "rule");
  assert.deepEqual(body.lanes.map((l) => l.lane), ["L2", "L3"], "a lane on the default without criteria is not sent");
});

test("pinned cards stand first, in the order of their positions, whatever the rule says", () => {
  const cards = [card(1), card(2, { pinned: true, position: 9 }), card(3), card(4, { pinned: true, position: 5 })];
  assert.deepEqual(numbers(cards, [{ key: "number", direction: "asc" }]), [4, 2, 1, 3], "the pins by position, then the rule");
  assert.deepEqual(numbers(cards, [{ key: "number", direction: "desc" }]), [4, 2, 3, 1], "the direction touches only the unpinned cards");
});

test("Waiting for you puts the cards with an open question first when ascending, last when descending", () => {
  const cards = [card(1), card(2, { open_questions: 2 }), card(3), card(4, { open_questions: 1 })];
  assert.deepEqual(numbers(cards, [{ key: "waiting" }]), [2, 4, 1, 3]);
  assert.deepEqual(numbers(cards, [{ key: "waiting", direction: "desc" }]), [1, 3, 2, 4]);
});

test("Running now reads the live state the page gives: the cards that run come first when ascending", () => {
  const cards = [card(1), card(2), card(3)];
  const running = new Set(["c3"]);
  const ordered = (direction) => m.sortedBy(cards, [{ key: "running", direction }], { ...defs, isRunning: (c) => running.has(c.id) }, "en").map((c) => c.number);
  assert.deepEqual(ordered("asc"), [3, 1, 2]);
  assert.deepEqual(ordered("desc"), [1, 2, 3]);
  running.clear();
  assert.deepEqual(ordered("asc"), [1, 2, 3], "nothing runs: the positions");
});

test("Last activity orders by the newest activity; a card without a moment is last in both directions", () => {
  const cards = [card(1, { last_activity: "2026-11-03T10:00:00Z" }), card(2), card(3, { last_activity: "2026-11-02T10:00:00Z" })];
  assert.deepEqual(numbers(cards, [{ key: "last_activity" }]), [3, 1, 2]);
  assert.deepEqual(numbers(cards, [{ key: "last_activity", direction: "desc" }]), [1, 3, 2]);
});

test("Phase orders backlog, in progress, done by default and a custom order changes it; a card without a phase is last in both directions", () => {
  const cards = [card(1, { phase: "done" }), card(2), card(3, { phase: "backlog" }), card(4, { phase: "in_progress" })];
  assert.deepEqual(numbers(cards, [{ key: "phase" }]), [3, 4, 1, 2]);
  assert.deepEqual(numbers(cards, [{ key: "phase", direction: "desc" }]), [1, 4, 3, 2], "no phase stays last, whichever the direction");
  assert.deepEqual(numbers(cards, [{ key: "phase", order: ["done", "in_progress"] }]), [1, 4, 3, 2], "the custom order first, the rest after it in the default order");
});

test("Phase is a criterion with a custom order like the status, and is offered to a rule", () => {
  assert.ok(m.CRITERIA.includes("phase") && m.isCustom("phase"));
  assert.deepEqual(m.added([], "phase"), [{ key: "phase", direction: "asc", order: [] }]);
  assert.deepEqual(m.PHASES, ["backlog", "in_progress", "done"]);
});

test("the three new criteria can be added to a rule", () => {
  for (const key of ["waiting", "running", "last_activity"]) assert.ok(m.available([]).includes(key));
});
