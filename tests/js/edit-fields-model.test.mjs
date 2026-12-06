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

test("a row may name a type, and the names it sets are the part before the colon", () => {
  assert.deepEqual(variableNames({ fields: "a: number = 1\nvar.b :json= [1]\nc = x: y" }), ["a", "b", "c"]);
  assert.deepEqual(variableNames({ fields: "a: text = 1\nBad: number = 2" }), ["a"], "the type is the server's to judge: the name still counts");
  const caption = FUNCTIONS.caption.set_summary;
  assert.equal(caption({ config: { fields: "priority: string = high\nscore: number = 3" } }), "priority, score");
});

test("a Mapping node offers its variables as data too, as the other modes do", () => {
  const nodes = [{ id: "s", kind: "set", name: "Prepare", config: { fields: "priority: string = high\nscore = 3" } }];
  const inserts = candidatesFor(nodes, { kinds }).map(shown);
  assert.ok(inserts.includes("(Prepare).data.priority") && inserts.includes("(Prepare).data.score"));
  assert.ok(!inserts.includes("(Prepare).data.fields"), "the names are no longer one list in data");
  assert.deepEqual(inserts.filter((i) => i.startsWith("var.")), ["var.priority", "var.score"]);
});

test("the rows of the Mapping text are name, type and value, and write back the same lines", () => {
  assert.deepEqual(M.FIELD_TYPES, ["string", "number", "boolean", "json"]);
  assert.deepEqual(M.parseRows("a: number = 1\n\nvar.b :Boolean= true\nc = x: y = z\nd =\ne"), [
    { name: "a", type: "number", value: "1" },
    { name: "b", type: "boolean", value: "true" },
    { name: "c", type: "", value: "x: y = z" },
    { name: "d", type: "", value: "" },
    { name: "e", type: "", value: "" },
  ]);
  assert.deepEqual(M.parseRows(""), []);
  assert.deepEqual(M.parseRows(undefined), []);
  const text = "a: number = 1\nb = text\nc: json = {\"k\": [1, 2]}\nd =";
  assert.equal(M.formatRows(M.parseRows(text)), text, "a text in the form of the window comes back unchanged");
  assert.equal(M.formatRows(M.parseRows("a=1\nb :string=  x")), "a = 1\nb: string = x");
  assert.equal(M.formatRows([{ name: "", type: "number", value: "" }, { name: "a", type: "", value: "1" }]), "a = 1", "an empty row is not a line");
  assert.equal(M.formatRows([{ name: "", type: "", value: "x" }]), " = x", "a value without a name is left for the server to refuse");
});

test("a row that is added gets a free name and no type, and the list is edited without changing the old one", () => {
  const rows = [{ name: "field", type: "", value: "" }];
  assert.deepEqual(M.addRow(rows), [rows[0], { name: "field_2", type: "", value: "" }]);
  assert.deepEqual(M.addRow([]), [{ name: "field", type: "", value: "" }]);
  assert.equal(rows.length, 1);
  assert.deepEqual(M.setRow(rows, 0, "type", "number"), [{ name: "field", type: "number", value: "" }]);
  assert.deepEqual(M.removeRow([...rows, { name: "b", type: "", value: "" }], 0), [{ name: "b", type: "", value: "" }]);
  assert.deepEqual(M.moveRow([{ name: "a" }, { name: "b" }, { name: "c" }], 0, 2).map((r) => r.name), ["b", "c", "a"]);
  assert.equal(M.moveRow(rows, 0, 5), rows);
});

test("a row without a type shows what the node's value types make of its value, and a row with one shows its own", () => {
  const row = (value, type = "") => ({ name: "a", type, value });
  assert.equal(M.shownType(row("3"), "text"), "string", "text: every value is text");
  assert.equal(M.shownType(row(""), "text"), "string");
  const detected = (value) => M.shownType(row(value), "detect");
  assert.deepEqual(
    ["3", " -1.5 ", "2e3", "true", "false", "null", '{"a": 1}', "[1, 2]", "high", '"quoted"', "", "${var.n}", "1 2", "tru"].map(detected),
    ["number", "number", "number", "boolean", "boolean", "json", "json", "json", "string", "string", "string", "string", "string", "string"],
  );
  assert.equal(M.shownType(row("3"), undefined), "string", "a node that names no value types stores text");
  assert.equal(M.shownType(row("3", "string"), "detect"), "string", "a type of the row wins");
  assert.equal(M.shownType(row("high", "number"), "detect"), "number", "even when the value does not fit it");
  assert.equal(M.formatRows([row("3")]).includes(":"), false, "showing a type does not write it");
});

test("a row with a wrong name, a name twice or an unknown type is told before the server is asked", () => {
  const row = (name, type = "", value = "") => ({ name, type, value });
  assert.equal(M.rowsProblem([row("a"), row("b", "json")]), null);
  assert.equal(M.rowsProblem([row("", "number"), row("", "", "")]), null, "an empty row is no line");
  assert.deepEqual(M.rowsProblem([row("a"), row("Bad")]), { code: "name_format", params: { n: 2 } });
  assert.deepEqual(M.rowsProblem([row("", "", "x")]), { code: "name_format", params: { n: 1 } });
  assert.deepEqual(M.rowsProblem([row("a"), row("var.a")]), { code: "name_twice", params: { name: "a" } });
  assert.deepEqual(M.rowsProblem([row("a", "text")]), { code: "type", params: { n: 1, type: "text" } });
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
