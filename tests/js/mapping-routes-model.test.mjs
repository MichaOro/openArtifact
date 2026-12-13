import test from "node:test";
import assert from "node:assert/strict";
import { mappingPath } from "../../openartifact/static/js/editor/geometry.js";
import { HEADER } from "../../openartifact/static/js/editor/node-types.js";
import { MAPPING_LANE, ROUTE, channelCandidates, routeMapping, routesOf, sidesOf } from "../../openartifact/static/js/editor/mapping-routes-model.js";

// The router of the Mapping tab (mapping-routes-model.js) is pure: lines, the rectangles of the cards and the frames of the stages in, a route for every line out.

const card = (x, y, width = 250, height = 84) => ({ x, y, width, height });
const cards = (spec) => new Map(Object.entries(spec));
const line = (from, to, width = 40) => ({ id: `${from}>${to}`, from, to, width });
/** The points of a route that lie inside a box, `pad` round it. */
const inside = (route, box, pad = 0) => route.points.filter((p) => p.x > box.x - pad && p.x < box.x + box.width + pad && p.y > box.y - pad && p.y < box.y + box.height + pad);
const numbers = (d) => d.match(/-?\d+(?:\.\d+)?(?:e-?\d+)?/gi).map(Number);
const distance = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
const overlapping = (a, b) => Math.abs(a.x - b.x) < (a.width + b.width) / 2 && Math.abs(a.y - b.y) < (a.height + b.height) / 2;

/** The example graph of the concept (and of the mocks): eight cards in two rows, a stage "Build" round four of them, ten lines. */
function example() {
  const place = { Plan: [24, 96], Compile: [416, 96], Test: [730, 96], Ship: [1100, 96], Draft: [24, 250], Lint: [416, 250], Package: [730, 250], Notify: [1100, 250] };
  const boxes = cards(Object.fromEntries(Object.entries(place).map(([name, [x, y]]) => [name, card(x, y)])));
  const frames = new Map([["Build", { x: 360, y: 40, width: 676, height: 350 }]]);
  const pairs = [["Plan", "Compile", "spec"], ["Compile", "Test", "binary, log"], ["Test", "Compile", "retries"], ["Plan", "Ship", "version"], ["Draft", "Lint", "notes"], ["Lint", "Package", "report"], ["Test", "Package", "result"], ["Ship", "Draft", "tag"], ["Test", "Notify", "status"], ["Draft", "Build", "branch"]];
  const lines = pairs.map(([from, to, label]) => line(from, to, Math.max(18, label.length * 6.5 + 14)));
  return { boxes, frames, lines };
}

test("a line that is free is the curve of mappingPath, as it always was drawn", () => {
  const [a, b] = [card(0, 0), card(500, 40)];
  const route = routeMapping([line("a", "b")], cards({ a, b })).get("a>b");
  assert.equal(route.mode, "free");
  assert.equal(route.d, mappingPath(a, b, { offset: MAPPING_LANE }).d);
  assert.equal(route.channel, null);
  assert.equal(route.lane, null);
});

test("a free line leaves the side that faces the other card in every direction, like mappingPath", () => {
  const origin = card(400, 400);
  for (const other of [card(900, 380), card(0, 420), card(430, 0), card(380, 800)]) {
    const route = routeMapping([line("o", "x")], cards({ o: origin, x: other })).get("o>x");
    assert.equal(route.d, mappingPath(origin, other, { offset: MAPPING_LANE }).d, JSON.stringify(other));
    assert.deepEqual([route.startSide, route.endSide], [sidesOf(origin, other).start, sidesOf(origin, other).end]);
  }
});

test("a card in the way: the line goes round it, in a free channel, and no point of it is inside a foreign card", () => {
  const boxes = cards({ a: card(0, 200), b: card(400, 200), c: card(800, 200) });
  const route = routeMapping([line("a", "c")], boxes).get("a>c");
  assert.equal(route.mode, "detour");
  assert.equal(route.axis, "y");
  assert.ok(route.run < 200 - ROUTE.CLEAR || route.run > 284 + ROUTE.CLEAR, `the run ${route.run} is above or below the row`);
  assert.deepEqual(inside(route, boxes.get("b"), ROUTE.CLEAR), []);
  assert.ok(route.points.every((p) => Number.isFinite(p.x) && Number.isFinite(p.y)));
  // it leaves and arrives straight: out of the right side of a, into the left side of c, by the middle of the side
  assert.equal(route.start.x, 250);
  assert.equal(route.end.x, 800);
  assert.match(route.d, /Q/); // the corners are rounded
});

test("a card in the way of a line between cards one above the other: the detour runs in a column", () => {
  const boxes = cards({ a: card(200, 0), b: card(200, 300), c: card(200, 600) });
  const route = routeMapping([line("a", "c")], boxes).get("a>c");
  assert.equal(route.mode, "detour");
  assert.equal(route.axis, "x");
  assert.deepEqual([route.startSide, route.endSide], ["B", "T"]);
  assert.deepEqual(inside(route, boxes.get("b"), ROUTE.CLEAR), []);
});

test("the channel between two rows is the one chosen when there is one; the way round the graph when there is not", () => {
  const rows = cards({ a: card(0, 100), b: card(400, 100), c: card(800, 100), d: card(0, 400), e: card(400, 400) });
  const between = routeMapping([line("a", "c")], rows).get("a>c");
  assert.equal(between.mode, "detour");
  assert.ok(between.channel > 184 && between.channel < 400, `in the gap between the rows: ${between.channel}`);
  const alone = routeMapping([line("a", "c")], cards({ a: card(0, 100), b: card(400, 100), c: card(800, 100) })).get("a>c");
  assert.ok(alone.channel < 100 || alone.channel > 184, "round the row");
});

test("lines that meet on one side of a card have places of their own, at least 14 apart; a line alone keeps the place mappingPath gave it", () => {
  const boxes = cards({ a: card(0, 300), b: card(500, 0), c: card(500, 300), d: card(500, 600) });
  const routes = routeMapping([line("a", "b"), line("a", "c"), line("a", "d")], boxes);
  const starts = [...routes.values()].map((r) => r.start);
  for (const [i, p] of starts.entries()) for (const q of starts.slice(i + 1)) assert.ok(distance(p, q) >= ROUTE.SLOT - 1e-9, `${distance(p, q)} apart`);
  // ordered by where they go: the line to the higher card leaves higher
  assert.ok(routes.get("a>b").start.y < routes.get("a>c").start.y && routes.get("a>c").start.y < routes.get("a>d").start.y);
  const single = routeMapping([line("a", "b")], boxes).get("a>b");
  assert.equal(single.start.y, 342 + MAPPING_LANE); // the middle of the side and the lane of old
});

test("the two lines of a pair that address each other are 14 apart on both cards, the same side of the way as before", () => {
  const boxes = cards({ a: card(0, 0), b: card(500, 0) });
  const routes = routeMapping([line("a", "b"), line("b", "a")], boxes);
  const [there, back] = [routes.get("a>b"), routes.get("b>a")];
  assert.ok(Math.abs(there.start.y - back.end.y) >= ROUTE.SLOT - 1e-9);
  assert.ok(Math.abs(there.end.y - back.start.y) >= ROUTE.SLOT - 1e-9);
  assert.ok(there.start.y > back.end.y, "the line that goes right is below the one that comes back (the right-hand side of its way)");
  assert.equal(there.start.x, 250);
  assert.equal(back.start.x, 500);
});

test("two detours that run in one channel have lanes of their own, a lane apart, when their stretches meet", () => {
  const boxes = cards({ a: card(0, 100), b: card(400, 100), c: card(800, 100), d: card(0, 400), e: card(400, 400), f: card(800, 400) });
  const routes = routeMapping([line("a", "c"), line("d", "f")], boxes);
  const [one, two] = [routes.get("a>c"), routes.get("d>f")];
  // the first goes through the gap above the lower row from above, the second from below: they share the gap, so the lanes differ
  assert.equal(one.mode, "detour");
  assert.equal(two.mode, "detour");
  if (one.channel === two.channel) {
    assert.notEqual(one.lane, two.lane);
    assert.ok(Math.abs(one.run - two.run) >= ROUTE.LANE_STEP - 1e-9);
  }
  const same = cards({ a: card(0, 100), b: card(400, 100), c: card(800, 100), d: card(0, 400), e: card(400, 400), f: card(800, 400) });
  // a pair that addresses each other: each takes the shorter way for its own ends (the one that leaves lower goes through the gap below the row, the other round the row above it, see the distance rule), and
  // whether they share a channel or not their runs lie a lane apart at least
  const both = routeMapping([line("a", "c"), line("c", "a")], same);
  const [x, y] = [both.get("a>c"), both.get("c>a")];
  assert.ok(Math.abs(x.run - y.run) >= ROUTE.LANE_STEP - 1e-9, `the runs ${x.run} and ${y.run}`);
  if (x.channel === y.channel) assert.notEqual(x.lane, y.lane);
  // two lines that go the same way and cover stretches that meet share the channel the shorter way gives them, in lanes of their own, a lane apart
  const row = cards({ a: card(0, 100), b: card(300, 100), c: card(600, 100), d: card(900, 100), e: card(1200, 100) });
  const [first, second] = [routeMapping([line("a", "d"), line("b", "e")], row).get("a>d"), routeMapping([line("a", "d"), line("b", "e")], row).get("b>e")];
  assert.equal(first.channel, second.channel);
  assert.notEqual(first.lane, second.lane);
  assert.equal(Math.abs(first.run - second.run), ROUTE.LANE_STEP);
});

test("lines whose stretches do not meet may share a lane", () => {
  const boxes = cards({ a: card(0, 100), b: card(300, 100), c: card(600, 100), d: card(1400, 100), e: card(1700, 100), f: card(2000, 100) });
  const routes = routeMapping([line("a", "c"), line("d", "f")], boxes);
  const [one, two] = [routes.get("a>c"), routes.get("d>f")];
  assert.equal(one.channel, two.channel);
  assert.equal(one.lane, 0);
  assert.equal(two.lane, 0);
});

test("cards that overlap and no way round: the fallback, drawn as it always was, with numbers only", () => {
  // a wall above and one below the column right of "a": a detour out of a would have to cross it, so there is no way round
  const boxes = cards({ a: card(0, 200), b: card(100, 200), c: card(800, 200), wallUp: card(262, -2000, 40, 2190), wallDown: card(262, 294, 40, 2400), wallRight: card(780, -2000, 8, 2190) });
  const route = routeMapping([line("a", "c")], boxes).get("a>c");
  assert.equal(route.mode, "fallback");
  assert.ok(numbers(route.d).every(Number.isFinite));
  assert.ok(route.points.every((p) => Number.isFinite(p.x) && Number.isFinite(p.y)));
  assert.equal(route.lane, null);
  assert.ok(Number.isFinite(route.label.x) && Number.isFinite(route.label.y));
});

test("cards on top of each other, a card with no size, lines to nothing: still numbers only, and the lines that cannot be drawn are left out", () => {
  const boxes = cards({ a: card(0, 0), b: card(0, 0), c: card(0, 0, 0, 0), d: { x: Number.NaN, y: 0, width: 10, height: 10 } });
  const routes = routeMapping([line("a", "b"), line("b", "a"), line("a", "c"), line("a", "d"), line("a", "gone"), line("a", "a")], boxes);
  assert.deepEqual([...routes.keys()].sort(), ["a>b", "a>c", "b>a"]);
  for (const route of routes.values()) {
    assert.ok(numbers(route.d).every(Number.isFinite), route.id);
    assert.ok(route.points.every((p) => Number.isFinite(p.x) && Number.isFinite(p.y)), route.id);
    assert.ok(Number.isFinite(route.label.x) && Number.isFinite(route.label.y), route.id);
  }
});

test("a stage's header is not used: no run along its title band, no point in the name or the plus", () => {
  const stage = { x: 0, y: 0, width: 900, height: 300 };
  const frames = new Map([["s", stage]]);
  const inBand = (y) => y > stage.y - ROUTE.CLEAR && y < stage.y + HEADER + ROUTE.CLEAR;
  const zones = [{ x: 0, y: 0, width: ROUTE.TITLE_ZONE, height: HEADER }, { x: 900 - ROUTE.ADD_ZONE, y: 0, width: ROUTE.ADD_ZONE, height: HEADER }];
  // a row in the stage, 4 units short of a gap between the header and the cards: the only ways are round the stage; the pieces into the way above (at x 306 and 604) cross the header between the name and the plus, which is allowed
  const row = cards({ a: card(40, 60), b: card(330, 60), c: card(620, 60) });
  const above = routeMapping([line("a", "c")], row, { frames }).get("a>c");
  assert.equal(above.mode, "detour");
  assert.ok(!inBand(above.run), `the run at ${above.run} is not in the band of the header`);
  for (const zone of zones) assert.deepEqual(inside(above, zone), []);
  // the card left of the stage: the piece out of its side would cross the header inside the name, so the way above is not taken; the one under the cards is (the body of a stage is free: the run does not
  // go round the frame, it hugs the card it passes, see the distance rule)
  const outside = cards({ a: card(-250, 60), b: card(60, 60), c: card(400, 60) });
  const under = routeMapping([line("a", "c")], outside, { frames }).get("a>c");
  assert.equal(under.mode, "detour");
  assert.equal(under.run, 60 + 84 + ROUTE.FIRST_LANE, `the run at ${under.run} is under the card b, the clearance from its edge`);
  for (const zone of zones) assert.deepEqual(inside(under, zone), []);
  // a line that would be free but crosses the name and the plus is not free: it goes round, over the header or (the body of a stage is free, and the way is shorter) across the body under it
  const across = cards({ a: card(-300, -20), b: card(950, -20) });
  const direct = routeMapping([line("a", "b")], across, { frames }).get("a>b");
  assert.equal(direct.mode, "detour");
  assert.ok(!inBand(direct.run), `the run at ${direct.run} is not in the band of the header`);
  assert.equal(direct.run, stage.y + HEADER + ROUTE.CLEAR + (ROUTE.FIRST_LANE - ROUTE.CLEAR), "under the header, the clearance from it (the shorter way)");
  for (const zone of zones) assert.deepEqual(inside(direct, zone), [], "no point of the line in the name or the plus");
});

test("a line to a stage ends at its side, as at a card; the stage is no obstacle", () => {
  const stage = { x: 600, y: 0, width: 700, height: 400 };
  const boxes = cards({ a: card(0, 150), inner: card(700, 150) });
  const route = routeMapping([line("a", "s"), line("inner", "s")], boxes, { frames: new Map([["s", stage]]) });
  assert.equal(route.get("a>s").mode, "free");
  assert.equal(route.get("a>s").end.x, 600);
  assert.equal(route.get("a>s").end.y, 200 + MAPPING_LANE);
  assert.ok(numbers(route.get("inner>s").d).every(Number.isFinite));
});

test("deterministic: the same input gives the same output, whatever order the lines come in", () => {
  const { boxes, frames, lines } = example();
  const first = routeMapping(lines, boxes, { frames });
  const again = routeMapping(lines, boxes, { frames });
  assert.deepEqual([...again.entries()], [...first.entries()]);
  const reversed = routeMapping([...lines].reverse(), boxes, { frames });
  const shuffled = routeMapping([lines[3], lines[7], lines[0], lines[9], lines[1], lines[5], lines[2], lines[8], lines[4], lines[6]], boxes, { frames });
  for (const other of [reversed, shuffled]) for (const [id, route] of first) assert.deepEqual(other.get(id), route, id);
  // and nothing is kept between calls
  routeMapping([line("Plan", "Ship")], boxes, { frames });
  assert.deepEqual([...routeMapping(lines, boxes, { frames }).entries()], [...first.entries()]);
});

// ── the picture is the same however the graph is loaded ───────────────────────────

/** The example of the browser test (the cards are 250 x 104, the Trigger and the Complete lie below), the cards and lines named by `idOf` (a card's name -> the id it gets), the lines with the key the canvas gives them. */
function loaded(idOf = (name) => name, move = {}) {
  const place = { Plan: [24, 96], Compile: [416, 96], Test: [730, 96], Ship: [1100, 96], Draft: [24, 250], Lint: [416, 250], Package: [730, 250], Notify: [1100, 250] };
  const sizes = { Trigger: [500, 460, 160, 64], Complete: [800, 460, 160, 56] };
  const boxes = new Map([...Object.entries(place).map(([n, [x, y]]) => [n, card(x + (move[n]?.[0] ?? 0), y + (move[n]?.[1] ?? 0), 250, 104)]), ...Object.entries(sizes).map(([n, [x, y, w, h]]) => [n, card(x, y, w, h)])].map(([n, box]) => [idOf(n), box]));
  const frames = new Map([[idOf("Build"), { x: 360, y: 40, width: 676, height: 350 }]]);
  const pairs = [["Plan", "Compile", "output"], ["Compile", "Test", "output"], ["Test", "Compile", "condition"], ["Plan", "Ship", "version"], ["Draft", "Lint", "notes"], ["Lint", "Package", "report"], ["Test", "Package", "result"], ["Ship", "Draft", "tag"], ["Test", "Notify", "status"], ["Draft", "Build", "output"]];
  const lines = pairs.map(([from, to, segment]) => ({ id: `${idOf(from)}>${idOf(to)}`, key: [from, to, segment].join("\u0001"), from: idOf(from), to: idOf(to), width: Math.max(18, segment.length * 6.5 + 14), logical: `${from}>${to}` }));
  return { boxes, frames, lines };
}

/** Per logical line (its two card names), what the router says of it that is not an id. */
function picture(scene, order = (lines) => lines) {
  const { boxes, frames, lines } = scene;
  const routes = routeMapping(order(lines), boxes, { frames });
  return Object.fromEntries(lines.map((l) => {
    const { id, from, to, ...rest } = routes.get(l.id);
    return [l.logical, rest];
  }));
}

/** A small deterministic shuffle (the same numbers on every run). */
function shuffled(list, seed) {
  const out = [...list];
  let state = seed;
  for (let i = out.length - 1; i > 0; i -= 1) {
    state = (state * 1664525 + 1013904223) % 4294967296;
    const j = state % (i + 1);
    [out[i], out[j]] = [out[j], out[i]];
  }
  return out;
}

test("the picture of a graph does not depend on the ids of its lines and cards, nor on the order the lines come in: every tie is broken by what stays the same when the graph is loaded again", () => {
  const names = ["Plan", "Compile", "Test", "Ship", "Draft", "Lint", "Package", "Notify", "Trigger", "Complete", "Build"];
  const first = picture(loaded());
  assert.equal(Object.keys(first).length, 10);
  // the same graph with other ids (as a new run, a copy or an import has them: here the ids sort in an order of their own), the lines handed over in another order: the same paths, places, lanes and label places per line
  for (let seed = 1; seed <= 12; seed += 1) {
    const ids = Object.fromEntries(shuffled(names, seed).map((name, i) => [name, `${(i * 7919 + seed * 104729) % 100003}-${name.length}`]));
    const again = picture(loaded((name) => ids[name]), (lines) => shuffled(lines, seed * 31));
    assert.deepEqual(again, first, `ids ${JSON.stringify(ids)}`);
  }
  // the same when the graph is not as it was laid out: a card has been moved
  const moved = picture(loaded((name) => name, { Ship: [-60, 90] }));
  for (let seed = 1; seed <= 6; seed += 1) {
    const ids = Object.fromEntries(shuffled(names, seed + 100).map((name, i) => [name, `c${(i * 6151 + seed * 7727) % 99991}`]));
    assert.deepEqual(picture(loaded((name) => ids[name], { Ship: [-60, 90] }), (lines) => shuffled(lines, seed)), moved);
  }
  // a line with no key (a caller that does not give one) is broken by the places of its cards: the same
  const keyless = (scene) => ({ ...scene, lines: scene.lines.map(({ key, ...line }) => line) });
  const bare = picture(keyless(loaded()));
  const ids = Object.fromEntries(names.map((name, i) => [name, `z${names.length - i}`]));
  assert.deepEqual(picture(keyless(loaded((name) => ids[name])), (lines) => [...lines].reverse()), bare);
});

test("of two lines that cover the same stretch of one channel the one whose ends lie higher takes the higher lane, whatever their ids", () => {
  // a line that comes down at both ends (Plan to Ship) stays above one that goes on down at one of them (Ship to Draft): they cross nowhere
  for (const [one, two] of [["a", "b"], ["b", "a"]]) {
    const { boxes, frames, lines } = loaded((name) => (name === "Plan" ? one + name : name === "Ship" ? two + name : name));
    const routes = routeMapping(lines, boxes, { frames });
    const [u, z] = [routes.get(lines.find((l) => l.logical === "Plan>Ship").id), routes.get(lines.find((l) => l.logical === "Ship>Draft").id)];
    assert.equal(u.channel, z.channel);
    assert.ok(u.run < z.run, `${u.run} above ${z.run}`);
  }
});

/** The measure of the browser test: of two lines, how many units of the one are nearer than 5 to the other in nearly the same direction (a crossing is no stretch side by side). */
function alongside(a, b) {
  const direction = (points, i) => {
    const [p, q] = [points[Math.max(i - 1, 0)], points[Math.min(i + 1, points.length - 1)]];
    const size = Math.hypot(q.x - p.x, q.y - p.y) || 1;
    return { x: (q.x - p.x) / size, y: (q.y - p.y) / size };
  };
  let units = 0;
  a.points.forEach((p, i) => {
    const t = direction(a.points, i);
    if (b.points.some((q, j) => distance(p, q) < 5 && Math.abs(t.x * direction(b.points, j).x + t.y * direction(b.points, j).y) > 0.94)) units += ROUTE.STEP;
  });
  return units;
}

test("no two lines run side by side for more than 24 units in the example of the browser test, whichever ids it has, at rest and with a card moved: a run keeps off the line that ends in a card beside its channel", () => {
  const names = ["Plan", "Compile", "Test", "Ship", "Draft", "Lint", "Package", "Notify", "Trigger", "Complete", "Build"];
  for (const move of [{}, { Ship: [-60, 90] }, { Ship: [-30, 45] }]) {
    for (let seed = 0; seed < 6; seed += 1) {
      const ids = Object.fromEntries(shuffled(names, seed + 7).map((name, i) => [name, `${(i * 7919 + seed * 104729) % 100003}`]));
      const { boxes, frames, lines } = loaded((name) => ids[name], move);
      const routes = [...routeMapping(lines, boxes, { frames }).values()];
      assert.equal(routes.filter((r) => r.mode === "fallback").length, 0);
      for (const [i, a] of routes.entries()) for (const b of routes.slice(i + 1)) assert.ok(alongside(a, b) <= 24, `${move.Ship ?? "rest"}: ${lines.find((l) => l.id === a.id).logical} and ${lines.find((l) => l.id === b.id).logical} run side by side for ${alongside(a, b)} units`);
    }
  }
});

// ── the distance rule: a detour hugs what it goes round ───────────────────────────

test("the first lane of a channel lies the clearance from the edge of the cards it passes, and the lanes follow a lane apart, with no empty band between them", () => {
  const row = cards({ a: card(0, 100), b: card(300, 100), c: card(600, 100), d: card(900, 100), e: card(1200, 100) });
  const bottom = 100 + 84;
  const one = routeMapping([line("a", "d")], row).get("a>d");
  assert.equal(one.mode, "detour");
  assert.equal(one.run, bottom + ROUTE.FIRST_LANE);
  assert.equal(one.channel, bottom + ROUTE.FIRST_LANE); // the channel is told by its first lane
  // three lines that cover meeting stretches: three lanes, the first at the clearance, each next one a lane further out and none further than that
  const three = routeMapping([line("a", "e"), line("b", "d"), line("a", "d")], row);
  const runs = [...three.values()].map((r) => r.run).sort((x, y) => x - y);
  assert.deepEqual(runs, [0, 1, 2].map((k) => bottom + ROUTE.FIRST_LANE + k * ROUTE.LANE_STEP));
  // and the same above the row, for a line that leaves by the upper half: the cheaper side is the one that is nearer its ends
  const high = cards({ a: card(0, 100, 250, 200), b: card(400, 100, 250, 200), c: card(800, 100, 250, 200) });
  const above = routeMapping([{ id: "up", from: "c", to: "a", width: 40 }], high).get("up");
  assert.ok(above.run === 100 - ROUTE.FIRST_LANE || above.run === 300 + ROUTE.FIRST_LANE, `the run at ${above.run} is the clearance from the row`);
});

test("a way round follows the cards between the two ends of the line, not the bounding box of the graph: a card far away, or a frame, does not push the run out", () => {
  const row = { a: card(0, 100), b: card(400, 100), c: card(800, 100) };
  const alone = routeMapping([line("a", "c")], cards(row)).get("a>c");
  const far = cards({ ...row, tool: card(150, 1400, 200, 60), later: card(2600, -900), stage: card(-700, 600) });
  const crowded = routeMapping([line("a", "c")], far, { frames: new Map([["frame", { x: -900, y: 1700, width: 3000, height: 500 }]]) }).get("a>c");
  assert.equal(alone.mode, "detour");
  assert.equal(crowded.mode, "detour");
  assert.equal(crowded.run, alone.run);
  assert.equal(alone.run, 100 + 84 + ROUTE.FIRST_LANE);
  assert.equal(crowded.length, alone.length);
});

test("a stage is no obstacle for a line that ends inside it, and the shorter way wins: between two stages of different height past a card the run hugs the card, it does not go under the frames", () => {
  // the picture the owner sent: Refine (in a low stage) to Gap (in a tall one), a router card between them; the way under the taller frame is 220 units from the cards and twice as long
  const frames = new Map([["A", { x: 0, y: 0, width: 372, height: 244 }], ["B", { x: 830, y: -46, width: 372, height: 392 }]]);
  const boxes = cards({ refine: card(62, 66, 250, 80), router: card(470, 56, 275, 92), gap: card(886, 70, 250, 80) });
  const route = routeMapping([line("refine", "gap"), line("refine", "router")], boxes, { frames }).get("refine>gap");
  assert.equal(route.mode, "detour");
  assert.equal(route.run, 56 + 92 + ROUTE.FIRST_LANE, "just under the router");
  assert.ok(route.run < 346, "not under the taller frame (it ends at 346)");
  assert.ok(route.length < 700, `the way is short: ${route.length}`);
  for (const name of ["refine", "router", "gap"]) assert.deepEqual(inside(route, boxes.get(name), name === "router" ? ROUTE.CLEAR - 0.01 : -1), []);
});

test("in a wide gap between two rows the lanes start at the side the lines come from, and the middle of the gap stays empty", () => {
  const boxes = cards({ a: card(0, 100), b: card(400, 100), c: card(800, 100), d: card(0, 700), e: card(400, 700), f: card(800, 700) });
  const routes = routeMapping([line("a", "c"), line("f", "d")], boxes); // (the second leaves a little above the middle of its card: the gap is its shorter way)
  const [upper, lower] = [routes.get("a>c"), routes.get("f>d")];
  assert.equal(upper.run, 100 + 84 + ROUTE.FIRST_LANE, "under the upper row");
  assert.equal(lower.run, 700 - ROUTE.FIRST_LANE, "over the lower row");
  assert.ok(Math.abs(upper.run - 442) > 100 && Math.abs(lower.run - 442) > 100, "the middle of the gap (442) is empty");
});

test("a narrow gap keeps the lanes in the middle of it, as before: the room is shared out when the lanes need it", () => {
  const boxes = cards({ a: card(0, 100), b: card(400, 100), c: card(800, 100), d: card(0, 250), e: card(400, 250), f: card(800, 250) });
  const routes = routeMapping([line("a", "c"), line("f", "d")], boxes);
  const [upper, lower] = [routes.get("a>c"), routes.get("f>d")];
  assert.ok(upper.mode === "detour" && lower.mode === "detour");
  for (const route of [upper, lower]) assert.ok(route.run > 184 + ROUTE.CLEAR - 1e-9 && route.run < 250 - ROUTE.CLEAR + 1e-9, `the run at ${route.run} lies in the gap`);
});

test("the runs of two channels that lie in one place are a lane apart as well", () => {
  // the way just under the row for a line that passes the row only, and the gap a longer line goes through, are one place: the later one is moved on
  const boxes = cards({ a: card(0, 100), b: card(400, 100), c: card(800, 100), d: card(1200, 100), g: card(400, 600), h: card(800, 600) });
  const routes = routeMapping([line("a", "c"), line("b", "d"), line("a", "d")], boxes);
  const runs = [...routes.values()].filter((r) => r.mode === "detour").map((r) => r.run).sort((x, y) => x - y);
  for (let i = 1; i < runs.length; i += 1) assert.ok(runs[i] - runs[i - 1] >= ROUTE.LANE_STEP - 1e-9 || runs[i] === runs[i - 1] === false, `${runs.join(", ")}`);
});

test("the example graph: two of ten lines detour, none runs through a card, no two lines end in one point", () => {
  const { boxes, frames, lines } = example();
  const routes = routeMapping(lines, boxes, { frames });
  assert.deepEqual([...routes.values()].filter((r) => r.mode === "detour").map((r) => r.id).sort(), ["Plan>Ship", "Ship>Draft"]);
  assert.equal([...routes.values()].filter((r) => r.mode === "fallback").length, 0);
  for (const route of routes.values()) {
    for (const [name, box] of boxes) {
      const own = name === route.from || name === route.to;
      assert.deepEqual(inside(route, box, own ? -1 : ROUTE.CLEAR - 0.01), [], `${route.id} in ${name}`);
    }
  }
  const ends = [...routes.values()].flatMap((r) => [["start", r.start, r.id], ["end", r.end, r.id]]);
  for (const [i, [, p, id]] of ends.entries()) for (const [, q, other] of ends.slice(i + 1)) if (id !== other) assert.ok(distance(p, q) >= 10, `${id} and ${other} end ${distance(p, q)} apart`);
  // no two lines run side by side: of two lines, fewer than 24 units of the one are nearer than 5 to the other (they meet at a card, and cross)
  const list = [...routes.values()];
  for (const [i, a] of list.entries()) {
    for (const b of list.slice(i + 1)) {
      const near = a.points.filter((p) => b.points.some((q) => distance(p, q) < 5)).length * ROUTE.STEP;
      assert.ok(near <= 24, `${a.id} and ${b.id} run together for ${near} units`);
    }
  }
  // at the end by the left column the one line comes down out of Plan and the other goes down into Draft: their straight pieces lie in different columns, not on each other
  const columnAt = (route, y) => route.points.filter((p) => p.x < 600).reduce((best, p) => (Math.abs(p.y - y) < Math.abs(best.y - y) ? p : best)).x;
  const [down, into] = [routes.get("Plan>Ship"), routes.get("Ship>Draft")];
  assert.ok(Math.abs(columnAt(down, down.run - 20) - columnAt(into, into.run + 20)) >= ROUTE.SEPARATION, "the pieces share a column");
  // the two detours share the channel between the rows and have lanes of their own
  const [one, two] = [routes.get("Plan>Ship"), routes.get("Ship>Draft")];
  assert.equal(one.channel, two.channel);
  assert.notEqual(one.lane, two.lane);
});

test("labels: none over another, none over a card where a place beside the cards exists, each on its line where the gap is wide", () => {
  const { boxes, frames, lines } = example();
  const routes = [...routeMapping(lines, boxes, { frames }).values()];
  for (const [i, a] of routes.entries()) {
    for (const b of routes.slice(i + 1)) assert.ok(!overlapping(a.label, b.label), `${a.id} and ${b.id}`);
  }
  // a wide gap: the label sits on the line and clear of both cards
  const wide = cards({ a: card(0, 0), b: card(500, 0) });
  const route = routeMapping([line("a", "b", 100)], wide).get("a>b");
  assert.equal(route.label.beside, false);
  assert.equal(route.label.overCard, false);
  assert.ok(Math.min(...route.points.map((p) => distance(p, route.label))) < 1.5, "on its line");
  assert.ok(route.label.x - 50 >= 250 + 3 && route.label.x + 50 <= 500 - 3);
  // the narrow gap of the default layout: the label may reach over the edge of a card (the owner's decision), and says so
  const narrow = cards({ a: card(0, 0), b: card(314, 0) });
  const over = routeMapping([line("a", "b", 100)], narrow).get("a>b");
  assert.equal(over.label.overCard, true);
});

test("a label keeps off the other lines where a free place exists, and off the ends of its own line", () => {
  const boxes = cards({ a: card(0, 0), b: card(600, 0), c: card(0, 300), d: card(600, 300) });
  const lines = [line("a", "b", 60), line("c", "d", 60), line("a", "d", 60), line("c", "b", 60)];
  const routes = [...routeMapping(lines, boxes).values()];
  for (const route of routes) {
    const { label } = route;
    const rect = { x: label.x - label.width / 2, y: label.y - label.height / 2, width: label.width, height: label.height };
    for (const other of routes) {
      if (other === route) continue;
      assert.deepEqual(inside(other, rect, 0), [], `the label of ${route.id} lies on ${other.id}`);
    }
    for (const end of [route.start, route.end]) assert.ok(!(end.x > rect.x && end.x < rect.x + rect.width && end.y > rect.y && end.y < rect.y + rect.height), `${route.id} label on its own end`);
  }
});

test("the extension point: the step that finds channels can be replaced, and the rest (places, checks, labels) stays", () => {
  const boxes = cards({ a: card(0, 200), b: card(400, 200), c: card(800, 200) });
  const none = routeMapping([line("a", "c")], boxes, { candidates: () => [] }).get("a>c");
  assert.equal(none.mode, "fallback"); // blocked, and no way offered: today's picture
  const mine = routeMapping([line("a", "c")], boxes, { candidates: (found, nominal) => [{ key: "mine", axis: "y", anchor: nominal.s.y - 150, outer: null, lo: -1e9, hi: 1e9 }] }).get("a>c");
  assert.equal(mine.mode, "detour");
  assert.equal(mine.channel, 242 - 150 + MAPPING_LANE);
});

test("routesOf: the routes that start or end at a card", () => {
  const { boxes, frames, lines } = example();
  const routes = routeMapping(lines, boxes, { frames });
  assert.deepEqual(routesOf(routes, "Compile").map((r) => r.id).sort(), ["Compile>Test", "Plan>Compile", "Test>Compile"]);
  assert.deepEqual(routesOf(routes, "nothing"), []);
});

test("nothing is kept apart from the arguments: no lines, no cards, and no frames are answers too", () => {
  assert.equal(routeMapping([], new Map()).size, 0);
  assert.equal(routeMapping(undefined, undefined).size, 0);
  assert.equal(routeMapping([line("a", "b")], new Map()).size, 0);
});

// ── stage 3: the way on a grid (ADR-181 addendum 3) ───────────────────────────────

/** Four cards that stand too close for a channel: `c` 20 units from the side of `a` and 10 from `d`, and a line from `a` to `d` has no channel it can leave by (the gap beside `a` is a column of 20 units, the one in front of
 * `d` of 10): the way is up beside `c`, 24 units from it, and over it into `d`, with a jog where the first piece meets the track beside `c` (more bends than a channel has). */
const nestedScene = () => cards({ a: card(280, 310), b: card(1050, 200), c: card(550, 180), d: card(810, 60) });
const CORNER = 12; // the radius of the rounded corners (geometry.js)
const foreign = (route, boxes, pad = 0) => [...boxes].filter(([id]) => id !== route.from && id !== route.to).flatMap(([id, box]) => (inside(route, box, pad).length ? [id] : []));

test("nested detours: a line the channels of stage 1 cannot find a way for gets one on the grid, and without the grid the same graph is the fallback of old", () => {
  const boxes = nestedScene();
  const lines = [line("a", "d")];
  const without = routeMapping(lines, boxes, { candidates: channelCandidates }).get("a>d");
  assert.equal(without.mode, "fallback", "the channels have no way: this is the case the grid is for");
  assert.equal(without.by, null);
  const route = routeMapping(lines, boxes).get("a>d");
  assert.equal(route.mode, "detour");
  assert.equal(route.by, "grid");
  assert.equal(route.channel, null, "a way on the grid is no channel");
  assert.deepEqual(foreign(route, boxes, ROUTE.CLEAR - 0.01), [], "no point of it in a card that is not its own, nor nearer than the clearance");
  assert.deepEqual([...inside(route, boxes.get("a")), ...inside(route, boxes.get("d"))], [], "nor in the cards it joins");
  // it is the same kind of route as ever: out of the side that faces the way, numbers only, ends where `start` and `end` say, and the label on it
  assert.deepEqual([route.startSide, route.endSide], ["R", "L"]);
  assert.ok(route.d.startsWith("M ") && !route.d.includes("NaN"));
  assert.deepEqual([route.points[0], route.points[route.points.length - 1]], [route.start, route.end]);
  assert.ok(route.length > 0 && route.label.width > 0);
  // the run beside `c` lies where the first lane of a channel lies: ROUTE.FIRST_LANE (24) from the edge of the card it passes
  // (a change of track right at the end of the card, a jog, may come nearer over the length of a corner: the stretch beside the card is looked at)
  const c = boxes.get("c");
  const gaps = route.points.filter((p) => p.y > c.y + CORNER && p.y < c.y + c.height - CORNER && p.x < c.x).map((p) => c.x - p.x);
  assert.ok(gaps.length > 20, "a run beside the card");
  assert.ok(Math.abs(Math.min(...gaps) - ROUTE.FIRST_LANE) < 1e-6, `the run beside the card lies on the first lane (${ROUTE.FIRST_LANE}): ${Math.min(...gaps)}`);
});

test("the way on the grid is no loop: it is no longer than a few times the distance of the two ends, however many bends it has", () => {
  const route = routeMapping([line("a", "d")], nestedScene()).get("a>d");
  const reach = Math.abs(route.start.x - route.end.x) + Math.abs(route.start.y - route.end.y);
  assert.ok(route.length < 3 * reach, `${route.length} for ends ${reach} apart`);
});

test("a case no way leads out of stays the fallback of old, with the grid as well: the grid finds no way through cards", () => {
  const boxes = cards({ A: card(0, 300), B: card(350, 300), C: card(700, 300), Above: card(150, 216), Below: card(150, 384) });
  const route = routeMapping([line("A", "C")], boxes).get("A>C");
  assert.equal(route.mode, "fallback");
  assert.equal(route.by, null);
  assert.ok(route.d.startsWith("M ") && !route.d.includes("NaN"));
});

test("a free line stays the curve of mappingPath, a line a channel can take stays in its channel: the grid is for what is left", () => {
  const { boxes, frames, lines } = example();
  const routes = routeMapping(lines, boxes, { frames });
  const by = Object.fromEntries([...routes.values()].map((r) => [r.id, r.by]));
  assert.deepEqual(Object.values(by).filter(Boolean), ["channel", "channel"], "the two detours of the example are channels: no line of it is on the grid");
  const same = routeMapping(lines, boxes, { frames, candidates: channelCandidates });
  for (const [id, route] of routes) assert.deepEqual([route.d, route.mode], [same.get(id).d, same.get(id).mode], id);
});

/** Lines that leave one card for three on its other side, and a line of another card in the way of both: two of the three need the grid and share their first stretch. */
function bundleScene(idOf = (name) => name) {
  const place = { a: [280, 310], c: [550, 180], d: [810, 120], e: [810, 224], f: [810, 16] };
  const boxes = new Map(Object.entries(place).map(([name, [x, y]]) => [idOf(name), card(x, y)]));
  const lines = [["a", "d"], ["a", "e"], ["a", "f"]].map(([from, to]) => ({ id: `${idOf(from)}>${idOf(to)}`, key: [from, to, "output"].join("\u0001"), from: idOf(from), to: idOf(to), width: 40, logical: `${from}>${to}` }));
  return { boxes, frames: new Map(), lines };
}

test("lines of one source on the grid: each has its place and its own line to press, and they may lie a lane apart on the way they share (a bundle), never on one track", () => {
  const { boxes, lines } = bundleScene();
  const routes = routeMapping(lines, boxes);
  const [d, e, f] = ["a>d", "a>e", "a>f"].map((id) => routes.get(id));
  assert.deepEqual([d.by, e.mode, f.by], ["grid", "free", "grid"], "two lines on the grid, the one that is free stays free");
  assert.deepEqual(foreign(d, boxes, ROUTE.CLEAR - 0.01).concat(foreign(f, boxes, ROUTE.CLEAR - 0.01)), []);
  // own places on the side of the card they leave: three, 14 apart or more
  const starts = [d, e, f].map((r) => r.start.y).sort((x, y) => x - y);
  assert.ok(starts.every((y, i) => !i || y - starts[i - 1] >= 14 - 1e-6), `places ${starts}`);
  assert.deepEqual([d, e, f].map((r) => r.slots.start.count), [3, 3, 3]);
  // the two lines on the grid share a stretch of their way a lane apart ...
  const within = (one, other, reach) => one.points.filter((p) => other.points.some((q) => distance(p, q) < reach)).length / one.points.length;
  assert.ok(within(d, f, 14) > 0.25, `the two lines of the one card go together for a good part of their way: ${within(d, f, 14).toFixed(2)}`);
  // ... and are never one on the other (a line of its own to press, to dim and to select): no run of 24 units or more within 5 units
  for (const [one, other] of [[d, f], [f, d]]) {
    let run = 0;
    let longest = 0;
    for (const p of one.points) {
      run = other.points.some((q) => distance(p, q) < 5) ? run + 2 : 0;
      longest = Math.max(longest, run);
    }
    assert.ok(longest <= 24, `${one.id} runs ${longest} units on ${other.id}`);
  }
});

test("the lines on the grid do not depend on the ids of the cards and lines, nor on the order the lines come in", () => {
  const names = ["a", "c", "d", "e", "f"];
  const first = picture(bundleScene());
  assert.equal(Object.keys(first).length, 3);
  assert.equal(first["a>d"].by, "grid");
  for (let seed = 1; seed <= 12; seed += 1) {
    const ids = Object.fromEntries(shuffled(names, seed).map((name, i) => [name, `${(i * 7919 + seed * 104729) % 100003}-${name}`]));
    assert.deepEqual(picture(bundleScene((name) => ids[name]), (lines) => shuffled(lines, seed * 31)), first, `ids ${JSON.stringify(ids)}`);
  }
});

test("the middle of a short free line is not covered by a detour while another channel is free: the line stays something to press", () => {
  // A, B and C in a row, B in the way of the line from A to C; a free line from B to the card P under it is 45 units long, and the channel under B (the nearest) would run right across its middle
  const boxes = cards({ A: card(0, 200), B: card(400, 200), C: card(800, 200), P: card(400, 329) });
  const routes = routeMapping([line("A", "C"), line("B", "P")], boxes);
  const [detour, short] = [routes.get("A>C"), routes.get("B>P")];
  assert.equal(short.mode, "free");
  assert.equal(short.length < 48, true);
  assert.equal(detour.mode, "detour");
  const covered = short.points.filter((p) => detour.points.some((q) => distance(p, q) < ROUTE.HIT / 2)).length * 2;
  assert.ok(covered <= ROUTE.SHARE * short.length, `${covered} of ${short.length} units of the short line lie under the detour`);
  assert.ok(detour.channel < 200, `it took the channel over B (${detour.channel}), not the one under`);
  // with the room above taken as well (a second short line over B) there is no way that spares them: the line is drawn, over one of them, and is no fallback
  const both = cards({ A: card(0, 200), B: card(400, 200), C: card(800, 200), P: card(400, 329), Q: card(400, 71) });
  const all = routeMapping([line("A", "C"), line("B", "P"), line("Q", "B")], both);
  assert.equal(all.get("A>C").mode, "detour");
});

test("a detour whose run cannot be moved off a free line it keeps company with takes the way on the grid, which keeps off it", () => {
  // the free curve from n5 to n0 rises and runs flat at the height of the channel the line from n2 to n4 would take along the cards: no place within a lane is quiet
  const boxes = cards({ n0: card(2, 7, 250, 104), n1: card(323, 2, 250, 104), n2: card(628, 5, 250, 104), n4: card(7, 173, 250, 104), n5: card(314, 174, 250, 104) });
  const lines = [line("n5", "n0"), line("n2", "n4")];
  const [curve, detour] = ["n5>n0", "n2>n4"].map((id) => routeMapping(lines, boxes).get(id));
  assert.equal(curve.mode, "free", "the free line stays as it is");
  assert.equal(detour.by, "grid");
  assert.ok(alongside(detour, curve) <= ROUTE.ALONGSIDE, `${alongside(detour, curve)} units beside the free line`);
  assert.deepEqual(foreign(detour, boxes, ROUTE.CLEAR - 0.01), []);
  // with only channels to take (a replacement of the step that finds ways) the detour is in its channel, beside the free line: that is what the grid is for
  const channel = routeMapping(lines, boxes, { candidates: channelCandidates }).get("n2>n4");
  assert.equal(channel.by, "channel");
  assert.ok(alongside(channel, curve) > 24, `${alongside(channel, curve)} units: the picture the grid takes away`);
});

test("a drawing made while a card is dragged (interactive) has no grid: it is the picture of stage 1, line for line; the drawing at rest (the default) has the grid", () => {
  const boxes = nestedScene();
  const lines = [line("a", "d")];
  const dragged = routeMapping(lines, boxes, { interactive: true }).get("a>d");
  assert.equal(dragged.mode, "fallback", "no way for the channels: the fallback of old while the card is dragged");
  assert.equal(dragged.by, null);
  assert.deepEqual([dragged.d, dragged.mode], [routeMapping(lines, boxes, { candidates: channelCandidates }).get("a>d").d, "fallback"], "the same drawing as with the channels of stage 1 alone");
  const dropped = routeMapping(lines, boxes).get("a>d");
  assert.equal(dropped.by, "grid", "the drawing at the drop (and at rest) has the grid");
  // the example graph, the bundle and the beside case: every route of a drag is what the channels give, and no route is on the grid
  const scenes = [example(), bundleScene(), { boxes: cards({ n0: card(2, 7, 250, 104), n1: card(323, 2, 250, 104), n2: card(628, 5, 250, 104), n4: card(7, 173, 250, 104), n5: card(314, 174, 250, 104) }), frames: new Map(), lines: [line("n5", "n0"), line("n2", "n4")] }];
  for (const { boxes: each, frames, lines: ls } of scenes) {
    const drag = routeMapping(ls, each, { frames, interactive: true });
    const stage1 = routeMapping(ls, each, { frames, candidates: channelCandidates });
    for (const [id, route] of drag) {
      assert.notEqual(route.by, "grid", id);
      assert.deepEqual([route.mode, route.by, route.d], [stage1.get(id).mode, stage1.get(id).by, stage1.get(id).d], id);
    }
  }
  // the grazing rule is part of the drawing at rest only: a drag has the picture of stage 1 (the detour in the middle of the gap, over the short free line), the drop the way that spares the line
  const short = cards({ A: card(0, 200), B: card(400, 200), C: card(800, 200), P: card(400, 329) });
  const pair = [line("A", "C"), line("B", "P")];
  assert.equal(routeMapping(pair, short, { interactive: true }).get("A>C").channel, 306.5);
  assert.equal(routeMapping(pair, short).get("A>C").channel, 176);
});

test("the way on the grid is asked for where the ladder has it, and a grid that finds no way is silent: a line that needed it is the fallback of old, a line that had a channel keeps it", () => {
  // the router is replaced by one that finds no way (and counts what it is asked)
  const asked = [];
  const none = (request) => {
    asked.push(request.source);
    return { reason: "none", expanded: 0, cost: 0 };
  };
  const nested = routeMapping([line("a", "d")], nestedScene(), { grid: none }).get("a>d");
  assert.equal(nested.mode, "fallback", "no error, no other mode: the line of old");
  assert.ok(nested.d.startsWith("M ") && !nested.d.includes("NaN"));
  assert.ok(asked.length > 0, "the grid was asked");
  // the line that keeps company with a free curve is tried on the grid once and, with no way there, stays in its channel: a detour, not a fallback
  const boxes = cards({ n0: card(2, 7, 250, 104), n1: card(323, 2, 250, 104), n2: card(628, 5, 250, 104), n4: card(7, 173, 250, 104), n5: card(314, 174, 250, 104) });
  const lines = [line("n5", "n0"), line("n2", "n4")];
  asked.length = 0;
  const kept = routeMapping(lines, boxes, { grid: none }).get("n2>n4");
  assert.deepEqual(asked, ["n2"], "the line was tried on the grid, once");
  assert.deepEqual([kept.mode, kept.by], ["detour", "channel"]);
  assert.equal(kept.d, routeMapping(lines, boxes, { candidates: channelCandidates }).get("n2>n4").d, "the very channel it had, not another one");
  assert.deepEqual(foreign(kept, boxes, ROUTE.CLEAR - 0.01), []);
  // and with the router that finds the way (the default) it is the grid
  assert.equal(routeMapping(lines, boxes).get("n2>n4").by, "grid");
});
