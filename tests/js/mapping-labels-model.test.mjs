import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { LABEL_PAD, labelBox, intersects, resolveLabels, runAt } from "../../openartifact/static/js/editor/mapping-labels-model.js";
import { routeMapping } from "../../openartifact/static/js/editor/mapping-routes-model.js";

// The placement of the labels of the Mapping tab (mapping-labels-model.js) is pure: labels with the run they sit on in, their places out.

const H = (x0, x1, y) => ({ orientation: "h", x0, x1, y0: y, y1: y });
const V = (x, y0, y1) => ({ orientation: "v", x0: x, x1: x, y0, y1 });
const label = (id, x, y, run, width = 60) => ({ id, x, y, width, height: 18, run });
const box = (l, at) => labelBox({ ...l, x: at.x, y: at.y });

test("a label is a rectangle of its size with the padding round it", () => {
  assert.deepEqual(labelBox({ x: 100, y: 50, width: 60, height: 18 }), { x0: 100 - 30 - LABEL_PAD, y0: 50 - 9 - LABEL_PAD, x1: 100 + 30 + LABEL_PAD, y1: 50 + 9 + LABEL_PAD });
  assert.equal(intersects({ x0: 0, y0: 0, x1: 10, y1: 10 }, { x0: 10, y0: 0, x1: 20, y1: 10 }), false, "touching edges share no area");
  assert.equal(intersects({ x0: 0, y0: 0, x1: 10, y1: 10 }, { x0: 9, y0: 9, x1: 20, y1: 20 }), true);
});

test("the vertical label keeps its place and the horizontal one slides to the right along its run, the case of the screenshot (sha and branch_name)", () => {
  const sha = label("sha", 200, 100, V(200, 40, 160), 30);
  const branch = label("branch", 190, 100, H(100, 500, 100), 90); // sits across the vertical run
  const placed = resolveLabels([branch, sha]); // (the order of the input does not rank them: the vertical one is first)
  assert.deepEqual(placed.get("sha"), { x: 200, y: 100, moved: false });
  const moved = placed.get("branch");
  assert.equal(moved.moved, true);
  assert.equal(moved.y, 100, "a horizontal label stays on its run: only x changes");
  assert.ok(moved.x > 190, "it gives way to the right when both sides are free");
  assert.equal(intersects(box(branch, moved), box(sha, placed.get("sha"))), false, "the two rectangles share no area");
  // the nearest free place: one step less would still overlap
  assert.equal(intersects(labelBox({ ...branch, x: moved.x - 2 }), box(sha, placed.get("sha"))), true);
});

test("a label slides to the left when the right is out of its run", () => {
  const sha = label("sha", 200, 100, V(200, 40, 160), 30);
  const branch = label("branch", 215, 100, H(100, 270, 100), 60); // the run ends at 270: the label may not go right of 240 (its right edge at 270)
  const moved = resolveLabels([sha, branch]).get("branch");
  assert.ok(moved.x < 215, "to the left");
  assert.ok(moved.x - 30 >= 100 && moved.x + 30 <= 270, "the whole label stays on its run");
  assert.equal(intersects(labelBox({ ...branch, x: moved.x }), labelBox(sha)), false);
});

test("two horizontal labels on one run: the first stays, the second slides off it", () => {
  const [a, b] = [label("a", 300, 80, H(100, 600, 80)), label("b", 320, 80, H(100, 600, 80))];
  const placed = resolveLabels([a, b]);
  assert.deepEqual(placed.get("a"), { x: 300, y: 80, moved: false });
  assert.equal(intersects(box(b, placed.get("b")), box(a, placed.get("a"))), false);
  assert.equal(placed.get("b").y, 80);
});

test("a label that has no run (a curve, beside its line) stays and is not moved by others", () => {
  const curve = label("curve", 200, 100, null);
  const h = label("h", 210, 100, H(100, 500, 100));
  const placed = resolveLabels([h, curve]);
  assert.deepEqual(placed.get("curve"), { x: 200, y: 100, moved: false });
  assert.equal(intersects(box(h, placed.get("h")), labelBox(curve)), false);
});

test("no free place on the run: the label keeps its original place and overlaps rather than disappears", () => {
  const sha = label("sha", 200, 100, V(200, 40, 160), 30);
  const branch = label("branch", 205, 100, H(180, 235, 100), 50); // the run is as short as the label's room: it cannot leave the vertical label
  const placed = resolveLabels([sha, branch]);
  assert.deepEqual(placed.get("branch"), { x: 205, y: 100, moved: false });
  assert.equal(placed.size, 2, "no label is dropped");
});

test("a run shorter than the label offers no room: the label stays", () => {
  const sha = label("sha", 200, 100, V(200, 40, 160), 30);
  const branch = label("branch", 200, 100, H(190, 210, 100), 90);
  assert.deepEqual(resolveLabels([sha, branch]).get("branch"), { x: 200, y: 100, moved: false });
});

test("a sliding label keeps clear of a card it was clear of", () => {
  const sha = label("sha", 200, 100, V(200, 40, 160), 30);
  const branch = label("branch", 190, 100, H(0, 600, 100), 90);
  const card = { x0: 260, y0: 60, x1: 360, y1: 140 }; // the right side is a card, so it goes left
  const moved = resolveLabels([sha, branch], [card]).get("branch");
  assert.ok(moved.x < 190, "to the left, round the card");
  assert.equal(intersects(labelBox({ ...branch, x: moved.x }, 0), card), false);
});

test("the same input gives the same output, and the output given in again changes nothing", () => {
  const input = [label("h1", 300, 80, H(100, 700, 80)), label("v1", 310, 80, V(310, 20, 200), 30), label("h2", 330, 80, H(100, 700, 80)), label("h3", 340, 80, H(100, 700, 80)), label("c", 600, 80, null)];
  const first = resolveLabels(input);
  assert.deepEqual([...resolveLabels(input)], [...first], "deterministic");
  const again = resolveLabels(input.map((l) => ({ ...l, x: first.get(l.id).x, y: first.get(l.id).y })));
  for (const l of input) assert.deepEqual(again.get(l.id), { x: first.get(l.id).x, y: first.get(l.id).y, moved: false }, `${l.id} is stable`);
  const boxes = input.map((l) => box(l, first.get(l.id)));
  boxes.forEach((a, i) => boxes.slice(i + 1).forEach((b) => assert.equal(intersects(a, b), false)));
});

test("the run under a label is the straight stretch of the path it sits on", () => {
  const points = [];
  for (let x = 0; x <= 100; x += 2) points.push({ x, y: 50 });
  for (let y = 52; y <= 120; y += 2) points.push({ x: 100, y });
  assert.deepEqual(runAt(points, { x: 40, y: 50 }), { orientation: "h", x0: 0, y0: 50, x1: 100, y1: 50 });
  assert.deepEqual(runAt(points, { x: 100, y: 90 }), { orientation: "v", x0: 100, y0: 50, x1: 100, y1: 120 });
  assert.equal(runAt(points, { x: 40, y: 70 }), null, "a point off the path is on no run");
  assert.equal(runAt([{ x: 0, y: 0 }, { x: 3, y: 3 }, { x: 6, y: 7 }], { x: 3, y: 3 }), null, "a diagonal is no run");
});

test("in the router a label moved stays on its line and keeps its size; the same cards give the same labels", () => {
  const card = (x, y) => ({ x, y, width: 250, height: 84 });
  const boxes = new Map(Object.entries({ a: card(0, 0), b: card(0, 200), c: card(0, 400), d: card(500, 0), e: card(500, 200), f: card(500, 400) }));
  const lines = [["a", "e"], ["b", "f"], ["c", "d"], ["a", "f"], ["c", "e"]].map(([from, to]) => ({ id: `${from}>${to}`, key: `${from}${to}`, from, to, width: 90 }));
  const routes = routeMapping(lines, boxes);
  const again = routeMapping([...lines].reverse(), boxes);
  for (const [id, route] of routes) {
    assert.deepEqual(again.get(id).label, route.label, `${id}: the same picture in whatever order the lines come`);
    assert.equal(route.label.width, 90);
    if (route.label.beside) continue;
    const near = route.points.some((p) => Math.abs(p.x - route.label.x) < 0.7 && Math.abs(p.y - route.label.y) < 0.7);
    assert.ok(near, `${id}: the label is on a point of its line`);
  }
});

test("z-order contract: the label that is seen is drawn after every line, and the structure the e2e tests rely on is kept (canvas.js, editor.css)", () => {
  const read = (name) => readFileSync(new URL(`../../openartifact/static/js/editor/${name}`, import.meta.url), "utf8");
  const source = read("canvas.js");
  const draw = source.slice(source.indexOf("#drawMapping() {"), source.indexOf("/** What is told of a line by more than"));
  assert.match(draw, /group\.append\(pill\)/, "the pill stays in the group of its line, as before (`.ge-mapline .ge-mapline__label`)");
  const lastLine = draw.lastIndexOf("this.edgeLayer.append(group)");
  const layerAt = draw.indexOf("this.edgeLayer.append(layer)");
  assert.ok(lastLine > -1 && layerAt > lastLine, "the layer of the seen labels is put in after the groups of the lines are all in it: later in the document is on top in SVG");
  const copy = draw.slice(draw.indexOf('svg("g", { class: `ge-mapline-labels__item'), draw.indexOf("shown.push(copy)"));
  assert.ok(!/ge-mapline[ `"]|data-mapping-(from|to|label)|tabindex|role/.test(copy.replace(/ge-mapline-labels__item|ge-mapline__shown|ge-mapline__glyph/g, "")), "the copy is no `.ge-mapline`, has no data of the line but its id, no role and no focus");
  assert.match(draw, /"aria-hidden": "true"/);
  const css = readFileSync(new URL("../../openartifact/static/css/editor.css", import.meta.url), "utf8");
  assert.match(css, /\.ge-mapline-labels__item \{ pointer-events: none;/, "the copy takes no pointer: hit-testing is the one of the pill in the group");
  assert.match(css, /\.ge-mapline__label \{ opacity: 0; \}/, "the pill in the group is not seen (opacity, not visibility: the tests read its visibility and its text)");
});
