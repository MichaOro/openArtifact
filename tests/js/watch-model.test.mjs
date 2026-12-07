/* Watching a card without the DOM (ADR-149): what the window opens with, what may be saved, the words of the rail's entry, and that every type the
 * server can send has a text in both languages. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const { canSave, initialTypes, labelKey, orderedTypes, railView } = await import("../../openartifact/static/js/components/watch-model.js");

const english = JSON.parse(readFileSync(new URL("../../openartifact/i18n/locales/en.json", import.meta.url), "utf8"));
const german = JSON.parse(readFileSync(new URL("../../openartifact/i18n/locales/de.json", import.meta.url), "utf8"));
const available = ["run", "lane", "state", "title", "description", "labels", "parent", "comment", "field", "archived", "pinned", "guard"];
const server = { watching: false, types: [], available, default: ["run", "lane", "comment", "archived"] };

test("a card that is not watched opens with the preselected types, one that is watched with its own", () => {
  assert.deepEqual([...initialTypes(server)], ["run", "lane", "comment", "archived"]);
  assert.deepEqual([...initialTypes({ ...server, watching: true, types: ["state", "guard"] })], ["state", "guard"]);
});

test("a type the server does not offer is left out of what the window opens with", () => {
  assert.deepEqual([...initialTypes({ ...server, default: ["run", "rule"] })], ["run"]);
  assert.deepEqual([...initialTypes({ watching: false })], []);
});

test("the chosen types are sent in the order of the server's list, once each", () => {
  assert.deepEqual(orderedTypes(["comment", "run", "comment", "lane"], available), ["run", "lane", "comment"]);
  assert.deepEqual(orderedTypes([], available), []);
});

test("a watch needs at least one type", () => {
  assert.equal(canSave(new Set()), false);
  assert.equal(canSave([]), false);
  assert.equal(canSave(["run"]), true);
});

test("the rail's entry is pressed and reads Watching while the card is watched", () => {
  assert.deepEqual(railView(null), { pressed: false, key: "nav.watch" });
  assert.deepEqual(railView({ watching: false }), { pressed: false, key: "nav.watch" });
  assert.deepEqual(railView({ watching: true }), { pressed: true, key: "nav.watching" });
});

test("every type, the entry and the window have a text in English and in German", () => {
  const keys = [...available.map(labelKey), "nav.watch.label", "nav.watch.tooltip", "nav.watching.label", "nav.watching.tooltip", "watch.heading", "watch.title", "watch.intro", "watch.types", "watch.start", "watch.stop", "watch.choose_one", "watch.failed", "watch.saved", "watch.stopped"];
  for (const key of keys) {
    assert.ok(english[key], `en: ${key}`);
    assert.ok(german[key], `de: ${key}`);
    assert.notEqual(english[key], german[key], `${key} is translated`);
  }
  assert.equal(labelKey("lane"), "watch.type.lane");
});
