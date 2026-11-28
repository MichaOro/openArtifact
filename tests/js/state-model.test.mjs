/* The card state without the page (ADR-097): which value a card has, which one gets a chip, what the pickers and the rule builder offer, and what
 * the settings may do with a row. */
import assert from "node:assert/strict";
import { test } from "node:test";

const model = await import("../../openartifact/static/js/tasks/state-model.js");
const { buildSchema } = await import("../../openartifact/static/js/tasks/card-rules-schema.js");
const { sentenceOf } = await import("../../openartifact/static/js/tasks/activity-model.js");

const OPEN = { id: "s-open", name: "Open", tone: "neutral", position: 0, is_default: true, show_on_card: false, artifact_count: 3, rule_count: 0, deletable: false };
const MVP = { id: "s-mvp", name: "MVP", tone: "blue", position: 1, is_default: false, show_on_card: true, artifact_count: 0, rule_count: 0, deletable: true };
const USED = { id: "s-used", name: "Used", tone: "green", position: 2, is_default: false, show_on_card: false, artifact_count: 2, rule_count: 1, deletable: false };
const STATES = { title: "Status", states: [OPEN, MVP, USED] };

test("a card has the value its state_id names, and none when that value is gone", () => {
  assert.equal(model.stateOf(STATES, { state_id: "s-mvp" }).name, "MVP");
  assert.equal(model.stateOf(STATES, { state_id: "gone" }), null);
  assert.equal(model.stateOf(null, { state_id: "s-mvp" }), null, "before the list is known");
});

test("only a state whose \"Show on card\" is on gets a chip, whether or not it is the default", () => {
  assert.equal(model.chipState(STATES, { state_id: "s-open" }), null, "the default with the box off says nothing");
  assert.equal(model.chipState(STATES, { state_id: "s-mvp" }).name, "MVP");
  assert.equal(model.chipState(STATES, { state_id: "s-used" }), null, "a value that is not the default but has the box off says nothing either");
  assert.equal(model.chipState(STATES, { state_id: "gone" }), null);
  const everything = { states: STATES.states.map((s) => ({ ...s, show_on_card: true })) };
  assert.equal(model.chipState(everything, { state_id: "s-open" }).name, "Open", "the default with the box on gets a chip");
  assert.equal(model.chipState(null, { state_id: "s-mvp" }), null, "before the list is known");
});

test("the default is found, and the pickers get id, name, tone and the one selected", () => {
  assert.equal(model.defaultState(STATES).id, "s-open");
  const choices = model.stateChoices(STATES, "s-mvp");
  assert.deepEqual(choices.map((c) => [c.value, c.label, c.selected]), [["s-open", "Open", false], ["s-mvp", "MVP", true], ["s-used", "Used", false]]);
  assert.deepEqual(model.stateChoices(null), []);
});

test("the rule builder offers the values by id: a rename changes no rule", () => {
  assert.deepEqual(model.ruleOptions(STATES).map((o) => o.value), ["s-open", "s-mvp", "s-used"]);
  const field = buildSchema({ fields: [{ key: "state", kind: "choice", operators: ["is", "is_not"], options: [] }], consequences: [] }, { states: STATES }).fields[0];
  assert.equal(field.kind, "choice");
  assert.equal(field.label, "Status", "the label is the title the board gave the field");
  assert.deepEqual(field.options, [{ value: "s-open", label: "Open" }, { value: "s-mvp", label: "MVP" }, { value: "s-used", label: "Used" }]);
  const renamed = buildSchema({ fields: [{ key: "state", kind: "choice", operators: ["is"], options: [] }], consequences: [] }, { states: { ...STATES, title: "Area" } }).fields[0];
  assert.equal(renamed.label, "Area", "a renamed field reads with its new title in the rule builder");
});

test("the title is the owner's word, with a fallback before the list is known", () => {
  assert.equal(model.titleOf({ title: " Area ", states: [] }, "Status"), "Area");
  assert.equal(model.titleOf({ title: "  ", states: [] }, "Status"), "Status");
  assert.equal(model.titleOf(null, "Status"), "Status");
});

test("a row says why it cannot be deleted: the default, or what uses it", () => {
  const texts = { default: "is the default", used: (cards, rules) => `${cards} cards, ${rules} rules` };
  assert.equal(model.whyNotDeletable(MVP, texts), null);
  assert.equal(model.whyNotDeletable(OPEN, texts), "is the default");
  assert.equal(model.whyNotDeletable(USED, texts), "2 cards, 1 rules");
});

test("moving a row up or down gives the new order of ids, and the same order at the ends", () => {
  assert.deepEqual(model.movedOrder(STATES.states, 1, -1), ["s-mvp", "s-open", "s-used"]);
  assert.deepEqual(model.movedOrder(STATES.states, 1, 1), ["s-open", "s-used", "s-mvp"]);
  assert.deepEqual(model.movedOrder(STATES.states, 0, -1), ["s-open", "s-mvp", "s-used"]);
  assert.deepEqual(model.movedOrder(STATES.states, 2, 1), ["s-open", "s-mvp", "s-used"]);
  assert.deepEqual(model.movedOrder(STATES.states, 0, 2), ["s-mvp", "s-used", "s-open"], "a drop moves a row by more than one place (to - from)");
});

test("the history says what the state became", () => {
  assert.match(sentenceOf({ kind: "state", data: { from: "Open", to: "MVP" } }), /Open.*MVP/);
  assert.match(sentenceOf({ kind: "state", data: { to: "MVP" } }), /MVP/);
});
