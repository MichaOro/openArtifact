/* The lane headers are fitted with all reads together and all writes together (static/js/tasks/lane-header-fit.js, ADR-190 5.7).
 * A fake page logs every read of layout ("R") and every write to the DOM ("W") in order; a read after a write forces the browser to lay the page out. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { fitHeaders } from "../../openartifact/static/js/tasks/lane-header-fit.js";
import { LaneHeader } from "../../openartifact/static/js/tasks/lane-header.js";

let log = [];

function element({ width = 30, extra = {} } = {}) {
  let hidden = false;
  const dataset = new Proxy({}, { set: (target, key, value) => ((target[key] = value), log.push("W"), true) });
  const el = { dataset, style: {}, title: "", textContent: "Backlog", isConnected: true, setAttribute() {}, addEventListener() {}, remove() {}, click() {}, append: () => log.push("W"), ...extra };
  Object.defineProperty(el, "hidden", { get: () => hidden, set: (value) => ((hidden = value), log.push("W")) });
  Object.defineProperty(el, "offsetWidth", { get: () => (log.push("R"), width) });
  return el;
}

/** A section with a header of the given width: three configured elements of 30 px, the menu 30 px, the reserved title 53 px, no gap. */
function section(headerWidth) {
  const parts = {
    ".lane__header": element({ extra: { isConnected: true } }),
    ".lane__title": element(),
    "[data-lane-name]": element(),
    "[data-lane-tools]": element(),
    ".lane__count": element(),
    "[data-lane-sort]": element(),
    "[data-create-task]": element(),
    "[data-lane-collapse]": element(),
    "[data-lane-fold]": element(),
    "[data-lane-menu]": element(),
  };
  Object.defineProperty(parts[".lane__header"], "clientWidth", { get: () => (log.push("R"), headerWidth) });
  return { dataset: {}, classList: { contains: () => false }, hasAttribute: () => false, querySelector: (selector) => parts[selector] ?? null, parts };
}

function stubBrowser() {
  const frames = [];
  globalThis.requestAnimationFrame = (callback) => frames.push(callback);
  globalThis.cancelAnimationFrame = () => {};
  globalThis.getComputedStyle = () => (log.push("R"), { paddingLeft: "0px", paddingRight: "0px", columnGap: "0px", width: "10px", fontStyle: "normal", fontWeight: "400", fontSize: "12px", fontFamily: "x", letterSpacing: "0px", textTransform: "none" });
  globalThis.document = { createElement: () => ({ getContext: () => ({ font: "", measureText: () => ({ width: 40 }) }) }) };
  return frames;
}

/** The kinds of operation in a row: ["W", "W", "R", "R", "W"] becomes "W R W". */
const phases = (entries) => entries.filter((entry, i) => entry !== entries[i - 1]).join(" ");

test("fitHeaders does every write of the first step, then every read, then every write of the last step", () => {
  const trace = [];
  const header = (name, mode) => ({
    prepare: () => trace.push(`prepare ${name}`),
    measure: () => (trace.push(`measure ${name}`), mode === null ? null : { mode }),
    apply: (measured) => trace.push(`apply ${name} ${measured.mode}`),
  });
  const a = header("a", "fold");
  fitHeaders([a, header("b", null), header("c", "bare"), a]);
  assert.deepEqual(trace, ["prepare a", "prepare b", "prepare c", "measure a", "measure b", "measure c", "apply a fold", "apply c bare"], "a header asked twice is fitted once; a header with nothing to measure is not applied");
});

test("fit() of 12 lanes reads layout once per frame and never alternates reads and writes", () => {
  log = [];
  const frames = stubBrowser();
  const widths = [200, 150, 100, 200, 150, 100, 200, 150, 100, 200, 150, 100];
  const sections = widths.map(section);
  const headers = sections.map((s) => new LaneHeader(s));
  headers.forEach((header) => header.fit()); // asked again, as setLanes and the counts do
  assert.equal(frames.length, 1, "ONE frame for all 12 headers");
  log = [];
  frames.shift()();
  assert.equal(phases(log), "W R W", `writes, then one block of reads, then writes: ${phases(log)}`);
  assert.equal(log.indexOf("R") > 0 && log.lastIndexOf("R") < log.lastIndexOf("W"), true);
  const reads = log.filter((entry) => entry === "R").length;
  assert.equal(reads, 12 * 11, "the reads are the ones the header-by-header fit made (2 widths, 5 computed styles, 3 elements, the menu); only their order changed");
  // The mode each header chose is the one the old header-by-header fit chose for its room: 200 px inline, 150 px fold, 100 px bare.
  assert.deepEqual(sections.map((s) => s.parts[".lane__header"].dataset.laneHeader), widths.map((w) => (w >= 173 ? "inline" : w >= 113 ? "fold" : "bare")));
});

test("a header that is folded or not in the page is not measured", () => {
  log = [];
  const frames = stubBrowser();
  const folded = section(200);
  folded.classList.contains = () => true; // lane--collapsed
  const gone = section(200);
  gone.parts[".lane__header"].isConnected = false;
  const headers = [new LaneHeader(folded), new LaneHeader(gone)];
  headers.forEach((header) => header.fit());
  log = [];
  frames.shift()();
  assert.equal(log.filter((entry) => entry === "R").length, 0);
});
