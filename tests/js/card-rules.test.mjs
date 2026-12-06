/* The card rules in the browser (ADR-071): what a rule makes of a card (tasks/card-marks.js) and the schema the rule builder
 * takes (tasks/card-rules-schema.js). No browser: a card is a small object with what the code touches. */
import assert from "node:assert/strict";
import { test } from "node:test";

const { applyFormat, applyMarks, cssColour, hasBadColour, marksOfRule, drawLabels } = await import("../../openartifact/static/js/tasks/card-marks.js");
const { buildSchema, problemOf } = await import("../../openartifact/static/js/tasks/card-rules-schema.js");

/** An element as far as the marks touch it: its data attributes and its style properties. */
function fakeElement() {
  const properties = new Map();
  return {
    dataset: {},
    properties,
    style: { setProperty: (name, value) => properties.set(name, value), removeProperty: (name) => properties.delete(name) },
  };
}

function fakeCard() {
  const classes = new Set();
  const list = { hidden: true, children: [], replaceChildren(...items) { this.children = items; } };
  return {
    ...fakeElement(),
    classes,
    list,
    title: fakeElement(),
    body: fakeElement(),
    classList: { toggle: (name, on) => (on ? classes.add(name) : classes.delete(name)) },
    querySelector(selector) {
      return { ".task-card__labels": list, ".task-card__title": this.title, ".task-card__body": this.body }[selector] ?? null;
    },
  };
}

globalThis.document = { createElement: () => ({ dataset: {} }) };

test("each action gives the card its own look and nothing else", () => {
  assert.deepEqual(marksOfRule({ action: "set_done" }), { done: true, labels: [], colour: null, format: null }); // the shape grew a `format` (ADR-071 addendum)
  assert.deepEqual(marksOfRule({ action: "label", params: { text: "Old", tone: "red" } }).labels, [{ text: "Old", tone: "red" }]);
  assert.deepEqual(marksOfRule({ action: "colour", params: { tone: "green", mode: "border" } }).colour, { tone: "green", mode: "border" });
  assert.equal(marksOfRule({ action: "archive" }).archived, true);
  assert.equal(marksOfRule({ action: "delete" }).done, false, "a deleted card has no look: it is gone");
});

test("the preview of a rule with several actions draws them together, and a bad colour in any of them is found", () => {
  const rule = { actions: [{ action: "label", params: { text: "Old", tone: "red" } }, { action: "colour", params: { tone: "green", mode: "fill" } }, { action: "label", params: { text: "Two", tone: "blue" } }] };
  const marks = marksOfRule(rule);
  assert.deepEqual(marks.labels.map((l) => l.text), ["Old", "Two"]);
  assert.equal(marks.colour.tone, "green");
  assert.equal(hasBadColour(rule), false);
  assert.equal(hasBadColour({ actions: [{ action: "label", params: { text: "x", tone: "red" } }, { action: "colour", params: { tone: "custom", hex: "nope" } }] }), true);
});

test("a label without text still shows something in the preview", () => {
  assert.equal(marksOfRule({ action: "label", params: {} }).labels[0].text, "…");
});

test("marks are drawn on the card and taken off again when they are gone", () => {
  const card = fakeCard();
  applyMarks(card, { done: true, labels: [{ text: "Old", tone: "red" }], colour: { tone: "green", mode: "fill" } });
  assert.ok(card.classes.has("task-card--done"));
  assert.equal(card.dataset.colourTone, "green");
  assert.equal(card.dataset.colourMode, "fill");
  assert.equal(card.list.hidden, false);
  assert.equal(card.list.children[0].textContent, "Old");
  assert.equal(card.list.children[0].dataset.tone, "red");
  applyMarks(card, { done: false, labels: [], colour: null });
  assert.ok(!card.classes.has("task-card--done"));
  assert.equal(card.dataset.colourTone, undefined);
  assert.equal(card.list.hidden, true);
  applyMarks(card, undefined); // a card the server sent without marks
  assert.equal(card.list.children.length, 0);
});

test("labels hide their list while there are none", () => {
  const list = { hidden: false, replaceChildren() {} };
  drawLabels(list, []);
  assert.equal(list.hidden, true);
});

const SERVER = {
  fields: [
    { key: "lane", kind: "text", operators: ["is", "is_not"], options: [], minimum: null, prefix: null, units: [] },
    { key: "in_lane", kind: "duration", operators: ["at_least", "below"], options: [], minimum: 0, prefix: null, units: ["days", "hours", "minutes"] },
    { key: "has_parent", kind: "choice", operators: ["is"], options: ["yes", "no"], minimum: null, prefix: null, units: [] },
    { key: "field.", kind: "text", operators: ["is"], options: [], minimum: null, prefix: "field.", units: [] },
  ],
  consequences: [
    { key: "archive", available: true },
    { key: "delete", available: true },
    { key: "label", available: true },
    { key: "colour", available: true },
    { key: "planned", available: false },
  ],
};

test("the schema offers the available actions, with the settings of the ones that have some", () => {
  const schema = buildSchema(SERVER);
  assert.deepEqual(schema.actions.map((a) => a.key), ["archive", "delete", "label", "colour"], "an action that is not available is not offered");
  const byKey = Object.fromEntries(schema.actions.map((a) => [a.key, a]));
  assert.equal(byKey.delete.startsOff, true, "a rule that deletes starts switched off");
  assert.equal(byKey.archive.startsOff, false);
  assert.deepEqual(byKey.label.defaults, { text: "", tone: "blue" });
  assert.deepEqual(byKey.label.params.map((p) => p.key), ["text", "tone"]);
  assert.deepEqual(byKey.colour.params.map((p) => p.key), ["tone", "hex", "mode"], "the hex comes with the tone Custom");
  assert.equal(byKey.archive.params, undefined);
});

test("Notify is offered like the other actions, needs one that is carried out on a card and has no settings", () => {
  const server = { ...SERVER, consequences: [...SERVER.consequences, { key: "notify", available: true }] };
  const byKey = Object.fromEntries(buildSchema(server).actions.map((a) => [a.key, a]));
  assert.equal(byKey.notify.once, true, "once in a rule");
  assert.deepEqual(byKey.notify.needsAlso, ["archive", "delete", "move", "set_state", "labels"]);
  assert.equal(byKey.notify.params, undefined, "no type and no text to choose");
  assert.ok(byKey.notify.help.length > 0 && byKey.notify.needsAlsoText.length > 0);
  assert.equal(byKey.archive.needsAlso, undefined);
  const schema = buildSchema(server);
  assert.ok(problemOf(schema, { actions: [{ action: "notify" }] }), "alone it has nothing to tell about");
  assert.equal(problemOf(schema, { actions: [{ action: "archive" }, { action: "notify" }] }), null);
});

test("the choice Always / Only when is there for card rules only, and a rule that deletes cannot be always", () => {
  assert.equal(buildSchema(SERVER).always, undefined, "no scope, no choice (the retention rules and guards keep their meaning)");
  assert.ok(buildSchema(SERVER, { scope: "lane" }).always.label.length > 0);
  assert.notEqual(buildSchema(SERVER, { scope: "lane" }).always.label, buildSchema(SERVER, { scope: "board" }).always.label, "each place names its cards");
  const byKey = Object.fromEntries(buildSchema(SERVER, { scope: "board" }).actions.map((a) => [a.key, a]));
  assert.equal(byKey.delete.needsCondition, true);
  assert.equal(byKey.archive.needsCondition, false);
});

test("the board's lanes are the choices of the field Lane", () => {
  const schema = buildSchema(SERVER, { lanes: [{ id: "backlog", title: "Optional" }, { id: "done_2", title: "Done" }] });
  const lane = schema.fields.find((f) => f.key === "lane");
  assert.equal(lane.kind, "choice");
  assert.deepEqual(lane.options, [{ value: "backlog", label: "Optional" }, { value: "done_2", label: "Done" }]);
});

test("a duration starts at a week, a field with a prefix asks for a name", () => {
  const schema = buildSchema(SERVER);
  assert.equal(schema.fields.find((f) => f.key === "in_lane").default, 604800);
  const custom = schema.fields.find((f) => f.key === "field.");
  assert.equal(custom.prefix, "field.");
  assert.ok(custom.placeholder);
});

test("a custom colour is drawn from its hex, a tone from the theme, and neither leaves a trace when the mark goes", () => {
  assert.equal(cssColour({ tone: "custom", hex: "#2E7D32" }), "#2E7D32");
  assert.equal(cssColour({ tone: "custom", hex: "#2E7" }), null, "a colour that is not #RRGGBB is not drawn");
  assert.equal(cssColour({ tone: "red" }), "var(--card-tone-red)");
  assert.equal(marksOfRule({ action: "colour", params: { tone: "custom", hex: "#2E7D32" } }).colour.hex, "#2E7D32");
  const card = fakeCard();
  applyMarks(card, { colour: { tone: "custom", mode: "fill", hex: "#2E7D32" } });
  assert.equal(card.dataset.colourTone, "custom");
  assert.equal(card.properties.get("--card-tone"), "#2E7D32");
  applyMarks(card, { colour: { tone: "green", mode: "fill" } });
  assert.equal(card.properties.has("--card-tone"), false, "a tone takes its colour from the theme");
  applyMarks(card, null);
  assert.equal(card.dataset.colourTone, undefined);
});

test("a format draws the title and the body apart: effects as words, the colour as a property", () => {
  const rule = { action: "format", params: { title: { bold: true, strikethrough: true }, body: { tone: "custom", hex: "#C0392B", italic: true } } };
  const marks = marksOfRule(rule);
  assert.equal(marks.done, false);
  const card = fakeCard();
  applyMarks(card, marks);
  assert.equal(card.title.dataset.fmt, "bold strikethrough");
  assert.equal(card.title.properties.has("--fmt-colour"), false);
  assert.equal(card.body.dataset.fmt, "italic");
  assert.equal(card.body.properties.get("--fmt-colour"), "#C0392B");
  applyMarks(card, { format: { title: { tone: "blue" }, body: null } });
  assert.equal(card.title.dataset.fmt, undefined, "an effect that is off is gone");
  assert.equal(card.title.properties.get("--fmt-colour"), "var(--card-tone-blue)");
  assert.equal(card.body.dataset.fmtColour, undefined);
  applyFormat(null, { bold: true }); // a card without that element is left alone
});

test("Format is the first action of a lane, Set card as done stays only for the rule that has it", () => {
  const server = { ...SERVER, consequences: [{ key: "format", available: true }, { key: "colour", available: true }, { key: "set_done", available: true, legacy: true }] };
  const schema = buildSchema(server, { scope: "lane" });
  assert.deepEqual(schema.actions.map((a) => a.key), ["format", "colour", "set_done"]);
  assert.equal(schema.actions[2].legacy, true);
  assert.equal(schema.actions[0].legacy, false);
  assert.deepEqual(schema.actions[0].params.map((p) => p.key), ["title", "body"]);
  assert.deepEqual(schema.actions[0].defaults, { title: { bold: true } });
  assert.deepEqual(schema.actions[0].params[0].effects.map((e) => e.key), ["bold", "italic", "strikethrough", "underline"]);
});

test("a rule that names a colour of its own that is no colour is found, a tone or a good hex is not", () => {
  assert.equal(hasBadColour({ action: "colour", params: { tone: "custom", hex: "#12" } }), true);
  assert.equal(hasBadColour({ action: "colour", params: { tone: "custom", hex: "" } }), true);
  assert.equal(hasBadColour({ action: "colour", params: { tone: "custom", hex: "#2e7d32" } }), false);
  assert.equal(hasBadColour({ action: "colour", params: { tone: "red" } }), false);
  assert.equal(hasBadColour({ action: "format", params: { title: { bold: true }, body: { tone: "custom", hex: "red" } } }), true);
  assert.equal(hasBadColour({ action: "format", params: { title: { tone: "custom", hex: "#FFF" } } }), false);
  assert.equal(hasBadColour({ action: "label", params: { text: "x", tone: "red" } }), false);
});
