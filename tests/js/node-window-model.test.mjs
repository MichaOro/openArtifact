/* The node window with two registers (editor/node-window-model.js, card #456): which kinds have it, what the registers are and which settings the second
 * one shows. The If node is the first kind to fill it, so its registration is read from where it is made (editor/conditions-panel.js). */
import assert from "node:assert/strict";
import { test } from "node:test";
import { readFileSync } from "node:fs";

const M = await import("../../openartifact/static/js/editor/node-window-model.js");
await import("../../openartifact/static/js/editor/conditions-panel.js");

const description = JSON.parse(readFileSync(new URL("./../fixtures/node-types.json", import.meta.url), "utf8"));
const kind = (name) => description.find((d) => d.kind === name);

const setting = (key, extra = {}) => ({ key, label: key, type: "text", default: null, stored_in: "config", level: "core", ...extra });

test("the If has two registers, its own first (named after its task) and Settings second", () => {
  const spec = M.nodeWindowOf("if");
  assert.deepEqual(M.registersOf(spec), [
    { key: "conditions", label: "Conditions" },
    { key: "settings", label: "Settings" },
  ]);
});

test("a kind that has not been switched over has no window: it keeps the inspector", () => {
  for (const name of ["code", "http", "switch", "agent", "set", "trigger"]) assert.equal(M.nodeWindowOf(name), null, name);
  assert.equal(M.nodeWindowOf({ kind: "if" }), M.nodeWindowOf("if"), "a node is looked up by its kind");
});

test("the title is the kind and the name of the node", () => {
  assert.equal(M.windowTitle("If", "Check priority"), "If – Check priority");
});

test("the second register holds what the first does not: the failure setting of the If, not the conditions and not the case switch", () => {
  const spec = M.nodeWindowOf("if");
  assert.deepEqual(M.settingsOf(kind("if"), spec).map((s) => s.key), ["on_failure"]);
  assert.deepEqual(spec.main.holds, ["conditions", "case_sensitive"]);
});

test("a few settings are all shown, many are offered through Add setting", () => {
  const few = Array.from({ length: M.FEW_SETTINGS }, (_, i) => setting(`s${i}`));
  assert.equal(M.showsAll(few), true);
  assert.equal(M.showsAll([...few, setting("one_more")]), false);
  assert.equal(M.showsAll([]), true);
});

test("showing all makes the optional settings core and leaves the others as they are", () => {
  const list = [setting("a", { level: "optional" }), setting("b", { level: "advanced" }), setting("c")];
  assert.deepEqual(M.allShown(list).map((s) => s.level), ["core", "advanced", "core"]);
  assert.equal(list[0].level, "optional", "the kind's own description is not changed");
});

test("the draft is a copy: writing into it leaves the node alone, and null takes a value away", () => {
  const failure = kind("if").settings.find((s) => s.key === "on_failure");
  const node = { id: "n", kind: "if", config: { on_failure: "error_output" } };
  const draft = M.draftOf(node);
  M.writeDraft(draft, failure, "fail");
  assert.equal(node.config.on_failure, "error_output");
  assert.equal(draft.config.on_failure, "fail");
  M.writeDraft(draft, failure, null);
  assert.equal("on_failure" in draft.config, false);
});

test("a change is a value that differs from what applies: the default chosen again is none, going back to the default is one", () => {
  const failure = kind("if").settings.find((s) => s.key === "on_failure");
  const fresh = { id: "n", kind: "if", config: {} };
  const draft = M.draftOf(fresh);
  assert.deepEqual(M.changesOf([failure], fresh, draft), []);
  M.writeDraft(draft, failure, "fail"); // "Stop the run" is what applies anyway
  assert.deepEqual(M.changesOf([failure], fresh, draft), [], "the default chosen on a node that never set it");
  M.writeDraft(draft, failure, "error_output");
  assert.deepEqual(M.changesOf([failure], fresh, draft), [{ setting: failure, value: "error_output" }]);

  const set = { id: "n", kind: "if", config: { on_failure: "error_output" } };
  const back = M.draftOf(set);
  M.writeDraft(back, failure, null);
  assert.deepEqual(M.changesOf([failure], set, back), [{ setting: failure, value: null }], "use the default again is saved as not set");
});

test("a column setting is written to the node, not to its config", () => {
  const seconds = setting("seconds", { stored_in: "column", default: 5 });
  const node = { id: "n", config: {}, seconds: 5 };
  const draft = M.draftOf(node);
  M.writeDraft(draft, seconds, 9);
  assert.equal(draft.seconds, 9);
  assert.deepEqual(M.changesOf([seconds], node, draft), [{ setting: seconds, value: 9 }]);
});
