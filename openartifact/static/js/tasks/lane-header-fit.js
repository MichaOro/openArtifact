/* Fitting the lane headers without forcing layout again and again (ADR-190 5.7).
 *
 * A header is fitted in three steps: draw it with everything inline (write), measure it (read: its width, the computed styles, the width of each
 * element), draw it for the room it has (write). Done header by header, every header's first write throws away the layout the previous header's reads
 * had just paid for: 12 lanes made 12 layouts. `fitHeaders` does the steps for ALL headers of a frame together, so the reads stand side by side and
 * the browser lays out once; the result of every header is the one it had before, each header being measured against its own room.
 *
 * A header is an object with `prepare()` (writes), `measure()` (reads; the numbers `apply` needs, or null when there is nothing to fit) and
 * `apply(measured)` (writes). Pure: no DOM here. */
import { FrameBatcher } from "../loading/frame-batcher.js";

/** Fit these headers: all writes of the first step, then all reads, then all writes of the last step. */
export function fitHeaders(headers) {
  const unique = [...new Set(headers)];
  for (const header of unique) header.prepare();
  const measured = unique.map((header) => header.measure());
  unique.forEach((header, index) => {
    if (measured[index] !== null) header.apply(measured[index]);
  });
}

/** The headers that asked to be fitted in this frame (a header asks again and again while a lane is being drawn): fitted once, together. */
const queue = new FrameBatcher((entries) => fitHeaders(entries.keys()));

/** Fit this header in the next frame, together with every other one that asked until then. */
export function requestFit(header) {
  queue.push(header, header);
}

/** Fit these headers now (a resize: the browser has laid the page out already, and a frame later would show the old fit once), all together. */
export function fitNow(headers) {
  for (const header of headers) queue.drop(header);
  fitHeaders(headers);
}
