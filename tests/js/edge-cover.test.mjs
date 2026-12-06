import assert from "node:assert/strict";
import { test } from "node:test";

const { coveredRects, freeAreaPath, nearestFree, covers } = await import("../../openartifact/static/js/editor/edge-cover.js");

const box = (x, y, width, height) => ({ x, y, width, height });
const area = (rects) => rects.reduce((sum, r) => sum + r.width * r.height, 0);

test("one card is one rectangle", () => {
  assert.deepEqual(coveredRects([box(10, 20, 100, 40)]), [box(10, 20, 100, 40)]);
});

test("no cards cover nothing", () => {
  assert.deepEqual(coveredRects([]), []);
});

test("cards apart stay apart, and the result does not depend on their order", () => {
  const a = box(0, 0, 50, 50);
  const b = box(200, 100, 50, 50);
  assert.deepEqual(coveredRects([a, b]), coveredRects([b, a]));
  assert.equal(area(coveredRects([a, b])), 5000);
});

test("overlapping cards are covered once: the rectangles do not overlap and add up to the union", () => {
  const rects = coveredRects([box(0, 0, 100, 100), box(50, 50, 100, 100)]);
  assert.equal(area(rects), 100 * 100 + 100 * 100 - 50 * 50);
  for (const [i, a] of rects.entries()) {
    for (const b of rects.slice(i + 1)) {
      const overlap = Math.min(a.x + a.width, b.x + b.width) > Math.max(a.x, b.x) && Math.min(a.y + a.height, b.y + b.height) > Math.max(a.y, b.y);
      assert.equal(overlap, false, `${JSON.stringify(a)} overlaps ${JSON.stringify(b)}`);
    }
  }
});

test("cards that touch are joined", () => {
  assert.deepEqual(coveredRects([box(0, 0, 50, 40), box(50, 0, 50, 40)]), [box(0, 0, 100, 40)]);
});

test("covers: a point is covered inside a rectangle, not outside it", () => {
  const rects = coveredRects([box(10, 10, 100, 40)]);
  assert.equal(covers(rects, { x: 60, y: 30 }), true);
  assert.equal(covers(rects, { x: 5, y: 30 }), false);
  assert.equal(covers(rects, { x: 60, y: 60 }), false);
});

test("the free area is the whole canvas with a hole for each covered rectangle", () => {
  const path = freeAreaPath([box(10, 20, 100, 40)]);
  assert.match(path, /^M -\d+ -\d+ /, "starts with the outer rectangle");
  assert.equal((path.match(/M /g) ?? []).length, 2, "the outer rectangle and one hole");
  assert.match(path, /M 10 20 h 100 v 40 h -100 z/);
  assert.equal((freeAreaPath([]).match(/M /g) ?? []).length, 1, "nothing covered: no hole");
});

test("nearestFree keeps the middle when it is free", () => {
  assert.equal(nearestFree(200, () => false), 100);
});

test("nearestFree moves to the free place nearest the middle", () => {
  const covered = (s) => s > 80 && s < 150; // the middle (100) is under a card that ends at 150
  const at = nearestFree(200, covered);
  assert.equal(covered(at), false);
  assert.ok(at <= 80 || at >= 150);
  assert.ok(Math.abs(at - 100) <= 22, `${at} is the nearest free place to the middle`);
});

test("nearestFree falls back to the middle when the whole line is covered", () => {
  assert.equal(nearestFree(200, () => true), 100);
});
