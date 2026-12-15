import assert from "node:assert/strict";
import { test } from "node:test";

const { edgeBarTarget, edgeBarVisible } = await import("../../openartifact/static/js/editor/edge-bar-model.js");

test("nothing hovered, selected or focused: no bar (it does not stay after the pointer left)", () => {
  assert.equal(edgeBarVisible({}), false);
  assert.equal(edgeBarVisible({ hovered: false, selected: false, menuHovered: false, focused: false }), false);
});

test("each reason alone shows the bar: the pointer on the line, a selected line, the pointer on the bar, the keys on the bar", () => {
  assert.equal(edgeBarVisible({ hovered: true }), true);
  assert.equal(edgeBarVisible({ selected: true }), true);
  assert.equal(edgeBarVisible({ menuHovered: true }), true);
  assert.equal(edgeBarVisible({ focused: true }), true);
});

test("the pointer on the line, then onto the bar: the bar does not close on the way", () => {
  assert.equal(edgeBarTarget({ hoverId: "e1" }), "e1");
  assert.equal(edgeBarTarget({ hoverId: null, menuId: "e1", menuHovered: true }), "e1");
});

test("the pointer left the line and the bar and nothing is selected: no connection has a bar", () => {
  assert.equal(edgeBarTarget({ hoverId: null, selectedId: null, menuId: "e1", menuHovered: false, focused: false }), null);
});

test("a selected connection keeps its bar with no pointer anywhere, and loses it when it is deselected", () => {
  assert.equal(edgeBarTarget({ selectedId: "e2" }), "e2");
  assert.equal(edgeBarTarget({ selectedId: null }), null);
});

test("the pointer over another connection takes the bar from the selected one, and gives it back on leaving", () => {
  assert.equal(edgeBarTarget({ hoverId: "e1", selectedId: "e2" }), "e1");
  assert.equal(edgeBarTarget({ hoverId: null, selectedId: "e2", menuId: "e1" }), "e2");
});

test("the keys on the bar keep it on its connection; without them a bar that is no longer hovered or selected goes", () => {
  assert.equal(edgeBarTarget({ menuId: "e1", focused: true, selectedId: "e2" }), "e1");
  assert.equal(edgeBarTarget({ menuId: "e1", focused: false }), null);
});
