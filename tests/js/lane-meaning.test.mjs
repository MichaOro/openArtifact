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
  { id: "backlog", title: "Backlog", meaning: null },
  { id: "doing", title: "Doing", meaning: "in_progress" },
  { id: "done", title: "Done", meaning: "done" },
];
const parent = (over = {}) => ({ id: "p", lane_id: "doing", phase: "in_progress", archived_at: null, children_total: 3, children_done: 3, all_children_done: true, ...over });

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
  assert.deepEqual(check.targets.map((l) => l.id), ["done"]);
  assert.equal(check.blocked, null);
});

test("no check mark for a card without children", () => {
  assert.equal(P.closeCheck(parent({ children_total: 0, children_done: 0, all_children_done: false }), LANES).visible, false);
});

test("no check mark while one child stands elsewhere", () => {
  assert.equal(P.closeCheck(parent({ children_done: 2, all_children_done: false }), LANES).visible, false);
});

test("no check mark when a child was archived from a lane that is not done: the parent is not complete", () => {
  // 2 children are done, the third was archived from a not-done lane: children_total 3, children_done 2, all_children_done false
  assert.equal(P.closeCheck(parent({ children_total: 3, children_done: 2, all_children_done: false }), LANES).visible, false);
});

test("seven children, three of them archived from the done lane: the bar says 7 of 7 and the check mark is offered", () => {
  // the server counts an archived child as it was when archived (card #232 read 4 of 7 before)
  const seven = parent({ children_total: 7, children_done: 7, all_children_done: true });
  assert.deepEqual(P.progressOf(seven), { done: 7, total: 7, ratio: 1 });
  assert.equal(P.closeCheck(seven, LANES).visible, true);
});

test("no check mark once the parent itself stands in a done lane, whether its lane or its phase says so", () => {
  assert.equal(P.closeCheck(parent({ lane_id: "done" }), LANES).visible, false, "its lane means done");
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
  const two = [...LANES, { id: "wont", title: "Won't do", meaning: "done" }];
  assert.deepEqual(P.closeCheck(parent(), two).targets.map((l) => l.id), ["done", "wont"]);
});

test("a parent that stands in one done lane is offered no lane it is in, and one that is in a done lane has no check mark at all", () => {
  const two = [...LANES, { id: "wont", title: "Won't do", meaning: "done" }];
  assert.equal(P.closeCheck(parent({ lane_id: "wont" }), two).visible, false);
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
    { key: "labels", available: true },
    { key: "unmark", available: true },
    { key: "label", available: true },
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

test("Set the state offers the board's states by id and starts with the default one; Labels offers the board's labels by id as a matrix", () => {
  const actions = byKey(buildSchema(SERVER, { scope: "lane", states: STATES, labels: LABELS }));
  assert.deepEqual(actions.set_state.params[0].options, [{ value: "s1", label: "Open" }, { value: "s2", label: "Closed" }]);
  assert.equal(actions.set_state.params[0].label, "Status", "named as the board named the field");
  assert.deepEqual(actions.set_state.defaults, { state: "s1" });
  assert.equal(actions.labels.params[0].kind, "label-effects");
  assert.deepEqual(actions.labels.params[0].options, [{ value: "l1", label: "Shipped" }, { value: "l2", label: "Review" }]);
  assert.deepEqual(actions.labels.params[0].effects.map((e) => e.value), ["add", "remove", "keep"]);
  assert.deepEqual(actions.labels.params[1].options.map((o) => o.value), ["keep", "remove"], "what happens to all the other labels");
  assert.deepEqual(actions.labels.defaults, { labels: {}, others: "keep" });
});

test("a rule that sets a state or changes labels that are not there cannot be saved, nor can a Labels action that does nothing", () => {
  const schema = buildSchema(SERVER, { scope: "lane", states: STATES, labels: LABELS });
  assert.equal(problemOf(schema, { action: "set_state", params: { state: "s2" } }), null);
  assert.ok(problemOf(schema, { action: "set_state", params: { state: "gone" } }));
  assert.equal(problemOf(schema, { action: "labels", params: { labels: {}, others: "remove" } }), null, "removing all the others is an effect");
  assert.match(problemOf(schema, { action: "labels", params: { labels: {}, others: "keep" } }), /no effect/, "nothing to add, remove or clear");
  assert.match(problemOf(schema, { actions: [{ action: "phase", params: { phase: "done" } }, { action: "labels", params: { labels: { l1: "add" }, others: "keep" } }, { action: "labels", params: { labels: {}, others: "keep" } }] }), /no effect/, "a problem in any action of a rule counts");
  assert.ok(problemOf(schema, { action: "labels", params: { labels: { l1: "add", gone: "remove" }, others: "keep" } }));
  assert.equal(problemOf(schema, { action: "labels", params: { labels: { l1: "add" }, others: "keep" } }), null);
  assert.match(problemOf(schema, { action: "unmark", params: { text: "  " } }), /Name the mark/);
  assert.equal(problemOf(schema, { action: "phase", params: { phase: "done" } }), null);
});

test("the choices follow when the states or the labels of the board change while the dialog is open", () => {
  const schema = buildSchema(SERVER, { scope: "lane", states: STATES, labels: LABELS });
  setChoices(schema, { states: { ...STATES, states: [...STATES.states, { id: "s3", name: "Review" }] }, labels: { labels: [LABELS.labels[0]] } });
  const actions = byKey(schema);
  assert.equal(actions.set_state.params[0].options.length, 3);
  assert.deepEqual(actions.labels.params[0].options.map((o) => o.value), ["l1"]);
  assert.ok(problemOf(schema, { action: "labels", params: { labels: { l2: "add" }, others: "keep" } }), "the label that went is no longer a choice");
});

test("a row of the list says what the rule sets, and a missing state or label as a problem", () => {
  const schema = buildSchema(SERVER, { scope: "lane", states: STATES, labels: LABELS });
  const always = (action, params) => L.summaryOf({ when: M.emptyGroup?.() ?? { type: "group", mode: "all", items: [] }, action, params, enabled: true }, schema);
  assert.match(always("phase", { phase: "done" }).text, /Lane meaning: Done/);
  assert.match(always("set_state", { state: "s2" }).text, /Closed/);
  assert.equal(always("labels", { labels: { l1: "add", l2: "remove" }, others: "keep" }).text, "Always: Labels: + Shipped, − Review, all others stay");
  assert.equal(always("labels", { labels: { l1: "add" }, others: "remove" }).text, "Always: Labels: + Shipped, all others are removed");
  assert.equal(always("labels", { labels: {}, others: "remove" }).text, "Always: Labels: All labels are removed");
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

// ── several actions in one rule (ADR-071 addendum 8) ──

test("a rule with several actions reads each in turn in the row of the list, before its conditions", () => {
  const schema = buildSchema(SERVER, { scope: "lane", states: STATES, labels: LABELS });
  const cond = { type: "condition", field: "title", op: "contains", value: "a" };
  const rule = {
    when: { type: "group", mode: "all", items: [cond] },
    actions: [
      { action: "set_state", params: { state: "s2" } },
      { action: "labels", params: { labels: { l1: "add", l2: "remove" }, others: "keep" } },
    ],
    enabled: true,
  };
  assert.equal(L.summaryOf(rule, schema).text, `Set the state: Closed; Labels: + Shipped, − Review, all others stay, when Title contains "a"`);
  const broken = { ...rule, actions: [...rule.actions, { action: "set_state", params: { state: "gone" } }] };
  assert.equal(L.summaryOf(broken, schema).state, "incomplete", "a problem in the last action shows in the row");
});

test("the list keeps the shape of a rule: actions for the card rules, one action with its params for retention and guards", () => {
  const card = { when: { type: "group", mode: "all", items: [] }, actions: [{ action: "phase", params: { phase: "done" } }], name: " x ", enabled: true };
  assert.deepEqual(L.kept(L.normalize([card])), [{ when: card.when, actions: card.actions, name: "x", enabled: true }]);
  const old = { when: card.when, action: "delete", name: "", enabled: true };
  assert.deepEqual(L.kept(L.normalize([old])), [{ when: card.when, action: "delete", name: null, enabled: true }]);
  assert.deepEqual(M.actionsOf(old), [{ action: "delete", params: undefined }]);
});

test("a new rule of the card rules has one action in a list; a schema without multipleActions keeps the single action", () => {
  const multi = buildSchema(SERVER, { scope: "lane", states: STATES, labels: LABELS });
  assert.equal(multi.multipleActions, true);
  assert.equal(multi.maxActions, 6);
  const first = M.emptyRule(multi);
  assert.equal(first.action, undefined);
  assert.equal(first.actions.length, 1);
  const retention = { fields: [], actions: [{ key: "delete", label: "Delete", defaults: undefined }] };
  assert.deepEqual(M.emptyRule(retention), { when: M.emptyGroup(), action: "delete" });
});

test("only the actions that would contradict themselves are limited to one per rule; marks may be several", () => {
  const actions = byKey(buildSchema(SERVER, { scope: "lane", states: STATES, labels: LABELS }));
  assert.equal(actions.set_state.once, true);
  assert.equal(actions.labels.once, true);
  assert.equal(actions.phase.once, true);
  assert.equal(actions.label.once, false);
  assert.equal(actions.unmark.once, false);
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
  const parent = { lane_id: "a", all_children_done: true, children_total: 2 };
  const lanes = [{ id: "a", title: "A" }, { id: "d", title: "D", meaning: "done" }];
  assert.equal(P.closeCheck(parent, lanes).visible, true, "the check mark does not depend on the mode");
});

// ── Move card to lane (card #369) ──

const MOVE_LANES = [{ id: "a", title: "Backlog" }, { id: "b", title: "Review" }, { id: "c", title: "Done" }];
const MOVE_SERVER = { ...SERVER, consequences: [{ key: "move", available: true }] };

test("Move card to lane offers the other lanes of a lane's rule, all lanes of the board's, starts with the first one it may name", () => {
  const ofLane = byKey(buildSchema(MOVE_SERVER, { scope: "lane", lanes: MOVE_LANES, own: "a" })).move;
  assert.deepEqual(ofLane.params[0].options, [{ value: "b", label: "Review" }, { value: "c", label: "Done" }], "not its own lane");
  assert.deepEqual(ofLane.defaults, { lane_id: "b" });
  const ofBoard = byKey(buildSchema(MOVE_SERVER, { scope: "board", lanes: MOVE_LANES })).move;
  assert.deepEqual(ofBoard.params[0].options.map((o) => o.value), ["a", "b", "c"]);
  assert.deepEqual(ofBoard.defaults, { lane_id: "a" });
  assert.equal(ofLane.detail({ lane_id: "c" }), "Done", "the row says the lane's title");
});

test("a Move card to lane rule whose lane is gone, or is its own lane, cannot be saved and says so", () => {
  const schema = buildSchema(MOVE_SERVER, { scope: "lane", lanes: MOVE_LANES, own: "a" });
  assert.equal(problemOf(schema, { action: "move", params: { lane_id: "b" } }), null);
  assert.match(problemOf(schema, { action: "move", params: { lane_id: "gone" } }), /not there any more/);
  assert.match(problemOf(schema, { action: "move", params: { lane_id: "a" } }), /not there any more/, "a lane's rule cannot name its own lane");
});

// ── the parents that read their progress again ──

test("a card that left a parent or came to another has both parents read again, a card that moved between lanes the one it keeps", () => {
  assert.deepEqual(P.parentsToRefresh("a", null), ["a"]); // the parent was removed: the old one must follow, whatever lane the child stood in
  assert.deepEqual(P.parentsToRefresh("a", "c"), ["a", "c"]); // changed to another parent: both
  assert.deepEqual(P.parentsToRefresh(null, "c"), ["c"]); // got a parent
  assert.deepEqual(P.parentsToRefresh("a", "a"), ["a"]); // moved to or from a done lane: the same parent, once
  assert.deepEqual(P.parentsToRefresh(undefined, null), []); // no parent before or after
});
