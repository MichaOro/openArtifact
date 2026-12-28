/* The order between a read of the runs and what happens to a run while the answer is on its way (static/js/tasks/runs-read-model.js): a run that an
 * event told, or that the page started, stopped or removed after the read was asked is newer than the answer; a read asked before an applied one is older. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { createRunsReads } from "../../openartifact/static/js/tasks/runs-read-model.js";

const run = (task_id, status = "running") => ({ task_id, status });
const shown = (...runs) => new Map(runs.map((r) => [r.task_id, r]));

test("an answer replaces what is shown when nothing changed since it was asked", () => {
  const reads = createRunsReads();
  const token = reads.begin();
  const next = reads.merge(token, [run("a")], shown(run("b")));
  assert.deepEqual([...next.keys()], ["a"]);
  reads.end();
});

test("a run that an event or a start told after the read was asked is not replaced by the answer", () => {
  const reads = createRunsReads();
  const token = reads.begin();
  reads.changed("started"); // told after the read was asked: the answer was read before it
  const next = reads.merge(token, [run("other")], shown(run("started")));
  assert.deepEqual([...next.keys()].sort(), ["other", "started"]);
  reads.end();
});

test("a stop or a removal after the read was asked is kept too: the run the answer still has stays away or stopped", () => {
  const reads = createRunsReads();
  const token = reads.begin();
  reads.changed("stopped");
  reads.changed("gone");
  const next = reads.merge(token, [run("stopped"), run("gone"), run("other")], shown(run("stopped", "stopped")));
  assert.equal(next.get("stopped").status, "stopped");
  assert.equal(next.has("gone"), false);
  assert.equal(next.has("other"), true);
  reads.end();
});

test("a change before the read was asked does not hold the answer back", () => {
  const reads = createRunsReads();
  const early = reads.begin(); // keeps the changes recorded
  reads.changed("a");
  const token = reads.begin(); // asked after the change: its answer has it
  const next = reads.merge(token, [run("a", "done")], shown(run("a")));
  assert.equal(next.get("a").status, "done");
  reads.end();
  reads.end();
  assert.ok(early < token);
});

test("an answer of a read asked before one that was applied is dropped", () => {
  const reads = createRunsReads();
  const older = reads.begin();
  const newer = reads.begin();
  assert.ok(reads.merge(newer, [run("a")], shown()));
  assert.equal(reads.merge(older, [], shown(run("a"))), null);
  reads.end();
  reads.end();
});

test("an older read that answers first stands until the newer one answers", () => {
  const reads = createRunsReads();
  const older = reads.begin();
  const newer = reads.begin();
  assert.deepEqual([...reads.merge(older, [run("a")], shown()).keys()], ["a"]);
  assert.deepEqual([...reads.merge(newer, [run("a"), run("b")], shown(run("a"))).keys()], ["a", "b"]);
  reads.end();
  reads.end();
});

test("the changes are forgotten when no read is on its way", () => {
  const reads = createRunsReads();
  reads.changed("a"); // no read: nothing to protect
  const token = reads.begin();
  const next = reads.merge(token, [], shown(run("a")));
  assert.equal(next.has("a"), false);
  reads.end();
});
