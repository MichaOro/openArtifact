import assert from "node:assert/strict";
import test from "node:test";

import { conversionRows, formatPoints, validWeight } from "../../openartifact/static/js/components/quota-model.js";

const DEFAULTS = { claude_code: 1.0, opencode: 0.9, internal: 0.2 };

test("the conversion is derived from the weights: 1 Claude = 1.11 OpenCode = 5 internal", () => {
  const rows = conversionRows(DEFAULTS);
  const claude = rows.find((row) => row.kind === "claude_code");
  assert.deepEqual(claude.others, [
    { kind: "opencode", per: "1.11" },
    { kind: "internal", per: "5" },
  ]);
});

test("1 internal = 0.2 Claude = 0.22 OpenCode (the owner's 0.25 is not reachable with 0.9 and 0.2 on one scale)", () => {
  const internal = conversionRows(DEFAULTS).find((row) => row.kind === "internal");
  assert.deepEqual(internal.others, [
    { kind: "claude_code", per: "0.2" },
    { kind: "opencode", per: "0.22" },
  ]);
});

test("1 OpenCode = 0.9 Claude = 4.5 internal", () => {
  const opencode = conversionRows(DEFAULTS).find((row) => row.kind === "opencode");
  assert.deepEqual(opencode.others, [
    { kind: "claude_code", per: "0.9" },
    { kind: "internal", per: "4.5" },
  ]);
});

test("rounding is half up on integer hundredths, so 0.25 / 0.8 = 0.3125 shows 0.31 and 0.5 / 0.8 = 0.625 shows 0.63", () => {
  const rows = conversionRows({ claude_code: 1, opencode: 0.8, internal: 0.25 });
  assert.equal(rows.find((row) => row.kind === "internal").others.find((o) => o.kind === "opencode").per, "0.31");
  const half = conversionRows({ claude_code: 1, opencode: 0.8, internal: 0.5 });
  assert.equal(half.find((row) => row.kind === "internal").others.find((o) => o.kind === "opencode").per, "0.63");
});

test("a weight that is not valid gives no rows (the page says to enter one)", () => {
  assert.equal(conversionRows({ ...DEFAULTS, internal: -1 }), null);
  assert.equal(conversionRows({ ...DEFAULTS, opencode: null }), null);
  assert.equal(conversionRows({ ...DEFAULTS, claude_code: "x" }), null);
  assert.equal(conversionRows({ ...DEFAULTS, claude_code: 1.234 }), null);
});

test("a weight is at least 0 with at most two decimals", () => {
  for (const good of [0, 0.01, 0.9, 1, 2.5, 100]) assert.equal(validWeight(good), true, String(good));
  for (const bad of [-1, 0.001, 1.234, NaN, Infinity, null, undefined, "1", true]) assert.equal(validWeight(bad), false, String(bad));
});

test("points are shown with at most two decimals and no trailing zeros", () => {
  assert.equal(formatPoints(500), "5");
  assert.equal(formatPoints(450), "4.5");
  assert.equal(formatPoints(111), "1.11");
  assert.equal(formatPoints(20), "0.2");
});

// -- a weight of 0 takes no place (card #435) --

test("a weight of 0 is valid, a negative one and a third decimal are not", () => {
  for (const good of [0, 0.01]) assert.equal(validWeight(good), true, String(good));
  for (const bad of [-0.01, -1, 0.001, 1.234]) assert.equal(validWeight(bad), false, String(bad));
});

test("a kind of weight 0 takes no place: its row is free and has no numbers, nobody is compared to it", () => {
  const rows = conversionRows({ claude_code: 1, opencode: 0.9, internal: 0 });
  const internal = rows.find((row) => row.kind === "internal");
  assert.deepEqual({ free: internal.free, others: internal.others }, { free: true, others: [] });
  const claude = rows.find((row) => row.kind === "claude_code");
  assert.equal(claude.free, false);
  assert.deepEqual(claude.others, [{ kind: "opencode", per: "1.11" }]); // no "1 Claude = infinity internal"
});

test("all weights 0: every row is free and there is no division at all", () => {
  const rows = conversionRows({ claude_code: 0, opencode: 0, internal: 0 });
  assert.deepEqual(rows.map((row) => [row.free, row.others.length]), [[true, 0], [true, 0], [true, 0]]);
});

test("rows of nonzero weights are not free", () => {
  assert.ok(conversionRows(DEFAULTS).every((row) => row.free === false));
});
