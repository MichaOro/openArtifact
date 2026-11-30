/* The card fields a pipeline needs without the DOM (static/js/tasks/needs-model.js): what stops a start and the words for it. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { reasonText, shown, stopping } from "../../openartifact/static/js/tasks/needs-model.js";

const need = (name, extra = {}) => ({ name, required: true, used_by: [], defined: true, empty: false, ...extra });

test("a required field without a value stops a start, an optional one does not", () => {
  const needs = [need("repository", { empty: true }), need("branch", { required: false, empty: true }), need("owner")];
  assert.deepEqual(stopping(needs).map((n) => n.name), ["repository"]);
  assert.deepEqual(stopping([need("repository")]), []);
  assert.deepEqual(stopping(undefined), []);
});

test("a field the artifact does not have stops a start even when it is optional", () => {
  assert.deepEqual(stopping([need("branch", { required: false, defined: false, empty: true })]).map((n) => n.name), ["branch"]);
});

test("the reason names every field that stops the start, the empty ones and the missing ones apart", () => {
  assert.equal(reasonText([]), "");
  assert.equal(reasonText([need("repository", { empty: true })]), "The card has no value for repository");
  assert.equal(
    reasonText([need("repository", { empty: true }), need("owner", { empty: true }), need("mco", { defined: false })]),
    "The card has no value for repository, owner. The artifact has no field mco",
  );
});

test("the block shows the needed fields in the pipeline's order and keeps one the artifact lacks", () => {
  const fields = [{ name: "branch" }, { name: "repository" }];
  const rows = shown(fields, [need("repository"), need("mco", { defined: false }), need("branch")]);
  assert.deepEqual(rows.map((r) => [r.need.name, r.field?.name ?? null]), [["repository", "repository"], ["mco", null], ["branch", "branch"]]);
});
