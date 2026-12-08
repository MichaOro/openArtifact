import test from "node:test";
import assert from "node:assert/strict";
import { mappingPath } from "../../openartifact/static/js/editor/geometry.js";
import { EDGE_KINDS } from "../../openartifact/static/js/editor/edge-kinds.js";

// The line of a mapping runs between the two cards (it has no ports): out of the side that faces the other card, into the side that faces this one.

const box = (x, y, width = 200, height = 60) => ({ x, y, width, height });
const points = (d) => d.match(/-?\d+(?:\.\d+)?/g).map(Number);

test("a card to the right of the other: out of its right side, into the left side of the next", () => {
  const [mx, my, , , , , ex, ey] = points(mappingPath(box(0, 0), box(400, 100)).d);
  assert.deepEqual([mx, my], [200, 30]);
  assert.deepEqual([ex, ey], [400, 130]);
});

test("a card to the left: out of its left side, into the right side of the next", () => {
  const [mx, my, , , , , ex, ey] = points(mappingPath(box(400, 0), box(0, 0)).d);
  assert.deepEqual([mx, my], [400, 30]);
  assert.deepEqual([ex, ey], [200, 30]);
});

test("a card below: out of the bottom, into the top; above: out of the top, into the bottom", () => {
  const down = points(mappingPath(box(0, 0), box(20, 200)).d);
  assert.deepEqual([down[0], down[1], down[6], down[7]], [100, 60, 120, 200]);
  const up = points(mappingPath(box(0, 200), box(20, 0)).d);
  assert.deepEqual([up[0], up[1], up[6], up[7]], [100, 200, 120, 60]);
});

test("cards that overlap still give a path with numbers only", () => {
  const { d } = mappingPath(box(0, 0), box(50, 20));
  assert.ok(points(d).every(Number.isFinite));
});

test("the two lines of a pair that address each other run apart", () => {
  const a = points(mappingPath(box(0, 0), box(400, 0), { offset: -6 }).d);
  const b = points(mappingPath(box(400, 0), box(0, 0), { offset: -6 }).d);
  assert.notEqual(a[1], b[1]); // the same offset is to the other side when the line runs the other way
  assert.equal(Math.abs(a[1] - 30), 6);
});

test("the kind of line is a row of the table of edge kinds: an arrow, no line style to choose, not hung on a node", () => {
  const kind = EDGE_KINDS.mapping;
  assert.equal(kind.arrow, true);
  assert.deepEqual(kind.styles, []);
  assert.equal(kind.hangs, false);
  assert.equal(kind.levelsPorts, false);
});
