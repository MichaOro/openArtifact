import assert from "node:assert/strict";
import { test } from "node:test";

const { barStop, coveredRects, covers, freeAreaPath, nearestLength, overlaps } = await import("../../openartifact/static/js/editor/edge-cover.js");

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

const line = { total: 400, pointAt: (length) => ({ x: length, y: 0 }) };

test("nearestLength is the length of the point of the line nearest to a position", () => {
  assert.equal(nearestLength(line.total, line.pointAt, { x: 120, y: 30 }), 120);
  assert.equal(nearestLength(line.total, line.pointAt, { x: -50, y: 0 }), 0);
  assert.equal(nearestLength(line.total, line.pointAt, { x: 999, y: 0 }), 400);
});

test("barStop keeps the middle when it is free", () => {
  assert.equal(barStop(400, () => false), 200);
});

test("barStop moves to the free stretch nearest the middle when a card covers it", () => {
  const covered = (s) => s > 100 && s < 300; // the middle (200) is under a card
  const at = barStop(400, covered);
  assert.equal(covered(at), false);
  assert.ok(at <= 100 || at >= 300, `${at} is the end of the free stretch nearest the middle`);
});

test("barStop stays on the stretch the pointer is on, even when another is nearer the middle", () => {
  const covered = (s) => s > 100 && s < 300;
  assert.ok(barStop(400, covered, 40) <= 100, "the pointer is on the left stretch");
  assert.ok(barStop(400, covered, 360) >= 300, "the pointer is on the right stretch");
});

test("barStop keeps a distance from the card, when the stretch is long enough", () => {
  const covered = (s) => s > 200 && s < 400;
  assert.equal(barStop(600, covered, 450, 40), 442, "40 from the end of the stretch (found in steps of 4, so it ends at 402)");
  assert.equal(barStop(600, covered, 450), 402, "no distance asked: the end of the stretch");
  assert.equal(barStop(600, (s) => s > 20 && s < 600 - 20, 5, 40), 9, "a stretch shorter than twice the distance: its middle");
});

test("barStop falls back to the middle when the whole line is covered", () => {
  assert.equal(barStop(400, () => true), 200);
});

test("a box overlaps the covered rectangles when it shares area with one; touching edges and a clear distance do not", () => {
  const rects = [box(100, 100, 100, 50)];
  assert.equal(overlaps(rects, box(150, 120, 20, 10)), true, "inside");
  assert.equal(overlaps(rects, box(90, 90, 20, 20)), true, "over a corner");
  assert.equal(overlaps(rects, box(200, 100, 30, 50)), false, "it touches the right edge only");
  assert.equal(overlaps(rects, box(100, 150, 100, 10)), false, "it touches the bottom edge only");
  assert.equal(overlaps(rects, box(300, 300, 10, 10)), false, "far away");
  assert.equal(overlaps([], box(0, 0, 10, 10)), false, "nothing is covered");
});
