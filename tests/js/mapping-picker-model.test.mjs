import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { mappingCandidates } from "../../openartifact/static/js/editor/mapping-model.js";
import { choiceOf, placeNear, suggestedName, takesEntry, valueCount, valueRoot, valueRows } from "../../openartifact/static/js/editor/mapping-picker-model.js";
import { placesOf } from "../../openartifact/static/js/editor/mapping-targets-model.js";

// What the picker of the Mapping tab shows and decides (editor/mapping-picker-model.js): the values of the source node are the explorer's own list, the places are those of
// mapping-targets-model.js, and a choice says what it would write without writing anything.
const DESCRIBED = new Map(JSON.parse(readFileSync(new URL("../fixtures/node-types.json", import.meta.url), "utf8")).map((d) => [d.kind, d]));
const kinds = (kind) => DESCRIBED.get(kind);
const ID = (n) => `00000000-0000-4000-8000-00000000000${n}`;
const [FETCH, ASK] = [ID(1), ID(2)];
const fetch = { id: FETCH, kind: "http", name: "Fetch", config: {} };
const ask = { id: ASK, kind: "http", name: "Ask", config: { url: "http://example.test/", body: "" } };
const nodes = new Map([[FETCH, fetch], [ASK, ask]]);
const candidates = mappingCandidates({ nodes: () => [...nodes.values()], contracts: () => null, answers: () => [] }, { kinds });
const root = valueRoot(candidates, FETCH);
const placeOf = (key, node = ask) => placesOf(node, kinds(node.kind).settings).places.find((p) => p.key === key);
const rowsOf = (query = "", open = []) => valueRows(root, query, new Set(open)).map((r) => [r.entry.label, r.depth, r.expandable, Boolean(r.entry.reference)]);

test("the values of a node are the explorer's own, below the node: the fixed fields, and data as a branch", () => {
  const rows = rowsOf();
  assert.deepEqual(rows.find((r) => r[0] === "output"), ["output", 0, false, true]);
  assert.ok(rows.some((r) => r[0] === "data" && r[2] && !r[3]), "data opens and is no value itself");
  assert.ok(rows.every((r) => r[1] === 0), "a branch that is closed shows nothing below it");
});

test("a branch that was opened shows its values one step lower; a node that leaves nothing has no root", () => {
  const open = rowsOf("", ["node:" + FETCH + "/data"]);
  assert.ok(open.some((r) => r[1] === 1), "the values of data");
  assert.equal(valueRoot(candidates, ID(9)), null);
  assert.deepEqual(valueRows(null, "", new Set()), []);
});

test("a search keeps the values that match, opens the way to them and counts them", () => {
  assert.deepEqual(rowsOf("exit_code").map((r) => r[0]), ["exit_code"]);
  assert.deepEqual(rowsOf("nothing matches this"), []);
  assert.equal(valueCount(root, "exit_code"), 1);
  assert.ok(valueCount(root, "") > 5);
  assert.equal(valueCount(null, ""), 0);
  assert.deepEqual(rowsOf("fetch").length, rowsOf().length, "the name of the node alone shows all its values");
});

test("the availability words of the explorer are not part of the rows: the Mapping tab says nothing about the flow", () => {
  assert.ok(valueRows(root, "", new Set()).every((r) => r.entry.availability === undefined));
});

test("choosing a value for an empty place makes it the whole value, in stored form and as the editor shows it", () => {
  const entry = valueRows(root, "", new Set()).find((r) => r.entry.label === "output").entry;
  const done = choiceOf({ entry, place: placeOf("body"), nodes });
  assert.deepEqual(done, { ready: true, reference: `\${node:${FETCH}.output}`, value: `\${node:${FETCH}.output}`, shown: "${node:Fetch.output}", appended: false });
});

test("choosing a value for a place with text appends it and shows the result with the names of the nodes; the text is not touched", () => {
  const entry = valueRows(root, "", new Set()).find((r) => r.entry.label === "output").entry;
  const done = choiceOf({ entry, place: placeOf("url"), nodes });
  assert.equal(done.shown, "http://example.test/${node:Fetch.output}");
  assert.equal(done.value, `http://example.test/\${node:${FETCH}.output}`);
  assert.equal(done.appended, true);
});

test("a branch is no value; no place, a disabled place and a value that does not fit say why", () => {
  const branch = valueRows(root, "", new Set()).find((r) => r.entry.label === "data").entry;
  const output = valueRows(root, "", new Set()).find((r) => r.entry.label === "output").entry;
  assert.deepEqual(choiceOf({ entry: branch, place: placeOf("url"), nodes }), { ready: false, why: "no_value" });
  assert.deepEqual(choiceOf({ entry: null, place: placeOf("url"), nodes }), { ready: false, why: "no_value" });
  assert.deepEqual(choiceOf({ entry: output, place: null, nodes }), { ready: false, why: "no_place" });
  assert.deepEqual(choiceOf({ entry: output, place: { ...placeOf("url"), disabled: "inherited" }, nodes }), { ready: false, why: "inherited" });
  const full = { ...placeOf("url"), text: "x".repeat(1990), maxLength: 2000 };
  const refused = choiceOf({ entry: output, place: full, nodes });
  assert.deepEqual([refused.ready, refused.why, refused.limit], [false, "too_long", 2000]);
  assert.ok(refused.length > 2000);
});

test("the length that is checked is that of the stored text, where the node is its id and not its name", () => {
  const output = valueRows(root, "", new Set()).find((r) => r.entry.label === "output").entry;
  const stored = `\${node:${FETCH}.output}`.length; // 52: the display form "${node:Fetch.output}" has 20
  const fits = choiceOf({ entry: output, place: { ...placeOf("url"), text: "", maxLength: stored }, nodes });
  const short = choiceOf({ entry: output, place: { ...placeOf("url"), text: "", maxLength: stored - 1 }, nodes });
  assert.deepEqual([fits.ready, short.ready, short.why], [true, false, "too_long"]);
});

// The structured places (ADR-161): what choosing a value for a row, a condition, an Output field or a new field would write.
const entryOf = (label) => valueRows(root, "", new Set(["node:" + FETCH + "/data"])).find((r) => r.entry.label === label)?.entry;
const withConfig = (kind, config) => ({ id: ASK, kind, name: "Ask", config });
const found = (kind, config, options) => placesOf(withConfig(kind, config), kinds(kind).settings, options).places;
const REF = (path) => `\${node:${FETCH}.${path}}`;

test("choosing a value for the row of an agent input writes that row, and shows the row as the editor shows it", () => {
  const places = found("agent", { repo: "o/r", inputs: "tone = formal" }, { agentInputs: [{ name: "ticket", type: "text" }, { name: "tone", type: "text" }] });
  const done = choiceOf({ entry: entryOf("output"), place: places.find((p) => p.id === "inputs#ticket"), nodes });
  assert.deepEqual(done, { ready: true, reference: REF("output"), value: `tone = formal\nticket = ${REF("output")}`, shown: "ticket = ${node:Fetch.output}", appended: false });
  const more = choiceOf({ entry: entryOf("output"), place: places.find((p) => p.id === "inputs#tone"), nodes });
  assert.deepEqual([more.value, more.shown, more.appended], [`tone = formal${REF("output")}`, "tone = formal${node:Fetch.output}", true]);
});

test("choosing a value for a part of a condition writes the tree and shows the text of that part", () => {
  const place = found("if", {}).find((p) => p.id === "conditions#items.0.right");
  const done = choiceOf({ entry: entryOf("output"), place, nodes });
  assert.equal(done.ready, true);
  assert.equal(done.value.items[0].right, REF("output"));
  assert.equal(done.shown, "${node:Fetch.output}");
});

test("a new Output field is named from the node and the value, and is written with its type, its description and the reference", () => {
  const place = found("output", { outputs: [{ name: "review", type: "text", required: false, description: "", value: "" }] }).find((p) => p.kind === "new_field");
  assert.equal(suggestedName({ entry: entryOf("output"), place, sourceName: "Fetch" }), "fetch_output");
  const done = choiceOf({ entry: entryOf("output"), place, nodes, sourceName: "Fetch" });
  assert.deepEqual(done.value.at(-1), { name: "fetch_output", type: "text", required: false, description: "Fetch.output", value: REF("output") });
  assert.equal(done.value.length, 2);
  assert.deepEqual([done.ready, done.name, done.shown, done.appended], [true, "fetch_output", "fetch_output = ${node:Fetch.output}", false]);
  const number = choiceOf({ entry: entryOf("exit_code"), place, nodes, sourceName: "Fetch" });
  assert.deepEqual([number.value.at(-1).name, number.value.at(-1).type], ["fetch_exit_code", "number"]);
  const flag = choiceOf({ entry: entryOf("success"), place, nodes, sourceName: "Fetch" });
  assert.equal(flag.value.at(-1).type, "boolean");
});

test("the name of a new field is the user's when they changed it, and a name that cannot be used says why", () => {
  const place = found("output", { outputs: [{ name: "review", type: "text", required: false, description: "", value: "" }] }).find((p) => p.kind === "new_field");
  const entry = entryOf("output");
  assert.equal(choiceOf({ entry, place, nodes, sourceName: "Fetch", name: "answer" }).value.at(-1).name, "answer");
  assert.deepEqual(choiceOf({ entry, place, nodes, sourceName: "Fetch", name: "Fetch.output" }), { ready: false, why: "name_invalid" });
  assert.deepEqual(choiceOf({ entry, place, nodes, sourceName: "Fetch", name: "" }), { ready: false, why: "name_empty" });
  assert.deepEqual(choiceOf({ entry, place, nodes, sourceName: "Fetch", name: "review" }), { ready: false, why: "name_exists" });
});

test("the suggested name of a field that is there already gets the number: the second mapping of the same value is fetch_output_2", () => {
  const place = found("output", { outputs: [{ name: "fetch_output", type: "text", required: false, description: "", value: REF("output") }] }).find((p) => p.kind === "new_field");
  assert.equal(suggestedName({ entry: entryOf("output"), place, sourceName: "Fetch" }), "fetch_output_2");
  assert.equal(suggestedName({ entry: entryOf("data"), place, sourceName: "Fetch" }), "fetch_data");
  assert.equal(suggestedName({ entry: null, place, sourceName: "Fetch" }), "fetch");
  assert.equal(suggestedName({ entry: entryOf("output"), place: { ...place, create: undefined }, sourceName: "Fetch" }), "");
});

test("a new field of Edit Fields takes the suggested name too, and a variable may be 64 characters long", () => {
  const place = found("set", { mode: "mapping", fields: "fetch_output = x" }).find((p) => p.kind === "new_row");
  assert.equal(suggestedName({ entry: entryOf("output"), place, sourceName: "Fetch" }), "fetch_output_2");
  const done = choiceOf({ entry: entryOf("output"), place, nodes, sourceName: "Fetch" });
  assert.deepEqual([done.ready, done.value, done.shown], [true, `fetch_output = x\nfetch_output_2 = ${REF("output")}`, "fetch_output_2 = ${node:Fetch.output}"]);
});

test("a Code node takes a file and says so when the value is not one: the text of a file is no file", () => {
  const place = found("script", {}).find((p) => p.kind === "files");
  assert.deepEqual(choiceOf({ entry: entryOf("output"), place, nodes }), { ready: false, why: "not_file" });
  const file = { ...entryOf("output"), reference: "${node:Fetch.file:output.md}", path: "file:output.md" };
  const done = choiceOf({ entry: file, place, nodes });
  assert.deepEqual([done.ready, done.value, done.shown], [true, `\${node:${FETCH}.file:output.md}`, "${node:Fetch.file:output.md}"]);
});

test("a full Output node, an operator with no right value and a refusal of the length say why in the same words as before", () => {
  const output = entryOf("output");
  const full = Array.from({ length: 30 }, (_, i) => ({ name: `f${i}`, type: "text", required: false, description: "", value: "" }));
  const place = found("output", { outputs: full }).find((p) => p.kind === "new_field");
  assert.deepEqual(choiceOf({ entry: output, place, nodes, sourceName: "Fetch" }), { ready: false, why: "full" });
  const unary = found("if", { conditions: { type: "group", mode: "all", items: [{ type: "condition", value_type: "string", operator: "is empty", left: "", right: "" }] } }).find((p) => p.disabled === "unary");
  assert.deepEqual(choiceOf({ entry: output, place: unary, nodes }), { ready: false, why: "unary" });
  const row = found("agent", { repo: "o/r" }, { agentInputs: [{ name: "ticket", type: "text" }] }).find((p) => p.id === "inputs#ticket");
  const refused = choiceOf({ entry: output, place: { ...row, maxLength: 20 }, nodes });
  assert.deepEqual([refused.ready, refused.why, refused.limit], [false, "too_long", 20]);
});

test("a place that takes a file only is the one place that a value that is no file does not fit; the picker marks it before anything is chosen", () => {
  const files = found("script", {}).find((p) => p.kind === "files");
  const text = found("http", {}).find((p) => p.key === "body");
  assert.equal(takesEntry(files, entryOf("output")), false);
  assert.equal(takesEntry(files, { ...entryOf("output"), path: "file:output.md" }), true);
  assert.equal(takesEntry(files, null), true, "with no value chosen nothing is unfit");
  assert.equal(takesEntry(text, entryOf("output")), true);
  assert.equal(takesEntry(null, entryOf("output")), true);
});

// Where the picker stands next to a card.
const VIEW = { width: 1200, height: 800 };
const SIZE = { width: 760, height: 500 };
const CARD = (left, top) => ({ left, top, right: left + 160, bottom: top + 64 });

test("the picker stands below the card when it fits there, above when it does not, clear of the card", () => {
  assert.deepEqual(placeNear(CARD(100, 100), SIZE, VIEW), { left: 100, top: 172, side: "below" });
  assert.deepEqual(placeNear(CARD(100, 600), SIZE, VIEW), { left: 100, top: 92, side: "above" });
});

test("where neither below nor above has room it stands beside the card: right first, then left", () => {
  const view = { width: 1000, height: 560 };
  assert.deepEqual(placeNear(CARD(20, 250), { width: 700, height: 500 }, view), { left: 188, top: 52, side: "right" });
  assert.deepEqual(placeNear(CARD(760, 250), { width: 700, height: 500 }, view), { left: 52, top: 52, side: "left" });
});

test("where it fits nowhere beside the card it stands as low as the window allows, inside it", () => {
  const found = placeNear(CARD(300, 100), { width: 700, height: 500 }, { width: 800, height: 560 });
  assert.equal(found.side, "over");
  assert.ok(found.left >= 8 && found.left + 700 <= 800 - 8 && found.top >= 8 && found.top + 500 <= 560 - 8, JSON.stringify(found));
});

// ── a guard's place (ADR-177 P7) ──

const guardPlaces = (scopeType, values = {}) => placesOf(ask, kinds("http").settings, { guards: [{ id: "a1", guard: "Health", scopeType, inputs: [{ name: "history", type: "text" }], input_values: values }] }).places.filter((p) => p.guard);

test("a value put into a guard's input is the reference as the input's text, and appended to a text that is there, as for an input of an action node", () => {
  const entry = valueRows(root, "", new Set()).find((r) => r.entry.label === "output").entry;
  const [empty] = guardPlaces("node");
  const done = choiceOf({ entry, place: empty, nodes, sourceName: "Fetch" });
  assert.equal(done.ready, true);
  assert.deepEqual(done.value, { history: `\${node:${FETCH}.output}` });
  const [held] = guardPlaces("node", { history: "Log:", other: "kept" });
  assert.deepEqual(choiceOf({ entry, place: held, nodes, sourceName: "Fetch" }).value, { history: `Log:\${node:${FETCH}.output}`, other: "kept" });
});

test("a guard's input on a stage or an action card takes no input and no loop of an action, with the reason; on a node it does", () => {
  const input = { reference: "${input.topic}", path: "topic" };
  const [onStage] = guardPlaces("stage");
  assert.deepEqual(choiceOf({ entry: input, place: onStage, nodes }), { ready: false, why: "guard_scope" });
  assert.deepEqual(choiceOf({ entry: { reference: "${loop.item}", path: "item" }, place: onStage, nodes }), { ready: false, why: "guard_scope" });
  const [onNode] = guardPlaces("node");
  assert.equal(choiceOf({ entry: input, place: onNode, nodes }).ready, true);
});

test("the Trigger is a source for its declared inputs: the values are the inputs with their types, and a click gives `${input.NAME}`", () => {
  const TRIG = ID(3);
  const withTrigger = new Map([...nodes, [TRIG, { id: TRIG, kind: "trigger", name: "Trigger", config: { inputs: [{ name: "who", type: "text" }, { name: "count", type: "number" }] } }]]);
  const found = mappingCandidates({ nodes: () => [...withTrigger.values()], contracts: () => null, answers: () => [] }, { kinds });
  const trigRoot = valueRoot(found, TRIG, true);
  assert.deepEqual(valueRows(trigRoot, "", new Set()).map((r) => [r.entry.label, r.entry.valueType, r.entry.reference]), [["who", "text", "${input.who}"], ["count", "number", "${input.count}"]]);
  assert.equal(valueRoot(mappingCandidates({ nodes: () => [...nodes.values()], contracts: () => null, answers: () => [] }, { kinds }), TRIG, true), null, "no declared input, no values");
});
