import assert from "node:assert/strict";
import { test } from "node:test";

const m = await import("../../openartifact/static/js/components/system-model.js");
const shared = await import("../../openartifact/static/js/components/uncontrolled-model.js");

test("the window knows two sections in a fixed order: the executions first, then the findings", () => {
  assert.deepEqual(m.SECTIONS, ["executions", "findings"]);
});

test("only the sections with something unseen are shown, and a single one is the whole window", () => {
  assert.deepEqual(m.layoutOf({ executions: 2, findings: 1 }), { sections: ["executions", "findings"], single: false, total: 3 });
  assert.deepEqual(m.layoutOf({ executions: 0, findings: 4 }), { sections: ["findings"], single: true, total: 4 });
  assert.deepEqual(m.layoutOf({ executions: 1, findings: 0 }), { sections: ["executions"], single: true, total: 1 });
  assert.deepEqual(m.layoutOf({}), { sections: [], single: false, total: 0 });
});

test("a single section keeps its own title as before, two sections share one title with the total", () => {
  assert.deepEqual(m.titleOf({ executions: 3, findings: 0 }), { key: "uncontrolled.title", count: 3 });
  assert.deepEqual(m.titleOf({ executions: 0, findings: 2 }), { key: "findings.title", count: 2 });
  assert.deepEqual(m.titleOf({ executions: 3, findings: 2 }), { key: "system.title", count: 5 });
});

test("closing acknowledges the executions only, never the findings (they are acknowledged on purpose)", () => {
  assert.equal(m.closeAcknowledges("executions"), true);
  assert.equal(m.closeAcknowledges("findings"), false);
  assert.equal(m.closeAcknowledges("anything"), false);
});

test("an item is known by its section and its id, so equal ids of the two kinds never meet", () => {
  assert.notEqual(m.keyOf("executions", "a"), m.keyOf("findings", "a"));
  assert.deepEqual(m.freshKeys(new Set(["executions:a"]), ["executions:a", "findings:a"]), ["findings:a"]);
  assert.deepEqual(m.freshKeys(new Set(), []), []);
});

test("nothing unseen: the window closes; something unseen: it opens, or stays", () => {
  assert.equal(m.decide({ total: 0, isOpen: true, dismissed: false, fresh: 0 }), "close");
  assert.equal(m.decide({ total: 0, isOpen: false, dismissed: false, fresh: 0 }), "stay");
  assert.equal(m.decide({ total: 2, isOpen: false, dismissed: false, fresh: 2 }), "open");
  assert.equal(m.decide({ total: 2, isOpen: true, dismissed: false, fresh: 0 }), "stay");
});

test("a window the user closed with findings left does not come back by an acknowledgement, only by something new", () => {
  assert.equal(m.decide({ total: 1, isOpen: false, dismissed: true, fresh: 0 }), "stay");
  assert.equal(m.decide({ total: 2, isOpen: false, dismissed: true, fresh: 1 }), "open");
});

test("a section that appears while the window is open is a reason to arm it again", () => {
  assert.equal(m.appeared(["findings"], ["executions", "findings"]), true);
  assert.equal(m.appeared(["executions", "findings"], ["findings"]), false);
  assert.equal(m.appeared([], ["findings"]), true);
  assert.equal(m.appeared(["findings"], ["findings"]), false);
});

test("the delay and the pages are the ones of the window of ADR-106, one way", () => {
  assert.equal(m.ARM_MS, shared.ARM_MS);
  assert.equal(m.isArmed, shared.isArmed);
  assert.equal(m.mayShow, shared.mayShow);
});
