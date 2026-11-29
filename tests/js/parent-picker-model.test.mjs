import assert from "node:assert/strict";
import { test } from "node:test";

const m = await import("../../openartifact/static/js/tasks/parent-picker-model.js");

const cards = [
  { id: "a", number: 6, title: "Generische Pipeline-Plattform", status: "next" },
  { id: "b", number: 27, title: "Warten auf den Menschen", status: "mvp" },
  { id: "c", number: 127, title: "Mini-Agent ohne Pipeline", status: "mvp" },
  { id: "d", number: 30, title: "Ärger mit Äpfeln", status: "next" },
];
const base = { cards, selfId: "a", blocked: new Set(["c"]), currentParentId: "b", noParentLabel: "No parent" };

test("the list starts with 'No parent' and offers every card except the card itself and its descendants", () => {
  const choices = m.parentChoices(base);
  assert.deepEqual(choices.map((choice) => choice.label), ["No parent", "Warten auf den Menschen", "Ärger mit Äpfeln"]);
  assert.equal(choices[0].sticky, true);
  assert.equal(choices[0].value, "");
  assert.deepEqual(choices.map((choice) => choice.selected), [false, true, false], "the current parent is marked");
  assert.equal(choices[1].number, 27);
});

test("no current parent marks 'No parent'", () => {
  assert.equal(m.parentChoices({ ...base, currentParentId: null })[0].selected, true);
});

test("the hue of a row comes from the card", () => {
  const choices = m.parentChoices({ ...base, hueOf: (card) => `hue-${card.status}` });
  assert.deepEqual(choices.map((choice) => choice.hue), [undefined, "hue-mvp", "hue-next"]);
});

test("a number with or without '#' finds the card; digits also find titles that contain them", () => {
  const choices = m.parentChoices({ ...base, selfId: "zz", blocked: new Set() });
  assert.deepEqual(m.filterChoices(choices, "#27").map((choice) => choice.number), [undefined, 27], "'No parent' stays, then exactly that card");
  assert.deepEqual(m.filterChoices(choices, "27").map((choice) => choice.number), [undefined, 27], "the number 127 is not the number 27");
  const withDigits = m.parentChoices({ ...base, cards: [...cards, { id: "e", number: 99, title: "Phase 27 planen", status: "mvp" }], selfId: "zz", blocked: new Set() });
  assert.deepEqual(m.filterChoices(withDigits, "27").map((choice) => choice.number), [undefined, 27, 99], "digits also find a title that contains them");
});

test("words of the title: every word must be in it, case and accents ignored", () => {
  const choices = m.parentChoices({ ...base, selfId: "zz", blocked: new Set() });
  assert.deepEqual(m.filterChoices(choices, "pipeline").map((choice) => choice.number), [undefined, 6, 127]);
  assert.deepEqual(m.filterChoices(choices, "MENSCHEN warten").map((choice) => choice.number), [undefined, 27]);
  assert.deepEqual(m.filterChoices(choices, "aerger").map((choice) => choice.number), [undefined, 30], "ä is ae");
});

test("a query without a match keeps only 'No parent'; an empty query keeps everything", () => {
  const choices = m.parentChoices(base);
  assert.deepEqual(m.filterChoices(choices, "xyz").map((choice) => choice.label), ["No parent"]);
  assert.equal(m.filterChoices(choices, "  ").length, choices.length);
});

test("the descendants stay out of the result even when they match", () => {
  const choices = m.parentChoices(base);
  assert.deepEqual(m.filterChoices(choices, "mini").map((choice) => choice.label), ["No parent"], "card c is a descendant");
});

test("the search of the list picker carries the texts and the matcher of the board search", () => {
  const search = m.parentSearch("Search", "None");
  assert.equal(search.placeholder, "Search");
  assert.equal(search.emptyText, "None");
  assert.equal(search.matches({ number: 5, label: "Alpha" }, search.parse("#5")), true);
  assert.equal(search.matches({ number: 5, label: "Alpha" }, search.parse("#6")), false);
});
