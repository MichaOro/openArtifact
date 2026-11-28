/* The arrow buttons that are kept on purpose and not used by any page today (components/move-buttons.js): what they build and what they call back. */
import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";
import { FakeNode, installDocument, uninstallDocument } from "./support.mjs";

/** A button that remembers its click handler (the support node has no events). */
class Button extends FakeNode {
  addEventListener(type, handler) {
    this.handlers = { ...this.handlers, [type]: handler };
  }
}

beforeEach(() => {
  installDocument(["arrow-up", "arrow-down"]);
  const base = globalThis.document.createElement;
  globalThis.document.createElement = (tag) => (tag === "button" ? new Button(tag) : base(tag));
});
afterEach(uninstallDocument);

const { moveButtons } = await import("../../openartifact/static/js/components/move-buttons.js");

test("two buttons with the arrows and the labels naming what they move", () => {
  const { up, down } = moveButtons({ name: "Review", onMove: () => {} });
  assert.equal(up.attributes["aria-label"], "Move Review up");
  assert.equal(down.attributes["aria-label"], "Move Review down");
  assert.equal(up.title, "Move Review up");
  assert.equal(up.children[0].iconName, "arrow-up");
  assert.equal(down.children[0].iconName, "arrow-down");
  assert.match(up.className, /icon-button/);
});

test("a click calls back with -1 for up and +1 for down", () => {
  const steps = [];
  const { up, down } = moveButtons({ name: "Review", onMove: (step) => steps.push(step) });
  up.handlers.click();
  down.handlers.click();
  assert.deepEqual(steps, [-1, 1]);
});

test("the first entry cannot go up and the last cannot go down, and update() follows a move", () => {
  const first = moveButtons({ name: "A", onMove: () => {}, index: 0, last: 2 });
  assert.equal(first.up.disabled, true);
  assert.equal(first.down.disabled, false);
  const last = moveButtons({ name: "C", onMove: () => {}, index: 2, last: 2 });
  assert.equal(last.up.disabled, false);
  assert.equal(last.down.disabled, true);
  last.update({ index: 1, last: 2 });
  assert.equal(last.down.disabled, false);
  const only = moveButtons({ name: "X", onMove: () => {}, index: 0, last: 0 });
  assert.equal(only.up.disabled && only.down.disabled, true, "a single entry has nowhere to go");
});
