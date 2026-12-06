import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const JS = "../../openartifact/static/js/editor/";
const M = await import(`${JS}edit-fields-model.js`);
const { candidatesFor, variableNames } = await import(`${JS}reference-completion.js`);
const { FUNCTIONS } = await import(`${JS}view-functions.js`);

const DESCRIBED = new Map(JSON.parse(readFileSync(new URL("../fixtures/node-types.json", import.meta.url), "utf8")).map((d) => [d.kind, d]));
const kinds = (kind) => DESCRIBED.get(kind);
const shown = (c) => c.label ?? c.insert;

test("a node without a mode is a Mapping node, and the modes are the server's", () => {
  assert.deepEqual(M.MODES, ["mapping", "json", "markdown"]);
  assert.equal(M.modeOf({}), "mapping");
  assert.equal(M.modeOf(undefined), "mapping");
  assert.equal(M.modeOf({ mode: null }), "mapping");
  assert.equal(M.modeOf({ mode: "json" }), "json");
  const mode = kinds("set").settings.find((s) => s.key === "mode");
  assert.deepEqual(mode.options, M.MODES, "the list of the editor is the list of the server");
});

test("a JSON text that is fine, or not written yet, has no problem", () => {
  assert.equal(M.jsonProblem(""), null);
  assert.equal(M.jsonProblem("  \n "), null);
  assert.equal(M.jsonProblem('{"a": 1, "b": {"c": [1, 2.5e3, -0, true, null, "x\\n\\u00e9"]}}'), null);
  assert.equal(M.jsonProblem("{}"), null);
  assert.equal(M.jsonProblem('{"a": "${node.Fetch.output}"}'), null);
});

test("a JSON text that is not valid says what and where, the line and the column counted from 1", () => {
  assert.deepEqual(M.jsonProblem('{\n  "a": 1,\n  "b": }'), { code: "expected_value", line: 3, column: 8 });
  assert.deepEqual(M.jsonProblem('{"a": 1,}'), { code: "expected_key", line: 1, column: 9 });
  assert.deepEqual(M.jsonProblem('{"a" 1}'), { code: "expected_colon", line: 1, column: 6 });
  assert.deepEqual(M.jsonProblem('{"a": 1 "b": 2}'), { code: "expected_comma_or_end", line: 1, column: 9 });
  assert.deepEqual(M.jsonProblem('{"a": "x'), { code: "unterminated_string", line: 1, column: 7 });
  assert.deepEqual(M.jsonProblem('{"a": "x\\q"}'), { code: "bad_escape", line: 1, column: 9 });
  assert.deepEqual(M.jsonProblem('{"a": "x\ny"}'), { code: "control_character", line: 1, column: 9 });
  assert.deepEqual(M.jsonProblem('{"a": 01}'), { code: "expected_comma_or_end", line: 1, column: 8 });
  assert.deepEqual(M.jsonProblem('{"a": 1} x'), { code: "extra_text", line: 1, column: 10 });
  assert.deepEqual(M.jsonProblem('{"a": NaN}'), { code: "not_allowed", line: 1, column: 7, params: { value: "NaN" } });
  assert.deepEqual(M.jsonProblem('{"a": [1, 2'), { code: "expected_comma_or_end", line: 1, column: 12 });
});

test("the top level must be an object whose keys are variable names, written once", () => {
  assert.deepEqual(M.jsonProblem("[1, 2]"), { code: "not_object", line: 1, column: 1 });
  assert.deepEqual(M.jsonProblem('"text"'), { code: "not_object", line: 1, column: 1 });
  assert.deepEqual(M.jsonProblem('{\n  "ok": 1,\n  "MyField": 2\n}'), { code: "bad_key", line: 3, column: 3, params: { key: "MyField", path: "$.MyField" } });
  assert.equal(M.jsonProblem('{"a-b": 1}').params.path, "$.a-b");
  assert.equal(M.jsonProblem('{"1st": 1}').code, "bad_key");
  assert.deepEqual(M.jsonProblem('{"a": 1,\n "a": 2}'), { code: "duplicate_key", line: 2, column: 2, params: { key: "a", path: "$.a" } });
  assert.deepEqual(M.jsonProblem('{"a": {"b": 1, "b": 2}}'), { code: "duplicate_key", line: 1, column: 16, params: { key: "b", path: "$.a.b" } });
  assert.equal(M.jsonProblem('{"a": {"Any Key": [{"x-y": 1}]}}'), null, "only the top level is variable names");
  assert.equal(M.jsonProblem('{"a": "${secret:KEY}"}').code, "secret");
  assert.equal(M.jsonProblem('{"a": "${secret:KEY}"}').line, 1);
});

test("the names a node sets follow its mode, as the server's variable_names does", () => {
  assert.deepEqual(variableNames({ fields: "a = 1\nb = 2" }), ["a", "b"]);
  assert.deepEqual(variableNames({ mode: "mapping", fields: "a = 1", json: '{"x": 1}' }), ["a"]);
  assert.deepEqual(variableNames({ mode: "json", json: '{"x": 1, "y": {"z": 2}}' }), ["x", "y"]);
  assert.deepEqual(variableNames({ mode: "json", json: '{"x": 1, "Bad": 2}' }), []);
  assert.deepEqual(variableNames({ mode: "json", json: "{" }), []);
  assert.deepEqual(variableNames({ mode: "markdown", markdown_name: "report", markdown: "t" }), ["report"]);
  assert.deepEqual(variableNames({ mode: "markdown", markdown_name: "Bad" }), []);
  assert.deepEqual(variableNames({ mode: "markdown", fields: "a = 1" }), []);
  assert.deepEqual(variableNames(undefined), []);
});

test("an Edit Fields node in the JSON or the Markdown mode offers its variables and their data", () => {
  const nodes = [
    { id: "s", kind: "set", name: "Prepare", config: { mode: "json", json: '{"priority": "high", "config": {"limit": 3}}', fields: "old = 1" } },
    { id: "t", kind: "set", name: "Text", config: { mode: "markdown", markdown_name: "report" } },
  ];
  const inserts = candidatesFor(nodes, { kinds }).map(shown);
  assert.deepEqual(inserts.filter((i) => i.startsWith("var.")), ["var.priority", "var.config", "var.report"]);
  assert.ok(inserts.includes("(Prepare).data.priority") && inserts.includes("(Prepare).data.config"));
  assert.ok(inserts.includes("(Text).data.report"));
  assert.ok(!inserts.includes("(Prepare).data.old"), "what the mode does not use is not offered");
  assert.ok(inserts.includes("(Prepare).file:json.json") && inserts.includes("(Prepare).file:text.md"), "the two files the node may leave");
});

test("the card of the node says what it sets by its mode", () => {
  const caption = FUNCTIONS.caption.set_summary;
  assert.equal(caption({ config: {} }), "no field yet");
  assert.equal(caption({ config: { fields: "priority = high\nvar.score = 3\nBad = 1" } }), "priority, score");
  assert.equal(caption({ config: { mode: "json", json: '{"a": 1, "b": 2}', fields: "old = 1" } }), "JSON: a, b");
  assert.equal(caption({ config: { mode: "json", json: "" } }), "JSON: no key yet");
  assert.equal(caption({ config: { mode: "json", json: "{" } }), "JSON: not valid yet");
  assert.equal(caption({ config: { mode: "markdown", markdown_name: "report" } }), "Markdown: report");
  assert.equal(caption({ config: { mode: "markdown" } }), "Markdown: no name yet");
  const names = Array.from({ length: 30 }, (_, i) => `field_${i}`);
  assert.ok(caption({ config: { mode: "json", json: JSON.stringify(Object.fromEntries(names.map((n) => [n, 1]))) } }).endsWith("…"));
});

test("the first register holds settings the kind has, and none of the second register's", () => {
  const keys = kinds("set").settings.map((s) => s.key);
  for (const held of M.HELD) assert.ok(keys.includes(held), `${held} is a setting of the kind`);
  assert.deepEqual(keys.filter((key) => !M.HELD.includes(key)), ["value_types", "on_failure"], "what the Settings register shows");
  assert.deepEqual(M.HELD.slice(0, 1), ["mode"]);
});
