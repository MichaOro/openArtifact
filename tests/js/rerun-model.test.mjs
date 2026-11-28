import assert from "node:assert/strict";
import { test } from "node:test";

const m = await import("../../openartifact/static/js/tasks/rerun-model.js");

const run = (id, status, extra = {}) => ({ id, status, dry_run: false, observed: false, ...extra });

test("only finished executions can be rerun, a running one is skipped", () => {
  const plan = m.rerunPlan([run("a", "done"), run("b", "failed"), run("c", "stopped"), run("d", "running")]);
  assert.deepEqual(plan.ids, ["a", "b", "c"]);
  assert.equal(plan.running, 1);
  assert.equal(m.canRerun(run("x", "running")), false);
  assert.equal(m.canRerun(run("x", "stopped")), true);
});

test("a manual dry run counts as dry, a real run and an observed run count as real (those ask first)", () => {
  const plan = m.rerunPlan([run("a", "done", { dry_run: true }), run("b", "done"), run("c", "done", { dry_run: true, observed: true })]);
  assert.deepEqual([plan.dry, plan.real], [1, 2], "an observed run is a start nobody asked to be a dry run: the observe mode decides again");
});

test("the bulk button is off with the reason when nothing finished is selected or when everything is selected", () => {
  assert.deepEqual(m.rerunState([run("a", "done")], false), { enabled: true, reason: null });
  assert.deepEqual(m.rerunState([run("a", "running")], false), { enabled: false, reason: "running" });
  assert.deepEqual(m.rerunState([], false), { enabled: false, reason: "running" });
  assert.deepEqual(m.rerunState([run("a", "done")], true), { enabled: false, reason: "everything" });
});

test("a batch counts what was started and names what was refused", () => {
  const sum = m.summarize([
    { id: "a", ok: true },
    { id: "b", ok: false, reason: "The artifact is already being processed", label: "execution #2 of #7" },
    { id: "c", ok: true },
  ]);
  assert.equal(sum.started, 2);
  assert.deepEqual(sum.refused, [{ id: "b", label: "execution #2 of #7", reason: "The artifact is already being processed" }]);
});

test("the result line names the first reasons and counts the others", () => {
  const refused = (n) => Array.from({ length: n }, (_, i) => ({ id: `r${i}`, label: `#${i}`, reason: "no" }));
  assert.deepEqual(m.resultMessage({ started: 3, refused: [] }), { started: "3 started", refused: "" });
  const few = m.resultMessage({ started: 1, refused: refused(2) });
  assert.equal(few.refused, "1 started, 2 refused: #0: no; #1: no");
  const many = m.resultMessage({ started: 0, refused: refused(5) });
  assert.equal(many.refused, "0 started, 5 refused: #0: no; #1: no; #2: no and 2 more");
});
