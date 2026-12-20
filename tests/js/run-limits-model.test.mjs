import assert from "node:assert/strict";
import test from "node:test";

import { FIELDS, LONG_TEXT_KINDS, RUN_FIELDS, SIZE_FIELDS, editedSince, longerThan, longerWarning, placeOfError, saveBody } from "../../openartifact/static/js/settings/run-limits-model.js";

const SAVED = {
  max_steps: 1000, time_limit_minutes: 0, list_max_items: 200, loop_max_rounds: 100, workbench_max_files: 50,
  workbench_max_file_kib: 1024, workbench_max_total_kib: 5120, content_max_chars: 100000, value_max_kib: 960, context_default_kib: 960,
};

test("the form holds the seven run limits and the three sizes of the column Sizes, the content length first", () => {
  assert.equal(RUN_FIELDS.length, 7);
  assert.deepEqual(SIZE_FIELDS, ["content_max_chars", "value_max_kib", "context_default_kib"]);
  assert.deepEqual(FIELDS, [...RUN_FIELDS, ...SIZE_FIELDS]);
});

test("a Save sends the run limits as before and a size only when it changed", () => {
  assert.deepEqual(Object.keys(saveBody({ ...SAVED, max_steps: 250 }, SAVED)), RUN_FIELDS, "an unchanged size is not checked again");
  const body = saveBody({ ...SAVED, value_max_kib: 1024 }, SAVED);
  assert.equal(body.value_max_kib, 1024);
  assert.equal("context_default_kib" in body, false);
  const raised = saveBody({ ...SAVED, content_max_chars: 150000 }, SAVED);
  assert.equal(raised.content_max_chars, 150000);
  assert.equal("content_max_chars" in saveBody({ ...SAVED, max_steps: 250 }, SAVED), false, "an unchanged content length is not sent");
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

test("a refused content length is said at its field", () => {
  const detail = "content_max_chars 250000 needs value_max_kib ≥ 1041 (it is 960): one text of that length in the widest characters must fit in a whole value";
  assert.deepEqual(placeOfError({ detail }, ["max_steps", "content_max_chars"]), { field: "content_max_chars", message: detail });
  assert.deepEqual(placeOfError({ fieldErrors: { content_max_chars: "Input should be greater than or equal to 100000" } }), {
    field: "content_max_chars", message: "Input should be greater than or equal to 100000",
  });
});

// the lengths of the saved texts longer than the standard, as GET /api/settings/run-limits gives them (`long_texts`, longest first)
const LONG = { cards: [150000, 120000], comments: [130000], agent_prompts: [101000] };

test("a lower content length counts the saved texts it leaves longer, by kind, before it is saved", () => {
  assert.deepEqual(LONG_TEXT_KINDS, ["cards", "comments", "agent_prompts"]);
  assert.deepEqual(longerThan(LONG, 150000), { total: 0, cards: 0, comments: 0, agent_prompts: 0 }, "a text of exactly the length fits");
  assert.deepEqual(longerThan(LONG, 125000), { total: 2, cards: 1, comments: 1, agent_prompts: 0 });
  assert.deepEqual(longerThan(LONG, 100000), { total: 4, cards: 2, comments: 1, agent_prompts: 1 });
  assert.deepEqual(longerThan(undefined, 100000), { total: 0, cards: 0, comments: 0, agent_prompts: 0 }, "an answer without the lengths");
  assert.deepEqual(longerThan(LONG, Number.NaN), { total: 0, cards: 0, comments: 0, agent_prompts: 0 }, "no number typed: nothing said");
});

test("the warning names the count and says the texts stay whole; none when nothing is longer", () => {
  assert.equal(longerWarning(LONG, 150000), null);
  assert.equal(longerWarning({ cards: [150000] }, 100000),
    "1 saved text is longer than 100,000 characters (1 card). It stays whole and readable, nothing is cut; to save it again, shorten it or raise the length.");
  assert.equal(longerWarning(LONG, 100000),
    "4 saved texts are longer than 100,000 characters (2 cards, 1 comment, 1 agent prompt). They stay whole and readable, nothing is cut; to save one of them again, shorten it or raise the length.");
});

test("the fields typed on while a save was on its way are the ones whose number is not the one that was sent", () => {
  assert.deepEqual(editedSince(SAVED, SAVED), []);
  assert.deepEqual(editedSince(SAVED, { ...SAVED, list_max_items: 55, value_max_kib: 1 }), ["list_max_items", "value_max_kib"]);
});
