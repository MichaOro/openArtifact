import test from "node:test";
import assert from "node:assert/strict";
import { GRID, gridRoute } from "../../openartifact/static/js/editor/mapping-grid-router.js";

// The grid router of the Mapping tab (mapping-grid-router.js, ADR-181 addendum 3) is pure: the two ends of a line, the cards, the lines that are drawn already in, the corners of a way out.

const RULES = { first: 24, step: 12, clear: 6, near: 5.5, minBand: 12 };
const rect = (x, y, width = 250, height = 84, own = false) => ({ x0: x, y0: y, x1: x + width, y1: y + height, own });
/** A line that leaves the right side of a card at (x, y) and arrives at the left side of another at (x2, y2). */
const across = (start, end) => ({ start: { x: start[0], y: start[1], nx: 1, ny: 0 }, end: { x: end[0], y: end[1], nx: -1, ny: 0 } });
const near = (a, b, margin = 1e-6) => Math.abs(a - b) < margin;
/** Every piece of the way runs along an axis. */
const orthogonal = (corners) => corners.slice(1).every((p, i) => near(p.x, corners[i].x) || near(p.y, corners[i].y));
const bends = (corners) => Math.max(0, corners.length - 2);
/** Does a piece of the way run through the card, `pad` round it? (The pieces are axis-aligned: an exact test.) */
const through = (corners, r, pad) =>
  corners.slice(1).some((p, i) => {
    const q = corners[i];
    return Math.max(p.x, q.x) > r.x0 - pad && Math.min(p.x, q.x) < r.x1 + pad && Math.max(p.y, q.y) > r.y0 - pad && Math.min(p.y, q.y) < r.y1 + pad;
  });
/** The points of a straight line (a point every 2 units), as another line that is drawn already. */
const horizontal = (y, x0, x1, source = "other") => ({ points: Array.from({ length: Math.round((x1 - x0) / 2) + 1 }, (_, i) => ({ x: x0 + 2 * i, y })), source });

/** The cards of the nested case: the line leaves `a` at the right and must arrive at the left of `d`. A card `c` stands 20 units from `a` (the straight piece out of `a` and the way up along `a` are shut: a detour that
 * leaves a card by a piece of 16 units and runs in one channel has no room), and `d` stands 10 units to the right of the end of `c`, so a piece that comes up along `d` runs along `c`. */
const nested = () => ({
  ...across([530, 364], [810, 114]),
  cards: [rect(280, 310, 250, 84, true), rect(1050, 200), rect(550, 180), rect(810, 60, 250, 84, true)],
  rules: RULES,
  source: "a",
});

test("with nothing in the way a line runs straight: two corners, no bend", () => {
  const found = gridRoute({ ...across([250, 100], [600, 100]), cards: [rect(0, 58, 250, 84, true), rect(600, 58, 250, 84, true)], rules: RULES, source: "a" });
  assert.deepEqual(found.corners, [{ x: 250, y: 100 }, { x: 600, y: 100 }]);
});

test("a way with several bends: round the cards of the nested case, orthogonal, leaving and arriving straight, no point nearer than the clearance to a card that is not its own", () => {
  const request = nested();
  const { corners } = gridRoute(request);
  assert.ok(corners, "a way exists");
  assert.ok(bends(corners) >= 4, `${bends(corners)} bends: more than one run`);
  assert.ok(orthogonal(corners));
  assert.deepEqual([corners[0], corners[corners.length - 1]], [{ x: 530, y: 364 }, { x: 810, y: 114 }]);
  assert.ok(corners[1].y === 364 && corners[1].x > 530, "out of the right side of its card by a straight piece");
  const last = corners[corners.length - 2];
  assert.ok(last.y === 114 && last.x < 810, "into the left side of its card by a straight piece");
  for (const card of request.cards.filter((r) => !r.own)) assert.equal(through(corners, card, RULES.clear - 0.01), false);
  for (const card of request.cards.filter((r) => r.own)) assert.equal(through(corners, card, -0.01), false, "a run does not enter a card it joins");
});

/** The runs of a way (the pieces longer than `min`), with the stretch each covers: `{at, from, to, axis}` where `axis` is the axis the run goes along. */
function runsOf(corners, min = 40) {
  return corners
    .slice(1)
    .map((p, i) => {
      const q = corners[i];
      if (near(p.y, q.y)) return { axis: "x", at: p.y, from: Math.min(p.x, q.x), to: Math.max(p.x, q.x) };
      return { axis: "y", at: p.x, from: Math.min(p.y, q.y), to: Math.max(p.y, q.y) };
    })
    .filter((run) => run.to - run.from > min);
}

/** How far a run lies from the nearest edge of a card that is not its own and stands beside it (the card's extent meets the run's). */
function clearanceOf(run, cards) {
  const gaps = cards
    .filter((r) => !r.own)
    .flatMap((r) => {
      const [along, across] = run.axis === "x" ? [[r.x0, r.x1], [r.y0, r.y1]] : [[r.y0, r.y1], [r.x0, r.x1]];
      return run.from < along[1] && run.to > along[0] ? across.map((edge) => Math.abs(edge - run.at)) : [];
    });
  return gaps.length ? Math.min(...gaps) : Infinity;
}

test("the runs lie where a detour in a channel lies: none nearer a card than the first lane (24 units), the first lane at exactly that distance", () => {
  const request = nested();
  const { corners } = gridRoute(request);
  const clearances = runsOf(corners).map((run) => clearanceOf(run, request.cards));
  assert.ok(clearances.every((c) => c >= RULES.first - 1e-6), `no run beside a card nearer than the first lane: ${clearances}`);
  assert.ok(clearances.some((c) => near(c, RULES.first)), `a run on the first lane: ${clearances}`);
});

test("a second line that runs the same way, with the first drawn already, takes the next track, a lane further out: no run of it beside a run of the first nearer than a lane", () => {
  const request = nested();
  const first = gridRoute(request);
  const points = [];
  first.corners.slice(1).forEach((p, i) => {
    const q = first.corners[i];
    const count = Math.max(1, Math.round(Math.hypot(p.x - q.x, p.y - q.y) / 2));
    for (let k = 0; k < count; k += 1) points.push({ x: q.x + ((p.x - q.x) * k) / count, y: q.y + ((p.y - q.y) * k) / count });
  });
  points.push(first.corners[first.corners.length - 1]);
  const second = gridRoute({ ...request, start: { ...request.start, y: 378 }, end: { ...request.end, y: 128 }, source: "b", others: [{ points, source: "a" }] });
  assert.ok(second.corners && orthogonal(second.corners));
  for (const a of runsOf(first.corners, 12)) {
    for (const b of runsOf(second.corners, 12)) {
      const meet = a.axis === b.axis && Math.min(a.to, b.to) - Math.max(a.from, b.from) > RULES.near;
      assert.ok(!meet || Math.abs(a.at - b.at) >= RULES.step - 1e-6, `two runs ${a.at} and ${b.at} lie nearer than a lane and meet`);
    }
  }
});

test("a line does not run beside another: no long run lies on the track of a line that is drawn already", () => {
  const request = { ...across([250, 112], [850, 112]), cards: [rect(0, 70, 250, 84, true), rect(850, 70, 250, 84, true), rect(400, 170, 100, 60)], rules: RULES, source: "b" };
  const onTop = gridRoute({ ...request, others: [horizontal(112, 250, 850, "a")] }).corners; // one on the very same track: it is never shared
  assert.ok(onTop && onTop.length > 2);
  assert.ok(onTop.slice(1).every((p, i) => !(near(p.y, onTop[i].y) && near(p.y, 112) && Math.abs(p.x - onTop[i].x) > 40)), "no long run on the track of the other line");
});

test("lines of one source may lie nearer than a lane (a bundle), lines of different sources keep away from lying so where another track is as short", () => {
  // a line of source "a" lies at y 104, ours leaves at y 112: 8 apart. A card whose edge gives a track at 124 is there for the line of another source, the line of the same source stays
  const request = { ...across([250, 112], [850, 112]), cards: [rect(0, 70, 250, 84, true), rect(850, 70, 250, 84, true), rect(500, 148, 100, 60)], rules: RULES };
  const longest = (corners) => runsOf(corners).filter((run) => run.axis === "x").sort((a, b) => b.to - b.from - (a.to - a.from))[0];
  const same = gridRoute({ ...request, source: "a", others: [horizontal(104, 250, 850, "a")] }).corners;
  const other = gridRoute({ ...request, source: "b", others: [horizontal(104, 250, 850, "a")] }).corners;
  assert.equal(longest(same).at, 112, "of one source: straight on, 8 under the other line");
  assert.notEqual(longest(other).at, 112, "of another source: the run does not lie 8 from the other line");
  assert.ok(Math.abs(longest(other).at - 104) >= RULES.step - 1e-6, `a lane away: ${longest(other).at}`);
});

test("a card with a wall right in front of its side has no way out: none, with the reason", () => {
  const request = { ...across([250, 100], [900, 100]), cards: [rect(0, 58, 250, 84, true), rect(900, 58, 250, 84, true), rect(256, -400, 30, 900)], rules: RULES, source: "a" };
  const found = gridRoute(request);
  assert.equal(found.corners, undefined, "a wall 6 units from the card: no room to leave it");
  assert.equal(found.reason, "none");
});

test("a way that would be a loop round half the graph is not taken: the line is as long as 3 times the distance of its ends and a little more, at most", () => {
  // two cards that touch, the line from the right side of the first to the left side of the second would have to go round both
  const request = { ...across([250, 100], [240, 100]), cards: [rect(0, 58, 250, 84, true), rect(240, 58, 250, 84, true)], rules: RULES, source: "a" };
  const found = gridRoute(request);
  assert.equal(found.corners, undefined, "no way: the end lies in the way out");
});

test("the same question gives the same answer: whatever order the cards and the lines come in, and whether it was asked before or not", () => {
  const request = { ...nested(), others: [horizontal(300, 0, 900, "x"), horizontal(412, 0, 900, "y")] };
  const first = gridRoute(request);
  const again = gridRoute(request);
  const turned = gridRoute({ ...request, cards: [...request.cards].reverse(), others: [...request.others].reverse() });
  assert.deepEqual(again, first);
  assert.deepEqual(turned.corners, first.corners);
  assert.ok(first.corners);
});

test("a meter that is used up stops the search; a search is charged what it cost, the same whether it was worked out now or before", () => {
  const request = nested();
  const [one, two] = [{ left: 100000 }, { left: 100000 }];
  assert.ok(gridRoute(request, one).corners);
  assert.ok(gridRoute(request, two).corners); // the second answer comes from what was kept
  assert.ok(one.left < 100000);
  assert.equal(one.left, two.left);
  const spent = gridRoute(request, { left: 0 });
  assert.deepEqual([spent.corners, spent.reason], [undefined, "budget"]);
  assert.ok(GRID.TOTAL > 0 && GRID.BUDGET > 0);
});

test("a question that was asked before in the same drawing has its answer again and costs nothing: the later rounds of the model do not spend the budget of the first", () => {
  const request = nested();
  const meter = { left: 100000, answers: new Map() };
  const first = gridRoute(request, meter);
  const spent = 100000 - meter.left;
  assert.ok(first.corners && spent > 0, "the first search is charged");
  const again = gridRoute(request, meter);
  assert.deepEqual(again.corners, first.corners);
  assert.equal(meter.left, 100000 - spent, "the same question again costs nothing");
  // even when the budget is used up by then: what was answered is answered
  meter.left = 0;
  assert.deepEqual(gridRoute(request, meter).corners, first.corners);
  // a question that is another one (the ends are not the same) is charged, and with the budget gone is not begun
  const other = { ...request, end: { ...request.end, y: 120 } };
  assert.equal(gridRoute(other, meter).reason, "budget");
});

test("a line that is free and shorter than the stroke it is pressed with is wide is not crossed where a way round costs less than the crossing: its middle stays free to press", () => {
  // a short line (40 units) stands across the straight way; a card above gives a track at 100 that passes over its top
  const request = { ...across([250, 112], [850, 112]), cards: [rect(0, 70, 250, 84, true), rect(850, 70, 250, 84, true), rect(400, 148, 100, 60), rect(400, 16, 100, 60)], rules: RULES, source: "a" };
  const upright = { points: Array.from({ length: 21 }, (_, i) => ({ x: 600, y: 104 + 2 * i })), source: "b" };
  const crossed = gridRoute({ ...request, others: [upright] }).corners;
  const kept = gridRoute({ ...request, others: [{ ...upright, short: true }] }).corners;
  assert.ok(crossed && kept);
  const crosses = (corners) => runsOf(corners).some((run) => run.axis === "x" && run.at >= 104 && run.at <= 144 && run.from < 600 && run.to > 600);
  assert.equal(crosses(crossed), true, "an ordinary line is crossed where that is shortest");
  assert.equal(crosses(kept), false, "a short line is not crossed in its middle");
});
