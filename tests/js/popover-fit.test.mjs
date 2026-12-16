/* fitInView (components/popover.js): the menu opened at the end of a released line stays inside the window. */
import assert from "node:assert/strict";
import { test } from "node:test";

const { fitInView } = await import(new URL("../../openartifact/static/js/components/popover.js", import.meta.url).href);
const VIEW = { width: 1000, height: 800 };

test("a menu that fits stays exactly at the point", () => {
  assert.deepEqual(fitInView({ x: 100, y: 100 }, { width: 272, height: 300 }, VIEW), { left: 100, top: 100, maxHeight: 784 });
});

test("a menu that grows below the window is shifted up so its bottom edge is inside with the margin", () => {
  const r = fitInView({ x: 100, y: 600 }, { width: 272, height: 500 }, VIEW);
  assert.equal(r.top, 800 - 8 - 500);
  assert.equal(r.top + 500, 792);
});

test("a menu at the right edge is shifted left", () => {
  const r = fitInView({ x: 950, y: 100 }, { width: 272, height: 300 }, VIEW);
  assert.equal(r.left, 1000 - 8 - 272);
});

test("a menu taller than the window sits at the top margin with its height capped to the window", () => {
  const r = fitInView({ x: 100, y: 500 }, { width: 272, height: 2000 }, VIEW);
  assert.equal(r.top, 8);
  assert.equal(r.maxHeight, 800 - 16);
  assert.ok(r.top + r.maxHeight <= 800 - 8);
});

test("a point outside the window on the top left is pulled to the margin", () => {
  const r = fitInView({ x: -50, y: -20 }, { width: 272, height: 300 }, VIEW);
  assert.deepEqual([r.left, r.top], [8, 8]);
});
