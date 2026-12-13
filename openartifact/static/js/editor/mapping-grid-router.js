/* The grid router of the Mapping tab (ADR-181, addendum 3). A pure function, no DOM: for one line it finds an orthogonal way round the cards, with as many bends as it needs, where the detours
 * of mapping-routes-model.js (a straight piece out, one run along a channel, a straight piece in) have none.
 *
 * The grid is not a uniform one: its lines lie where the owner's distance rule of addendum 2 puts a line. Every edge of a card has tracks at `first` (24) from it and, for each further track,
 * `step` (12) beyond that (`TRACKS` of them), the middle of every narrow gap between two cards has one, and so has every end of the line (its row or column), so a line that hugs a card lies exactly
 * where a detour in a channel would have lain. A path goes from track to track and turns only where two tracks cross, so every run is on a track: the first lane 24 units from the cards, the next
 * ones a lane apart.
 *
 * The search is A* over (crossing, direction): the cost is the length, `CORNER_COST` for a bend, a heavy cost for running closer than `near` to another line in nearly the same direction (which would
 * be one line to the eye), a small one for running closer than a lane to a line of another source (lines of one source may lie a lane apart and so form a bundle: the form a trunk takes here),
 * and a cost for crossing another line. A line leaves its card straight out of the side and arrives straight in, as the other routes do. The result is deterministic: it depends on the
 * geometry only (the expansion order is fixed, the ties fall to the order the tracks are in), and the budget counts expansions, not milliseconds, so the same graph gives the same picture on every machine. */

export const GRID = Object.freeze({
  TRACKS: 4, // tracks on each side of a card edge: the first lane and three more, a lane apart (the fifth line round a card finds another way)
  MIN_STUB: 6, // the least straight piece out of a card and into one
  GUARD: 3, // a run does not lie nearer than this to the card it starts or ends at (except at the side it leaves by)
  CORNER_COST: 30, // a bend costs as much as this many units of length
  CROSS_COST: 16, // crossing another line
  CROSS_SHORT: 400, // crossing a line that is free and shorter than the stroke it takes the pointer with is wide (a crossing covers more than half of it, and what is left to press is its two ends)
  NEAR_COST: 12, // per unit of running nearer than `near` to another line in nearly the same direction (one line to the eye)
  LANE_COST: 0.6, // per unit of running nearer than a lane to a line of another source
  CROWD_COST: 0.5, // per unit of running beside a card nearer than the first lane (the grid has tracks there where the edges of two cards are near each other: the line keeps `first` from the card it passes where it can)
  WINDOW: 200, // the first search looks at the cards within this far of the two ends ...
  WIDE: 120, // ... the second at the whole graph and this much round it
  BUDGET: 16000, // the most expansions of one search
  LOOP: 3, // a way costs at most this many times the distance between the two ends (across and along) ...
  LOOP_EXTRA: 400, // ... and this much more: a line does not go round half the graph to reach a card that is next to it (that is the way of the channels round the whole graph, not of the grid)
  TRIES: 6, // the most lines of one drawing that try the grid for a better picture only (each costs a round when the grid has no way) ...
  EXTRA: 12000, // ... and the most of TOTAL they may use together: the lines that need the grid come first
  TOTAL: 100000, // the work of all the searches of one drawing (an expansion is one unit, a crossing of the grid a quarter): the lines after it take their next way
  MAX_NODES: 6000, // the most crossings of one grid: with more the tracks of each edge are fewer (down to the first lane), and a window that is still larger is not searched
  MERGE: 1.5, // two tracks nearer than this are one
  PARALLEL: 0.34, // a stretch of another line whose direction is within 20 degrees of an axis keeps company with a run along that axis
});

const DIRS = [
  [1, 0],
  [-1, 0],
  [0, 1],
  [0, -1],
]; // +x, -x, +y, -y: the order the neighbours are expanded in

/** The first index whose value is not below `v` (the length of the list if there is none). */
function lower(list, v) {
  let [lo, hi] = [0, list.length];
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (list[mid] < v) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

/** The first index whose value is above `v`. */
function upper(list, v) {
  let [lo, hi] = [0, list.length];
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (list[mid] <= v) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

/** A binary heap of states ordered by `f` (the sum of the cost so far and the least that is left), a tie by the least that is left (the state nearer the end first: a search in the open does not spread
 * over every path of equal cost), then by the order they were pushed in: no tie depends on anything but the search itself. */
class Heap {
  constructor() {
    this.f = [];
    this.h = [];
    this.seq = [];
    this.state = [];
    this.count = 0;
  }

  get size() {
    return this.f.length;
  }

  less(i, j) {
    if (this.f[i] !== this.f[j]) return this.f[i] < this.f[j];
    return this.h[i] !== this.h[j] ? this.h[i] < this.h[j] : this.seq[i] < this.seq[j];
  }

  swap(i, j) {
    for (const list of [this.f, this.h, this.seq, this.state]) [list[i], list[j]] = [list[j], list[i]];
  }

  push(f, h, state) {
    this.f.push(f);
    this.h.push(h);
    this.seq.push(this.count++);
    this.state.push(state);
    let i = this.f.length - 1;
    while (i > 0) {
      const parent = (i - 1) >> 1;
      if (!this.less(i, parent)) break;
      this.swap(i, parent);
      i = parent;
    }
  }

  top() {
    return this.f[0];
  }

  pop() {
    const [f, state] = [this.f[0], this.state[0]];
    const last = this.f.length - 1;
    this.swap(0, last);
    this.f.pop();
    this.h.pop();
    this.seq.pop();
    this.state.pop();
    let i = 0;
    for (;;) {
      const [a, b] = [2 * i + 1, 2 * i + 2];
      let best = i;
      if (a < this.f.length && this.less(a, best)) best = a;
      if (b < this.f.length && this.less(b, best)) best = b;
      if (best === i) break;
      this.swap(i, best);
      i = best;
    }
    return { f, state };
  }
}

/** The sorted tracks of one axis: the ends of the line come as they are (the line is exactly there), of the others two nearer than `MERGE` are one, and one that lies by an end is dropped. */
function sortedTracks(ends, others) {
  const fixed = [...new Set(ends.filter(Number.isFinite))];
  const merged = [];
  for (const v of others.filter(Number.isFinite).sort((a, b) => a - b)) {
    if ((!merged.length || v - merged[merged.length - 1] >= GRID.MERGE) && !fixed.some((e) => Math.abs(e - v) < GRID.MERGE)) merged.push(v);
  }
  return [...fixed, ...merged].sort((a, b) => a - b);
}

/** The tracks of an axis (`x` or `y`) for the cards in the window: the hugging ones for each edge and the middle of each narrow gap between two cards that face each other. */
function tracksOf(axis, cards, ends, rules, [lo, hi], count) {
  const [a0, a1, b0, b1] = axis === "x" ? ["x0", "x1", "y0", "y1"] : ["y0", "y1", "x0", "x1"];
  const hugging = [];
  for (const card of cards) {
    for (let k = 0; k < count; k += 1) {
      hugging.push(card[a0] - rules.first - k * rules.step, card[a1] + rules.first + k * rules.step);
    }
  }
  const middles = [];
  for (const left of cards) {
    let facing = null; // the nearest card to its right that it faces: the gap between them is a place for a track
    for (const right of cards) {
      const gap = right[a0] - left[a1];
      if (gap < rules.minBand || right[b0] >= left[b1] || left[b0] >= right[b1]) continue;
      if (!facing || gap < facing[a0] - left[a1]) facing = right;
    }
    if (facing && facing[a0] - left[a1] < 2 * (rules.first + rules.step)) middles.push((left[a1] + facing[a0]) / 2); // a wide gap has the tracks of its two edges
  }
  const inside = (v) => v >= lo && v <= hi;
  return sortedTracks(ends, [...hugging, ...middles].filter(inside));
}

const boxes = new WeakMap();
/** The extent of the points of a line (kept for as long as the array of points lives: the same line is looked at by many searches). */
function extentOf(points) {
  let found = boxes.get(points);
  if (!found) {
    found = { x0: Infinity, y0: Infinity, x1: -Infinity, y1: -Infinity };
    for (const p of points) [found.x0, found.y0, found.x1, found.y1] = [Math.min(found.x0, p.x), Math.min(found.y0, p.y), Math.max(found.x1, p.x), Math.max(found.y1, p.y)];
    boxes.set(points, found);
  }
  return found;
}

/** Do the points of a line come within `reach` of the window? */
function reaches(points, window, reach) {
  const box = extentOf(points);
  return box.x1 >= window.x0 - reach && box.x0 <= window.x1 + reach && box.y1 >= window.y0 - reach && box.y0 <= window.y1 + reach;
}

/**
 * The cost the other lines put on the edges of the grid, as two arrays (`across` the grid: the edges along x, then the edges along y): running nearer than `near` to a line in nearly the same direction
 * is a heavy cost, nearer than a lane to a line of another source a small one, and crossing a line a flat one (once for each edge it crosses).
 */
function occupy(grid, others, source, rules) {
  const { xs, ys, hPen, vPen } = grid;
  const [nx, ny] = [xs.length, ys.length];
  const [margin, box] = [rules.step, grid.box];
  for (const other of others) {
    const points = other.points;
    if (!reaches(points, box, margin)) continue;
    const alien = other.source !== source;
    const [first] = points;
    let [px, py] = [first.x, first.y];
    for (let k = 1; k < points.length; k += 1) {
      const p = points[k];
      if (k % 3 !== 0 && k !== points.length - 1) continue; // a segment of about 6 units (the points are 2 apart)
      const [ax, ay, bx, by] = [px, py, p.x, p.y];
      [px, py] = [p.x, p.y];
      if (Math.max(ax, bx) < box.x0 - margin || Math.min(ax, bx) > box.x1 + margin || Math.max(ay, by) < box.y0 - margin || Math.min(ay, by) > box.y1 + margin) continue;
      const [dx, dy] = [bx - ax, by - ay];
      const cross = other.short ? GRID.CROSS_SHORT : GRID.CROSS_COST;
      const size = Math.hypot(dx, dy);
      if (size < 1e-9) continue;
      const [x0, x1, y0, y1] = [Math.min(ax, bx), Math.max(ax, bx), Math.min(ay, by), Math.max(ay, by)];
      const flat = Math.abs(dy) <= GRID.PARALLEL * size;
      const upright = Math.abs(dx) <= GRID.PARALLEL * size;
      if (flat) {
        const y = (ay + by) / 2;
        for (let j = lower(ys, y - margin); j < ny && ys[j] < y + margin; j += 1) {
          const gap = Math.abs(ys[j] - y);
          const weight = gap < rules.near ? GRID.NEAR_COST : alien && gap < margin - 0.25 ? GRID.LANE_COST : 0;
          if (!weight) continue;
          const [i0, i1] = [Math.max(0, upper(xs, x0) - 1), Math.min(nx - 2, lower(xs, x1) - 1)];
          for (let i = i0; i <= i1; i += 1) hPen[j * (nx - 1) + i] += weight * Math.max(0, Math.min(xs[i + 1], x1) - Math.max(xs[i], x0));
        }
      }
      if (upright) {
        const x = (ax + bx) / 2;
        for (let i = lower(xs, x - margin); i < nx && xs[i] < x + margin; i += 1) {
          const gap = Math.abs(xs[i] - x);
          const weight = gap < rules.near ? GRID.NEAR_COST : alien && gap < margin - 0.25 ? GRID.LANE_COST : 0;
          if (!weight) continue;
          const [j0, j1] = [Math.max(0, upper(ys, y0) - 1), Math.min(ny - 2, lower(ys, y1) - 1)];
          for (let j = j0; j <= j1; j += 1) vPen[i * (ny - 1) + j] += weight * Math.max(0, Math.min(ys[j + 1], y1) - Math.max(ys[j], y0));
        }
      }
      // crossings: an edge along y at a column inside the stretch that the line passes, an edge along x at a row inside it
      if (!flat) {
        for (let j = upper(ys, y0); j < ny && ys[j] <= y1; j += 1) {
          const x = ax + ((ys[j] - ay) / dy) * dx;
          const i = upper(xs, x) - 1;
          if (i >= 0 && i < nx - 1) hPen[j * (nx - 1) + i] += cross;
        }
      }
      if (!upright) {
        for (let i = upper(xs, x0); i < nx && xs[i] <= x1; i += 1) {
          const y = ay + ((xs[i] - ax) / dx) * dy;
          const j = upper(ys, y) - 1;
          if (j >= 0 && j < ny - 1) vPen[i * (ny - 1) + j] += cross;
        }
      }
    }
  }
}

/** Marks what a rectangle shuts: the crossings strictly inside it (`nodePad` round it) and the edges that pass through it (`edgePad` round it; the edges along x if `along.x`, along y if `along.y`). */
function shut(grid, rect, nodePad, edgePad, { nodes = true, x = true, y = true, flag = grid.blocked } = {}) {
  const { xs, ys } = grid;
  const [nx, ny] = [xs.length, ys.length];
  if (nodes) {
    const [i0, i1] = [upper(xs, rect.x0 - nodePad), lower(xs, rect.x1 + nodePad) - 1];
    const [j0, j1] = [upper(ys, rect.y0 - nodePad), lower(ys, rect.y1 + nodePad) - 1];
    for (let j = j0; j <= j1; j += 1) for (let i = i0; i <= i1; i += 1) flag[j * nx + i] = 1;
  }
  const [ex0, ex1, ey0, ey1] = [rect.x0 - edgePad, rect.x1 + edgePad, rect.y0 - edgePad, rect.y1 + edgePad];
  if (x) {
    const [i0, i1] = [Math.max(0, upper(xs, ex0) - 1), Math.min(nx - 2, lower(xs, ex1) - 1)];
    for (let j = upper(ys, ey0); j < ny && ys[j] < ey1; j += 1) for (let i = i0; i <= i1; i += 1) grid.hBlocked[j * (nx - 1) + i] = 1;
  }
  if (y) {
    const [j0, j1] = [Math.max(0, upper(ys, ey0) - 1), Math.min(ny - 2, lower(ys, ey1) - 1)];
    for (let i = upper(xs, ex0); i < nx && xs[i] < ex1; i += 1) for (let j = j0; j <= j1; j += 1) grid.vBlocked[i * (ny - 1) + j] = 1;
  }
}

/** The cost of running beside a card nearer than the first lane (and not nearer than `clear`, where the card shuts the way): the edges along it, over the stretch the card has beside them. */
function crowd(grid, rect, rules) {
  const { xs, ys } = grid;
  const [nx, ny] = [xs.length, ys.length];
  const [near, far] = [rules.clear, rules.first - 0.5];
  for (const [lo, hi] of [[rect.y0 - far, rect.y0 - near], [rect.y1 + near, rect.y1 + far]]) {
    const [i0, i1] = [Math.max(0, upper(xs, rect.x0) - 1), Math.min(nx - 2, lower(xs, rect.x1) - 1)];
    for (let j = lower(ys, lo + 1e-9); j < ny && ys[j] <= hi + 1e-9; j += 1) {
      for (let i = i0; i <= i1; i += 1) grid.hPen[j * (nx - 1) + i] += GRID.CROWD_COST * Math.max(0, Math.min(xs[i + 1], rect.x1) - Math.max(xs[i], rect.x0));
    }
  }
  for (const [lo, hi] of [[rect.x0 - far, rect.x0 - near], [rect.x1 + near, rect.x1 + far]]) {
    const [j0, j1] = [Math.max(0, upper(ys, rect.y0) - 1), Math.min(ny - 2, lower(ys, rect.y1) - 1)];
    for (let i = lower(xs, lo + 1e-9); i < nx && xs[i] <= hi + 1e-9; i += 1) {
      for (let j = j0; j <= j1; j += 1) grid.vPen[i * (ny - 1) + j] += GRID.CROWD_COST * Math.max(0, Math.min(ys[j + 1], rect.y1) - Math.max(ys[j], rect.y0));
    }
  }
}

/** The straight way from a point of the grid out of a side, as far as it is free: the crossings along it, with the cost of getting there. */
function walk(grid, node, [dx, dy]) {
  const { xs, ys } = grid;
  const [nx, ny] = [xs.length, ys.length];
  const out = [];
  let [i, j, cost] = [node % nx, Math.floor(node / nx), 0];
  const origin = [xs[i], ys[j]];
  for (;;) {
    const [ni, nj] = [i + dx, j + dy];
    if (ni < 0 || nj < 0 || ni >= nx || nj >= ny) break;
    const edge = dx ? (dx > 0 ? j * (nx - 1) + i : j * (nx - 1) + ni) : dy > 0 ? i * (ny - 1) + j : i * (ny - 1) + nj;
    if (dx ? grid.hBlocked[edge] : grid.vBlocked[edge]) break;
    const length = Math.abs(xs[ni] - xs[i]) + Math.abs(ys[nj] - ys[j]);
    cost += length + (dx ? grid.hPen[edge] : grid.vPen[edge]);
    [i, j] = [ni, nj];
    if (grid.blocked[j * nx + i]) break;
    out.push({ node: j * nx + i, distance: Math.abs(xs[i] - origin[0]) + Math.abs(ys[j] - origin[1]), cost });
  }
  return out;
}

/**
 * One search on a window of the graph. Returns the corners of the way (the start, every bend, the end) or `null`: `reason` says why (`"none"`: no way exists in the window, `"budget"`).
 */
function search(request, window) {
  const { start, end, rules, source } = request;
  const inWindow = (r) => r.x1 + rules.clear > window.x0 && r.x0 - rules.clear < window.x1 && r.y1 + rules.clear > window.y0 && r.y0 - rules.clear < window.y1;
  const cards = request.cards.filter(inWindow);
  const bands = (request.bands ?? []).filter(inWindow);
  const zones = (request.zones ?? []).filter(inWindow);
  // the grid is as fine as the budget allows: tracks for each edge of a card (`TRACKS`, fewer the more cards the window holds: a lane beside the first is only needed where lines are stacked)
  const tracks = (count) => [tracksOf("x", cards, [start.x, end.x], rules, [window.x0, window.x1], count), tracksOf("y", cards, [start.y, end.y], rules, [window.y0, window.y1], count)];
  let [xs, ys] = tracks(1);
  if (xs.length * ys.length > GRID.MAX_NODES) return { reason: "budget", expanded: 0, cost: (xs.length * ys.length) / 4 }; // not even the first lanes fit: the window is too large for a grid
  let count = GRID.TRACKS;
  while (count > 1 && (xs.length + 2 * (count - 1) * cards.length) * (ys.length + 2 * (count - 1) * cards.length) > GRID.MAX_NODES) count -= 1; // an upper bound: the grid certainly fits
  if (count > 1) [xs, ys] = tracks(count);
  const [nx, ny] = [xs.length, ys.length];
  if (nx < 2 || ny < 2) return { reason: "none", expanded: 0, cost: 0 };
  const grid = {
    xs,
    ys,
    box: window,
    blocked: new Uint8Array(nx * ny), // a crossing a path may not use: inside a card that is not the line's own, or in the name or the "+" of a stage
    guard: new Uint8Array(nx * ny), // a crossing close to a card the line starts or ends at (only the run out of its side and into it may be there)
    hBlocked: new Uint8Array((nx - 1) * ny),
    vBlocked: new Uint8Array(nx * (ny - 1)),
    hPen: new Float32Array((nx - 1) * ny),
    vPen: new Float32Array(nx * (ny - 1)),
  };
  for (const card of cards) {
    if (card.own) {
      shut(grid, card, 0, 0, { nodes: false }); // a run does not enter its own card, and keeps `GUARD` from it ...
      shut(grid, card, GRID.GUARD, 0, { x: false, y: false, flag: grid.guard });
    } else shut(grid, card, rules.clear, rules.clear);
  }
  for (const card of cards) crowd(grid, card, rules);
  for (const zone of zones) shut(grid, zone, 0, 0);
  for (const band of bands) shut(grid, band, 0, 0, { nodes: false, y: false }); // the band of a stage's header: no run along it (one across it is fine, outside the name and the "+")
  occupy(grid, (request.others ?? []).filter((o) => o.points.length > 1), source, rules);

  const nodeOf = (point) => {
    const [i, j] = [lower(xs, point.x - 1e-6), lower(ys, point.y - 1e-6)];
    return j * nx + i;
  };
  const [startNode, endNode] = [nodeOf(start), nodeOf(end)];
  grid.blocked[startNode] = grid.blocked[endNode] = 0;
  const direction = (n) => DIRS.findIndex(([dx, dy]) => dx === n.x && dy === n.y);
  const [startDir, endDir] = [direction({ x: start.nx, y: start.ny }), direction({ x: -end.nx, y: -end.ny })]; // out of the start, and the way into the end
  const setup = (nx * ny) / 4; // what the grid cost to make, in the unit of an expansion
  if (startDir < 0 || endDir < 0) return { reason: "none", expanded: 0, cost: setup };
  const goals = new Map();
  for (const c of walk(grid, endNode, DIRS[direction({ x: end.nx, y: end.ny })])) if (c.distance >= GRID.MIN_STUB && !grid.guard[c.node]) goals.set(c.node, c);
  const firstSeed = walk(grid, startNode, DIRS[startDir]).find((c) => c.distance >= GRID.MIN_STUB && !grid.guard[c.node]);
  if (!firstSeed || !goals.size) return { reason: "none", expanded: 0, cost: setup };

  const g = new Map();
  const parent = new Map();
  const heap = new Heap();
  const heuristic = (node) => {
    const [rx, ry] = [Math.abs(xs[node % nx] - end.x), Math.abs(ys[Math.floor(node / nx)] - end.y)];
    return rx + ry + (rx > 1e-9 && ry > 1e-9 ? GRID.CORNER_COST : 0); // what is left is at least the distance, and a bend if the end is not in line with the crossing
  };
  const seed = firstSeed.node * 4 + startDir;
  g.set(seed, firstSeed.cost);
  parent.set(seed, -1);
  heap.push(firstSeed.cost + heuristic(firstSeed.node), heuristic(firstSeed.node), seed);
  let best = { total: Infinity, state: -1, goal: null };
  let expanded = 0;
  const limit = GRID.LOOP * (Math.abs(start.x - end.x) + Math.abs(start.y - end.y)) + GRID.LOOP_EXTRA;
  while (heap.size && heap.top() < best.total && heap.top() <= limit) {
    const { f, state } = heap.pop();
    const [node, dir] = [state >> 2, state & 3];
    const cost = g.get(state);
    if (f > cost + heuristic(node) + 1e-9) continue; // a stale entry: the state was reached by a cheaper way since
    expanded += 1;
    if (expanded > GRID.BUDGET) return { reason: "budget", expanded, cost: setup + expanded };
    const goal = goals.get(node);
    if (goal && dir !== (endDir ^ 1)) {
      const total = cost + goal.cost + (dir === endDir ? 0 : GRID.CORNER_COST);
      if (total < best.total) best = { total, state, goal };
    }
    const [i, j] = [node % nx, Math.floor(node / nx)];
    for (let nd = 0; nd < 4; nd += 1) {
      if (nd === (dir ^ 1)) continue; // no way back
      const [dx, dy] = DIRS[nd];
      const [ni, nj] = [i + dx, j + dy];
      if (ni < 0 || nj < 0 || ni >= nx || nj >= ny) continue;
      const target = nj * nx + ni;
      if (grid.blocked[target] || grid.guard[target]) continue;
      const edge = dx ? j * (nx - 1) + Math.min(i, ni) : i * (ny - 1) + Math.min(j, nj);
      if (dx ? grid.hBlocked[edge] : grid.vBlocked[edge]) continue;
      const length = Math.abs(xs[ni] - xs[i]) + Math.abs(ys[nj] - ys[j]);
      const next = cost + length + (dx ? grid.hPen[edge] : grid.vPen[edge]) + (nd === dir ? 0 : GRID.CORNER_COST);
      const key = target * 4 + nd;
      if (next < (g.get(key) ?? Infinity) - 1e-9) {
        g.set(key, next);
        parent.set(key, state);
        const left = heuristic(target);
        heap.push(next + left, left, key);
      }
    }
  }
  if (best.state < 0 || best.total > limit) return { reason: "none", expanded, cost: setup + expanded };
  const nodes = [];
  for (let state = best.state; state >= 0; state = parent.get(state)) nodes.push(state >> 2);
  nodes.reverse();
  const at = (n) => ({ x: xs[n % nx], y: ys[Math.floor(n / nx)] });
  const corners = [{ x: start.x, y: start.y }, ...nodes.map(at), { x: end.x, y: end.y }];
  return { corners: straightened(corners), expanded, cost: setup + expanded };
}

/** The same corners without the points that lie on a straight piece between their neighbours, and without a repeat. */
function straightened(points) {
  const out = [];
  for (const p of points) {
    const last = out[out.length - 1];
    if (last && Math.abs(last.x - p.x) < 1e-6 && Math.abs(last.y - p.y) < 1e-6) continue;
    const before = out[out.length - 2];
    if (before && last && ((Math.abs(before.x - last.x) < 1e-6 && Math.abs(last.x - p.x) < 1e-6) || (Math.abs(before.y - last.y) < 1e-6 && Math.abs(last.y - p.y) < 1e-6))) out.pop();
    out.push(p);
  }
  return out;
}

// ── the same question is asked again (the rounds of the model, the next frame while a card is dragged): a search is kept by what it was given ───────────────────────────────────

const MEMO_SIZE = 400;
const memo = new Map(); // fingerprint -> the answer of a search; a pure function's cache: what is returned is the same with or without it
const float = new Float64Array(1);
const words = new Uint32Array(float.buffer);

/** Two 32-bit hashes of a list of numbers, exactly (the bits of each number): a search with the same fingerprint was given the same window, cards, ends and lines. */
function fingerprint(request, window, near) {
  let [h1, h2] = [0x811c9dc5, 0x9e3779b9];
  const mix = (v) => {
    float[0] = v;
    for (const w of words) {
      h1 = Math.imul(h1 ^ w, 0x01000193);
      h2 = Math.imul(h2 + w, 0x85ebca6b) ^ (h2 >>> 13);
    }
  };
  const { start, end, rules } = request;
  for (const v of [window.x0, window.y0, window.x1, window.y1, start.x, start.y, start.nx, start.ny, end.x, end.y, end.nx, end.ny, rules.first, rules.step, rules.clear, rules.near, rules.minBand]) mix(v);
  for (const list of [request.cards, request.bands ?? [], request.zones ?? []]) {
    mix(-1);
    for (const r of list) if (near(r)) for (const v of [r.x0, r.y0, r.x1, r.y1, r.own ? 1 : 0]) mix(v);
  }
  const reach = rules.step + 24; // a segment of a line (6 units) that touches the window and its margin
  for (const other of request.others ?? []) {
    const { points } = other;
    if (!reaches(points, window, reach)) continue;
    mix(-2);
    mix(other.source === request.source ? 1 : 0);
    mix(other.short ? 1 : 0);
    if (typeof other.sig === "string") {
      for (let k = 0; k < other.sig.length; k += 1) mix(other.sig.charCodeAt(k)); // what the line was made from says its points
      continue;
    }
    for (let k = 0; k < points.length; k += 1) {
      const p = points[k];
      if (p.x < window.x0 - reach || p.x > window.x1 + reach || p.y < window.y0 - reach || p.y > window.y1 + reach) continue;
      mix(k % 3); // the segments are cut at every third point
      mix(p.x);
      mix(p.y);
    }
  }
  return `${h1 >>> 0}:${h2 >>> 0}`;
}

/**
 * One search, kept: the answer comes back with the number of units of work (`cost`) it took, so a meter that is charged for it is charged the same whether it was worked out now or before. A question that
 * was asked before in the same drawing (the `meter` keeps the answers of it) has the same answer and costs nothing again: the later rounds of the model ask most of what the first asked.
 */
function remembered(request, window, meter) {
  const near = (r) => r.x1 + request.rules.clear > window.x0 && r.x0 - request.rules.clear < window.x1 && r.y1 + request.rules.clear > window.y0 && r.y0 - request.rules.clear < window.y1;
  const key = fingerprint(request, window, near);
  const again = meter?.answers?.get(key);
  if (again) return { ...again, cost: 0 };
  if (meter && meter.left <= 0) return { reason: "budget", expanded: 0, cost: 0 };
  let found = memo.get(key);
  if (!found) {
    found = search(request, window);
    memo.set(key, found);
    if (memo.size > MEMO_SIZE) memo.delete(memo.keys().next().value);
  }
  if (meter) {
    meter.left -= found.cost;
    meter.answers?.set(key, found);
  }
  return found;
}

/**
 * The way of one line on the grid.
 * @param {object} request
 * @param {{x: number, y: number, nx: number, ny: number}} request.start where the line leaves its card, and the unit vector out of the side it leaves by
 * @param {{x: number, y: number, nx: number, ny: number}} request.end where it arrives, and the unit vector out of the side it arrives at (the line comes in against it)
 * @param {{x0: number, y0: number, x1: number, y1: number, own?: boolean}[]} request.cards the cards; `own` for the two the line joins (it may touch them at its ends only)
 * @param {{x0: number, y0: number, x1: number, y1: number}[]} [request.bands] the headers of the stages: no run along them
 * @param {{x0: number, y0: number, x1: number, y1: number}[]} [request.zones] the name and the "+" of a stage's header: no path through them
 * @param {{points: {x: number, y: number}[], source: string, short?: boolean, sig?: string}[]} [request.others] the lines that are drawn already (a point every 2 units), with the card each comes from whether it is a free one shorter than its stroke is wide (a crossing covers over half of it), and `sig`: what it was made from, which says its points (the same text for the same points; without it the points are read)
 * @param {string} [request.source] the card this line comes from
 * @param {{first: number, step: number, clear: number, near: number, minBand: number}} request.rules the distances of the model (first lane, lane, clearance, side by side, narrowest gap)
 * @param {{left: number, answers?: Map}} [meter] the work that is left for a whole drawing (in the unit of `BUDGET`): every search is charged what it cost, and none is begun when it is used up; the same drawing is charged the
 *   same. With `answers` (a Map) a question that was asked before in the drawing has its answer again and costs nothing
 * @returns {{corners: {x: number, y: number}[], reason?: undefined} | {corners?: undefined, reason: "none" | "budget"}} the corners of the way (the first is `start`, the last `end`), or why there is none
 */
export function gridRoute(request, meter = null) {
  const { start, end } = request;
  const around = [...request.cards, ...(request.zones ?? [])];
  const everything = around.length ? { x0: Math.min(...around.map((r) => r.x0)), y0: Math.min(...around.map((r) => r.y0)), x1: Math.max(...around.map((r) => r.x1)), y1: Math.max(...around.map((r) => r.y1)) } : { x0: 0, y0: 0, x1: 0, y1: 0 };
  const box = { x0: Math.min(start.x, end.x), y0: Math.min(start.y, end.y), x1: Math.max(start.x, end.x), y1: Math.max(start.y, end.y) };
  const near = { x0: box.x0 - GRID.WINDOW, y0: box.y0 - GRID.WINDOW, x1: box.x1 + GRID.WINDOW, y1: box.y1 + GRID.WINDOW };
  const whole = { x0: Math.min(everything.x0, box.x0) - GRID.WIDE, y0: Math.min(everything.y0, box.y0) - GRID.WIDE, x1: Math.max(everything.x1, box.x1) + GRID.WIDE, y1: Math.max(everything.y1, box.y1) + GRID.WIDE };
  const sameWindow = near.x0 <= whole.x0 && near.y0 <= whole.y0 && near.x1 >= whole.x1 && near.y1 >= whole.y1;
  const found = remembered(request, near, meter);
  if (found.corners || sameWindow || found.reason === "budget") return found; // the wide window is no cheaper: a search that ran out of budget in the small one is not repeated in the large one
  return remembered(request, whole, meter);
}
