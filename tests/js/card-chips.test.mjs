/* The chips of a board card (tasks/card-chips.js): the status and the labels as one collection, sorted by text, cut after a few with "+k"; the
 * rule marks are not part of it. */
import assert from "node:assert/strict";
import { test } from "node:test";

const { MAX_CHIPS, cardChips, collect, sorted } = await import("../../openartifact/static/js/tasks/card-chips.js");

const state = (id, name, show, tone = "neutral") => ({ id, name, tone, is_default: false, show_on_card: show });
const label = (id, name, show, tone = "neutral") => ({ id, name, tone, show_on_card: show });
const STATES = { states: [state("s-open", "Open", false), state("s-mvp", "MVP", true, "blue"), state("s-review", "review", true, "yellow")] };
const LABELS = { labels: [label("l-bug", "Bug", true, "red"), label("l-idea", "idea", true, "green"), label("l-quiet", "Quiet", false), label("l-zed", "Zed", true)] };
const ref = (l) => ({ id: l.id, name: l.name, tone: l.tone });
const texts = (chips) => chips.map((c) => c.text);

test("the status and the labels that show on the card are one collection; the ones with the box off are not in it", () => {
  const task = { state_id: "s-mvp", labels: [ref(LABELS.labels[0]), ref(LABELS.labels[2])] };
  assert.deepEqual(collect(task, STATES, LABELS).map((c) => [c.kind, c.text]), [["state", "MVP"], ["label", "Bug"]], "Quiet has the box off");
  assert.deepEqual(collect({ state_id: "s-open", labels: [] }, STATES, LABELS), [], "Open has the box off: a card with it and no label shows nothing");
  const everything = { states: STATES.states.map((s) => ({ ...s, show_on_card: true })) };
  assert.deepEqual(texts(collect({ state_id: "s-open", labels: [] }, everything, LABELS)), ["Open"], "the default may be shown too");
});

test("the chips are sorted alphabetically by text, ignoring case, status and labels mixed", () => {
  const task = { state_id: "s-review", labels: [ref(LABELS.labels[3]), ref(LABELS.labels[1]), ref(LABELS.labels[0])] };
  assert.deepEqual(texts(cardChips(task, STATES, LABELS, { max: 10 }).shown), ["Bug", "idea", "review", "Zed"], "the status 'review' stands between the labels");
  assert.deepEqual(cardChips(task, STATES, LABELS, { max: 10 }).shown.map((c) => c.kind), ["label", "label", "state", "label"]);
});

test("numbers sort by value and accents by their letter; the page's language can be given", () => {
  const chips = [{ kind: "label", id: "a", text: "Task 10" }, { kind: "label", id: "b", text: "Task 2" }, { kind: "label", id: "c", text: "Élan" }, { kind: "label", id: "d", text: "Eagle" }];
  assert.deepEqual(texts(sorted(chips)), ["Eagle", "Élan", "Task 2", "Task 10"]);
  assert.deepEqual(texts(sorted([{ kind: "label", id: "x", text: "Ärger" }, { kind: "label", id: "y", text: "Zebra" }, { kind: "label", id: "z", text: "Apfel" }], "de")), ["Apfel", "Ärger", "Zebra"]);
});

test("two chips with the same text keep a fixed order: the status first", () => {
  const chips = [{ kind: "label", id: "l1", text: "Same" }, { kind: "state", id: "s1", text: "same" }];
  assert.deepEqual(sorted(chips).map((c) => c.kind), ["state", "label"]);
  assert.deepEqual(sorted([...chips].reverse()).map((c) => c.kind), ["state", "label"], "whatever came first");
});

test("the cut comes after the sort, and +k counts only chips of the collection", () => {
  const task = { state_id: "s-review", labels: LABELS.labels.map(ref) }; // Quiet has the box off
  const { shown, more, rest } = cardChips(task, STATES, LABELS);
  assert.equal(MAX_CHIPS, 3);
  assert.deepEqual(texts(shown), ["Bug", "idea", "review"]);
  assert.equal(more, 1);
  assert.deepEqual(texts(rest), ["Zed"], "the hover text of +k names what is left; Quiet is not part of it");
  assert.equal(cardChips(task, STATES, LABELS, { max: 2 }).more, 2, "the limit is a parameter");
  assert.deepEqual(cardChips({ state_id: "s-mvp", labels: [] }, STATES, LABELS), { shown: [{ kind: "state", id: "s-mvp", text: "MVP", tone: "blue" }], more: 0, rest: [] });
});

test("before the lists are known nothing is drawn, and a card without any of it has no chips", () => {
  assert.deepEqual(cardChips({ state_id: "s-mvp", labels: [ref(LABELS.labels[0])] }, null, null), { shown: [], more: 0, rest: [] });
  assert.deepEqual(cardChips({}, STATES, LABELS), { shown: [], more: 0, rest: [] });
});

test("the tone of a chip is the tone of its value or label", () => {
  const task = { state_id: "s-mvp", labels: [ref(LABELS.labels[0])] };
  assert.deepEqual(cardChips(task, STATES, LABELS).shown.map((c) => [c.text, c.tone]), [["Bug", "red"], ["MVP", "blue"]]);
});

test("a chip of a custom colour carries its hex, a chip of a tone none", () => {
  const own = { ...label("l-own", "Own", true, "custom"), hex: "#2E7D32" };
  const task = { state_id: null, labels: [{ id: "l-own", name: "Own", tone: "custom", hex: "#2E7D32" }, ref(LABELS.labels[0])] };
  const chips = collect(task, STATES, { labels: [own, LABELS.labels[0]] });
  assert.deepEqual(chips.find((c) => c.id === "l-own"), { kind: "label", id: "l-own", text: "Own", tone: "custom", hex: "#2E7D32" });
  assert.deepEqual(chips.find((c) => c.id === "l-bug"), { kind: "label", id: "l-bug", text: "Bug", tone: "red" });
});
