/* The card labels without the page (ADR-098): which labels a card carries and how many chips the board draws, what the picker and the rule builder
 * offer, what the settings may do with a row, and the sentence of the history. */
import assert from "node:assert/strict";
import { test } from "node:test";

const model = await import("../../openartifact/static/js/tasks/label-model.js");
const { buildSchema } = await import("../../openartifact/static/js/tasks/card-rules-schema.js");
const { sentenceOf } = await import("../../openartifact/static/js/tasks/activity-model.js");

const REVIEW = { id: "l-review", name: "Needs review", tone: "yellow", position: 0, show_on_card: true, artifact_count: 2, rule_count: 0, deletable: true };
const BUG = { id: "l-bug", name: "Bug", tone: "red", position: 1, show_on_card: true, artifact_count: 0, rule_count: 0, deletable: true };
const ASKED = { id: "l-asked", name: "Asked", tone: "blue", position: 2, show_on_card: false, artifact_count: 1, rule_count: 2, deletable: false };
const LABELS = { labels: [REVIEW, BUG, ASKED] };
const ref = (label) => ({ id: label.id, name: label.name, tone: label.tone });

test("a card carries the labels the server sent, and none when it sent none", () => {
  const task = { labels: [ref(REVIEW), ref(BUG)] };
  assert.deepEqual(model.carriedIds(task), ["l-review", "l-bug"]);
  assert.deepEqual(model.carried({}), []);
  assert.deepEqual(model.carried(null), []);
});

const FOUR = { id: "l-4", name: "Four", tone: "green", position: 3, show_on_card: true, artifact_count: 1, rule_count: 0, deletable: true };

test("only the labels whose \"Show on card\" is on are drawn on the card, in the order the card carries them", () => {
  const task = { labels: [ref(REVIEW), ref(ASKED), ref(BUG), ref(FOUR)] };
  assert.deepEqual(model.visible(task, LABELS).map((l) => l.id), ["l-review", "l-bug"], "Asked has the box off, Four is not in the list");
  assert.deepEqual(model.visible({ labels: [ref(ASKED)] }, LABELS), [], "all boxes off: none");
  assert.deepEqual(model.visible(task, null), [], "before the list of labels is known nothing is drawn");
  assert.deepEqual(model.visible({}, LABELS), []);
});

test("the picker gets id, name, tone and whether the card carries the label", () => {
  const items = model.pickerItems(LABELS, ["l-bug"]);
  assert.deepEqual(items.map((i) => [i.value, i.label, i.tone, i.checked]), [
    ["l-review", "Needs review", "yellow", false],
    ["l-bug", "Bug", "red", true],
    ["l-asked", "Asked", "blue", false],
  ]);
  assert.deepEqual(model.pickerItems(null, []), [], "before the list is known");
});

test("switching a label on adds it, switching it off takes it away, and the rest stays", () => {
  assert.deepEqual(model.toggled(["a"], "b"), ["a", "b"]);
  assert.deepEqual(model.toggled(["a", "b"], "a"), ["b"]);
  assert.deepEqual(model.toggled([], "a"), ["a"]);
});

test("the rail shows the names, or null when the card carries none", () => {
  assert.equal(model.railValue({ labels: [ref(REVIEW), ref(BUG)] }), "Needs review, Bug");
  assert.equal(model.railValue({ labels: [] }), null);
  assert.equal(model.railValue({}), null);
});

test("the rule builder offers the labels by id, so a rename changes no rule", () => {
  assert.deepEqual(model.ruleOptions(LABELS).map((o) => [o.value, o.label]), [["l-review", "Needs review"], ["l-bug", "Bug"], ["l-asked", "Asked"]]);
  assert.deepEqual(model.ruleOptions(null), []);
});

test("deleting a row: refused while a rule asks for it, asks first while cards carry it, plain otherwise", () => {
  assert.equal(model.deleteKind(ASKED), "rules", "a rule wins over the cards");
  assert.equal(model.deleteKind(REVIEW), "confirm");
  assert.equal(model.deleteKind(BUG), "plain");
  const texts = { used: (rules) => `used by ${rules}` };
  assert.equal(model.whyNotDeletable(ASKED, texts), "used by 2");
  assert.equal(model.whyNotDeletable(REVIEW, texts), null, "cards only need a confirmation");
  assert.equal(model.whyNotDeletable(BUG, texts), null);
});

test("moving a row gives the order the server takes, and the same order at the ends", () => {
  const rows = LABELS.labels;
  assert.deepEqual(model.movedOrder(rows, 0, 1), ["l-bug", "l-review", "l-asked"]);
  assert.deepEqual(model.movedOrder(rows, 2, -1), ["l-review", "l-asked", "l-bug"]);
  assert.deepEqual(model.movedOrder(rows, 0, -1), ["l-review", "l-bug", "l-asked"]);
  assert.deepEqual(model.movedOrder(rows, 2, 1), ["l-review", "l-bug", "l-asked"]);
  assert.deepEqual(model.movedOrder(rows, 2, -2), ["l-asked", "l-review", "l-bug"], "a drop moves a row by more than one place (to - from)");
});

const SERVER = {
  fields: [
    { key: "lane", kind: "text", operators: ["is"], options: [] },
    { key: "label", kind: "choice", operators: ["has", "has_not"], options: [] },
  ],
  consequences: [{ key: "colour", available: true }],
};

test("the rule builder's field Label is a choice of the defined labels by id with has and does not have", () => {
  const schema = buildSchema(SERVER, { labels: LABELS });
  const field = schema.fields.find((f) => f.key === "label");
  assert.equal(field.kind, "choice");
  assert.deepEqual(field.options.map((o) => [o.value, o.label]), [["l-review", "Needs review"], ["l-bug", "Bug"], ["l-asked", "Asked"]]);
  assert.deepEqual(field.operators.map((o) => o.key), ["has", "has_not"]);
  assert.equal(field.operators[0].label, "has");
  assert.equal(field.operators[1].label, "does not have");
});

test("the history says which labels were put on a card and which were taken off", () => {
  const entry = (data) => ({ kind: "labels", data });
  assert.equal(sentenceOf(entry({ added: ["Bug"], removed: [] })), "put the label “Bug” on the card");
  assert.equal(sentenceOf(entry({ added: ["Bug", "Idea"], removed: [] })), "put the labels “Bug”, “Idea” on the card");
  assert.equal(sentenceOf(entry({ added: [], removed: ["Bug"] })), "took the label “Bug” off the card");
  assert.equal(
    sentenceOf(entry({ added: ["Idea"], removed: ["Bug"] })),
    "put the label “Idea” on the card and took the label “Bug” off the card",
  );
});
