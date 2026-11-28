/* The list of changes of the Artifact node (editor/changes-model.js, ADR-110): the rules of the list as pure functions, the same as the
 * server's (graph/artifact_changes.py). */
import assert from "node:assert/strict";
import { test } from "node:test";
import { readFileSync } from "node:fs";

const { addChange, available, listProblem, moveChange, removeChange, setPart, specOf } = await import(
  "../../openartifact/static/js/editor/changes-model.js"
);

/** The specs as the server describes them: the live answer recorded for the editor tests. */
const description = JSON.parse(readFileSync(new URL("./../fixtures/node-types.json", import.meta.url), "utf8"));
const setting = description.find((d) => d.kind === "artifact").settings.find((s) => s.key === "changes");
const specs = setting.changes;

test("the server describes the changes in the order of the menu, with the bound of the list", () => {
  assert.deepEqual(
    specs.map((s) => s.key),
    ["title", "body", "lane", "state", "add_label", "remove_label", "parent", "no_parent", "pipeline", "stage", "action", "field", "pin", "unpin", "archive"],
  );
  assert.equal(setting.max_changes, 40);
});

test("a change that is not repeatable is offered until it is in the list; labels and fields always", () => {
  const list = [{ change: "lane", value: "Done" }, { change: "add_label", value: "bug" }];
  const keys = available(list, specs).map((s) => s.key);
  assert.ok(!keys.includes("lane"));
  assert.ok(keys.includes("add_label") && keys.includes("field"));
});

test("Set parent hides Remove parent and Pin hides Unpin", () => {
  const keys = available([{ change: "parent", value: "4" }, { change: "pin" }], specs).map((s) => s.key);
  assert.ok(!keys.includes("no_parent") && !keys.includes("unpin"));
});

test("a new card is offered only what it can take", () => {
  const keys = available([], specs, true).map((s) => s.key);
  for (const key of ["remove_label", "no_parent", "unpin", "archive"]) assert.ok(!keys.includes(key), key);
  assert.ok(keys.includes("title") && keys.includes("add_label"));
});

test("a new row starts empty and has a field name only for Set field; a change without value has none", () => {
  assert.deepEqual(addChange([], specOf(specs, "state")), [{ change: "state", value: "" }]);
  assert.deepEqual(addChange([], specOf(specs, "field")), [{ change: "field", field: "", value: "" }]);
  assert.deepEqual(addChange([], specOf(specs, "archive")), [{ change: "archive" }]);
});

test("remove, move and set return a new list and never change the one they were given", () => {
  const list = Object.freeze([{ change: "title", value: "A" }, { change: "lane", value: "B" }, { change: "pin" }]);
  assert.deepEqual(removeChange(list, 1).map((r) => r.change), ["title", "pin"]);
  assert.deepEqual(moveChange(list, 2, 0).map((r) => r.change), ["pin", "title", "lane"]);
  assert.deepEqual(setPart(list, 0, "value", "New")[0], { change: "title", value: "New" });
  assert.equal(list[0].value, "A");
});

test("the problems the server refuses are found before a request", () => {
  assert.equal(listProblem([{ change: "lane", value: "a" }, { change: "lane", value: "b" }], specs).code, "twice");
  assert.deepEqual(listProblem([{ change: "add_label", value: "Bug" }, { change: "remove_label", value: "bug" }], specs), {
    code: "label_both",
    params: { label: "bug" },
  });
  assert.equal(listProblem([{ change: "pin" }, { change: "unpin" }], specs).code, "exclusive");
  assert.equal(listProblem([{ change: "field", field: "x", value: "1" }, { change: "field", field: "x", value: "2" }], specs).code, "field_twice");
  assert.equal(listProblem([{ change: "nope" }], specs).code, "unknown");
  // a row without its value yet is fine: the editor saves every row at once, the run says what is missing
  assert.equal(listProblem([{ change: "state", value: "" }, { change: "field", field: "", value: "" }], specs), null);
});
