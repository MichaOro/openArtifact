import assert from "node:assert/strict";
import { test } from "node:test";

const { clearableKeys, isSendable } = await import("../../openartifact/static/js/settings/personal-model.js");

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
