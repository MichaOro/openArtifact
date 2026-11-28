import assert from "node:assert/strict";
import { test } from "node:test";

const { HEADER_ORDER, HEADER_TOOLS } = await import("../../openartifact/static/js/components/header-tools.js");
const { placeOf, shownKeys } = await import("../../openartifact/static/js/components/icon-list-model.js");

const entries = (active) => Object.keys(HEADER_ORDER).map((key) => ({ key, order: HEADER_ORDER[key], visible: active.includes(key) }));

test("the header of a dialog, left to right: the number, the way back, the close button", () => {
  assert.deepEqual(shownKeys(entries(["close", "origin", "number"])), ["number", "origin", "close"]);
});

test("without the way back the number stands directly beside the close button; no placeholder where the button would be", () => {
  assert.deepEqual(shownKeys(entries(["close", "number"])), ["number", "close"]);
  assert.deepEqual(shownKeys(entries(["close"])), ["close"], "a card that is not saved yet has no number");
});

test("the way back appears between the number and the close button, not at the end", () => {
  const before = shownKeys(entries(["close", "number"]));
  const after = shownKeys(entries(["close", "number", "origin"]));
  assert.deepEqual(before, ["number", "close"]);
  assert.deepEqual(after, ["number", "origin", "close"]);
});

test("the list allows only its three entries", () => {
  assert.equal(placeOf(HEADER_TOOLS, "origin"), HEADER_ORDER.origin);
  assert.throws(() => placeOf(HEADER_TOOLS, "pencil"), /not allowed here/);
});
