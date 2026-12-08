/* Where a connection runs under a card. The lines are drawn over the cards (ports have to stay reachable), but a card is what carries the
 * information: the full line is clipped to the free part of the canvas, a pale copy to the cards, and only the free part takes the pointer.
 * This file is the geometry of that: the cards as rectangles that do not overlap (a clip path needs them so), and the clip of the rest. */

const REACH = 1e6; // the "whole canvas" of the free area: far beyond anything a pipeline places

/** The union of the boxes `{x, y, width, height}` as rectangles that do not overlap, in the order of the canvas (top to bottom, left to right). */
export function coveredRects(boxes) {
  const ys = [...new Set(boxes.flatMap((b) => [b.y, b.y + b.height]))].sort((a, b) => a - b);
  const rects = [];
  for (let i = 0; i + 1 < ys.length; i += 1) {
    const [top, bottom] = [ys[i], ys[i + 1]];
    const spans = boxes
      .filter((b) => b.y < bottom && b.y + b.height > top)
      .map((b) => [b.x, b.x + b.width])
      .sort((a, b) => a[0] - b[0]);
    const merged = [];
    for (const span of spans) {
      const last = merged[merged.length - 1];
      if (last && span[0] <= last[1]) last[1] = Math.max(last[1], span[1]);
      else merged.push([...span]);
    }
    for (const [left, right] of merged) {
      const above = rects.find((r) => r.x === left && r.width === right - left && r.y + r.height === top);
      if (above) above.height += bottom - top; // the same span as the band above: one rectangle, so there is no seam between the two
      else rects.push({ x: left, y: top, width: right - left, height: bottom - top });
    }
  }
  return rects;
}

/** Is the point under one of the rectangles? */
export function covers(rects, point) {
  return rects.some((r) => point.x >= r.x && point.x <= r.x + r.width && point.y >= r.y && point.y <= r.y + r.height);
}

/** Does the box `{x, y, width, height}` share area with one of the rectangles (a box that only touches an edge does not)? */
export function overlaps(rects, box) {
  return rects.some((r) => box.x < r.x + r.width && box.x + box.width > r.x && box.y < r.y + r.height && box.y + box.height > r.y);
}

/** The path of everything except the rectangles (use it with `clip-rule="evenodd"`: the rectangles must not overlap, see `coveredRects`). */
export function freeAreaPath(rects) {
  const outer = `M -${REACH} -${REACH} h ${2 * REACH} v ${2 * REACH} h -${2 * REACH} z`;
  return [outer, ...rects.map((r) => `M ${r.x} ${r.y} h ${r.width} v ${r.height} h -${r.width} z`)].join(" ");
}

/** The length along a line (its points: `pointAt(length)`) that is nearest to `at`. */
export function nearestLength(total, pointAt, at, step = 4) {
  let best = 0;
  let bestDistance = Infinity;
  for (let length = 0; length <= total + step; length += step) {
    const point = pointAt(Math.min(length, total));
    const distance = Math.hypot(point.x - at.x, point.y - at.y);
    if (distance < bestDistance) [best, bestDistance] = [Math.min(length, total), distance];
  }
  return best;
}

/**
 * The length along a line of `total` where its bar sits: on the free stretch (`isCovered(length)` is false there) that holds `near`, the length the
 * pointer is at, or else the one nearest the middle; on that stretch as near the middle as it can be, `margin` away from its ends so the bar
 * does not reach over a card. A line that is covered everywhere keeps the bar in the middle.
 */
export function barStop(total, isCovered, near = null, margin = 0, step = 4) {
  const middle = total / 2;
  let seed = near !== null && !isCovered(near) ? near : null;
  for (let offset = 0; seed === null && offset <= middle; offset += step) {
    seed = [middle - offset, middle + offset].find((at) => !isCovered(at)) ?? null;
  }
  if (seed === null) return middle;
  let [from, to] = [seed, seed];
  while (from - step >= 0 && !isCovered(from - step)) from -= step;
  while (to + step <= total && !isCovered(to + step)) to += step;
  return to - from < 2 * margin ? (from + to) / 2 : Math.min(Math.max(middle, from + margin), to - margin);
}
