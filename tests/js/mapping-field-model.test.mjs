import test from "node:test";
import assert from "node:assert/strict";
import { describeValue, fieldTypeOf, mappingNameOf, nameProblem, slugOf, suggestName } from "../../openartifact/static/js/editor/mapping-field-model.js";

// The name and the shape of a field that a mapping creates (editor/mapping-field-model.js): the rule of the names is the server's (graph/field_schema.py NAME, at most 32 characters;
// the variables of Edit Fields: engine/fields.py VAR_NAME, at most 64). Nothing here knows a node or the DOM.
const none = new Set();

test("a slug is lowercase letters, digits and single underscores: every other character becomes an underscore, the ends are trimmed", () => {
  assert.equal(slugOf("Agent"), "agent");
  assert.equal(slugOf("Get  comments!"), "get_comments");
  assert.equal(slugOf("  --Fetch / Ticket #3--"), "fetch_ticket_3");
  assert.equal(slugOf("output.md"), "output_md");
});

test("accents and the German sharp s are written with plain letters, a text of no letters at all is empty", () => {
  assert.equal(slugOf("Prüfung der Größe"), "prufung_der_grosse");
  assert.equal(slugOf("日本語"), "");
  assert.equal(slugOf(null), "");
});

test("the owner's example: a node called Agent and a mapping called output make the field agent_output", () => {
  assert.equal(suggestName({ nodeName: "Agent", mappingName: "output", taken: none }), "agent_output");
});

test("a name that starts with a digit gets a letter in front, a name with nothing to slug is 'field'", () => {
  assert.equal(suggestName({ nodeName: "3rd party", mappingName: "output", taken: none }), "f_3rd_party_output");
  assert.equal(suggestName({ nodeName: "日本", mappingName: "出力", taken: none }), "field");
  assert.equal(suggestName({ nodeName: "日本", mappingName: "status", taken: none }), "status");
});

test("a name that is taken gets _2, _3 and so on, the first that is free", () => {
  assert.equal(suggestName({ nodeName: "Agent", mappingName: "output", taken: new Set(["agent_output"]) }), "agent_output_2");
  assert.equal(suggestName({ nodeName: "Agent", mappingName: "output", taken: new Set(["agent_output", "agent_output_2", "agent_output_3"]) }), "agent_output_4");
});

test("a name over 32 characters is cut, and the mapping name is kept as far as it goes: the node name gives way", () => {
  const name = suggestName({ nodeName: "A very long name of a node in a real graph", mappingName: "output", taken: none });
  assert.equal(name, "a_very_long_name_of_a_nod_output");
  assert.equal(name.length, 32);
});

test("a long mapping name is cut too, and a collision of cut names still ends in a free name of 32 characters at most", () => {
  const first = suggestName({ nodeName: "N", mappingName: "x".repeat(60), taken: none });
  assert.equal(first, `n_${"x".repeat(30)}`);
  const second = suggestName({ nodeName: "N", mappingName: "x".repeat(60), taken: new Set([first]) });
  assert.equal(second, `n_${"x".repeat(28)}_2`);
  assert.equal(second.length, 32);
});

test("the variables of Edit Fields may be 64 characters long", () => {
  const name = suggestName({ nodeName: "N".repeat(50), mappingName: "output", taken: none, max: 64 });
  assert.equal(name, `${"n".repeat(50)}_output`);
});

test("the last step of the path is the name of the mapping, for a file its file name", () => {
  assert.equal(mappingNameOf("output"), "output");
  assert.equal(mappingNameOf("data.status"), "status");
  assert.equal(mappingNameOf("data.items.0.id"), "id");
  assert.equal(mappingNameOf("file:reports/summary.md"), "summary.md");
  assert.equal(mappingNameOf("file:output.md"), "output.md");
});

test("the description is the human form Node.path, kept to the 300 characters the server takes", () => {
  assert.equal(describeValue("Agent", "output"), "Agent.output");
  assert.equal(describeValue("Fetch", "data.status"), "Fetch.data.status");
  assert.equal([...describeValue("N".repeat(400), "output")].length, 300);
});

test("a name is judged as the server judges it: empty, not a name, taken", () => {
  assert.equal(nameProblem("agent_output", { taken: none }), null);
  assert.equal(nameProblem("", { taken: none }), "empty");
  assert.equal(nameProblem("   ", { taken: none }), "empty");
  for (const bad of ["Agent.output", "1abc", "_x", "has space", "ünder", "a".repeat(33)]) assert.equal(nameProblem(bad, { taken: none }), "invalid", bad);
  assert.equal(nameProblem("a".repeat(32), { taken: none }), null);
  assert.equal(nameProblem("a".repeat(33), { taken: none, max: 64 }), null);
  assert.equal(nameProblem("review", { taken: new Set(["review"]) }), "exists");
});

test("the type of the field follows the type of the value: a number, true or false and a list keep theirs, anything else is text", () => {
  assert.deepEqual(["text", "number", "flag", "list", "object", "any", undefined].map(fieldTypeOf), ["text", "number", "boolean", "list", "text", "text", "text"]);
});
