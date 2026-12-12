import assert from "node:assert/strict";
import test from "node:test";

import { FIELDS, RUN_FIELDS, SIZE_FIELDS, placeOfError, saveBody } from "../../openartifact/static/js/settings/run-limits-model.js";

const SAVED = {
  max_steps: 1000, time_limit_minutes: 0, list_max_items: 200, loop_max_rounds: 100, workbench_max_files: 50,
  workbench_max_file_kib: 1024, workbench_max_total_kib: 5120, value_max_kib: 960, context_default_kib: 960,
};

test("the form holds the seven run limits and the two sizes of the column Sizes", () => {
  assert.equal(RUN_FIELDS.length, 7);
  assert.deepEqual(SIZE_FIELDS, ["value_max_kib", "context_default_kib"]);
  assert.deepEqual(FIELDS, [...RUN_FIELDS, ...SIZE_FIELDS]);
});

test("a Save sends the run limits as before and a size only when it changed", () => {
  assert.deepEqual(Object.keys(saveBody({ ...SAVED, max_steps: 250 }, SAVED)), RUN_FIELDS, "an unchanged size is not checked again");
  const body = saveBody({ ...SAVED, value_max_kib: 1024 }, SAVED);
  assert.equal(body.value_max_kib, 1024);
  assert.equal("context_default_kib" in body, false);
});

test("the server's sentence about the sizes is shown at the size it names that the Save sent", () => {
  const detail = "context_default_kib 1000 needs value_max_kib ≥ 1000 (it is 960): a Build Context package is never larger than a whole value";
  assert.deepEqual(placeOfError({ detail }, ["max_steps", "context_default_kib"]), { field: "context_default_kib", message: detail });
  assert.deepEqual(placeOfError({ detail }, ["max_steps", "value_max_kib"]), { field: "value_max_kib", message: detail });
  assert.equal(placeOfError({ detail }, ["max_steps"]).field, "context_default_kib", "else the first it names");
});

test("a bound of a size goes to its field, a bound of a run limit and any other answer to the form's line", () => {
  assert.deepEqual(placeOfError({ fieldErrors: { value_max_kib: "Input should be less than or equal to 2048" } }), {
    field: "value_max_kib", message: "Input should be less than or equal to 2048",
  });
  assert.deepEqual(placeOfError({ fieldErrors: { max_steps: "Input should be greater than or equal to 10" } }), {
    field: null, message: "Input should be greater than or equal to 10",
  });
  assert.deepEqual(placeOfError({ detail: null, message: "Network error" }, FIELDS), { field: null, message: "Network error" });
});
