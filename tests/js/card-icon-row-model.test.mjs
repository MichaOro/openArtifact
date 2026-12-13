/* The icon row in the corner of a board card (ADR-149 addendum 1) without the DOM: the fixed order, only the active icons with no gap, the bin
 * only with the mouse over the card and then at the right end (the owner's order a), the room the row keeps, and the texts of the new icon in
 * both languages. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const { BOARD_CARD_ICONS, BOARD_CARD_ORDER, rowEntries, rowSlots, shownIcons } = await import(
  "../../openartifact/static/js/tasks/card-icon-row-model.js"
);
const { placeOf } = await import("../../openartifact/static/js/components/icon-list-model.js");

const english = JSON.parse(readFileSync(new URL("../../openartifact/i18n/locales/en.json", import.meta.url), "utf8"));
const german = JSON.parse(readFileSync(new URL("../../openartifact/i18n/locales/de.json", import.meta.url), "utf8"));

test("the fixed order, left to right: the buttons of other parts, watch, pin, the bin", () => {
  assert.deepEqual(Object.keys(BOARD_CARD_ORDER).sort((a, b) => BOARD_CARD_ORDER[a] - BOARD_CARD_ORDER[b]), ["actions", "watch", "pin", "delete"]);
  assert.deepEqual(shownIcons({ watched: true, pinned: true, actions: 2 }, { hover: true }), ["actions", "watch", "pin", "delete"]);
});

test("the owner's order a: at rest watch and pin, with the mouse over the card the bin at the right end", () => {
  const state = { watched: true, pinned: true };
  assert.deepEqual(shownIcons(state), ["watch", "pin"], "at rest the pin is the right-most icon");
  assert.deepEqual(shownIcons(state, { hover: true }), ["watch", "pin", "delete"], "the bin stays the right-most; watch and pin move one place left");
});

test("only the active icons are drawn and they close up: no place is kept for one that is not there", () => {
  assert.deepEqual(shownIcons({ pinned: true }), ["pin"], "only the pin: at the right anchor");
  assert.deepEqual(shownIcons({ watched: true }), ["watch"], "only the watch icon: at the right anchor, not where the pin would be");
  assert.deepEqual(shownIcons({ watched: true }, { hover: true }), ["watch", "delete"]);
  assert.deepEqual(shownIcons({}), [], "a plain card shows nothing at rest");
  assert.deepEqual(shownIcons({}, { hover: true }), ["delete"], "and only the bin on hover, where it always was");
});

test("a card whose watch is not known (null, one card or an event) shows no watch icon", () => {
  assert.deepEqual(shownIcons({ watched: null, pinned: true }), ["pin"]);
});

test("a layout that hides the bin leaves it out on hover too", () => {
  assert.deepEqual(shownIcons({ watched: true, pinned: true, del: false }, { hover: true }), ["watch", "pin"]);
});

test("the room of the row is every icon with the bin, the buttons of other parts counted one by one", () => {
  assert.equal(rowSlots({}), 1, "the bin alone, the room it always had");
  assert.equal(rowSlots({ pinned: true }), 2);
  assert.equal(rowSlots({ watched: true, pinned: true }), 3);
  assert.equal(rowSlots({ watched: true, pinned: true, actions: 2 }), 5);
  assert.equal(rowSlots({ del: false }), 0, "no bin and nothing else: no room");
});

test("the row's entries carry their place of the order table", () => {
  for (const entry of rowEntries({ watched: true })) assert.equal(entry.order, placeOf(BOARD_CARD_ICONS, entry.key));
  assert.throws(() => placeOf(BOARD_CARD_ICONS, "archive"), /"archive" is not allowed here/);
});

test("the watch icon's tooltip and name are in both languages", () => {
  for (const key of ["tasks.board.watching", "tasks.board.watching_title"]) {
    assert.ok(english[key], `en: ${key}`);
    assert.ok(german[key], `de: ${key}`);
  }
  assert.match(english["tasks.board.watching_title"], /\{title\}/);
  assert.match(german["tasks.board.watching_title"], /\{title\}/);
});
