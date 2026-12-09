import assert from "node:assert/strict";
import { test } from "node:test";

const { kindOptions, mentionsErrorKind } = await import("../../openartifact/static/js/editor/error-kinds-model.js");

test("a text mentions the error kind in every spelling of a reference, and nothing else does", () => {
  for (const text of ["${(Ask).error_kind}", "${node.Ask.error_kind}", "${node:0a024fde-5133-40e2-a6c6-23e951af8c09.error_kind}", "x ${(A).error_kind} y"]) assert.equal(mentionsErrorKind(text), true, text);
  for (const text of ["${(Ask).reason}", "error_kind", "${(Ask).data.error_kind_extra}", "", null, undefined]) assert.equal(mentionsErrorKind(text), false, String(text));
});

test("the options are the keywords the server named with the label the language gives", () => {
  assert.deepEqual(kindOptions([{ kind: "timeout", description: "x" }, { kind: "unknown", description: "y" }], (k) => k.toUpperCase()), [
    { value: "timeout", label: "TIMEOUT" },
    { value: "unknown", label: "UNKNOWN" },
  ]);
  assert.deepEqual(kindOptions([], (k) => k), []);
});
