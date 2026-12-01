/* The handbook section of Settings > Personal > Assistant without the DOM (static/js/settings/handbook-model.js): what the state and the last
 * update say, and when the two fields differ from what is saved. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { factRows, isDirty, parseUtc, resultLine } from "../../openartifact/static/js/settings/handbook-model.js";

const when = (text) => `at ${text}`;
const LOADED = { loaded: true, pages: 3, source_version: "0.2.0", source_ref: "main@0123456", fetched_at: "2026-12-01 08:00:00", repository: "a/b", ref: "main" };

test("a handbook that is not loaded says so and nothing else", () => {
  assert.deepEqual(factRows({ loaded: false, pages: 0 }, when), [["State", "Not loaded"]]);
});

test("a loaded handbook shows its version, source, date and number of pages", () => {
  assert.deepEqual(factRows(LOADED, when), [
    ["State", "Loaded"],
    ["Version", "0.2.0"],
    ["Source", "main@0123456"],
    ["Fetched", "at 2026-12-01 08:00:00"],
    ["Pages", "3"],
  ]);
  assert.equal(factRows({ ...LOADED, source_version: null }, when)[1][1], "Unknown");
});

test("the last update is Updated, Already up to date, or the error; none is nothing", () => {
  const base = { pages: 3, fetched_at: "2026-12-01 08:00:00", error: null };
  assert.equal(resultLine(null), null);
  assert.deepEqual(resultLine({ ...base, status: "updated" }, when), { kind: "ok", text: "Updated: at 2026-12-01 08:00:00" });
  assert.deepEqual(resultLine({ ...base, status: "up_to_date" }, when), { kind: "ok", text: "Already up to date: at 2026-12-01 08:00:00" });
  const failed = resultLine({ ...base, status: "failed", error: "the repository or the branch was not found" }, when);
  assert.equal(failed.kind, "error");
  assert.match(failed.text, /Update failed .*: the repository or the branch was not found$/);
});

test("the server's timestamp is read as UTC", () => {
  assert.equal(parseUtc("2026-12-01 08:00:00").toISOString(), "2026-12-01T08:00:00.000Z");
});

test("the fields are dirty only when they differ from the saved choice", () => {
  assert.equal(isDirty({ repository: "a/b", ref: "main" }, LOADED), false);
  assert.equal(isDirty({ repository: " a/b ", ref: "main " }, LOADED), false);
  assert.equal(isDirty({ repository: "a/c", ref: "main" }, LOADED), true);
  assert.equal(isDirty({ repository: "a/b", ref: "dev" }, LOADED), true);
});
