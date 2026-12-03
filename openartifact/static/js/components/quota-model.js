/* What the "Equals" line of the weighted quota (Settings > Personal, ADR-128) shows: how many agents of one kind one agent of another kind
 * takes the place of, derived from the three weights and never stored. Whole hundredths are used, so no float error enters (the server does
 * the same in `engine/quota.py`, `conversion_table`). Pure functions, unit-tested (tests/js/quota-model.test.mjs). */

/** The kinds in the order the page lists them (the names of `agents/runtimes.py`). */
export const KINDS = ["claude_code", "opencode", "internal"];

/** A weight is a number of at least 0 with at most two decimals; 0 takes no place (card #435). */
export function validWeight(value) {
  if (typeof value !== "number" || !Number.isFinite(value) || value < 0) return false;
  return Math.abs(Math.round(value * 100) - value * 100) < 1e-9;
}

/** Hundredths as text with at most two decimals and no trailing zeros: 500 -> "5", 450 -> "4.5", 111 -> "1.11". */
export function formatPoints(hundredths) {
  const whole = Math.trunc(hundredths / 100);
  const rest = String(hundredths % 100).padStart(2, "0").replace(/0+$/, "");
  return rest ? `${whole}.${rest}` : String(whole);
}

/** One row per kind: `{kind, free, others: [{kind, per}]}`, "1 of this equals `per` of that". `null` while a weight is not valid.
 * A kind of weight 0 is `free` (it takes no place, the page says so) and a kind of weight 0 is left out of `others` of the rows of the
 * others: nothing is divided by 0 and there is no "infinity". The server does the same (`conversion_table` has no number there). */
export function conversionRows(weights) {
  if (!KINDS.every((kind) => validWeight(weights?.[kind]))) return null;
  const hundredths = Object.fromEntries(KINDS.map((kind) => [kind, Math.round(weights[kind] * 100)]));
  return KINDS.map((kind) => ({
    kind,
    free: hundredths[kind] === 0,
    others: (hundredths[kind] === 0 ? [] : KINDS.filter((other) => other !== kind && hundredths[other] > 0)).map((other) => ({
      kind: other,
      // half up in whole numbers: round(a * 100 / b) without a float division
      per: formatPoints(Math.floor((hundredths[kind] * 200 + hundredths[other]) / (2 * hundredths[other]))),
    })),
  }));
}
