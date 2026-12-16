/* Where the labels of the lines of the Mapping tab sit once the router has placed them, without a DOM (ADR-181, update of 2026-12-15). Every label is a rectangle of its own size (`LABEL_PAD` kept
 * round it) that no other label may enter. A label on a vertical run has priority: it stays where the router put it. A label on a horizontal run gives way: it slides along its own run, to the
 * nearest place that is free (the right side first, so that the picture is the same for the same input), and stays on the run. A label that is on no straight run (a curve, a place beside the
 * line) stays, and so does a label for which no free place exists: it overlaps rather than disappears. Nothing moves a line: the runs are the router's (lanes: `spaceRuns` of mapping-routes-model.js).
 * The result depends on the input and its order only, and running it on its own output changes nothing. */

export const LABEL_PAD = 3; // the room two labels keep between them
export const SLIDE_STEP = 2; // the steps a label slides along its run

/** The rectangle of a label (`{x, y, width, height}`, the centre and the size) that another label has to keep out of: the label itself, `LABEL_PAD` round it. */
export function labelBox(label, pad = LABEL_PAD) {
  return { x0: label.x - label.width / 2 - pad, y0: label.y - label.height / 2 - pad, x1: label.x + label.width / 2 + pad, y1: label.y + label.height / 2 + pad };
}

/** Do two rectangles share area (touching edges is no overlap)? */
export const intersects = (a, b) => a.x0 < b.x1 && a.x1 > b.x0 && a.y0 < b.y1 && a.y1 > b.y0;

const SAME = 0.6; // two coordinates nearer than this are one (the points of a rounded path are not exact)

/**
 * The straight horizontal or vertical run of a path that a point lies on: the run is the stretch of consecutive points that keep one `y` (horizontal) or one `x` (vertical).
 * @param {{x: number, y: number}[]} points the points of the path, in order
 * @param {{x: number, y: number}} at the centre of the label
 * @returns {{orientation: "h"|"v", x0: number, y0: number, x1: number, y1: number}|null} the longer of the two when the point is on both (a corner), null when it is on no straight run
 */
export function runAt(points, at) {
  if (!points?.length) return null;
  let nearest = 0;
  let best = Infinity;
  points.forEach((p, i) => {
    const d = Math.hypot(p.x - at.x, p.y - at.y);
    if (d < best) [best, nearest] = [d, i];
  });
  const found = [];
  for (const [orientation, along, across] of [["h", "x", "y"], ["v", "y", "x"]]) {
    if (Math.abs(points[nearest][across] - at[across]) > SAME) continue;
    let [lo, hi] = [nearest, nearest];
    while (lo > 0 && Math.abs(points[lo - 1][across] - points[nearest][across]) < SAME) lo -= 1;
    while (hi < points.length - 1 && Math.abs(points[hi + 1][across] - points[nearest][across]) < SAME) hi += 1;
    if (hi === lo) continue;
    const [a, b] = [points[lo][along], points[hi][along]];
    const [from, to] = [Math.min(a, b), Math.max(a, b)];
    found.push(orientation === "h" ? { orientation, x0: from, y0: points[nearest].y, x1: to, y1: points[nearest].y } : { orientation, x0: points[nearest].x, y0: from, x1: points[nearest].x, y1: to });
  }
  if (!found.length) return null;
  const length = (r) => r.x1 - r.x0 + (r.y1 - r.y0);
  return found.sort((p, q) => length(q) - length(p))[0];
}

/**
 * The places of the labels with no two of them overlapping, where that can be had.
 * @param {{id: string, x: number, y: number, width: number, height: number, run?: {orientation: "h"|"v", x0: number, y0: number, x1: number, y1: number}|null}[]} labels in the order that breaks ties
 *   (the router's rank); `run` is the straight run the label sits on (`runAt`)
 * @param {{x0: number, y0: number, x1: number, y1: number}[]} [obstacles] rectangles (the cards) a label that kept clear of them keeps clear of while it slides
 * @returns {Map<string, {x: number, y: number, moved: boolean}>} for each label its centre; only a label on a horizontal run moves, and only along it
 */
export function resolveLabels(labels, obstacles = []) {
  const result = new Map();
  const placed = [];
  const keep = (label) => {
    result.set(label.id, { x: label.x, y: label.y, moved: false });
    placed.push(labelBox(label));
  };
  const sliding = labels.filter((label) => label.run?.orientation === "h");
  for (const label of labels) if (label.run?.orientation !== "h") keep(label); // the labels on a vertical run, and those on no run, are first and stay
  const taken = (box) => placed.some((other) => intersects(box, other));
  for (const label of sliding) {
    const clearOfCards = !obstacles.some((o) => intersects(labelBox(label, 0), o));
    const ok = (x) => {
      const box = labelBox({ ...label, x });
      return !taken(box) && (!clearOfCards || !obstacles.some((o) => intersects(labelBox({ ...label, x }, 0), o)));
    };
    let x = label.x;
    if (!ok(x)) {
      const [lo, hi] = [label.run.x0 + label.width / 2, label.run.x1 - label.width / 2]; // the whole label stays on its run
      x = null;
      for (let k = 1; lo <= hi && k * SLIDE_STEP <= hi - lo + SLIDE_STEP; k += 1) {
        const found = [label.x + k * SLIDE_STEP, label.x - k * SLIDE_STEP].find((c) => c >= lo && c <= hi && ok(c)); // the right first
        if (found !== undefined) {
          x = found;
          break;
        }
      }
    }
    const at = x ?? label.x; // no free place: the label stays and overlaps
    result.set(label.id, { x: at, y: label.y, moved: at !== label.x });
    placed.push(labelBox({ ...label, x: at }));
  }
  return result;
}
