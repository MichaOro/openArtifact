import assert from "node:assert/strict";
import test from "node:test";

import { findingItems, findingsConfirm, hasBlocking } from "../../openartifact/static/js/editor/findings.js";

const FOUND = [
  { level: "warning", node_name: "B", message: "maybe" },
  { level: "error", node_name: "Z", message: "late" },
  { level: "error", node_name: "A", message: "broken" },
];

test("the findings come errors first and then by the name of the node", () => {
  assert.deepEqual(findingItems(FOUND).map((i) => `${i.mark} ${i.label}`), ["Error A", "Error Z", "Warning B"]);
});

test("a publish over errors is asked in red and says how many of each", () => {
  const options = findingsConfirm(FOUND);
  assert.equal(options.tone, "danger");
  assert.match(options.message, /^The check found 2 error\(s\) and 1 warning\(s\) in the draft\./);
  assert.equal(options.confirmLabel, "Publish anyway");
  assert.equal(options.title, "Publish with findings?");
});

test("a publish over warnings only is asked in the accent colour", () => {
  assert.equal(findingsConfirm([FOUND[0]]).tone, "primary");
});

const SECRET = { level: "error", node_name: "Caller", message: "the field 'body' contains the value of the credential 'KEY'", blocking: true };

test("a finding that blocks (a secret in plain text) turns the window into a notice with nothing to confirm", () => {
  assert.equal(hasBlocking([...FOUND, SECRET]), true);
  assert.equal(hasBlocking(FOUND), false);
  const options = findingsConfirm([...FOUND, SECRET]);
  assert.equal(options.blocked, true);
  assert.equal(options.title, "A secret is written in plain text");
  assert.match(options.message, /^1 secret\(s\) are written in plain text in the draft, so it cannot be published\./);
  assert.equal(options.items.length, 4, "the other findings are listed too");
  assert.equal(findingsConfirm(FOUND).blocked, undefined, "without a blocking finding the question is the same as before");
});
