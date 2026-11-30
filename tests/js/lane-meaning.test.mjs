/* What a lane means and the progress of a parent (ADR-109, card #185) in the browser: the check mark that moves a parent into a done lane (when it is
 * shown, where it goes, why it cannot be used), the progress to draw, and the settings of the three lane rules (Lane meaning, Set the state, Put labels on
 * the card) as the rule editor takes them. No browser: plain objects. */
import assert from "node:assert/strict";
import { test } from "node:test";

const P = await import("../../openartifact/static/js/tasks/progress-model.js");
const { buildSchema, problemOf, setChoices } = await import("../../openartifact/static/js/tasks/card-rules-schema.js");
const L = await import("../../openartifact/static/js/components/rule-list-model.js");
const M = await import("../../openartifact/static/js/components/rule-model.js");

const LANES = [
  { status: "backlog", title: "Backlog", meaning: null },
  { status: "doing", title: "Doing", meaning: "in_progress" },
  { status: "done", title: "Done", meaning: "done" },
];
const parent = (over = {}) => ({ id: "p", status: "doing", phase: "in_progress", archived_at: null, children_total: 3, children_done: 3, all_children_done: true, ...over });

// ── the progress ──

test("a card without children draws no progress, a parent draws how many of its children are done", () => {
  assert.equal(P.progressOf({ children_total: 0, children_done: 0 }), null);
  assert.equal(P.progressOf({}), null);
  assert.deepEqual(P.progressOf({ children_total: 5, children_done: 3 }), { done: 3, total: 5, ratio: 0.6 });
});

test("a count that does not fit is kept inside the bar", () => {
  assert.equal(P.progressOf({ children_total: 2, children_done: 7 }).done, 2);
  assert.equal(P.progressOf({ children_total: 2, children_done: -1 }).done, 0);
});

// ── the check mark ──

test("the check mark is shown for a parent whose children are all done and that is not done itself, and it names the done lane", () => {
  const check = P.closeCheck(parent(), LANES);
  assert.equal(check.visible, true);
  assert.deepEqual(check.targets.map((l) => l.status), ["done"]);
  assert.equal(check.blocked, null);
});

test("no check mark for a card without children", () => {
  assert.equal(P.closeCheck(parent({ children_total: 0, children_done: 0, all_children_done: false }), LANES).visible, false);
});

test("no check mark while one child stands elsewhere", () => {
  assert.equal(P.closeCheck(parent({ children_done: 2, all_children_done: false }), LANES).visible, false);
});

test("no check mark when a child is archived: the server never counts it as done, so the parent is not complete", () => {
  // 2 children are done, the third is in the archive: children_total 3, children_done 2, all_children_done false (the server's rule, card #185)
  assert.equal(P.closeCheck(parent({ children_total: 3, children_done: 2, all_children_done: false }), LANES).visible, false);
});

test("no check mark once the parent itself stands in a done lane, whether its lane or its phase says so", () => {
  assert.equal(P.closeCheck(parent({ status: "done" }), LANES).visible, false, "its lane means done");
  assert.equal(P.closeCheck(parent({ phase: "done" }), LANES).visible, false, "a rule of its lane names the phase done");
});

test("no check mark when the board has no done lane: there is nowhere to move the parent", () => {
  const without = LANES.map((l) => ({ ...l, meaning: l.meaning === "done" ? null : l.meaning }));
  const check = P.closeCheck(parent(), without);
  assert.equal(check.visible, false);
  assert.deepEqual(check.targets, []);
});

test("no check mark for an archived parent", () => {
  assert.equal(P.closeCheck(parent({ archived_at: "2026-11-28T10:00:00Z" }), LANES).visible, false);
});

test("with several done lanes the check mark offers all of them, in board order, so one click or a small menu decides", () => {
  const two = [...LANES, { status: "wont", title: "Won't do", meaning: "done" }];
  assert.deepEqual(P.closeCheck(parent(), two).targets.map((l) => l.status), ["done", "wont"]);
});

test("a parent that stands in one done lane is offered no lane it is in, and one that is in a done lane has no check mark at all", () => {
  const two = [...LANES, { status: "wont", title: "Won't do", meaning: "done" }];
  assert.equal(P.closeCheck(parent({ status: "wont" }), two).visible, false);
});

test("while a run works on the parent the check mark is shown but cannot be used, and says why", () => {
  const check = P.closeCheck(parent(), LANES, { locked: true });
  assert.equal(check.visible, true);
  assert.equal(check.blocked, "processing");
  assert.equal(P.closeCheck(parent({ all_children_done: false }), LANES, { locked: true }).blocked, null, "nothing to block when it is not shown");
});

// ── the settings of the three lane rules ──

const SERVER = {
  fields: [{ key: "title", kind: "text", operators: ["contains"], options: [], minimum: null, prefix: null, units: [] }],
  consequences: [
    { key: "phase", available: true },
    { key: "set_state", available: true },
    { key: "add_labels", available: true },
  ],
};
const STATES = { title: "Status", states: [{ id: "s1", name: "Open", is_default: true }, { id: "s2", name: "Closed" }] };
const LABELS = { labels: [{ id: "l1", name: "Shipped" }, { id: "l2", name: "Review" }] };
const byKey = (schema) => Object.fromEntries(schema.actions.map((a) => [a.key, a]));

test("Lane meaning offers the three meanings and starts with Done", () => {
  const phase = byKey(buildSchema(SERVER, { scope: "lane", states: STATES, labels: LABELS })).phase;
  assert.deepEqual(phase.defaults, { phase: "done" });
  assert.deepEqual(phase.params[0].options.map((o) => o.value), ["backlog", "in_progress", "done"]);
});

test("Set the state offers the board's states by id and starts with the default one; Put labels offers the board's labels by id", () => {
  const actions = byKey(buildSchema(SERVER, { scope: "lane", states: STATES, labels: LABELS }));
  assert.deepEqual(actions.set_state.params[0].options, [{ value: "s1", label: "Open" }, { value: "s2", label: "Closed" }]);
  assert.equal(actions.set_state.params[0].label, "Status", "named as the board named the field");
  assert.deepEqual(actions.set_state.defaults, { state: "s1" });
  assert.equal(actions.add_labels.params[0].kind, "choices");
  assert.deepEqual(actions.add_labels.params[0].options, [{ value: "l1", label: "Shipped" }, { value: "l2", label: "Review" }]);
  assert.deepEqual(actions.add_labels.defaults, { labels: [] });
});

test("a rule that sets a state or labels that are not there cannot be saved, but no label at all can (it clears the labels)", () => {
  const schema = buildSchema(SERVER, { scope: "lane", states: STATES, labels: LABELS });
  assert.equal(problemOf(schema, { action: "set_state", params: { state: "s2" } }), null);
  assert.ok(problemOf(schema, { action: "set_state", params: { state: "gone" } }));
  assert.equal(problemOf(schema, { action: "add_labels", params: { labels: [] } }), null, "no label chosen is a rule that clears the labels");
  assert.ok(problemOf(schema, { action: "add_labels", params: { labels: ["l1", "gone"] } }));
  assert.equal(problemOf(schema, { action: "add_labels", params: { labels: ["l1"] } }), null);
  assert.equal(problemOf(schema, { action: "phase", params: { phase: "done" } }), null);
});

test("the choices follow when the states or the labels of the board change while the dialog is open", () => {
  const schema = buildSchema(SERVER, { scope: "lane", states: STATES, labels: LABELS });
  setChoices(schema, { states: { ...STATES, states: [...STATES.states, { id: "s3", name: "Review" }] }, labels: { labels: [LABELS.labels[0]] } });
  const actions = byKey(schema);
  assert.equal(actions.set_state.params[0].options.length, 3);
  assert.deepEqual(actions.add_labels.params[0].options.map((o) => o.value), ["l1"]);
  assert.ok(problemOf(schema, { action: "add_labels", params: { labels: ["l2"] } }), "the label that went is no longer a choice");
});

test("a row of the list says what the rule sets, and a missing state or label as a problem", () => {
  const schema = buildSchema(SERVER, { scope: "lane", states: STATES, labels: LABELS });
  const always = (action, params) => L.summaryOf({ when: M.emptyGroup?.() ?? { type: "group", mode: "all", items: [] }, action, params, enabled: true }, schema);
  assert.match(always("phase", { phase: "done" }).text, /Lane meaning: Done/);
  assert.match(always("set_state", { state: "s2" }).text, /Closed/);
  assert.match(always("add_labels", { labels: ["l1", "l2"] }).text, /Shipped, Review/);
  assert.match(always("add_labels", { labels: [] }).text, /Put labels on the card: All labels are removed/);
  const gone = always("set_state", { state: "gone" });
  assert.equal(gone.state, "incomplete", "shown as unfinished in the list");
  assert.match(gone.text, /not defined any more/);
});

test("a lane rule with nested conditions reads as the action and its groups, and one with a single condition as before", () => {
  const schema = buildSchema(SERVER, { scope: "lane", states: STATES, labels: LABELS });
  const cond = (value) => ({ type: "condition", field: "title", op: "contains", value });
  const rule = (when) => ({ when, action: "set_state", params: { state: "s2" }, enabled: true });
  const nested = { type: "group", mode: "all", items: [cond("a"), { type: "group", mode: "any", items: [cond("b"), cond("c")] }] };
  const text = L.summaryOf(rule(nested), schema).text;
  assert.match(text, /^Set the state: Closed, when /);
  for (const word of ["a", "b", "c"]) assert.ok(text.includes(word), `${word} is in ${text}`);
  assert.match(text, /\(.*\bor\b.*\)/i, "the inner group stands in brackets as an OR");
  assert.equal(L.summaryOf(rule(nested), schema).state, "ok");
  const single = L.summaryOf(rule({ type: "group", mode: "all", items: [cond("a")] }), schema);
  assert.equal(single.text, `Set the state: Closed, when Title contains "a"`);
});

// ── where the children stand and how the progress is shown (ADR-109 addendum 2: the owner's release of 2026-11-28) ──

test("where the children stand is told lane by lane in the order the server gives, the archived ones in words of their own", () => {
  const words = { inLane: (count, lane) => `${count} in ${lane}`, archived: (count) => `${count} archived` };
  const parent = { children_by_lane: [{ lane: "Backlog", count: 1 }, { lane: "Done", count: 2 }, { lane: "Archived", count: 1, archived: true }] };
  assert.equal(P.placesText(parent, words), "1 in Backlog, 2 in Done, 1 archived");
  assert.equal(P.placesText({}, words), "", "a card without children says nothing");
  assert.equal(P.placesText(null, words), "");
});

test("the setting Parent progress shows the bar and the number by default, only the bar or only the number; the check mark is not part of it", () => {
  assert.deepEqual(P.PROGRESS_MODES, ["both", "bar", "number"]);
  assert.equal(P.progressMode(undefined), "both");
  assert.equal(P.progressMode("sideways"), "both", "an unknown value is the default");
  assert.deepEqual(P.shownIn("both"), { bar: true, number: true });
  assert.deepEqual(P.shownIn("bar"), { bar: true, number: false });
  assert.deepEqual(P.shownIn("number"), { bar: false, number: true });
  const parent = { status: "a", all_children_done: true, children_total: 2 };
  const lanes = [{ status: "a", title: "A" }, { status: "d", title: "D", meaning: "done" }];
  assert.equal(P.closeCheck(parent, lanes).visible, true, "the check mark does not depend on the mode");
});
