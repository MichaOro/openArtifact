/* Where the lines of the Mapping tab run (ADR-181). A pure model, no DOM: from the lines (a pair of cards each), the rectangles of the cards and the frames of the stages it works out, for
 * every line, the path to draw, its points, its two ends, how it runs (`free`, `detour` or `fallback`), the channel and the lane it runs in, and the place of its label. The canvas draws what
 * this says (canvas.js `#drawMapping`); nothing here is stored, so the same cards and lines always give the same picture, in whatever order the lines are handed in.
 *
 * The rule is the defensive one (card "The lines of the Mapping tab run around the cards", option A of its concept):
 *  1. A line leaves the side of the first card that faces the second and ends at the side of the second that faces the first (the sides `mappingPath` picks), as before.
 *  2. Every line has a place of its own on a side (`SLOT` apart, ordered by where the line goes), so no two lines meet in one point. A side with a single line keeps the place `mappingPath`
 *     has always given it, a little to the right of the way (`MAPPING_LANE`), so it does not lie on the connection of the flow that joins the same two cards.
 *  3. A line that is free runs as the curve of `mappingPath` (`mappingCurve`): free is when the curve keeps `CLEAR` from every card but its own two, and out of the title of a stage.
 *  4. A line that would run through a card goes round: a straight piece out of the card, across into a free channel (a gap between two rows of cards, or the way round the whole graph),
 *     along it in a lane of its own, across to the other card and a straight piece in, with rounded corners. Which channel is chosen, and the lanes in it, follow the rules below.
 *  5. Every way is tried before it is taken (the points of the path are tested against every card). The ladder is the curve, the detours in the channels nearest the line, then a way on the
 *     grid (mapping-grid-router.js: orthogonal with as many bends as it needs, for the line the channels cannot take), then the way round the whole graph and, as the last, the curve again
 *     marked `fallback`: the canvas draws that one as it always did (clipped behind the cards, ADR-158) and it stays selectable. It is never worse than before.
 *  6. The labels are placed after all the lines (and kept apart: a label on a vertical run stays, one on a horizontal run slides along it, mapping-labels-model.js): on the line, clear of the cards, of the other labels and of the other lines, where such a place exists; else on the line over the edge of a card
 *     (the narrow gap of the default layout is the owner's decision), else beside it.
 * The picture is the same for the same graph however it is loaded: no tie is broken by the id of a line or of a card (the ids are new in every copy, import and test). Every tie falls to the
 * order of `rankOf`: the places of the two cards first, then the `key` of the line (what the canvas knows that stays the same: the names of the two cards and the segments of the references),
 * and only for two lines that are the same in all of that, the id (their pictures are the same then). Where a rule has a geometric answer of its own it comes before the rank
 * (the nearer card first on a side, the line whose ends lie higher in the higher lane).
 * The step that finds the ways of a detour is one function (`routeCandidates`: the channels of `channelCandidates` and the way on the grid) that `options.candidates` can replace; the places, the
 * checks, the lanes and the labels stay as they are. A drawing made while a card is dragged (`options.interactive`) takes the channels only: the grid is worked out once, when the card is dropped. What a card's selection needs is `routesOf`. */
import { CORNER, mappingCurve, polyline } from "./geometry.js";
import { GRID, gridRoute } from "./mapping-grid-router.js";
import { resolveLabels, runAt } from "./mapping-labels-model.js";
import { HEADER } from "./node-types.js";

export const MAPPING_LANE = 12; // how far a line alone on a side keeps from the middle, to the right of its way: clear of the flow's connection (it was the only rule before the slots)
export const ROUTE = Object.freeze({
  SLOT: 14, // distance between two lines on one side of a card
  SLOT_MARGIN: 16, // the places keep this far from the corners of the side
  STUB: 16, // the least straight piece out of a card on a detour
  STUB_STEP: 10, // each further detour that leaves the same way has a stub this much longer
  CLEAR: 6, // how far a line keeps from a card that is not its own
  LANE_STEP: 12, // distance between two lines in one channel
  LANE_GAP: 14, // two runs in one lane keep this far from each other along the channel
  OUTER: 24, // how far the way round the whole graph keeps from the outermost card or frame (only where no card lies between the ends of a line that a run could hug)
  FIRST_LANE: 24, // how far the first lane of a channel lies from the edge of the cards it passes, where the room allows: the further lanes stack on from there, LANE_STEP apart
  MIN_BAND: 12, // a gap between two rows of cards (after the clearance) must be this wide to be a channel
  SEPARATION: 8, // two straight pieces into a channel that lie nearer than this and share a stretch are moved apart
  STEP: 2, // distance between the points of a path
  TITLE_ZONE: 260, // the part of the header of a stage a line keeps out of: the name (from the left) ...
  ADD_ZONE: 64, // ... and the "+" (from the right)
  LABEL_HEIGHT: 18, // the height of the pill (edge-pill.js)
  LABEL_WIDTH: 40, // the width of a pill whose line does not say
  MAX_ROUNDS: 6,
  MAX_CHANNELS: 5, // the inner channels tried for one line, cheapest first
  NEAR: 5.5, // two lines nearer than this, in nearly one direction, run side by side (the e2e rule is 5; a little more is kept)
  ALONGSIDE: 12, // the most of a run that may keep company with another line (the e2e rule allows 24): more and the run is moved
  HIT: 24, // the width of the stroke a line takes the pointer with (editor.css `.ge-mapline__hit`): a detour covers the part of a line within half of it
  SHARE: 0.5, // a detour that covers more than this share of a free line leaves that line little to be pressed at ...
  SHORT_LINE: 60, // ... (only a line this short is looked at: a stroke 24 wide covers over half of a line of under 48 units, and a corner a little more) ...
  GRAZE: 400, // ... and counts as this many units of way when the ways of a line are put in order
});

const { SLOT, SLOT_MARGIN, STUB, STUB_STEP, CLEAR, LANE_STEP, LANE_GAP, OUTER, MIN_BAND, SEPARATION, STEP, TITLE_ZONE, ADD_ZONE, LABEL_HEIGHT, LABEL_WIDTH, MAX_ROUNDS, MAX_CHANNELS, NEAR, ALONGSIDE, FIRST_LANE, HIT, SHARE, SHORT_LINE, GRAZE } = ROUTE;
const NORMAL = { L: { x: -1, y: 0 }, R: { x: 1, y: 0 }, T: { x: 0, y: -1 }, B: { x: 0, y: 1 } }; // the way out of a side
/** Which of the two lines that meet on a side lies first (up, or to the left): the one that runs to the right of its way, as `mappingPath` has always put them (the line back is on the other side). */
const FIRST_ROLE = { R: "e", L: "s", T: "e", B: "s" };
const PERPENDICULAR_FAR = 1e9;

const finite = (box) => box && [box.x, box.y, box.width, box.height].every(Number.isFinite);
const entriesOf = (boxes) => (boxes instanceof Map ? [...boxes.entries()] : Object.entries(boxes ?? {}));
const centreOf = (box) => ({ x: box.x + box.width / 2, y: box.y + box.height / 2 });
const rectOf = (id, box) => ({ id, box, x0: box.x, y0: box.y, x1: box.x + box.width, y1: box.y + box.height });
const compare = (a, b) => (a < b ? -1 : a > b ? 1 : 0);

// ── the sides, the places on them, the curve ──────────────────────────────────

/** The sides a line leaves and arrives by, and whether the cards lie side by side (`horizontal`): the choice of `mappingPath`. */
export function sidesOf(fromBox, toBox) {
  const from = centreOf(fromBox);
  const to = centreOf(toBox);
  const across = Math.max(toBox.x - (fromBox.x + fromBox.width), fromBox.x - (toBox.x + toBox.width));
  const below = Math.max(toBox.y - (fromBox.y + fromBox.height), fromBox.y - (toBox.y + toBox.height));
  const side = Math.sign(to.x - from.x) || 1;
  const down = Math.sign(to.y - from.y) || 1;
  if (across >= below) return { horizontal: true, start: side > 0 ? "R" : "L", end: side > 0 ? "L" : "R" };
  return { horizontal: false, start: down > 0 ? "B" : "T", end: down > 0 ? "T" : "B" };
}

/** The point on a side of a box, `shift` from the middle of the side (along the side: down for a left or right side, to the right for a top or bottom one). */
function pointOn(box, side, shift) {
  const middle = centreOf(box);
  if (side === "L") return { x: box.x, y: middle.y + shift };
  if (side === "R") return { x: box.x + box.width, y: middle.y + shift };
  if (side === "T") return { x: middle.x + shift, y: box.y };
  return { x: middle.x + shift, y: box.y + box.height };
}

/** Where a line alone on a side sits: as `mappingPath` puts it, to the right of the way it runs (the first of the two lines that could meet there is on the left or top). */
function aloneShift(side, role) {
  return role === FIRST_ROLE[side] ? -MAPPING_LANE : MAPPING_LANE;
}

// ── the points of a path ──────────────────────────────────────────────────────

/** The points of a cubic Bezier, dense enough to be resampled. */
function curvePoints(from, [first, second], to) {
  const rough = Math.hypot(first.x - from.x, first.y - from.y) + Math.hypot(second.x - first.x, second.y - first.y) + Math.hypot(to.x - second.x, to.y - second.y);
  const count = Math.min(2000, Math.max(16, Math.ceil(rough / 1.5)));
  const points = [];
  for (let i = 0; i <= count; i += 1) {
    const t = i / count;
    const u = 1 - t;
    const [a, b, c, d] = [u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t];
    points.push({ x: a * from.x + b * first.x + c * second.x + d * to.x, y: a * from.y + b * first.y + c * second.y + d * to.y });
  }
  return points;
}

/** The corners of a polyline replaced by quadratic curves, as `polyline` of geometry.js draws them, as points (the straight pieces are left to the resampling). */
function roundedPoints(points, radius) {
  const out = [points[0]];
  const toward = (p, q, length) => {
    const size = Math.hypot(q.x - p.x, q.y - p.y) || 1;
    return { x: p.x + ((q.x - p.x) / size) * length, y: p.y + ((q.y - p.y) / size) * length };
  };
  for (let i = 1; i < points.length - 1; i += 1) {
    const [a, b, c] = [points[i - 1], points[i], points[i + 1]];
    const start = toward(b, a, Math.min(radius, Math.hypot(b.x - a.x, b.y - a.y) / 2));
    const end = toward(b, c, Math.min(radius, Math.hypot(c.x - b.x, c.y - b.y) / 2));
    out.push(start);
    for (let k = 1; k < 8; k += 1) {
      const t = k / 8;
      const u = 1 - t;
      out.push({ x: u * u * start.x + 2 * u * t * b.x + t * t * end.x, y: u * u * start.y + 2 * u * t * b.y + t * t * end.y });
    }
    out.push(end);
  }
  out.push(points[points.length - 1]);
  return out;
}

/** The points of a dense polyline at equal distances along it (the last one is where it ends), and its length. */
function resample(dense, step) {
  const out = [dense[0]];
  let carried = 0;
  let next = step;
  for (let i = 1; i < dense.length; i += 1) {
    const [a, b] = [dense[i - 1], dense[i]];
    const size = Math.hypot(b.x - a.x, b.y - a.y);
    while (size > 0 && carried + size >= next) {
      const t = (next - carried) / size;
      out.push({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t });
      next += step;
    }
    carried += size;
  }
  const last = dense[dense.length - 1];
  const tail = out[out.length - 1];
  if (Math.hypot(last.x - tail.x, last.y - tail.y) > 0.01) out.push(last);
  return { points: out, length: carried };
}

/** The same points without a repeat (and none in a straight line with its neighbours that is not needed). */
function simplified(points) {
  const out = [];
  for (const p of points) {
    const last = out[out.length - 1];
    if (!last || Math.hypot(p.x - last.x, p.y - last.y) > 1e-6) out.push(p);
  }
  return out;
}

const isNumber = (p) => Number.isFinite(p.x) && Number.isFinite(p.y);
/** The extent of some points. */
const boxOfPoints = (points) => ({ x0: Math.min(...points.map((p) => p.x)), y0: Math.min(...points.map((p) => p.y)), x1: Math.max(...points.map((p) => p.x)), y1: Math.max(...points.map((p) => p.y)) });
/** The distance from a point to the segment `a` to `b`. */
function distanceToSegment(p, a, b) {
  const [dx, dy] = [b.x - a.x, b.y - a.y];
  const length = dx * dx + dy * dy;
  const t = length ? Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / length)) : 0;
  return Math.hypot(p.x - (a.x + t * dx), p.y - (a.y + t * dy));
}
/** A line that goes round in a channel (a straight piece out, one run, a straight piece in) and one that goes on the grid (as many bends as it needs). Both have the mode `detour`. */
const viaChannel = (line) => line.way.mode === "detour" && !line.way.channel.grid;
const onGrid = (line) => line.way.mode === "detour" && line.way.channel.grid === true;

// ── what is in the way ────────────────────────────────────────────────────────

/** The cards (the obstacles), the frames of the stages with the parts of their headers a line keeps out of, and the extent of it all. */
function sceneOf(boxes, frames) {
  const byPlace = (a, b) => a.y0 - b.y0 || a.x0 - b.x0 || a.y1 - b.y1 || a.x1 - b.x1 || compare(a.id, b.id); // the order of the obstacles is the order of their places (the id only for two on one place)
  const cards = entriesOf(boxes).filter(([, box]) => finite(box)).map(([id, box]) => rectOf(id, box)).sort(byPlace);
  const stages = entriesOf(frames).filter(([, box]) => finite(box)).map(([id, box]) => rectOf(id, box)).sort(byPlace);
  const zones = stages.flatMap((s) => [
    { x0: s.x0, y0: s.y0, x1: Math.min(s.x1, s.x0 + TITLE_ZONE), y1: s.y0 + HEADER },
    { x0: Math.max(s.x0, s.x1 - ADD_ZONE), y0: s.y0, x1: s.x1, y1: s.y0 + HEADER },
  ]);
  const bands = stages.map((r) => ({ x0: r.x0, y0: r.y0 - CLEAR, x1: r.x1, y1: r.y0 + HEADER + CLEAR })); // no run along the header of a stage
  const everything = [...cards, ...stages];
  const bounds = everything.length
    ? { x0: Math.min(...everything.map((r) => r.x0)), y0: Math.min(...everything.map((r) => r.y0)), x1: Math.max(...everything.map((r) => r.x1)), y1: Math.max(...everything.map((r) => r.y1)) }
    : { x0: 0, y0: 0, x1: 0, y1: 0 };
  return { cards, stages, zones, bands, bounds, boxOf: new Map([...cards, ...stages].map((r) => [r.id, r.box])) };
}

/** Does a point lie inside the card (a card that is not the line's own: with `CLEAR` round it; the line's own: strictly inside it)? */
const inside = (p, r, pad) => p.x > r.x0 - pad && p.x < r.x1 + pad && p.y > r.y0 - pad && p.y < r.y1 + pad;

/** Does a path run through a card that is not its own, into its own, or into a part of a stage's header? Every other point is looked at (`CHECK_STEP` apart): the clearance is wider than that. */
function runsThrough(points, line, scene) {
  let [x0, y0, x1, y1] = [Infinity, Infinity, -Infinity, -Infinity];
  for (const p of points) [x0, y0, x1, y1] = [Math.min(x0, p.x), Math.min(y0, p.y), Math.max(x1, p.x), Math.max(y1, p.y)];
  const near = (r, pad) => r.x0 - pad < x1 && r.x1 + pad > x0 && r.y0 - pad < y1 && r.y1 + pad > y0;
  const cards = scene.cards.filter((r) => near(r, CLEAR));
  const zones = scene.zones.filter((z) => near(z, 0));
  if (!cards.length && !zones.length) return false;
  for (let i = 0; i < points.length; i += 2) {
    const p = points[i];
    for (const r of cards) if (inside(p, r, r.id === line.from || r.id === line.to ? -0.5 : CLEAR)) return true;
    for (const z of zones) if (inside(p, z, 0)) return true;
  }
  return false;
}

// ── the ways round ────────────────────────────────────────────────────────────

/** Which way `across` and `along` point for a line: along the cards for a line between side by side cards, so the runs of its detour are horizontal. */
const axesOf = (horizontal) => (horizontal ? { along: "x", across: "y" } : { along: "y", across: "x" });
const rangeOf = (r, axis) => (axis === "x" ? [r.x0, r.x1] : [r.y0, r.y1]);

/** The stretches across a run from `a0` to `a1` (along) cannot take: every card whose extent meets it, and the header of a stage it passes (the title and the "+" for a run across the stage). */
function blockedAcross(scene, horizontal, a0, a1) {
  const { along, across } = axesOf(horizontal);
  const blocked = [];
  for (const r of scene.cards) {
    const [r0, r1] = rangeOf(r, along);
    if (r0 - CLEAR < a1 && r1 + CLEAR > a0) blocked.push(rangeOf(r, across).map((v, i) => v + (i ? CLEAR : -CLEAR)));
  }
  if (horizontal) {
    for (const s of scene.stages) if (s.x0 < a1 && s.x1 > a0) blocked.push([s.y0 - CLEAR, s.y0 + HEADER + CLEAR]); // a run along the header of a stage is never put there
  } else {
    for (const z of scene.zones) if (z.y0 - CLEAR < a1 && z.y1 + CLEAR > a0) blocked.push([z.x0 - CLEAR, z.x1 + CLEAR]);
  }
  return blocked.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
}

/** The gaps between the stretches `blocked` (sorted) that are wide enough for a channel. */
function gapsOf(blocked) {
  const merged = [];
  for (const [lo, hi] of blocked) {
    const last = merged[merged.length - 1];
    if (last && lo <= last[1]) last[1] = Math.max(last[1], hi);
    else merged.push([lo, hi]);
  }
  return merged.slice(1).map(([lo], i) => [merged[i][1], lo]).filter(([lo, hi]) => hi - lo >= MIN_BAND);
}

/** Does a straight piece at `at` along, from `from` to `to` across, run through a card or a part of a header? */
function pieceBlocked(scene, horizontal, at, from, to) {
  const { along, across } = axesOf(horizontal);
  const [lo, hi] = [Math.min(from, to), Math.max(from, to)];
  const meets = (r, pad) => {
    const [a0, a1] = rangeOf(r, along);
    const [c0, c1] = rangeOf(r, across);
    return at > a0 - pad && at < a1 + pad && lo < c1 + pad && hi > c0 - pad;
  };
  return scene.cards.some((r) => meets(r, CLEAR)) || scene.zones.some((z) => meets(z, 0));
}

/**
 * The channels a line may detour in, cheapest first: the gaps between the rows of cards its run meets, the ways just outside the cards its run meets (above and below the row, left and right of the
 * column: a run hugs what it goes round, the cards between its two ends and no others), and last the way round the whole graph. A channel is
 * `{key, axis, anchor, outer: null | "low" | "high", lo, hi, hugs?, cost}`: the coordinate across the cards of the first lane for this line (the lanes stack on from there, see `stackOf`) and, for a gap, its
 * two limits and `hugs: true` (its lanes start at the side the lines come from and not in the middle); `outer` says on which side of the cards a way outside them lies (its lanes stack away from the cards).
 * A channel that a replacement step hands in (`options.candidates`) with neither keeps the old rule: its lanes lie in a row round its anchor.
 * `nominal` has what the line looks like alone (its two ends in the middle places). A line that is not blocked may still need one: the places it has when its sides are full.
 */
export function channelCandidates(line, nominal, scene) {
  const { horizontal } = line.sides;
  const { along, across } = axesOf(horizontal);
  const [a0, a1] = [Math.min(nominal.s1[along], nominal.e1[along]), Math.max(nominal.s1[along], nominal.e1[along])];
  const name = horizontal ? "y" : "x";
  const reach = FIRST_LANE - CLEAR; // the stretches of cards have their clearance in them: the first lane lies this much further out
  const grazing = (anchor) => {
    // the way covers a free line when more than `SHARE` of its length lies within half the width of the stroke the pointer is taken with: what is left of it to press is its two ends (the detour of the
    // branches test, a corner over the middle of a line of 45 units)
    if (!scene.shorts?.length) return 0;
    const at = (a, c) => (horizontal ? { x: a, y: c } : { x: c, y: a });
    const corners = [nominal.s, nominal.s1, at(nominal.s1[along], anchor), at(nominal.e1[along], anchor), nominal.e1, nominal.e];
    const reach = HIT / 2;
    const [x0, x1, y0, y1] = [Math.min(...corners.map((c) => c.x)) - reach, Math.max(...corners.map((c) => c.x)) + reach, Math.min(...corners.map((c) => c.y)) - reach, Math.max(...corners.map((c) => c.y)) + reach];
    return scene.shorts.some((short) => short.box.x1 >= x0 && short.box.x0 <= x1 && short.box.y1 >= y0 && short.box.y0 <= y1 && short.points.filter((p) => corners.slice(1).some((c, i) => distanceToSegment(p, corners[i], c) < reach)).length * STEP > SHARE * short.length) ? GRAZE : 0;
  };
  const cost = (anchor) => {
    const stray = Math.abs(anchor - nominal.s[across]) + Math.abs(anchor - nominal.e[across]);
    if (pieceBlocked(scene, horizontal, nominal.s1[along], nominal.s[across], anchor) || pieceBlocked(scene, horizontal, nominal.e1[along], nominal.e[across], anchor)) return stray + 1e6;
    return stray + grazing(anchor);
  };
  const blocked = blockedAcross(scene, horizontal, a0, a1);
  const middle = (nominal.s[across] + nominal.e[across]) / 2;
  const ways = gapsOf(blocked).map(([lo, hi]) => {
    const anchor = middle < (lo + hi) / 2 ? lo + Math.min(reach, (hi - lo) / 2) : hi - Math.min(reach, (hi - lo) / 2); // the first lane lies at the side the line comes from
    return { key: `${name}:${lo}:${hi}`, axis: across, anchor, outer: null, lo, hi, hugs: true, cost: cost(anchor) };
  });
  if (blocked.length) {
    for (const [side, anchor] of [["low", Math.min(...blocked.map((b) => b[0])) - reach], ["high", Math.max(...blocked.map((b) => b[1])) + reach]]) {
      ways.push({ key: `${name}:edge:${side}:${anchor}`, axis: across, anchor, outer: side, lo: -PERPENDICULAR_FAR, hi: PERPENDICULAR_FAR, cost: cost(anchor) });
    }
  }
  const near = ways.filter((w) => w.cost < 1e6).sort((a, b) => a.cost - b.cost || a.anchor - b.anchor).slice(0, MAX_CHANNELS);
  const edge = scene.bounds;
  const [low, high] = horizontal ? [edge.y0 - OUTER, edge.y1 + OUTER] : [edge.x0 - OUTER, edge.x1 + OUTER];
  const round = [["low", low], ["high", high]].map(([side, anchor]) => ({ key: `${name}:outer:${side}`, axis: across, anchor, outer: side, lo: -PERPENDICULAR_FAR, hi: PERPENDICULAR_FAR, wide: true, cost: cost(anchor) }));
  return [...near, ...round.filter((w) => w.cost < 1e6).sort((a, b) => a.cost - b.cost || a.anchor - b.anchor)];
}

/** The way on the grid, as a way a line can take after the channels nearest it: it has no channel of its own (the grid finds its runs when the line is drawn, see `routeOnGrid`). */
const GRID_WAY = Object.freeze({ key: "grid", grid: true, axis: null, anchor: null, outer: null, lo: -PERPENDICULAR_FAR, hi: PERPENDICULAR_FAR, cost: Infinity });

/**
 * The ways of a detour, in the order they are tried: the channel nearest the line (the cheapest: the way the owner's distance rule gives), the way on the grid (`mapping-grid-router.js`: it takes
 * the lines the channels cannot, with as many bends as they need, and keeps the distances of the channels: the first lane 24 units from the cards, the others a lane apart), the other channels nearby
 * and last the way round the whole graph. The step that `options.candidates` replaces; a replacement that wants the grid hands in `{ grid: true }` (`GRID_WAY`) where it should come.
 */
export function routeCandidates(line, nominal, scene) {
  const channels = channelCandidates(line, nominal, scene);
  const wide = channels.findIndex((c) => c.wide);
  const near = wide < 0 ? channels.length : wide;
  const at = Math.min(near, 1); // after the cheapest channel: the others are longer ways, and a round that a line spends on each of them is a round the others wait
  return [...channels.slice(0, at), GRID_WAY, ...channels.slice(at)];
}

// ── one round: the places, the stubs, the lanes, the paths ─────────────────────

/** What a line looks like alone: its ends in the middle places and the points where its straight pieces end. */
function nominalOf(line) {
  const { start, end } = line.sides;
  const s = pointOn(line.fromBox, start, aloneShift(start, "s"));
  const e = pointOn(line.toBox, end, aloneShift(end, "e"));
  const [ns, ne] = [NORMAL[start], NORMAL[end]];
  return { s, e, s1: { x: s.x + ns.x * STUB, y: s.y + ns.y * STUB }, e1: { x: e.x + ne.x * STUB, y: e.y + ne.y * STUB } };
}

/** The curve of a line that is free (and of one that is not, drawn as it always was): out of the side by the normal, in by the normal. */
function curveOf(line, s, e) {
  const { d, controls } = mappingCurve(s, e, NORMAL[line.sides.start]);
  return { d, points: resample(curvePoints(s, controls, e), STEP) };
}

/** The route of a line that goes round, as the points of the corners: out, across, along, across, in. */
function cornersOf(line, s, e, stubs, run) {
  const { start, end, horizontal } = line.sides;
  const [ns, ne] = [NORMAL[start], NORMAL[end]];
  const s1 = { x: s.x + ns.x * stubs.s, y: s.y + ns.y * stubs.s };
  const e1 = { x: e.x + ne.x * stubs.e, y: e.y + ne.y * stubs.e };
  const corners = horizontal ? [s, s1, { x: s1.x, y: run }, { x: e1.x, y: run }, e1, e] : [s, s1, { x: run, y: s1.y }, { x: run, y: e1.y }, e1, e];
  return simplified(corners);
}

/** The places the lines take on the sides: every end of a line on a side of a card is a member of that side; they are ordered by where each goes and spread `SLOT` apart round the middle. */
function placesOf(lines) {
  const sides = new Map();
  for (const line of lines) {
    for (const role of ["s", "e"]) {
      const side = role === "s" ? line.sides.start : line.sides.end;
      const id = role === "s" ? line.from : line.to;
      const other = role === "s" ? line.toBox : line.fromBox;
      const [horizontalSide, box] = [side === "L" || side === "R", role === "s" ? line.fromBox : line.toBox];
      const centre = centreOf(other);
      const channel = line.way?.mode === "detour" ? line.way.channel.anchor : null; // a line on the grid has no anchor: it is ordered by where the other card lies, like a free line
      const where = channel ?? (horizontalSide ? centre.y : centre.x);
      const near = horizontalSide ? Math.abs(centre.x - centreOf(box).x) : Math.abs(centre.y - centreOf(box).y); // how far the other card lies along the way out
      const key = `${id}|${side}`;
      if (!sides.has(key)) sides.set(key, { side, box, horizontalSide, members: [] });
      sides.get(key).members.push({ line, role, where, near });
    }
  }
  for (const group of [...sides.values()]) {
    const { side, box, horizontalSide, members } = group;
    members.sort((a, b) => a.where - b.where || (b.role === FIRST_ROLE[side]) - (a.role === FIRST_ROLE[side]) || a.near - b.near || a.line.rank - b.line.rank);
    const count = members.length;
    const span = Math.max(0, (horizontalSide ? box.height : box.width) / 2 - SLOT_MARGIN);
    const gap = count > 1 ? Math.min(SLOT, (2 * span) / (count - 1)) : 0;
    members.forEach((m, k) => {
      m.line.shift[m.role] = count === 1 ? aloneShift(side, m.role) : (k - (count - 1) / 2) * gap;
      m.line.slot[m.role] = { index: k, count };
    });
  }
  return sides;
}

/** The stubs: a detour that goes up out of a side has the longer piece at the lower place and the one that goes down at the higher place, so that the first pieces do not cross. */
function stubsOf(sides) {
  for (const { horizontalSide, members } of sides.values()) {
    const across = horizontalSide ? "y" : "x";
    const going = members
      .filter((m) => viaChannel(m.line))
      .map((m) => ({ m, at: m.line.ends[m.role][across], to: m.line.way.channel.anchor }));
    const [back, onward] = [going.filter((g) => g.to < g.at).sort((a, b) => a.at - b.at || a.m.line.rank - b.m.line.rank), going.filter((g) => g.to >= g.at).sort((a, b) => b.at - a.at || a.m.line.rank - b.m.line.rank)];
    for (const group of [back, onward]) group.forEach((g, rank) => (g.m.line.stubs[g.m.role] = STUB + STUB_STEP * rank));
  }
}

/**
 * The straight pieces that lead into a channel run across the cards, one for each end of a detour. Two of them in the same column that cover the same stretch would be one line to the eye, whichever
 * lane the runs take: the later one (by the rank of its line) has its stub made longer by `STUB_STEP`, again, until no two pieces that lie less than `SEPARATION` apart share a stretch.
 */
function separateStubs(detours) {
  const pieces = [];
  for (const line of detours) {
    const { horizontal, start, end } = line.sides;
    const [along, across] = horizontal ? ["x", "y"] : ["y", "x"];
    for (const [role, side] of [["s", start], ["e", end]]) {
      const outward = NORMAL[side][along];
      const from = line.ends[role][across];
      const to = line.way.channel.anchor;
      pieces.push({ line, role, outward, base: line.ends[role][along], at: from, range: [Math.min(from, to) - LANE_STEP, Math.max(from, to) + LANE_STEP] });
    }
  }
  pieces.sort((a, b) => a.line.rank - b.line.rank || (a.role === "s" ? 0 : 1) - (b.role === "s" ? 0 : 1));
  const where = (piece) => piece.base + piece.outward * piece.line.stubs[piece.role];
  for (let pass = 0; pass < 8; pass += 1) {
    let moved = false;
    pieces.forEach((piece, i) => {
      for (const other of pieces.slice(0, i)) {
        if (other.line === piece.line || Math.abs(where(piece) - where(other)) >= SEPARATION || piece.range[0] >= other.range[1] || piece.range[1] <= other.range[0]) continue;
        piece.line.stubs[piece.role] += STUB_STEP;
        moved = true;
      }
    });
    if (!moved) return;
  }
}

/** The lanes of some lines of one channel: the line with the earlier start takes the lowest lane no line of its stretch uses. Of two lines with the same stretch the one whose ends lie higher (nearer
 * the first side of the channel) takes the lower lane number, then the rank: a line that comes down at both ends stays above one that goes on down at one of them. Returns how many lanes there are. */
function colourLanes(lines, axis) {
  const across = (line) => (line.ends.s[axis] + line.ends.e[axis]) / 2; // where its two ends lie, across the channel
  const lanes = [];
  for (const line of [...lines].sort((a, b) => a.span[0] - b.span[0] || a.span[1] - b.span[1] || across(a) - across(b) || a.rank - b.rank)) {
    let lane = 0;
    while (lane < lanes.length && lanes[lane].some((s) => !(line.span[1] + LANE_GAP < s[0] || line.span[0] - LANE_GAP > s[1]))) lane += 1;
    if (lane === lanes.length) lanes.push([]);
    lanes[lane].push(line.span);
    line.lane = lane;
  }
  return lanes.length;
}

/**
 * The lanes of the detours. Every line has a stack to lie in: a row of lanes that starts at a coordinate (`first`) and goes on one way, a lane apart (`headOf`). Lines that lie in the stack that starts at one
 * coordinate (the way just outside the cards of one line and the gap another goes through start in one place) share its lanes: a line takes the lowest lane no line of its stretch uses (`colourLanes`).
 */
function lanesOf(detours) {
  const channels = new Map();
  for (const line of detours) {
    const channel = line.way.channel;
    if (!channels.has(channel.key)) channels.set(channel.key, { channel, lines: [] });
    channels.get(channel.key).lines.push(line);
  }
  const stacks = new Map();
  for (const { channel, lines } of channels.values()) {
    for (const [group, head] of headsOf(channel, lines)) {
      const key = head.shared ? `${channel.axis}|${head.direction}|${head.first}` : `${channel.key}|${head.first}`;
      if (!stacks.has(key)) stacks.set(key, { head, lines: [] });
      stacks.get(key).lines.push(...group);
    }
  }
  for (const { head, lines } of stacks.values()) {
    colourLanes(lines, lines[0].way.channel.axis);
    for (const line of lines) Object.assign(line, { run: head.first + head.direction * line.lane * LANE_STEP, first: head.start, direction: head.direction });
  }
}

/**
 * Where the lines of a channel start their stacks and which way the stacks go on: a list of `[lines, {first, start, direction, shared}]` (`first` is where lane 0 lies, `start` the coordinate the channel is
 * told by, the same or the anchor a row of lanes lies round; `shared`: the stack is a place and not a channel's own). A way outside the cards starts at its anchor and goes away from the cards. A gap
 * between two rows has the lines from its low side start at the clearance (`FIRST_LANE`) from the cards above and the others at the clearance from the cards below, where there is room for both stacks, and
 * the middle of the gap stays empty; else one stack at the side most of the lines come from, with the room shared out on both sides when the lanes need all of it. A channel that a replacement step hands
 * in (`options.candidates`) with neither keeps the old rule: its lanes lie in a row round its anchor.
 */
function headsOf(channel, lines) {
  if (channel.outer) return [[lines, { first: channel.anchor, start: channel.anchor, direction: channel.outer === "low" ? -1 : 1, shared: true }]];
  if (!channel.hugs || !Number.isFinite(channel.lo) || !Number.isFinite(channel.hi)) {
    const count = colourLanes(lines, channel.axis);
    return [[lines, { first: channel.anchor - ((count - 1) / 2) * LANE_STEP, start: channel.anchor, direction: 1, shared: false }]];
  }
  const across = (line) => (line.ends.s[channel.axis] + line.ends.e[channel.axis]) / 2; // where its two ends lie, across the channel
  const [low, high] = [lines.filter((l) => across(l) < (channel.lo + channel.hi) / 2), lines.filter((l) => across(l) >= (channel.lo + channel.hi) / 2)];
  const reach = FIRST_LANE - CLEAR;
  const [lowHead, highHead] = [{ first: channel.lo + reach, start: channel.lo + reach, direction: 1, shared: true }, { first: channel.hi - reach, start: channel.hi - reach, direction: -1, shared: true }];
  if (low.length && high.length) {
    const room = channel.hi - channel.lo - 2 * reach - (colourLanes(low, channel.axis) - 1) * LANE_STEP - (colourLanes(high, channel.axis) - 1) * LANE_STEP;
    if (room >= LANE_STEP) return [[low, lowHead], [high, highHead]];
  }
  const count = colourLanes(lines, channel.axis);
  const tight = Math.min(reach, Math.max(0, (channel.hi - channel.lo - (count - 1) * LANE_STEP) / 2)); // the gap has no more room than the lanes need: the room is shared out
  const travel = (first, direction) => lines.reduce((sum, l) => sum + Math.abs(first + direction * l.lane * LANE_STEP - l.ends.s[channel.axis]) + Math.abs(first + direction * l.lane * LANE_STEP - l.ends.e[channel.axis]), 0);
  const [near, far] = [{ first: channel.lo + tight, start: channel.lo + tight, direction: 1, shared: true }, { first: channel.hi - tight, start: channel.hi - tight, direction: -1, shared: true }];
  return [[lines, travel(near.first, near.direction) <= travel(far.first, far.direction) ? near : far]];
}

/** Do the stretches of two detours meet (with `LANE_GAP` between them), and do they run the same way, so that their runs lie side by side? */
const share = (a, b) => a.sides.horizontal === b.sides.horizontal && !(b.span[1] + LANE_GAP < a.span[0] || b.span[0] - LANE_GAP > a.span[1]);

/**
 * The lanes of one stack are a lane apart. Two stacks that start in places that are not the same (the ways outside the cards of two lines whose obstacles differ by a few units, a gap's stack and one of a
 * way outside) may meet: going away from the cards the stacks lead, the lines are put in order of where they lie and each is moved on, if it lies nearer than a lane to one before it that shares a stretch
 * with it, to a lane's distance from that one.
 */
function spaceRuns(detours) {
  for (const direction of [1, -1]) {
    const placed = [];
    for (const line of detours.filter((l) => l.direction === direction).sort((a, b) => direction * (a.run - b.run) || a.rank - b.rank)) {
      let moved = true;
      while (moved) {
        moved = false;
        for (const other of placed) {
          if (share(line, other) && Math.abs(line.run - other.run) < LANE_STEP - 1e-6) {
            line.run = other.run + direction * LANE_STEP;
            moved = true;
          }
        }
      }
      placed.push(line);
    }
  }
}

/**
 * The points of the lines that are no detours (their paths do not depend on the lanes), sorted by where they lie across, for each of the two ways a run can go: those that run nearly along
 * the x axis (a horizontal run could keep company with them) and those that run nearly along the y axis.
 */
function companyOf(lines) {
  const company = { x: [], y: [] };
  for (const line of lines) {
    const points = line.path.points;
    points.forEach((p, i) => {
      const [a, b] = [points[Math.max(i - 1, 0)], points[Math.min(i + 1, points.length - 1)]];
      const size = Math.hypot(b.x - a.x, b.y - a.y) || 1;
      if (Math.abs(b.y - a.y) / size < 0.34) company.x.push(p); // within 20 degrees of the x axis
      if (Math.abs(b.x - a.x) / size < 0.34) company.y.push(p);
    });
  }
  company.x.sort((p, q) => p.y - q.y || p.x - q.x);
  company.y.sort((p, q) => p.x - q.x || p.y - q.y);
  return company;
}

/** How much of the run `from` to `to` (along) at `at` (across) keeps company with the points: the length of the stretches of it that lie nearer than `NEAR` to one of them. */
function companyAlong(points, axis, at, from, to) {
  const [along, across] = axis === "x" ? ["x", "y"] : ["y", "x"];
  let [lo, hi] = [0, points.length];
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (points[mid][across] < at - NEAR) lo = mid + 1;
    else hi = mid;
  }
  const stretches = [];
  for (let i = lo; i < points.length && points[i][across] < at + NEAR; i += 1) {
    const q = points[i];
    const reach = Math.sqrt(NEAR * NEAR - (q[across] - at) ** 2);
    const [a, b] = [Math.max(from, q[along] - reach), Math.min(to, q[along] + reach)];
    if (a < b) stretches.push([a, b]);
  }
  stretches.sort((p, q) => p[0] - q[0]);
  let [length, end] = [0, -Infinity];
  for (const [a, b] of stretches) {
    length += b - Math.max(a, end);
    end = Math.max(end, b);
  }
  return length;
}

/**
 * A run keeps off the lines that are no detours: where it would run side by side with one (more than `ALONGSIDE` units of it nearer than `NEAR` to the other and in nearly the same direction, as
 * the end of a curve that comes into a card beside the channel does) it is moved, two units at a time and at most a lane, to the nearest place where it does not, as far from the other runs of its
 * channel as a lane is and inside the channel. Where there is no such place the run stays and the line is marked `beside`: `settle` tries the way on the grid for it (and keeps the run where it is when
 * the grid has no way).
 */
function keepRunsOff(detours, rest) {
  for (const line of detours) line.beside = false;
  if (!detours.length || !rest.length) return;
  const company = companyOf(rest);
  for (const line of [...detours].sort((a, b) => a.rank - b.rank)) {
    const { channel } = line.way;
    const axis = line.sides.horizontal ? "x" : "y"; // the run goes along this axis
    const taken = (at) => detours.some((other) => other !== line && share(line, other) && Math.abs(other.run - at) < LANE_STEP - 1e-6);
    const allowed = (at) => at >= channel.lo && at <= channel.hi && (channel.outer === "low" ? at <= channel.anchor : channel.outer === "high" ? at >= channel.anchor : true);
    const quiet = (at) => companyAlong(company[axis], axis, at, line.span[0], line.span[1]) <= ALONGSIDE;
    if (quiet(line.run)) continue;
    line.beside = true; // (until a place is found: `settle` gives such a line the grid, which keeps off the lines that stay)
    for (let step = STEP; step <= LANE_STEP; step += STEP) {
      const found = [line.run + step, line.run - step].find((at) => allowed(at) && !taken(at) && quiet(at));
      if (found !== undefined) {
        line.run = found;
        line.beside = false;
        break;
      }
    }
  }
}

/** One round: the places, the stubs, the lanes and the paths of every line as the ways they are on now, and which of them run through a card. */
function build(lines, scene) {
  for (const line of lines) {
    line.shift = { s: 0, e: 0 };
    line.slot = { s: { index: 0, count: 1 }, e: { index: 0, count: 1 } };
    line.stubs = { s: STUB, e: STUB };
  }
  const sides = placesOf(lines);
  for (const line of lines) {
    line.ends = { s: pointOn(line.fromBox, line.sides.start, line.shift.s), e: pointOn(line.toBox, line.sides.end, line.shift.e) };
  }
  stubsOf(sides);
  const detours = lines.filter(viaChannel);
  separateStubs(detours);
  for (const line of detours) {
    const { along } = axesOf(line.sides.horizontal);
    const [ns, ne] = [NORMAL[line.sides.start], NORMAL[line.sides.end]];
    const [s1, e1] = [line.ends.s[along] + (along === "x" ? ns.x : ns.y) * line.stubs.s, line.ends.e[along] + (along === "x" ? ne.x : ne.y) * line.stubs.e];
    line.span = [Math.min(s1, e1), Math.max(s1, e1)];
  }
  const [rest, grid] = [lines.filter((l) => !viaChannel(l) && !onGrid(l)), lines.filter(onGrid)];
  for (const line of rest) drawPath(line, scene); // the lines that are no detours do not depend on the lanes: they are drawn first, the runs keep off them
  lanesOf(detours);
  spaceRuns(detours);
  keepRunsOff(detours, rest);
  for (const line of detours) drawPath(line, scene);
  routeOnGrid(grid, [...rest, ...detours], scene); // the lines on the grid come last: they keep off everything that is drawn, the others do not move for them
}

/** The distances the grid router keeps: the ones of the model. */
const RULES = Object.freeze({ first: FIRST_LANE, step: LANE_STEP, clear: CLEAR, near: NEAR, minBand: MIN_BAND });

/**
 * The lines on the grid, one after the other, the shorter first (by the distance of their two ends, then by rank): each keeps off the cards, off every line that is drawn already (the free ones, the
 * detours in channels and the grid lines before it) and is drawn as a polyline with rounded corners. A search that finds no way (or runs out of its budget) leaves the line `not free`: the next round
 * gives it its next way, and nothing is said about it (the picture is the one of the ways that are left).
 */
function routeOnGrid(lines, drawn, scene) {
  const reach = (l) => Math.abs(l.ends.s.x - l.ends.e.x) + Math.abs(l.ends.s.y - l.ends.e.y);
  const done = [...drawn];
  for (const line of [...lines].sort((a, b) => reach(a) - reach(b) || a.rank - b.rank)) {
    const { s, e } = line.ends;
    const [ns, ne] = [NORMAL[line.sides.start], NORMAL[line.sides.end]];
    const optional = Number.isInteger(line.spare); // a line that has a way and tries the grid for a better picture: it may use a part of the budget only, the lines that need the grid come first
    const spent = scene.meter.left;
    const request = {
      start: { x: s.x, y: s.y, nx: ns.x, ny: ns.y },
      end: { x: e.x, y: e.y, nx: ne.x, ny: ne.y },
      cards: scene.cards.map((r) => ({ x0: r.x0, y0: r.y0, x1: r.x1, y1: r.y1, own: r.id === line.from || r.id === line.to })),
      bands: scene.bands,
      zones: scene.zones,
      others: done.filter((l) => l.path).map((l) => ({ points: l.path.points, source: l.from, sig: l.sig ?? l.shape, short: l.way.mode === "free" && l.path.length < HIT / SHARE })),
      source: line.from,
      rules: RULES,
    };
    const found = optional && scene.extra.left <= 0 ? { reason: "budget" } : scene.grid(request, scene.meter);
    if (optional) scene.extra.left -= spent - scene.meter.left;
    line.shape = null;
    line.lane = null;
    line.run = null;
    line.sig = null;
    if (found.corners) {
      line.d = polyline(found.corners, CORNER);
      line.sig = found.corners.map((p) => `${p.x},${p.y}`).join(" ");
      line.path = resample(roundedPoints(found.corners, CORNER), STEP);
      line.free = line.path.points.every(isNumber) && !runsThrough(line.path.points, line, scene);
    } else {
      const curve = curveOf(line, s, e); // the way is not found: the curve, so that the labels and the lines after it have a path to look at; the line takes its next way
      Object.assign(line, { d: curve.d, path: curve.points, free: false });
    }
    done.push(line);
  }
}

/** The path of a line as its way, its places, its stubs and its run say, and whether it is free (it is not worked out again when nothing of it changed since the round before). */
function drawPath(line, scene) {
  const { s, e } = line.ends;
  const shape = [line.way.mode, line.way.channel?.key, s.x, s.y, e.x, e.y, line.stubs.s, line.stubs.e, line.run].join("|");
  if (line.shape === shape) return; // the same shape as in the round before (the others moved, this one did not): its path and its verdict stand
  line.shape = shape;
  line.sig = null; // (a line that was on the grid in a round before has the corners of that way as its signature)
  if (line.way.mode === "detour") {
    const corners = cornersOf(line, s, e, line.stubs, line.run);
    line.d = polyline(corners, CORNER);
    line.path = resample(roundedPoints(corners, CORNER), STEP);
    line.free = line.path.points.every(isNumber) && !blockedByRun(line, scene) && !runsThrough(line.path.points, line, scene);
  } else {
    const curve = curveOf(line, s, e);
    line.d = curve.d;
    line.path = curve.points;
    line.lane = null;
    line.free = line.way.mode === "fallback" || (line.path.points.every(isNumber) && !runsThrough(line.path.points, line, scene));
  }
}

/** Is the run of a detour in a stretch no run may be in (beside a card, in the header of a stage)? The points of the path are tested too; this keeps the run itself off the edge. */
function blockedByRun(line, scene) {
  const { horizontal } = line.sides;
  return blockedAcross(scene, horizontal, line.span[0], line.span[1]).some(([lo, hi]) => line.run > lo && line.run < hi);
}

/** Choose the way of every line: the curve as long as it is free, else the channels from the cheapest, else the curve marked as the fallback. Rounds, until every way holds. */
function settle(lines, scene, options) {
  for (const line of lines) {
    line.nominal = nominalOf(line);
    const curve = resample(curvePoints(line.nominal.s, mappingCurve(line.nominal.s, line.nominal.e, NORMAL[line.sides.start]).controls, line.nominal.e), STEP);
    line.attempt = runsThrough(curve.points, line, scene) ? 1 : 0; // a curve that is clear alone is tried first; one that is not is not tried (with no channel, 1 is the fallback)
    line.curve = curve;
  }
  scene.shorts = options.interactive ? [] : lines.filter((l) => l.attempt === 0 && l.curve.length < SHORT_LINE).map((l) => ({ id: l.id, points: l.curve.points, length: l.curve.length, box: boxOfPoints(l.curve.points) })); // the short lines that are free: a detour in a channel that would cover one costs `GRAZE` (see `channelCandidates`; a drawing of a drag leaves it out: it is the picture before the grid)
  scene.extra = { left: GRID.EXTRA };
  scene.tries = GRID.TRIES;
  scene.meter = { left: GRID.TOTAL, answers: new Map() }; // the work all the searches of all the rounds may do together: a line after it takes its next way (what was asked in a round before costs nothing again)
  scene.grid = options.grid ?? gridRoute;
  const pick = options.candidates ?? (options.interactive ? channelCandidates : routeCandidates);
  for (const line of lines) {
    line.ways = [{ mode: "free" }, ...pick(line, line.nominal, scene).map((channel) => ({ mode: "detour", channel })), { mode: "fallback" }];
    line.way = line.ways[line.attempt];
  }
  for (let round = 0; round < MAX_ROUNDS; round += 1) {
    build(lines, scene);
    let changed = false;
    for (const line of lines) {
      const next = line.ways[line.attempt + 1];
      if (!line.free && Number.isInteger(line.spare) && line.way.channel?.grid) {
        line.attempt = line.spare; // the grid has no way for a line that kept company with a line that stays: it keeps its channel
        line.spare = null;
      } else if (!line.free) {
        line.attempt = Math.min(line.attempt + 1, line.ways.length - 1);
      } else if (line.beside && line.spare === undefined && next?.channel?.grid && scene.tries > 0) {
        scene.tries -= 1; // (the lines come in the order of their rank: the same ones every time)
        line.spare = line.attempt; // a run that keeps company with a line that stays (it could not be moved off it) is tried on the grid once; the way it has is kept if the grid has none
        line.attempt += 1;
      } else continue;
      line.way = line.ways[line.attempt];
      changed = true;
    }
    if (!changed) return;
  }
  build(lines, scene);
  for (const line of lines.filter((l) => !l.free && l.way.mode !== "fallback")) {
    // the ways are used up and the places of the others must not move now: the curve between the same two ends, as it always was drawn
    const curve = curveOf(line, line.ends.s, line.ends.e);
    Object.assign(line, { d: curve.d, path: curve.points, way: { mode: "fallback" }, lane: null, free: true });
  }
}

// ── the labels ────────────────────────────────────────────────────────────────

const CELL = 16;
const cellKey = (cx, cy) => (cx + 32768) * 65536 + (cy + 32768); // a whole number for a cell (the canvas does not reach 500,000 units: a clash could only make a label keep off a line it need not)
/** The points of all the lines in a grid, so that "is another line here" asks a few cells. */
function gridOf(lines) {
  const cells = new Map();
  for (const line of lines) {
    for (const p of line.path.points) {
      const key = cellKey(Math.floor(p.x / CELL), Math.floor(p.y / CELL));
      if (!cells.has(key)) cells.set(key, []);
      cells.get(key).push({ id: line.id, x: p.x, y: p.y });
    }
  }
  return {
    /** Does a point of a line other than `id` lie in the rectangle, `pad` round it? */
    crosses(rect, pad, id) {
      for (let cx = Math.floor((rect.x0 - pad) / CELL); cx <= Math.floor((rect.x1 + pad) / CELL); cx += 1) {
        for (let cy = Math.floor((rect.y0 - pad) / CELL); cy <= Math.floor((rect.y1 + pad) / CELL); cy += 1) {
          for (const p of cells.get(cellKey(cx, cy)) ?? []) if (p.id !== id && p.x > rect.x0 - pad && p.x < rect.x1 + pad && p.y > rect.y0 - pad && p.y < rect.y1 + pad) return true;
        }
      }
      return false;
    },
  };
}

const overlapArea = (a, b) => Math.max(0, Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0)) * Math.max(0, Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0));
const touches = (a, b, margin = 0, marginY = margin) => a.x0 < b.x1 + margin && a.x1 > b.x0 - margin && a.y0 < b.y1 + marginY && a.y1 > b.y0 - marginY;
const pillAt = (p, width) => ({ x0: p.x - width / 2, y0: p.y - LABEL_HEIGHT / 2, x1: p.x + width / 2, y1: p.y + LABEL_HEIGHT / 2 });

/** Places the labels: in a fixed order (detours, then free lines, then the fallbacks, then by rank), so the picture stays the same. */
function placeLabels(lines, scene) {
  const grid = gridOf(lines);
  const placed = [];
  const obstacles = [...scene.cards, ...scene.zones];
  const order = [...lines].sort((a, b) => ["detour", "free", "fallback"].indexOf(a.way.mode) - ["detour", "free", "fallback"].indexOf(b.way.mode) || a.rank - b.rank);
  for (const line of order) {
    const { points, length } = line.path;
    const width = line.width;
    const at = (s) => points[Math.max(0, Math.min(points.length - 1, Math.round(s / STEP)))]; // a point of the path at the length s along it
    const middle = length / 2;
    const [from, to] = [Math.min(10, middle), Math.max(middle, length - 14)];
    const lengths = [];
    for (let k = 0; k * STEP <= Math.max(middle - from, to - middle); k += 1) for (const s of k === 0 ? [middle] : [middle - k * STEP, middle + k * STEP]) if (s >= from && s <= to) lengths.push(s);
    const ends = [points[0], points[points.length - 1]];
    const straight = (s) => {
      if (line.way.mode !== "detour") return true;
      const [a, b, c] = [at(s - width / 2), at(s), at(s + width / 2)];
      return (Math.abs(a.y - c.y) < 0.6 && Math.abs(a.y - b.y) < 0.6) || (Math.abs(a.x - c.x) < 0.6 && Math.abs(a.x - b.x) < 0.6);
    };
    const free = (rect) => !placed.some((r) => touches(rect, r, 3, 2)) && !grid.crosses(rect, 2, line.id) && !ends.some((p) => p.x > rect.x0 - 6 && p.x < rect.x1 + 6 && p.y > rect.y0 - 6 && p.y < rect.y1 + 6);
    const overlap = (rect) => obstacles.reduce((sum, o) => sum + overlapArea(rect, o), 0);
    const clearOfCards = (rect) => !obstacles.some((o) => touches(rect, o, 3));
    let found = null;
    // 1. on the line, clear of everything
    for (const s of lengths) {
      const rect = pillAt(at(s), width);
      if (clearOfCards(rect) && free(rect) && straight(s)) {
        found = { p: at(s), beside: false };
        break;
      }
    }
    // 2. on the line over the edge of a card (the gap between the cards is narrower than the label): where it reaches over a card least, nearest the middle
    if (!found) {
      let best = null;
      for (const s of lengths) {
        const rect = pillAt(at(s), width);
        if (!free(rect) || !straight(s)) continue;
        const score = overlap(rect);
        if (!best || score < best.score) best = { score, p: at(s) };
      }
      if (best) found = { p: best.p, beside: false };
    }
    // 3. beside the line, 14 to 56 units off it (the nearest place that is free: near its line matters more than clear of a card)
    if (!found) {
      const [a, b] = [at(middle), at(Math.min(length, middle + 4))];
      const size = Math.hypot(b.x - a.x, b.y - a.y) || 1;
      const normal = { x: -(b.y - a.y) / size, y: (b.x - a.x) / size };
      for (const push of [14, 28, 42, 56]) {
        const options = [1, -1].map((sign) => ({ x: a.x + sign * normal.x * push, y: a.y + sign * normal.y * push })).filter((p) => free(pillAt(p, width)));
        if (!options.length) continue;
        const [best] = options.sort((p, q) => overlap(pillAt(p, width)) - overlap(pillAt(q, width))); // the nearest places first; of the two sides the one that reaches over the cards least
        found = { p: best, beside: true };
        break;
      }
    }
    if (!found) found = { p: at(middle), beside: false }; // nothing is free: the middle of the line, as it always was
    const rect = pillAt(found.p, width);
    placed.push(rect);
    line.label = { x: found.p.x, y: found.p.y, width, height: LABEL_HEIGHT, beside: found.beside, overCard: scene.cards.some((c) => touches(rect, c)) };
  }
}

/**
 * Keeps the labels apart (mapping-labels-model.js): a label on a vertical run stays, a label on a horizontal run slides along it to the nearest free place. Only the labels that sit on a line are
 * looked at (not those beside it); a line that is a curve has no straight run under its label, so its label stays.
 */
function separateLabels(lines, scene) {
  const items = lines.map((line) => ({ id: line.id, ...line.label, run: line.label.beside ? null : runAt(line.path.points, line.label) }));
  const placed = resolveLabels(items, scene.cards);
  for (const line of lines) {
    const at = placed.get(line.id);
    if (!at?.moved) continue;
    line.label.x = at.x;
    line.label.y = at.y;
    line.label.overCard = scene.cards.some((c) => touches(pillAt(at, line.width), c));
  }
}

// ── the entry ─────────────────────────────────────────────────────────────────

/** The order every tie falls to (see the top of the file): the places of the two cards (top to bottom, left to right, the first card before the second), then the key of the line, then the id. */
function rankLines(lines) {
  const place = (box) => [box.y, box.x, box.height, box.width];
  const order = (a, b) => {
    const [pa, pb] = [[...place(a.fromBox), ...place(a.toBox)], [...place(b.fromBox), ...place(b.toBox)]];
    for (let i = 0; i < pa.length; i += 1) if (pa[i] !== pb[i]) return pa[i] - pb[i];
    return compare(a.key, b.key) || compare(a.id, b.id);
  };
  [...lines].sort(order).forEach((line, rank) => (line.rank = rank));
}

/**
 * The routes of the lines of a graph.
 * @param {{id: string, from: string, to: string, width?: number, key?: string}[]} lines the lines (`mappingOf`): `from` and `to` are the ids of the two cards, `width` the width of the label's pill (edge-pill.js `pillWidth`),
 *   `key` what stays the same about the line when the graph is loaded again (the names of the two cards and the segments of its references): it breaks the ties that the places of the cards leave
 * @param {Map<string, {x: number, y: number, width: number, height: number}>|object} boxes the cards, in canvas units: the things a line must not run through (a stage is none of them)
 * @param {{frames?: Map<string, object>|object, candidates?: Function, interactive?: boolean, grid?: Function}} [options] `frames` are the stages: a line may end at one (as at a card), runs over it, but keeps out of the name and the "+" in its header;
 *   `candidates(line, nominal, scene)` is the step that finds the ways of a detour (`routeCandidates`: the nearest channel, the way on the grid, the other channels), the one a replacement takes over;
 *   `interactive` is for the drawings of a drag (a card or a stage moved or resized, one drawing for every move of the pointer): the ladder is the one of stage 1 (`channelCandidates`: no way on the grid, so the picture and
 *   the work are the ones before the grid), and the drawing at rest that follows the drop has the grid; `grid(request, meter)` is the router on the grid (`gridRoute`) that a test can replace
 * @returns {Map<string, {id: string, from: string, to: string, mode: "free"|"detour"|"fallback", d: string, points: {x: number, y: number}[], length: number, start: {x: number, y: number}, end: {x: number, y: number},
 *   startSide: string, endSide: string, channel: number|null, axis: "x"|"y"|null, lane: number|null, run: number|null, by: "channel"|"grid"|null, slots: {start: {index: number, count: number}, end: {index: number, count: number}},
 *   label: {x: number, y: number, width: number, height: number, beside: boolean, overCard: boolean}}>} for each line with both ends known (a line whose card is not in `boxes` or `frames`, or has no size, is left out), in the order of `lines`
 */
export function routeMapping(lines, boxes, options = {}) {
  const scene = sceneOf(boxes, options.frames);
  const mine = [];
  for (const line of lines ?? []) {
    const [fromBox, toBox] = [scene.boxOf.get(line.from), scene.boxOf.get(line.to)];
    if (!fromBox || !toBox || line.from === line.to) continue;
    mine.push({ id: line.id, key: typeof line.key === "string" ? line.key : "", from: line.from, to: line.to, width: Number.isFinite(line.width) ? line.width : LABEL_WIDTH, fromBox, toBox, sides: sidesOf(fromBox, toBox) });
  }
  rankLines(mine); // the picture depends on neither the order the lines come in nor on their ids
  const sorted = [...mine].sort((a, b) => a.rank - b.rank);
  settle(sorted, scene, options);
  placeLabels(sorted, scene);
  separateLabels(sorted, scene);
  const routes = new Map();
  for (const line of mine) {
    const { points, length } = line.path;
    const detour = line.way.mode === "detour";
    routes.set(line.id, {
      id: line.id,
      from: line.from,
      to: line.to,
      mode: line.way.mode,
      d: line.d,
      points,
      length,
      start: line.ends.s,
      end: line.ends.e,
      startSide: line.sides.start,
      endSide: line.sides.end,
      channel: detour && !line.way.channel.grid ? line.first : null,
      axis: detour ? line.way.channel.axis : null,
      lane: detour ? line.lane : null,
      run: detour ? line.run : null,
      by: detour ? (line.way.channel.grid ? "grid" : "channel") : null,
      slots: { start: line.slot.s, end: line.slot.e },
      label: line.label,
    });
  }
  return routes;
}

/** The routes that start or end at a card: what selecting the card highlights (a later step of the Mapping tab). */
export function routesOf(routes, cardId) {
  return [...routes.values()].filter((route) => route.from === cardId || route.to === cardId);
}
