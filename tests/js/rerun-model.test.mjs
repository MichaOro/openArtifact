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

const ran = (id, from, to, extra = {}) => run(id, "done", { pipeline_version: from, pipeline_current_version: to, ...extra });

test("the same version needs no question, another one does, the draft counts as another one", () => {
  assert.equal(m.versionChange(ran("a", 3, 3)), null, "the version that is published now: no question");
  assert.deepEqual(m.versionChange(ran("a", 2, 5)), { from: 2, to: 5 });
  assert.deepEqual(m.versionChange(ran("a", 0, 5)), { from: 0, to: 5 }, "0 is the draft: a manual dry run uses the draft by default");
});

test("an execution whose version is not known, or a graph that is not published, asks nothing", () => {
  assert.equal(m.versionChange(ran("a", null, 5)), null, "made before the version was recorded: we cannot tell");
  assert.equal(m.versionChange(run("b", "done")), null, "no version fields at all");
  assert.equal(m.versionChange(ran("c", 2, null)), null, "nothing is published: the rerun is refused with its own reason");
  assert.equal(m.versionChange(ran("d", 0, null)), null);
});

test("real and dry runs are treated alike: only the version decides", () => {
  const plan = m.rerunPlan([ran("a", 4, 4, { dry_run: true }), ran("b", 4, 4), ran("c", 4, 4, { dry_run: true, observed: true })]);
  assert.deepEqual(plan.changes, []);
  assert.equal(m.rerunQuestion(plan, (id) => id), null, "no question, whatever kind of runs these are");
});

test("the question names the change: one execution with its two versions, the draft in words", () => {
  const one = m.rerunPlan([ran("a", 2, 5)]);
  assert.deepEqual(m.rerunQuestion(one, (id) => id), {
    message: "Run again with the published version?",
    note: "This execution ran with version 2. It will run with version 5.",
  });
  const draft = m.rerunPlan([ran("a", 0, 5)]);
  assert.equal(m.rerunQuestion(draft, (id) => id).note, "This execution ran with the draft. It will run with version 5.");
});

test("several executions give one line with at most three examples", () => {
  const rows = [ran("a", 1, 5), ran("b", 5, 5), ran("c", 2, 5), ran("d", 0, 5), ran("e", 3, 5)];
  const plan = m.rerunPlan(rows);
  assert.equal(plan.changes.length, 4);
  const q = m.rerunQuestion(plan, (id) => `#${id}`);
  assert.equal(
    q.note,
    "4 of 5 ran with another version than the published one (e.g. #a: version 1, now 5; #c: version 2, now 5; #d: the draft, now version 5).",
  );
});

test("a running execution is not part of the question", () => {
  const plan = m.rerunPlan([run("a", "running", { pipeline_version: 1, pipeline_current_version: 2 }), ran("b", 2, 2)]);
  assert.deepEqual(plan.ids, ["b"]);
  assert.deepEqual(plan.changes, []);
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
