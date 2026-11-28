/* The line under a field that takes a card number (components/card-ref-model.js, ADR-111 add. 1): what a typed text is and what the line says
 * about it. The point is that the user sees at once whether the number points at a card, and which. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { classify, lineOf } from "../../openartifact/static/js/components/card-ref-model.js";

test("an empty text is nothing, a plain number a card number (a leading # is allowed), anything else an expression", () => {
  assert.deepEqual(classify("  "), { kind: "empty" });
  assert.deepEqual(classify("42"), { kind: "number", number: 42 });
  assert.deepEqual(classify(" #7 "), { kind: "number", number: 7 });
  assert.equal(classify("${node.Create.data.number}").kind, "expression");
  assert.equal(classify("12a").kind, "expression");
  assert.equal(classify("1234567890").kind, "expression", "more digits than a card number can have is no number");
});

test("a found card is shown with its number and title, an archived one marked", () => {
  assert.deepEqual(lineOf("12", { found: true, title: "Ship it" }), { tone: "quiet", key: "found", number: 12, title: "Ship it", archived: false });
  assert.equal(lineOf("12", { found: true, title: "Old", archived: true }).archived, true);
});

test("a number without a card is an error in its own tone, naming the number", () => {
  assert.deepEqual(lineOf("999", { found: false }), { tone: "error", key: "missing", number: 999 });
});

test("an expression is not looked up: the line says it is resolved when the pipeline runs", () => {
  assert.deepEqual(lineOf("${node.A.data.number}", null), { tone: "quiet", key: "expression" });
  assert.equal(lineOf("${node.A.data.number}", { found: false }).key, "expression", "a stray answer never turns an expression into an error");
});

test("while the lookup runs and when it could not be made the line stays quiet, never an error", () => {
  assert.equal(lineOf("5", undefined).key, "looking");
  assert.equal(lineOf("5", undefined).tone, "quiet");
  assert.equal(lineOf("5", "failed").key, "failed");
  assert.equal(lineOf("5", "failed").tone, "quiet");
});

test("an empty field has no line", () => {
  assert.equal(lineOf("", null).tone, "none");
});
