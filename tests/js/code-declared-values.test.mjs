/* The declared values and files of a Code node (ADR-185) in the editor, with no DOM: the places an Input value offers to the Mapping tab, the values and files an Output offers to the
 * suggestions and the explorer, the lines the stored references make, and what the tab says when a declared output is gone. The kind is the real description the server gives (tests/fixtures/node-types.json). */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const JS = "../../openartifact/static/js/";
const { candidatesFor, declaredFilesOf, referenceText } = await import(`${JS}editor/reference-completion.js`);
const { mappingOf } = await import(`${JS}editor/mapping-lines-model.js`);
const { placesOf } = await import(`${JS}editor/mapping-targets-model.js`);
const { validityOf } = await import(`${JS}editor/mapping-validity-model.js`);
const { buildTree } = await import(`${JS}editor/mapping-model.js`);
const { dataFieldsOf } = await import(`${JS}editor/node-types.js`);
const { addField, startField } = await import(`${JS}components/schema-fields-model.js`);

const DESCRIBED = new Map(JSON.parse(readFileSync(new URL("../fixtures/node-types.json", import.meta.url), "utf8")).map((d) => [d.kind, d]));
const kinds = (kind) => DESCRIBED.get(kind);
const SCRIPT = DESCRIBED.get("script");

const ID = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const NAMES = ID(1);
const COUNTER = ID(2);
const READER = ID(3);
const node = (id, name, kind, config = {}) => ({ id, name, kind, config });
const answers = (n) => dataFieldsOf(n, (each) => kinds(each.kind)) ?? [];

const counter = (config = {}) => node(COUNTER, "Counter", "script", { code: "result = {}", output_values: [{ name: "count", type: "number", required: true }, { name: "names", type: "list", required: false, description: "Who was counted" }], output_files: "report.md\nextra.txt?", ...config });

test("the kind says which settings define its declared values and files", () => {
  assert.deepEqual(SCRIPT.data_fields, { setting: "output_values", files: "output_files" });
  const types = Object.fromEntries(SCRIPT.settings.filter((s) => ["input_values", "output_values", "output_files"].includes(s.key)).map((s) => [s.key, [s.type, s.field_extra ?? null, s.field_start_required ?? null]]));
  // ADR-185 update: the output files are rows of the shape `files` now (they were a setting of lines), so that a test that pinned the type pins the rows
  assert.deepEqual(types, { input_values: ["fields", "value", null], output_values: ["fields", null, true], output_files: ["fields", null, true] });
  assert.equal(SCRIPT.settings.find((s) => s.key === "output_files").field_shape, "files");
  assert.equal(SCRIPT.settings.find((s) => s.key === "output_values").field_variable, true, "an output value may name the variable it is read from");
  const inputFiles = SCRIPT.settings.find((s) => s.key === "input_files");
  assert.deepEqual([inputFiles.type, inputFiles.presentation], ["lines", "pairs"], "the input files are the same lines, shown as rows");
});

// ── the Input values: a place for each declared value, like the Output of an action ──

test("each declared input value is a place for a reference, and there is a place for a new one", () => {
  const reader = node(READER, "Reader", "script", { code: "x", input_values: [{ name: "total", type: "number", value: "${(Names).data.count}" }, { name: "title", type: "text", value: "" }] });
  const found = placesOf(reader, SCRIPT.settings);
  const values = found.places.filter((place) => place.key === "input_values");
  assert.deepEqual(values.map((p) => [p.kind, p.label, p.path ?? null, p.state]), [["path", "total", [0, "value"], "text"], ["path", "title", [1, "value"], "empty"], ["new_field", "Input values", null, "empty"]]);
  assert.equal(values[0].text, "${(Names).data.count}");
  assert.equal(values[0].maxLength, 100000, "a value is a content text");
});

test("the Output values and files are no place: they are what the node hands back", () => {
  const found = placesOf(counter(), SCRIPT.settings);
  assert.equal(found.places.some((place) => ["output_values", "output_files"].includes(place.key)), false);
});

// ── the Output values and files: the same list the suggestions and the explorer read ──

test("the declared output values are offered as data.NAME with their type and description, the declared files as file:PATH", () => {
  const nodes = [counter(), node(READER, "Reader", "script", { code: "x" })];
  const found = candidatesFor(nodes, { kinds, exceptId: READER, answers });
  const own = Object.fromEntries(found.filter((c) => c.nodeId === COUNTER && /\.(data\.(count|names)|file:.+)$/.test(c.insert) && c.origin === "settings").map((c) => [c.insert.slice(c.head.length), c]));
  assert.deepEqual(Object.keys(own).sort(), ["data.count", "data.names", "file:extra.txt", "file:report.md"]);
  assert.equal(own["data.count"].valueType, "number");
  assert.equal(own["data.names"].info, "Who was counted");
  assert.equal(referenceText(own["data.count"]), "${node:Counter.data.count}");
  assert.equal(referenceText(own["file:report.md"]), "${node:Counter.file:report.md}");
  assert.equal(own["file:report.md"].complete, true);
});

test("a node that declares nothing offers what it did before: a file reference that goes on with a typed path and no value of its own", () => {
  const nodes = [counter({ output_values: [], output_files: "" }), node(READER, "Reader", "script")];
  const found = candidatesFor(nodes, { kinds, exceptId: READER, answers }).filter((c) => c.nodeId === COUNTER);
  assert.equal(found.some((c) => c.origin === "settings"), false);
  assert.equal(found.some((c) => c.insert.endsWith("file:") && c.complete === false), true);
});

test("the declared names are in the explorer's tree, under data and under file:", () => {
  const roots = buildTree(candidatesFor([counter(), node(READER, "Reader", "script")], { kinds, exceptId: READER, answers }));
  const root = roots.find((r) => r.nodeId === COUNTER);
  const data = root.children.find((c) => c.label === "data");
  assert.deepEqual(data.children.map((c) => c.label).filter((l) => ["count", "names"].includes(l)), ["count", "names"]);
  const files = root.children.find((c) => c.label === "file:");
  assert.deepEqual(files.children.map((c) => c.label), ["report.md", "extra.txt"]);
});

test("a path of the declared files is read from the setting: one a line, a question mark at the end is dropped, none twice", () => {
  assert.deepEqual(declaredFilesOf(counter({ output_files: " a.md \n\nb/c.txt?\na.md\n" }), SCRIPT), ["a.md", "b/c.txt"]);
  assert.deepEqual(declaredFilesOf(counter(), DESCRIBED.get("http")), [], "a kind that does not declare files");
});

// ── the lines the stored references make ──

test("a reference in an Input value is a line from the node it names, whichever way it is written", () => {
  const names = node(NAMES, "Names", "script", { code: "x", output_values: [{ name: "count", type: "number", required: true }] });
  const reader = node(READER, "Reader", "script", { code: "x", input_values: [{ name: "total", type: "number", value: "${(Names).data.count}" }, { name: "by_id", type: "number", value: `\${node:${NAMES}.data.count}` }] });
  const { lines } = mappingOf([names, counter(), reader]);
  assert.equal(lines.length, 1, "two references to one node are one line");
  assert.deepEqual([lines[0].from, lines[0].to, lines[0].occurrences.length], [NAMES, READER, 2]);
  assert.deepEqual(lines[0].occurrences.map((o) => [o.key, o.path]), [["input_values", [0, "value"]], ["input_values", [1, "value"]]]);
});

test("a setting of a later node that reads a declared output or file is a line from the Code node", () => {
  const later = node(READER, "Reader", "artifact", { operation: "Add comment", text: `\${(Counter).data.count} in \${node:${COUNTER}.file:report.md}` });
  const { lines } = mappingOf([counter(), later]);
  assert.deepEqual(lines.map((l) => [l.from, l.to, l.occurrences.length]), [[COUNTER, READER, 2]]);
});

// ── what the tab says of a declared output that is gone ──

const facts = (nodes) => {
  const found = candidatesFor(nodes, { kinds, answers });
  return { kinds, format: () => null, listed: (id, path) => found.some((c) => c.nodeId === id && c.insert.startsWith(`${c.head}${path}`)), valueType: () => undefined };
};
const judge = (nodes) => validityOf(nodes, mappingOf(nodes), facts(nodes));
const verdictsOf = (verdicts) => [...verdicts.lines.values()].flatMap((line) => line.verdicts.map((v) => ({ state: v.state, code: v.code, field: v.field, outputs: v.outputs, file: v.file, files: v.files })));
const reading = (text) => node(READER, "Reader", "artifact", { operation: "Add comment", text });

test("a reference to a declared output or file is fine", () => {
  const verdicts = judge([counter(), reading(`\${node:${COUNTER}.data.count} \${node:${COUNTER}.file:report.md} \${node:${COUNTER}.data.files}`)]);
  assert.deepEqual(verdictsOf(verdicts).map((v) => v.state), ["ok", "ok", "ok"]);
});

test("a reference to an output that was renamed or removed does not fit, like an input the Trigger no longer declares, and names the outputs there are", () => {
  const verdicts = judge([counter({ output_values: [{ name: "total", type: "number", required: true }] }), reading(`\${node:${COUNTER}.data.count}`)]);
  assert.deepEqual(verdictsOf(verdicts), [{ state: "unfit", code: "output_missing", field: "count", outputs: ["total"], file: undefined, files: undefined }]);
});

test("a reference to a file that is not declared any more does not fit and names the files there are", () => {
  const verdicts = judge([counter({ output_files: "summary.md" }), reading(`\${node:${COUNTER}.file:report.md}`)]);
  assert.deepEqual(verdictsOf(verdicts), [{ state: "unfit", code: "node_no_files", field: undefined, outputs: undefined, file: "report.md", files: ["summary.md"] }]);
});

test("a Code node that declares nothing keeps its free data and files: nothing is judged", () => {
  const free = counter({ output_values: [], output_files: "" });
  const verdicts = judge([free, reading(`\${node:${COUNTER}.data.anything} \${node:${COUNTER}.file:whatever.txt}`)]);
  assert.deepEqual(verdictsOf(verdicts).map((v) => v.state), ["unchecked", "unchecked"], "what the run decides is not judged, as before");
});

// ── the type "data" of the input and output values (ADR-185 update) ──

const inputReader = (type, value = `\${(Counter).data.names}`) => node(READER, "Reader", "script", { code: "x", input_values: [{ name: "files", type, value }] });
const judgeWith = (nodes, valueType) => validityOf(nodes, mappingOf(nodes), { ...facts(nodes), valueType: () => valueType });
const statesOf = (verdicts) => verdictsOf(verdicts).map((v) => [v.state, v.code ?? null]);

test("the Code node offers the type List or object for its input and output values, no other kind does", () => {
  for (const key of ["input_values", "output_values"]) assert.equal(SCRIPT.settings.find((s) => s.key === key).field_types.at(-1), "data", key);
  assert.equal(SCRIPT.settings.find((s) => s.key === "input_values").field_types.includes("choice"), false, "an input value is never a choice, as before");
  const others = [...DESCRIBED.values()].filter((d) => d.kind !== "script").flatMap((d) => d.settings.filter((x) => x.type === "fields" && x.field_types).map((x) => `${d.kind}.${x.key}: ${x.field_types.includes("data")}`));
  assert.ok(others.length > 0 && others.every((line) => line.endsWith("false")), others.join(", "));
});

test("a list, an object or a text that is put into the type data is no conflict", () => {
  for (const valueType of ["list", "object", "text", "any"]) {
    assert.deepEqual(statesOf(judgeWith([counter(), inputReader("data")], valueType)), [["ok", null]], valueType);
  }
});

test("the same list into a number is still a conflict, so the judgement above is the type's and not a blind eye", () => {
  assert.deepEqual(statesOf(judgeWith([counter(), inputReader("number")], "list")), [["warning", "type_conflict"]]);
});

// ── the editor of the list: a declared output starts required ──

test("a new row of the declared outputs starts required, any other list as before", () => {
  assert.equal(startField([], true).required, true);
  assert.equal(startField([]).required, false);
  assert.equal(addField([], true)[0].required, true);
});


// ── the rows of the output files and of the input files (ADR-185 update) ──

const { formatPairs, outputRowsOf, parseOutputLines, parsePairs, storedOutputRows, outputRowsProblem, columnPlan } = await import(`${JS}components/column-rows-model.js`);
const { fieldProblem, listProblem, nameOf, rowPlan } = await import(`${JS}components/schema-fields-model.js`);

test("the output files are offered under their mapping name, the path when a row has none", () => {
  const rows = [{ path: "out/raw.md", name: "report.md", required: true }, { path: "notes.txt", name: "", required: false }];
  assert.deepEqual(declaredFilesOf(counter({ output_files: rows }), SCRIPT), ["report.md", "notes.txt"]);
  const found = candidatesFor([counter({ output_files: rows }), node(READER, "Reader", "script", { code: "x" })], { kinds, exceptId: READER, answers });
  const files = found.filter((c) => c.nodeId === COUNTER && c.origin === "settings" && c.insert.includes(".file:")).map((c) => c.insert.slice(c.head.length));
  assert.deepEqual(files, ["file:report.md", "file:notes.txt"], "the path of a renamed file is not offered: the run keeps it under the name");
});

test("a reference to the name of a renamed file fits, one to its path does not", () => {
  const rows = [{ path: "out/raw.md", name: "report.md", required: true }];
  const verdicts = judge([counter({ output_files: rows }), reading(`\${node:${COUNTER}.file:report.md} \${node:${COUNTER}.file:out/raw.md}`)]);
  assert.deepEqual(verdictsOf(verdicts).map((v) => [v.state, v.file]), [["ok", undefined], ["unfit", "out/raw.md"]]);
});

test("the older text of the output files is read as the same rows, a question mark making a file optional", () => {
  assert.deepEqual(parseOutputLines(" a.md \n\nb/c.txt?\n"), [{ path: "a.md", name: "", required: true }, { path: "b/c.txt", name: "", required: false }]);
  assert.deepEqual(outputRowsOf("a.md\nb.txt?"), parseOutputLines("a.md\nb.txt?"));
  assert.deepEqual(outputRowsOf(undefined), []);
  assert.deepEqual(outputRowsOf([{ path: "a.md" }]), [{ path: "a.md", name: "", required: true }], "a row that does not say it is required is");
});

test("output rows are stored as the server takes them: empty rows dropped, a name equal to the path none, required kept", () => {
  assert.deepEqual(storedOutputRows([{ path: " a.md ", name: "a.md", required: true }, { path: "", name: "", required: true }, { path: "b.md", name: "x.md", required: false }]), [
    { path: "a.md", name: "", required: true },
    { path: "b.md", name: "x.md", required: false },
  ]);
  assert.deepEqual(outputRowsProblem([{ path: "", name: "x.md" }]), { code: "path_missing", params: { n: 1 } });
  assert.equal(outputRowsProblem([{ path: "a.md", name: "" }, { path: "", name: "" }]), null, "an empty row is no problem, it is not stored");
});

test("the input files keep their text through the rows: name = reference, a bare reference, blank lines as the parser treats them", () => {
  const text = "report.md = ${node:Fetch.file:report.md}\n${node:Fetch.file:other.md}\nin/x.txt = ${node:A.file:a=b.txt}";
  assert.deepEqual(parsePairs(text), [
    { name: "report.md", value: "${node:Fetch.file:report.md}" },
    { name: "", value: "${node:Fetch.file:other.md}" },
    { name: "in/x.txt", value: "${node:A.file:a=b.txt}" },
  ]);
  assert.equal(formatPairs(parsePairs(text)), text, "a text in this form comes back as it was");
  assert.equal(formatPairs(parsePairs("\n\n a =${node:X.file:y}  \n\n")), "a = ${node:X.file:y}", "blank lines are no rows; spaces around the sign are the editor's form");
});

test("a line that is neither form is kept as a row, so that no line is lost and the server says what is wrong", () => {
  assert.deepEqual(parsePairs("just words\nname = not a reference"), [{ name: "", value: "just words" }, { name: "", value: "name = not a reference" }]);
  assert.equal(formatPairs(parsePairs("just words\nname = not a reference")), "just words\nname = not a reference");
});

test("a row with a name and no value is written as it is, a row with nothing is not written", () => {
  assert.equal(formatPairs([{ name: "a.md", value: "" }, { name: "", value: "" }]), "a.md = ");
});

test("the Mapping tab still draws into the input files as one place that adds a line of the same text, whatever the editor shows", () => {
  const stored = "a.md = ${node:Counter.file:report.md}\n${node:Counter.file:b.md}";
  const reader = node(READER, "Reader", "script", { code: "x", input_files: stored });
  const places = placesOf(reader, SCRIPT.settings).places.filter((place) => place.key === "input_files");
  assert.deepEqual(places.map((p) => [p.kind, p.accepts, p.state, p.text]), [["files", "file", "text", stored]]);
});

test("a declared output that names only its variable is named like it, one with both is named by the name", () => {
  const rows = [{ variable: "iteration", type: "number", required: true }, { name: "it_count", variable: "iteration", type: "number", required: true }];
  assert.deepEqual(answers(counter({ output_values: rows })).map((f) => f.name), ["iteration", "it_count"]);
  const verdicts = judge([counter({ output_values: rows }), reading(`\${node:${COUNTER}.data.it_count} \${node:${COUNTER}.data.iteration} \${node:${COUNTER}.data.itCount}`)]);
  assert.deepEqual(verdictsOf(verdicts).map((v) => [v.state, v.field]), [["ok", undefined], ["ok", undefined], ["unfit", "itCount"]]);
});

test("the list of outputs with a variable column: the name is the variable when it is left empty, the rules of both are checked", () => {
  assert.equal(nameOf({ name: "", variable: "iteration" }, true), "iteration");
  assert.equal(nameOf({ name: "", variable: "iteration" }, false), "");
  assert.equal(listProblem([{ name: "", variable: "iteration", type: "text" }], undefined, 30, true), null);
  // ADR-186: "itCount" is a valid name now; a variable that is longer than a name (up to 64 against 32 characters) still cannot name the field
  assert.equal(listProblem([{ name: "", variable: "itCount", type: "text" }], undefined, 30, true), null);
  assert.deepEqual(listProblem([{ name: "", variable: "v".repeat(33), type: "text" }], undefined, 30, true), { code: "name_format", params: { n: 1 } }, "a variable that is no valid name cannot name the field");
  assert.deepEqual(listProblem([{ name: "ok", variable: "context", type: "text" }], undefined, 30, true), { code: "variable_format", params: { n: 1 } });
  assert.deepEqual(listProblem([{ name: "ok", variable: "__x", type: "text" }], undefined, 30, true), { code: "variable_format", params: { n: 1 } });
  assert.deepEqual(listProblem([{ name: "a", variable: "v", type: "text" }, { name: "", variable: "a", type: "text" }], undefined, 30, true), { code: "name_twice", params: { name: "a" } });
  assert.equal(fieldProblem([{ name: "a", variable: "not a name", type: "text" }], 0, undefined, false), null, "a list without the column ignores it");
});

test("the plan of the rows has a column for the variable only when the list has one", () => {
  assert.deepEqual(rowPlan({ showRequired: true, extra: null, variable: true }).columns, ["grip", "variable", "name", "type", "required", "more"]);
  assert.deepEqual(rowPlan({ showRequired: true, extra: null }).columns, ["grip", "name", "type", "required", "more"]);
  const plan = columnPlan([{ area: "name" }, { area: "extra" }]);
  assert.equal(plan.row, '"grip name extra more"');
  assert.equal(plan.template.split(" ").length >= 4, true);
});
