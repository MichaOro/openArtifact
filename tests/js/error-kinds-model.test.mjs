import assert from "node:assert/strict";
import { test } from "node:test";

const { comparedWith, kindOptions, mentionsErrorKind, offersErrorKinds } = await import("../../openartifact/static/js/editor/error-kinds-model.js");

test("the case of a Switch is matched with its value; the rows of the old If (right_N) are gone with them (card #450)", () => {
  assert.equal(comparedWith("case_3"), "value");
  for (const key of ["right_1", "left_1", "value", "operator_1", "case_operator_2", "url", "right_", "case_x", "conditions"]) assert.equal(comparedWith(key), null, key);
});

test("a text mentions the error kind in every spelling of a reference, and nothing else does", () => {
  for (const text of ["${(Ask).error_kind}", "${node.Ask.error_kind}", "${node:0a024fde-5133-40e2-a6c6-23e951af8c09.error_kind}", "x ${(A).error_kind} y"]) assert.equal(mentionsErrorKind(text), true, text);
  for (const text of ["${(Ask).reason}", "error_kind", "${(Ask).data.error_kind_extra}", "", null, undefined]) assert.equal(mentionsErrorKind(text), false, String(text));
});

test("the kinds are offered for the value of a comparison against the error kind only", () => {
  const config = { value: "${(Ask).error_kind}" };
  assert.equal(offersErrorKinds(config, "case_1"), true, "a case of a Switch on the error kind");
  assert.equal(offersErrorKinds({ value: "${(Ask).output}" }, "case_1"), false, "another comparison");
  assert.equal(offersErrorKinds(config, "value"), false, "the text compared is not the value");
  assert.equal(offersErrorKinds({}, "case_1"), false);
  assert.equal(offersErrorKinds(undefined, "case_1"), false);
});

test("the options are the keywords the server named with the label the language gives", () => {
  assert.deepEqual(kindOptions([{ kind: "timeout", description: "x" }, { kind: "unknown", description: "y" }], (k) => k.toUpperCase()), [
    { value: "timeout", label: "TIMEOUT" },
    { value: "unknown", label: "UNKNOWN" },
  ]);
  assert.deepEqual(kindOptions([], (k) => k), []);
});
