import assert from "node:assert/strict";
import { test } from "node:test";

const { clearableKeys, contextChanged, fieldKeys, isSendable, mayDraw } = await import("../../openartifact/static/js/settings/personal-model.js");

// /api/forms leaves a null default out (exclude_none): such a field has no `default` key at all
const manifest = {
  sections: [
    { fields: [{ key: "run_limit" }, { key: "execution_quota", default: null }] },
    { fields: [{ key: "quota_weight_internal", default: 0.2 }, { key: "flag", default: false }, { key: "zero", default: 0 }] },
  ],
};

test("a field without a default (missing or null) is clearable, a field with a default is not", () => {
  const keys = clearableKeys(manifest);
  assert.deepEqual([...keys].sort(), ["execution_quota", "run_limit"]);
  for (const key of ["quota_weight_internal", "flag", "zero"]) assert.equal(keys.has(key), false, key);
});

test("resetting or switching off a clearable limit yields a null to save; emptying a field with a default is not sent", () => {
  const keys = clearableKeys(manifest);
  assert.equal(isSendable("run_limit", null, keys), true, "default missing");
  assert.equal(isSendable("execution_quota", null, keys), true, "default null");
  assert.equal(isSendable("quota_weight_internal", null, keys), false);
  assert.equal(isSendable("run_limit", 5, keys), true);
  assert.equal(isSendable("quota_weight_internal", 0.5, keys), true);
});

test("a select with a default (the decimal separator, card #454) is not clearable: only a field without a default is", () => {
  const select = { sections: [{ fields: [{ key: "decimal_separator", default: "." }, { key: "execution_quota", default: null }] }] };
  const keys = clearableKeys(select);
  assert.equal(keys.has("decimal_separator"), false);
  assert.equal(isSendable("decimal_separator", null, keys), false, "emptied: not sent");
  assert.equal(isSendable("decimal_separator", ",", keys), true);
  assert.equal(isSendable("decimal_separator", ".", keys), true, "the default itself is sent (it stores the default)");
});

test("a context changes a form only through the entries of the keys the form draws", () => {
  const keys = fieldKeys(manifest);
  assert.deepEqual([...keys].sort(), ["execution_quota", "flag", "quota_weight_internal", "run_limit", "zero"]);
  const before = { defaults: { storage_keep_executions: 50 }, maxima: {}, on_values: {} };
  assert.equal(contextChanged(before, structuredClone(before), new Set(["storage_keep_executions"])), false); // the same status
  assert.equal(contextChanged(before, { ...before, defaults: { storage_keep_executions: 60 } }, new Set(["storage_keep_executions"])), true);
  assert.equal(contextChanged(before, { ...before, defaults: { storage_keep_executions: 60 } }, keys), false); // a form that draws none of them
  assert.equal(contextChanged({}, { maxima: { storage_step_output_kib: 100 } }, new Set(["storage_step_output_kib"])), true); // the first status
});

test("a form is not drawn while a number waits, whatever arrives; what arrives unasked also waits for a save and for the person", () => {
  const idle = { waiting: false, saving: false, unasked: true, focusInside: false };
  assert.equal(mayDraw(idle), true, "a form the person is not in is drawn at once");
  assert.equal(mayDraw({ ...idle, focusInside: true }), false, "the person is in the form");
  assert.equal(mayDraw({ ...idle, saving: true }), false, "a save is on its way: its answer is the newer truth");
  for (const unasked of [true, false]) assert.equal(mayDraw({ ...idle, waiting: true, unasked }), false, `a typed number waits (unasked: ${unasked})`);
});

test("the answer to the person's own action is drawn under them", () => {
  const answer = { waiting: false, saving: true, unasked: false, focusInside: true };
  assert.equal(mayDraw(answer), true);
});
