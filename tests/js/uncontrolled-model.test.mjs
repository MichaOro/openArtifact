import assert from "node:assert/strict";
import { test } from "node:test";

const m = await import("../../openartifact/static/js/components/uncontrolled-model.js");

const execution = (over = {}) => ({
  id: "e1",
  number: 2,
  task: { number: 98, title: "The last lighthouse" },
  pipeline_name: "Flow",
  note: "Interrupted by restart",
  end_cause: "restart",
  acknowledged: false,
  dry_run: false,
  observed: false,
  started_at: "2026-11-28T10:00:00Z",
  finished_at: "2026-11-28T10:05:00Z",
  ...over,
});

test("only an execution the system ended and nobody acknowledged is unseen", () => {
  const list = [execution({ id: "a" }), execution({ id: "b", end_cause: null }), execution({ id: "c", acknowledged: true }), execution({ id: "d", end_cause: "crash" })];
  assert.deepEqual(m.unseenOf(list).map((e) => e.id), ["a", "d"]);
  assert.deepEqual(m.unseenOf(null), []);
});

test("a row names the run like the executions page, says the kind and keeps the reason", () => {
  const row = m.rowOf(execution());
  assert.equal(row.name, "#98/#2");
  assert.equal(row.title, "The last lighthouse");
  assert.equal(row.pipeline, "Flow");
  assert.equal(row.reason, "Interrupted by restart");
  assert.equal(row.kind, "real");
  assert.equal(m.kindOf(execution({ dry_run: true })), "dry");
  assert.equal(m.kindOf(execution({ dry_run: true, observed: true })), "observed", "an observed run is a dry run too, but says only observed");
  assert.equal(m.rowOf(execution({ end_cause: "weird" })).cause, "restart", "an unknown cause is shown as the usual one");
});

test("an acknowledgement elsewhere removes its executions, and the window closes by itself when nothing unseen is left", () => {
  const list = [execution({ id: "a" }), execution({ id: "b" })];
  assert.equal(m.shouldBeOpen(list), true);
  const after = m.without(list, ["a"]);
  assert.deepEqual(after.map((e) => e.id), ["b"]);
  assert.equal(m.shouldBeOpen(after), true);
  assert.equal(m.shouldBeOpen(m.without(after, ["b"])), false);
  assert.equal(m.shouldBeOpen([]), false);
});

test("what an event added is what the list gained", () => {
  const before = [execution({ id: "a" })];
  const after = [execution({ id: "n" }), execution({ id: "a" })];
  assert.deepEqual(m.added(before, after).map((e) => e.id), ["n"]);
});

test("Open goes to the flow page with the from convention; the overview link carries the filter; the sign-in page shows nothing", () => {
  assert.equal(m.flowUrl(execution()), "/artifacts/98/executions/e1?from=executions");
  assert.equal(m.overviewUrl(), "/executions?ended=system");
  assert.equal(m.mayShow("/login"), false);
  assert.equal(m.mayShow("/"), true);
  assert.equal(m.mayShow("/executions"), true);
});

test("the window is ready for a deliberate action only some moments after it appeared (a click or key meant for the page behind it is ignored)", () => {
  assert.equal(m.isArmed(null, 1000), false, "closed: never ready");
  assert.equal(m.isArmed(1000, 1000), false, "the moment it appears");
  assert.equal(m.isArmed(1000, 1000 + m.ARM_MS - 1), false);
  assert.equal(m.isArmed(1000, 1000 + m.ARM_MS), true);
  assert.equal(m.isArmed(1000, 1500, 400), true, "the delay can be given");
});
