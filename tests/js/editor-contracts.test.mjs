/* What the editor keeps of the contract of a placed definition, and the one request that reads them all. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { contractOf } from "../../openartifact/static/js/editor/contract-shape.js";

test("the inputs, the output names, the lists and the fields are kept", () => {
  const found = {
    inputs: [{ name: "who", type: "text" }],
    outputs: [
      { name: "greeting", type: "text", description: "Hello" },
      { name: "rows", type: "list" },
    ],
  };
  assert.deepEqual(contractOf(found), {
    inputs: [{ name: "who", type: "text" }],
    outputs: ["greeting", "rows"],
    lists: ["rows"],
    fields: [
      { name: "greeting", type: "text", description: "Hello" },
      { name: "rows", type: "list", description: undefined },
    ],
  });
});

test("a contract without inputs or outputs is empty, not an error", () => {
  assert.deepEqual(contractOf({}), { inputs: [], outputs: [], lists: [], fields: [] });
  assert.deepEqual(contractOf(undefined), { inputs: [], outputs: [], lists: [], fields: [] });
});
